#!/usr/bin/env python3
"""Shared agent runtime used by the Desktop WebManager.

This module contains model interaction, tools, session persistence, permissions
and workspace operations. It is not a standalone terminal-chat entry point.
"""
import ast
import atexit
import base64
import contextvars
import copy
import difflib
import fnmatch
import gzip
import html
import http.client
import importlib
import importlib.machinery
import ipaddress
import io
import json
import mimetypes
import os
import signal
import platform
import re
import stat
import shlex
import shutil
import socket
import ssl
import subprocess
import sys
import textwrap
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from contextlib import contextmanager
from dataclasses import dataclass

DESKTOP_VERSION = "B2.1"
AGENT_VERSION = "0.38"  # two SmartCache slots and closed tool-call handling
from datetime import datetime
from decimal import Decimal
from html.parser import HTMLParser
from pathlib import Path

# Windows embeddable Python can omit the script directory from sys.path.
# Load only modules beside this entry point, regardless of the current folder.
_PROJECT_DIR = str(Path(__file__).resolve().parent)
if _PROJECT_DIR not in sys.path:
    sys.path.insert(0, _PROJECT_DIR)

from agent_modules.loader import load_agent_section as _load_agent_section

from workspace_metrics import workspace_size_bytes
import workspace_ops
import arena_security
import project_policy

def _blender_component_present() -> bool:
    """Check the bundled Blender tool manifest and its program-file dependencies.

    This is an installation check, not a runtime compatibility or permission check.
    The registry loader only reads packages from ``<program>/tools``; it never
    discovers code from a chat workspace or a user-provided search path.
    """
    registry = globals().get("TOOL_REGISTRY", {})
    return isinstance(registry, dict) and "blender" in registry


def _load_blender_component():
    """Load only the legacy Blender runtime dependency shipped with its package."""
    if not _blender_component_present():
        return None
    module_path = Path(_PROJECT_DIR) / "blender_tools.py"
    if module_path.is_symlink() or not module_path.is_file():
        raise ImportError("Файл Blender runtime отсутствует или небезопасен")
    existing = sys.modules.get("blender_tools")
    if existing is not None:
        origin = getattr(existing, "__file__", None)
    else:
        # Resolve only against the protected program directory before execution.
        spec = importlib.machinery.PathFinder.find_spec("blender_tools", [_PROJECT_DIR])
        origin = spec.origin if spec is not None else None
    if not origin or Path(origin).resolve().parent != Path(_PROJECT_DIR).resolve():
        raise ImportError("blender_tools найден вне каталога приложения; загрузка запрещена")
    return importlib.import_module("blender_tools")


# Capture once before any agent-controlled child process is launched.
_ARENA_API_KEY = arena_security.take_key_from_environment()

from runtime_paths import RuntimePaths


_PROGRAM_PATHS = RuntimePaths.plan(Path(__file__).resolve().parent)
WORK_MODE_FILE = _PROGRAM_PATHS.legacy_file("agent_work_mode.txt")


def _load_work_mode() -> str:
    """Read the supported legacy work mode; removed/unknown values safely fall back to chat."""
    try:
        value = os.environ.get("AI_WORK_MODE", "").strip().lower() or WORK_MODE_FILE.read_text(encoding="ascii").strip().lower()
    except OSError:
        return "chat"
    return "blender" if value == "blender" else "chat"


WORK_MODE = _load_work_mode()
BLENDER_MODE = WORK_MODE == "blender"

AGENT_DIR = Path(__file__).resolve().parent
def _default_workspace(agent_dir: Path, platform: str) -> Path:
    # Existing Windows installs keep their established D: path; an installer
    # choosing another folder opts in to storing workspaces beside the agent.
    if platform == "nt" and not (agent_dir / ".workspace_in_install_dir").is_file():
        return Path(r"D:\AI\agent_workspace")
    return agent_dir / "agent_workspace"


RUNTIME_PATHS = _PROGRAM_PATHS
_DEFAULT_WORKSPACE = _default_workspace(AGENT_DIR, os.name)
AGENT_WORKSPACE_DIR = RUNTIME_PATHS.workspaces.expanduser().resolve()
WORKSPACE_LIMIT_BYTES = 3 * 1024 ** 3
WORKSPACE_WARNING_BYTES = WORKSPACE_LIMIT_BYTES * 5 // 4  # уровень +25%: заметнее, но без блокировок/удаления
MAX_LOCAL_IMAGE_BYTES = 12 * 1024 * 1024
ALLOWED_LOCAL_IMAGE_MIMES = {"image/png", "image/jpeg", "image/webp", "image/gif"}
VISION_MODE_FILE = RUNTIME_PATHS.legacy_file("vision_mode.txt")
PRIMARY_SERVER_STATE_FILE = RUNTIME_PATHS.legacy_file("primary_server.conf")
MODELS_DIR = RUNTIME_PATHS.models
AGENT_PID_FILE = RUNTIME_PATHS.legacy_file("agent.pid")


def ensure_agent_workspace() -> Path:
    """Create and return the shared root containing one workspace per chat."""
    AGENT_WORKSPACE_DIR.mkdir(parents=True, exist_ok=True)
    return AGENT_WORKSPACE_DIR


def ensure_chat_workspace(chat_id: str, workspace_root: Path | None = None) -> Path:
    """Create a chat-specific workspace under the shared workspace root."""
    chat_id = str(chat_id or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", chat_id):
        raise ValueError("Недопустимый идентификатор чата для рабочей папки.")
    if workspace_root is None:
        root = ensure_agent_workspace().resolve()
    else:
        root = Path(workspace_root).expanduser().resolve(strict=True)
        if not root.is_dir():
            raise ValueError("Выбранный корень рабочих папок недоступен.")
    workspace = root / chat_id
    workspace.mkdir(parents=True, exist_ok=True)
    resolved = workspace.resolve()
    try:
        common = os.path.commonpath([os.path.normcase(str(root)), os.path.normcase(str(resolved))])
    except (OSError, ValueError) as e:
        raise ValueError("Не удалось проверить рабочую папку чата.") from e
    if common != os.path.normcase(str(root)) or resolved.parent != root:
        raise ValueError("Папка чата выходит за пределы корневой рабочей папки или подменена ссылкой.")
    return resolved



def workspace_size_level(size_bytes: int) -> str:
    """Информационный уровень для веб-индикатора; не участвует в разрешениях операций."""
    try:
        size = max(0, int(size_bytes))
    except (TypeError, ValueError):
        size = 0
    if size > WORKSPACE_WARNING_BYTES:
        return "high"
    if size > WORKSPACE_LIMIT_BYTES:
        return "mild"
    return ""


AGENT_ACTIVITY_FILE = RUNTIME_PATHS.legacy_file("agent_activity.txt")
AGENT_RESTART_FILE = RUNTIME_PATHS.legacy_file("agent_restart.request")
AGENT_RESTART_ACK_FILE = RUNTIME_PATHS.legacy_file("agent_restart.ack")
_AGENT_OWNED_PID = None

# WebManager hooks; the Desktop runtime configures them when it owns the agent.
WEB_MODE = False
WEB_EVENT_HOOK = None
WEB_PERMISSION_HANDLER = None
# Trusted Desktop-only policy/usage callbacks; no dynamic module import surface.
DESKTOP_COMPONENT_DISABLED = None
DESKTOP_ARENA_KEY_PROVIDER = None
DESKTOP_ARENA_REQUEST_GUARD = None
DESKTOP_ARENA_FINISH_HOOK = None
WEB_CANCEL_EVENT = threading.Event()
_WEB_IO_LOCK = threading.RLock()
_WEB_CURRENT_CANCEL = None
_WEB_CURRENT_COMMAND = None
_WEB_REQUEST_IDENTITY = contextvars.ContextVar("web_request_identity", default=None)


@contextmanager
def web_request_scope(identity):
    token = _WEB_REQUEST_IDENTITY.set(identity)
    try:
        yield
    finally:
        _WEB_REQUEST_IDENTITY.reset(token)


def configure_web_ui(event_hook=None, permission_handler=None):
    """Attach the Desktop WebManager event and permission adapters."""
    global WEB_MODE, WEB_EVENT_HOOK, WEB_PERMISSION_HANDLER
    WEB_MODE = True
    WEB_EVENT_HOOK = event_hook
    WEB_PERMISSION_HANDLER = permission_handler


def _ui_event(event_type: str, **payload) -> None:
    hook = WEB_EVENT_HOOK
    if not WEB_MODE or hook is None:
        return
    try:
        event = {"type": event_type, **payload}
        identity = _WEB_REQUEST_IDENTITY.get()
        if identity is not None:
            event["_request_identity"] = identity
        hook(event)
    except Exception:
        pass  # UI observers must never break the agent's normal turn.


def request_web_stop(reason: str = "user") -> None:
    """Stop the active Desktop model stream or command."""
    reason = "restart" if reason == "restart" or _restart_requested() else "user"
    WEB_CANCEL_EVENT.set()
    if "_INTERRUPTED" in globals():
        _INTERRUPTED["flag"] = True
        _INTERRUPTED["reason"] = reason
    with _WEB_IO_LOCK:
        cancel = _WEB_CURRENT_CANCEL
    if cancel is not None:
        cancel.abort(reason)
    # Command subprocesses are stopped by _run_live's polling loop so Windows can
    # terminate the complete child process tree rather than only its shell.


class _AgentRestartRequested(Exception):
    """Безопасный выход агента после сохранения чата для переключения серверов."""


def _read_restart_token() -> str:
    try:
        return AGENT_RESTART_FILE.read_text(encoding="ascii", errors="ignore").strip()
    except OSError:
        return ""


def _restart_requested() -> bool:
    return bool(_read_restart_token())


def _atomic_agent_text(path: Path, text: str) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _set_agent_activity(value: str) -> None:
    try:
        _atomic_agent_text(AGENT_ACTIVITY_FILE, value + "\n")
    except OSError:
        pass


def _agent_pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        try:
            import ctypes
            kernel32 = ctypes.windll.kernel32
            kernel32.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
            kernel32.OpenProcess.restype = ctypes.c_void_p
            kernel32.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
            kernel32.GetExitCodeProcess.restype = ctypes.c_int
            kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
            handle = kernel32.OpenProcess(0x1000, False, pid)
            if not handle:
                return False
            code = ctypes.c_ulong()
            ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
            kernel32.CloseHandle(handle)
            return bool(ok and code.value == 259)
        except Exception:
            return False
    try:
        os.kill(pid, 0)
        stat = Path(f"/proc/{pid}/stat")
        if stat.exists():
            try:
                if stat.read_text(encoding="ascii").split()[2] == "Z":
                    return False
            except (OSError, IndexError):
                pass
        return True
    except OSError:
        return False


def _claim_agent_instance() -> bool:
    """Ensure one Desktop WebManager owns the shared agent runtime."""
    global _AGENT_OWNED_PID
    pid = os.getpid()
    for _ in range(2):
        try:
            fd = os.open(str(AGENT_PID_FILE), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            try:
                old = int(AGENT_PID_FILE.read_text(encoding="ascii").strip())
            except (OSError, ValueError):
                old = 0
            if old and old != pid and _agent_pid_alive(old):
                print(f"Другой экземпляр агента уже работает (PID {old}); второй не запускаю.")
                return False
            try:
                AGENT_PID_FILE.unlink(missing_ok=True)
            except OSError:
                return False
            continue
        except OSError as exc:
            print(f"Не удалось создать маркер агента: {exc}")
            return False
        try:
            with os.fdopen(fd, "w", encoding="ascii") as f:
                f.write(str(pid) + "\n")
            _AGENT_OWNED_PID = pid
            _set_agent_activity("idle")
            atexit.register(_release_agent_instance)
            return True
        except OSError as exc:
            try:
                AGENT_PID_FILE.unlink(missing_ok=True)
            except OSError:
                pass
            print(f"Не удалось записать маркер агента: {exc}")
            return False
    print("Не удалось получить единственный экземпляр агента.")
    return False


def _release_agent_instance() -> None:
    if _AGENT_OWNED_PID != os.getpid():
        return
    _set_agent_activity("stopped")
    try:
        if int(AGENT_PID_FILE.read_text(encoding="ascii").strip()) == os.getpid():
            AGENT_PID_FILE.unlink(missing_ok=True)
    except (OSError, ValueError):
        pass

# Терминальный вывод читается агентом и веб-чатом как UTF-8; не зависим от OEM-кодовой страницы Windows.
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

# Включаем ANSI-цвета в современной консоли Windows.
if os.name == "nt" and os.environ.get("AI_DESKTOP_WINDOWED") != "1":
    try:
        os.system("")
    except Exception:
        pass


# ---------------------------------------------------------------- оформление чата
_load_agent_section(globals(), 'terminal_ui')


# Разметка выделения, которую модель может писать в ответе: [[red]]важно[[/]]








# ---------------------------------------------------------------- свёрнутые блоки
# Размышление модели и вывод команд: строка-заголовок и 3 последние строки под ней:
#   🧠 Размышление ▸ #1 · 685 симв.
#       последние строки размышления
#   >_ Терминал ▸ #2 · exit 0 · 12 строк
#       последние строки вывода
# Tab открывает панель блоков прямо во время ответа модели (и /b в приглашении).
# В панели: стрелки выбирают, Enter раскрывает или сворачивает, Tab, Esc или q закрывают.
# Пока панель открыта, Esc закрывает её и не прерывает модель. Ctrl+C прерывает всегда.












































# ---------------------------------------------------------------- система
def _env_info(workspace_dir: Path | None = None) -> str:
    """Факты о машине, чтобы модель не тратила вызовы инструментов на их выяснение."""
    workspace_dir = Path(workspace_dir or AGENT_WORKSPACE_DIR).expanduser().resolve()
    if os.name == "nt":
        shell = "cmd.exe (синтаксис Windows; PowerShell доступен через powershell -NoProfile -Command \"...\"; НЕ Linux)"
        hint = ("НЕ используй Linux-команды: uname, ls, cat, grep, pwd, python3 - их тут нет. "
                "Вместо них: dir, type, findstr, echo %CD%, python. "
                "findstr: слова через ПРОБЕЛ - это ИЛИ; знак | ищет буквально (нужен /r для регулярки). "
                "Код выхода 1 у findstr = совпадений нет, а НЕ 'файла нет'. Существование файла проверяй через dir. "
                "Не делай выводов о файле по пустому результату findstr. "
                "Несколько команд можно соединить в одну знаком &")
        py_cmd = "python"
    else:
        shell = "/bin/sh (Linux)"
        hint = ("Используй обычные Linux-команды: ls, cat, grep, python3.\n"
                "- Пути со скобками и пробелами ВСЕГДА в кавычках: "
                "\"/home/user/Download/файл (10).zip\"")
        py_cmd = "python3"
    cpu = os.environ.get("PROCESSOR_IDENTIFIER") or platform.processor() or platform.machine()
    skills = sorted({skill for tool in TOOL_REGISTRY.values() if _tool_available(tool.id) for skill in tool.skills}) if _tool_available("run_command") else []
    skill_line = ("- Навыки встроенных инструментов (читай нужный SKILL.md командой type или cat): "
                  + ", ".join(skills) + "\n") if skills else ""
    return (
        "\nИзвестные факты о машине (НЕ проверяй их командами, они уже известны):\n"
        f"- Операционная система: {platform.platform()}\n"
        f"- Процессор: {cpu}\n"
        f"- Оболочка инструмента run_command: {shell}\n"
        f"- Папка программы: {AGENT_DIR}\n"
        f"- Корень рабочих папок всех чатов: {AGENT_WORKSPACE_DIR}\n"
        f"- Рабочая папка этого чата: {workspace_dir}\n"
        f"{skill_line}"
        f"- Python УЖЕ установлен и работает (на нем запущен сам агент): {sys.executable}\n"
        f"  В терминале он вызывается командой: {py_cmd}\n"
        f"- {hint}\n"
    )


_load_agent_section(globals(), 'prompts')










_load_agent_section(globals(), 'tool_calls')


































# -1 = без ограничения: ответ идёт до конца, границей остаётся CONTEXT. AI_MAX_TOKENS задаёт свой лимит.
# Температура: LFM и Qwen держат 0.3, а DeepSeek-R1 советует 0.5-0.7 (иначе зацикливание).
_load_agent_section(globals(), 'model_client')






# ---------------------------------------------------------------- HTTP -> модель
# Ответ читается потоком (stream: true): внизу чата видны пришедшие фрагменты,
# а токены и скорость — только если сервер отдал точное число токенов и поток был постепенным.
# Set only by the local Desktop manager, never inherited from untrusted input.




# Родные вызовы инструментов: llama.cpp/KoboldCpp с шаблоном Qwen3 умеют сами
# возвращать tool_calls, если передать "tools". Это точнее, чем уговаривать
# модель текстом. Выключить: AI_NATIVE_TOOLS=0
_load_agent_section(globals(), 'tools_registry')







# Static built-ins only: this does not discover, import, or execute user plugins.


# Session restrictions only narrow the legacy global policy; they never grant access.




































# ---------------------------------------------------------------- живой вывод
# Во время ответа модели и во время команды под строкой прогресса показываются
# последние 3 строки размышления или вывода. Область перерисовывается на месте,
# а когда процесс заканчивается, очищается, и печатается обычный свёрнутый блок.
















_load_agent_section(globals(), 'command_execution')






# ---------------------------------------------------------------- прерывание ответа
# Пока модель генерирует, агент читает нажатия клавиш. Esc или Ctrl+C закрывают
# поток и возвращают управление в приглашение "Ты:", не убивая программу.
# Ввод во время ответа: буфер строки, очередь готовых сообщений, флаги разрыва потока.


# Живой счётчик контекста: реальные токены промпта от сервера + оценка новых сообщений.
# Сжимаем историю только когда действительно близко к пределу: любая правка
# старых сообщений обнуляет кэш префикса на сервере, а он и есть главный
# источник скорости на повторных ходах.
























_OVERFLOW_WORDS = ("exceed", "context", "too long", "too large", "n_ctx", "maximum")






































# ================================================================ НАВЫКИ
# Подробные инструкции по инструментам лежат в папке skills/ рядом с агентом, а не в системном
# промпте. Модель читает нужный файл сама (командой type/cat), когда он понадобился.
# Файлы создаются при первом запуске, если их ещё нет. Уже существующие файлы не перезаписываются,
# так что их можно править и дополнять вручную.




# ---- подробные навыки (вынесены из системного промпта, чтобы промпт был короче)


















# ---------------------------------------------------------------- web-инструменты
# Движок на базе websearch.py из скилла пользователя (stdlib + curl, если есть):
# несколько поисковиков с автоперебором, чтение страниц, сырой README с GitHub.
_load_agent_section(globals(), 'web_tools')



















































# The Desktop can inspect only coarse, query-free network telemetry. The internal
# trace above remains for the core's answer path and is never exposed by this API.








































# Защита от зацикливания: модель любит по кругу открывать одну и ту же
# тяжёлую страницу и забивать ею контекст. В ходе чата эти кэши изолированы
# от других ходов и сессий; standalone-вызовы используют старые глобальные кэши.















# ---------------------------------------------------------------- терминал


# ================================================================ РАЗРЕШЕНИЯ
_load_agent_section(globals(), 'permissions')

# Права устроены как в Claude Code: файл правил allow / ask / deny рядом с агентом.
# Проверка идёт строго в порядке deny -> ask -> allow, первое совпадение выигрывает.
# Но, в отличие от простого "можно команду X", каждая команда ещё и разбирается:
# на какие подкоманды она делится, к какому классу относится каждая и что она
# вообще делает. Поэтому "разрешить чтение один раз" = разрешить cat/head/grep/
# ls/find целиком на все файлы, а не по одному запросу на файл.


# Эти запреты действуют всегда, даже в режиме --yolo, и их нельзя "переразрешить".


# программа -> (класс, что делает)






_PERMISSION_POLICY_MAX_BYTES = 256 * 1024
_PERMISSION_RULE_MAX_CHARS = 512































































_load_agent_section(globals(), 'tools')





























# CLI and WebManager share the selected provider and confirmation mode only.




# Each dispatcher adapts the existing handler signature; it does not grant permissions.



















# ---------------------------------------------------------------- откат правок
# Перед командой класса write/delete агент копирует затрагиваемые файлы в .agent_snapshots/<id>/ текущего чата.
# /undo возвращает файлы из последнего снимка этого чата. Новые файлы, созданные после снимка,
# агент НЕ удаляет сам, а только перечисляет: удаление решает пользователь.


























# ---------------------------------------------------------------- тесты проекта






# ---------------------------------------------------------------- картинки



















# ---------------------------------------------------------------- сохранённые чаты
_load_agent_section(globals(), 'agent_loop')




























# Cache only metadata, never message bodies. File identity and timestamps are
# checked on every scan, so edits, replacements and deletions invalidate entries.












# ---------------------------------------------------------------- меню выбора чата
















# ---------------------------------------------------------------- главный цикл














# ---------------------------------------------------------------- сжатие чата (по образцу Claude Code)
# Три уровня: 1) _compact_history - старые результаты инструментов (дёшево);
# 2) _auto_compact - конспект пишет сама модель, последние сообщения идут дословно;
# 3) _carry_over - запасной вариант, если модель не смогла написать конспект 3 раза подряд.








































# ---------------------------------------------------------------- команды и подсказки












# ---------------------------------------------------------------- строка статуса в шапке










if __name__ == "__main__":
    print("Standalone CLI is retired; start the Desktop application instead.", file=sys.stderr)
    raise SystemExit(2)
