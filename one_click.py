# -*- coding: utf-8 -*-
"""Orchestrates the Windows one-click launcher and prevents duplicate agents."""
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

# Windows embeddable Python can omit the script directory from sys.path.
# Load only modules beside this entry point, regardless of the current folder.
_PROJECT_DIR = str(Path(__file__).resolve().parent)
if _PROJECT_DIR not in sys.path:
    sys.path.insert(0, _PROJECT_DIR)

from launcher_common import process_alive, read_pid, legacy_agent_running, http_ready
from runtime_paths import RuntimePaths

ROOT = Path(__file__).resolve().parent
RUNTIME_PATHS = RuntimePaths.plan(ROOT)
PICKER_REQUEST = RUNTIME_PATHS.legacy_file("picker_setup.request")
PICKER_STATUS = RUNTIME_PATHS.legacy_file("picker_setup.status")
REVIEWER_CONFIG = RUNTIME_PATHS.legacy_file("agent_reviewer.conf")
AGENT_PID = RUNTIME_PATHS.legacy_file("agent.pid")
PRIMARY_PID = RUNTIME_PATHS.legacy_file("primary_server.pid")



def agent_running() -> bool:
    return process_alive(read_pid(AGENT_PID))



def reviewer_enabled() -> bool:
    try:
        for line in REVIEWER_CONFIG.read_text(encoding="utf-8", errors="replace").splitlines():
            key, sep, value = line.partition("=")
            if sep and key.strip().lower() == "enabled":
                return value.strip() == "1"
    except OSError:
        pass
    return False


def start_picker() -> None:
    if os.name != "nt":
        raise RuntimeError("3_ONE_CLICK_ALL.bat предназначен для Windows.")
    # The Windows `start` command opens a separate console, as the original BAT did.
    subprocess.Popen('start "Local AI Server" START_AI.bat', cwd=str(ROOT), shell=True)


def wait_primary(timeout: int = 900) -> bool:
    deadline = time.time() + timeout
    next_note = time.time() + 10
    while time.time() < deadline:
        if http_ready(5001):
            return True
        if time.time() >= next_note:
            print("Жду основную модель на порту 5001…", flush=True)
            next_note = time.time() + 10
        time.sleep(1)
    return False


def wait_setup(token: str, timeout: int = 900) -> str | None:
    deadline = time.time() + timeout
    next_note = time.time() + 10
    while time.time() < deadline:
        try:
            data = json.loads(PICKER_STATUS.read_text(encoding="utf-8"))
            if data.get("token") == token and data.get("state") == "done":
                return str(data.get("action", "failed"))
        except (OSError, ValueError):
            pass
        if time.time() >= next_note:
            print("Жду выбора проверяющей модели в окне Local AI Server…", flush=True)
            next_note = time.time() + 10
        time.sleep(0.5)
    return None


def wait_reviewer(timeout: int = 360) -> bool:
    if not reviewer_enabled():
        return True
    deadline = time.time() + timeout
    next_note = time.time() + 10
    while time.time() < deadline:
        if http_ready(5002):
            return True
        if time.time() >= next_note:
            print("Жду проверяющую модель на порту 5002…", flush=True)
            next_note = time.time() + 10
        time.sleep(1)
    return False


def _agent_environment() -> dict:
    """Mirror the environment set by 2_START_AGENT.bat for the browser process."""
    env = os.environ.copy()
    env["AI_IMAGE_HOME"] = str(ROOT / "image")
    context_file = ROOT / "agent_context.bat"
    try:
        text = context_file.read_text(encoding="utf-8", errors="replace")
        match = re.search(r'(?im)^\s*@?\s*set\s+"?AI_CONTEXT\s*=\s*(\d+)"?\s*$', text)
        if match:
            env["AI_CONTEXT"] = match.group(1)
    except OSError:
        pass
    return env


def launch_agent() -> int:
    if agent_running() or legacy_agent_running():
        print("Найден работающий агент. Сохраняю текущий чат и переключаюсь на браузерный сайт…", flush=True)
        try:
            # Reuse the launcher's safe restart protocol so a running CLI/web chat
            # can finish or stop its current turn, save history, and release agent.pid.
            import pick_model
            if not pick_model._request_agent_restart(timeout=180):
                print("Не удалось безопасно переключить агент на сайт. Закрой старый CLI через /exit и повтори запуск.")
                return 1
        except Exception as exc:
            print(f"Не удалось безопасно завершить прежний агент: {exc}")
            return 1
    if reviewer_enabled() and not wait_reviewer():
        print("Проверяющая не поднялась за 6 минут. Отключаю её; запускаю основной чат без проверки.")
        try:
            REVIEWER_CONFIG.write_text("enabled=0\n", encoding="utf-8")
        except OSError:
            pass
    print("Сервер готов. Открываю сайт в браузере; терминальный чат не запускаю. "
          "Это окно оставь открытым для работы сайта; логи KoboldCpp смотри в панели «Логи KoboldCpp».\n",
          flush=True)
    try:
        return subprocess.call([sys.executable, str(ROOT / "web_app.py")], cwd=str(ROOT),
                               env=_agent_environment())
    except OSError as exc:
        print(f"Не удалось запустить браузерный интерфейс: {exc}")
        return 1


def main() -> int:
    required = ("agent.py", "runtime_paths.py", "project_policy.py", "arena_security.py", "workspace_ops.py", "workspace_metrics.py", "web_app.py", "web_ui.html", "web/static/app.js", "web/static/app.css", "launcher_common.py", "pick_model.py")
    missing = [name for name in required if not (ROOT / name).is_file()]
    if missing:
        print("[ОШИБКА] В папке проекта не хватает файлов: " + ", ".join(missing) + ". "
              "Распакуй полный архив рядом с 3_ONE_CLICK_ALL.bat.", flush=True)
        return 1
    print("Запускаю выбор модели/проверяющей в отдельном окне…", flush=True)
    already_running = http_ready(5001) or process_alive(read_pid(PRIMARY_PID))
    token = ""
    if already_running:
        token = uuid.uuid4().hex
        PICKER_STATUS.unlink(missing_ok=True)
        PICKER_REQUEST.write_text(token + "\n", encoding="ascii")
    else:
        PICKER_REQUEST.unlink(missing_ok=True)
        PICKER_STATUS.unlink(missing_ok=True)

    try:
        start_picker()
    except Exception as exc:
        print(f"Не удалось открыть START_AI.bat: {exc}")
        return 1

    if already_running:
        action = wait_setup(token)
        PICKER_REQUEST.unlink(missing_ok=True)
        if action is None:
            print("Выбор не завершился за 15 минут. Основной сервер не трогаю.")
            return 1
        if action == "cancel":
            print("Настройка проверяющей отменена.")
        elif action == "failed":
            print("Настройка не завершилась; оставляю работающие серверы без изменений.")
        if not wait_primary(timeout=900):
            print("Основная модель не ответила на порту 5001; проверь окно сервера.")
            return 1
        # When the active agent was restarted it removes agent.pid on exit; the fresh
        # process is started only after the picker has finished with both model servers.
        if action == "restart":
            deadline = time.time() + 30
            while time.time() < deadline and agent_running():
                time.sleep(0.25)
            if agent_running():
                print("Старый агент ещё работает; не запускаю второй экземпляр. Чат не тронут.")
                return 0
        elif agent_running() or legacy_agent_running():
            print("Текущий агент будет безопасно сохранён и переключён на браузерный сайт.", flush=True)
    else:
        if not wait_primary(timeout=900):
            print("Основная модель не ответила за 15 минут. Проверь окно Local AI Server.")
            return 1

    if reviewer_enabled() and not wait_reviewer():
        print("Проверяющая пока недоступна; смотри отдельное окно KoboldCpp на порту 5002.")
    return launch_agent()


if __name__ == "__main__":
    raise SystemExit(main())
