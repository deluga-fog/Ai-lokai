"""Explicit, per-manager lifecycle for optional Blender jobs.

This wrapper never discovers/starts Blender during app boot. The executable path
is stored in Desktop data, jobs are session-bound, each operation needs an
explicit confirmation, and shutdown requests cancellation only for a child job
owned by this manager. It is a consent aid, not an OS sandbox.
"""
from __future__ import annotations

import json
import os
import stat
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path


_REPARSE = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _plain_file(path: Path) -> bool:
    try:
        info = path.lstat()
    except OSError:
        return False
    return (stat.S_ISREG(info.st_mode) and not stat.S_ISLNK(info.st_mode)
            and not bool(getattr(info, "st_file_attributes", 0) & _REPARSE))


class LocalBlenderLifecycle:
    """A selected Blender binary and at most one confirmed background job."""

    def __init__(self, data_dir: Path | str, manager):
        self.data_dir = Path(data_dir).expanduser().resolve(strict=False)
        self.config_file = self.data_dir / "desktop_blender.json"
        self.settings_file = self.data_dir / "desktop_blender_render_settings.json"
        self._manager = manager
        self._lock = threading.RLock()
        self._job: dict | None = None
        self._worker: threading.Thread | None = None
        self._cancel: threading.Event | None = None

    def _read_selected_path(self) -> tuple[str, bool]:
        try:
            if not _plain_file(self.config_file):
                return "", self.config_file.exists() or self.config_file.is_symlink()
            raw = json.loads(self.config_file.read_text(encoding="utf-8"))
            value = raw.get("executable", "") if isinstance(raw, dict) else ""
            if not isinstance(value, str) or not value or len(value) > 4000:
                return "", True
            candidate = Path(value)
            if not candidate.is_absolute() or candidate.name.lower() != "blender.exe":
                return "", True
            return str(candidate), False
        except (OSError, ValueError, TypeError):
            return "", True

    def executable(self, *, required: bool = True) -> Path | None:
        selected, invalid = self._read_selected_path()
        if invalid:
            if required:
                raise ValueError("Выбранный путь Blender недоступен; проверьте выбор в Desktop.")
            return None
        if not selected:
            if required:
                raise ValueError("Выберите установленный blender.exe; приложение не скачивает Blender.")
            return None
        path = Path(selected)
        if not _plain_file(path):
            if required:
                raise ValueError("Выбранный blender.exe не найден как обычный файл.")
            return path
        return path.resolve(strict=True)

    def set_executable(self, value: str) -> dict:
        if not isinstance(value, str) or len(value) > 4000:
            raise ValueError("Укажите полный путь к blender.exe.")
        if value == "":
            self.data_dir.mkdir(parents=True, exist_ok=True)
            try:
                self.config_file.unlink(missing_ok=True)
            except OSError as exc:
                raise OSError("Не удалось сбросить выбор Blender.") from exc
            return {"executable": "", "configured": False, "executable_exists": False}
        candidate = Path(value).expanduser()
        if not candidate.is_absolute() or candidate.name.lower() != "blender.exe":
            raise ValueError("Нужен абсолютный путь к файлу blender.exe.")
        if not _plain_file(candidate):
            raise ValueError("Файл blender.exe не найден или является ссылкой/reparse point.")
        selected = str(candidate.resolve(strict=True))
        self.data_dir.mkdir(parents=True, exist_ok=True)
        temporary = self.config_file.with_name(self.config_file.name + "." + uuid.uuid4().hex + ".tmp")
        try:
            with temporary.open("x", encoding="utf-8") as stream:
                json.dump({"executable": selected}, stream, ensure_ascii=False)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.config_file)
        finally:
            temporary.unlink(missing_ok=True)
        return {"executable": selected, "configured": True, "executable_exists": True}

    def _read_render_settings(self) -> tuple[dict, bool]:
        from blender_tools import DEFAULT_RENDER_SETTINGS, normalize_render_settings
        defaults = normalize_render_settings(DEFAULT_RENDER_SETTINGS)
        try:
            if not self.settings_file.exists() and not self.settings_file.is_symlink():
                return defaults, False
            if not _plain_file(self.settings_file):
                return defaults, True
            raw = json.loads(self.settings_file.read_text(encoding="utf-8"))
            return normalize_render_settings(raw), False
        except (OSError, UnicodeError, ValueError, TypeError):
            return defaults, True

    def render_settings(self) -> dict:
        return self._read_render_settings()[0]

    def set_render_settings(self, value: dict) -> dict:
        from blender_tools import normalize_render_settings
        normalized = normalize_render_settings(value)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        if (self.settings_file.exists() or self.settings_file.is_symlink()) and not _plain_file(self.settings_file):
            raise OSError("Файл настроек Blender недоступен или является ссылкой.")
        temporary = self.settings_file.with_name(self.settings_file.name + "." + uuid.uuid4().hex + ".tmp")
        try:
            with temporary.open("x", encoding="utf-8") as stream:
                json.dump(normalized, stream, ensure_ascii=False, sort_keys=True)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.settings_file)
        finally:
            temporary.unlink(missing_ok=True)
        return normalized

    def status(self, session_id: str) -> dict:
        with self._manager.lock:
            current_session = str(self._manager.session.get("id", ""))
            if not isinstance(session_id, str) or not session_id or session_id != current_session:
                raise ValueError("Сначала выберите нужный чат.")
            with self._lock:
                selected, invalid = self._read_selected_path()
                render_settings, render_settings_invalid = self._read_render_settings()
                executable_exists = bool(selected and _plain_file(Path(selected)))
                job = None
                if self._job and self._job.get("session_id") == current_session:
                    job = {key: self._job.get(key) for key in (
                        "id", "session_id", "action", "status", "started_at", "finished_at", "result")
                           }
                return {
                    "session_id": current_session,
                    "executable": selected,
                    "configured": bool(selected),
                    "executable_exists": executable_exists,
                    "configuration_invalid": bool(invalid),
                    "render_settings": render_settings,
                    "render_settings_invalid": bool(render_settings_invalid),
                    "busy": bool(getattr(self._manager, "blender_busy", False)),
                    "job": job,
                    "scope": "desktop_data_and_current_chat_workspace",
                    "read_only_status": True,
                    "version_probe_performed": False,
                }

    def start(self, session_id: str, workspace: Path | str, plan: dict,
              executable: Path | None, execute, kill_tree) -> dict:
        with self._manager.lock:
            current_session = str(self._manager.session.get("id", ""))
            if not isinstance(session_id, str) or not session_id or session_id != current_session:
                raise ValueError("Сначала выберите нужный чат.")
            if (self._manager.busy or self._manager.translation_busy
                    or getattr(self._manager, "voice_busy", False)
                    or getattr(self._manager, "blender_busy", False)):
                raise RuntimeError("Дождитесь завершения текущей операции.")
            if getattr(self._manager, "closed", False):
                raise RuntimeError("Desktop завершает работу.")
            if not isinstance(plan, dict) or not isinstance(plan.get("action"), str):
                raise ValueError("Некорректное действие Blender.")
            job_id = uuid.uuid4().hex
            cancel = threading.Event()
            job = {
                "id": job_id, "session_id": current_session,
                "action": plan["action"], "status": "running",
                "started_at": _utc_now(), "finished_at": None, "result": "",
            }
            with self._lock:
                self._job = job
                self._cancel = cancel
                worker = threading.Thread(
                    target=self._run, args=(job_id, plan, Path(workspace), executable,
                                           cancel, execute, kill_tree),
                    name="desktop-blender-job", daemon=True)
                self._worker = worker
                self._manager.blender_busy = True
                try:
                    worker.start()
                except BaseException:
                    self._job = None
                    self._cancel = None
                    self._worker = None
                    self._manager.blender_busy = False
                    raise
            return {"job_id": job_id, "status": "running", "action": plan["action"],
                    "session_id": current_session, "started_at": job["started_at"]}

    def _run(self, job_id: str, plan: dict, workspace: Path, executable: Path | None,
             cancel: threading.Event, execute, kill_tree) -> None:
        try:
            result = execute(plan, workspace, executable, cancel.is_set, kill_tree, timeout=1800)
            status = "cancelled" if cancel.is_set() else "completed"
            text = str(result or "")[:24000]
        except BaseException as exc:  # a worker failure must release the Desktop busy gate
            status = "cancelled" if cancel.is_set() else "error"
            text = f"Операция Blender завершилась ошибкой {type(exc).__name__}; подробности исключения скрыты."
        with self._manager.lock:
            with self._lock:
                if self._job and self._job.get("id") == job_id:
                    self._job.update({"status": status, "finished_at": _utc_now(), "result": text})
                self._manager.blender_busy = False
                if self._cancel is cancel:
                    self._cancel = None
                    self._worker = None

    def stop(self, session_id: str, job_id: str) -> dict:
        with self._manager.lock:
            current_session = str(self._manager.session.get("id", ""))
            if not isinstance(session_id, str) or session_id != current_session:
                raise ValueError("Сначала выберите нужный чат.")
            with self._lock:
                if (not self._job or self._job.get("id") != job_id
                        or self._job.get("session_id") != current_session
                        or self._job.get("status") != "running" or self._cancel is None):
                    raise ValueError("Задача Blender уже завершена или устарела.")
                self._cancel.set()
                return {"job_id": job_id, "status": "cancellation_requested", "session_id": current_session}

    def close(self) -> None:
        with self._manager.lock:
            with self._lock:
                cancel = self._cancel
                worker = self._worker
                if cancel is not None:
                    cancel.set()
        if worker is not None and worker is not threading.current_thread():
            # Do not detach an owned Blender process when Desktop exits. The worker
            # observes the event and kills only the process tree passed to it.
            worker.join()
