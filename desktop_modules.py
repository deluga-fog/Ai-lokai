"""Fail-closed global state for the built-in Desktop capability modules.

This is a small control plane over statically bundled code, not a plug-in loader,
package installer, or operating-system sandbox.  Optional data-only resources
(such as the offline dictionary) have their own validated lifecycle manager.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import stat
import uuid


MODULES = {
    "coding": {"label": "Код и файлы", "scope": "tools"},
    "web": {"label": "Сеть и поиск", "scope": "tools"},
    "vision": {"label": "Изображения", "scope": "tools"},
    "blender": {"label": "Интеграция Blender", "scope": "tools"},
    "arena": {"label": "Облачный провайдер Arena", "scope": "provider"},
}
DEFAULT_ENABLED = frozenset(MODULES)
_STATE_SCHEMA = 1
_MAX_STATE_BYTES = 16 * 1024
_REPARSE_FLAG = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)


def _ordinary_file(info) -> bool:
    return (stat.S_ISREG(info.st_mode) and not stat.S_ISLNK(info.st_mode)
            and not bool(getattr(info, "st_file_attributes", 0) & _REPARSE_FLAG))


def _identity_matches(path: Path, path_info, opened_info, fd: int) -> bool:
    path_id = (int(getattr(path_info, "st_dev", 0) or 0), int(getattr(path_info, "st_ino", 0) or 0))
    opened_id = (int(getattr(opened_info, "st_dev", 0) or 0), int(getattr(opened_info, "st_ino", 0) or 0))
    if path_id[1] and opened_id[1]:
        return path_id == opened_id
    if os.name == "nt":
        try:
            from windows_app.backend.model_lifecycle import _same_path_descriptor_identity
            return _same_path_descriptor_identity(path, path_info, opened_info, fd) is True
        except (ImportError, OSError, ValueError, TypeError):
            return False
    return False


def _read_state(path: Path) -> tuple[dict[str, bool], bool, str]:
    defaults = {module_id: True for module_id in MODULES}
    try:
        before = path.lstat()
    except FileNotFoundError:
        return defaults, True, "defaults"
    except OSError:
        return {module_id: False for module_id in MODULES}, False, "unreadable"
    if not _ordinary_file(before) or before.st_size < 0 or before.st_size > _MAX_STATE_BYTES:
        return {module_id: False for module_id in MODULES}, False, "unsafe_or_oversized"
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(path, flags)
        with os.fdopen(fd, "rb") as stream:
            opened = os.fstat(stream.fileno())
            if (not _ordinary_file(opened) or opened.st_size != before.st_size
                    or not _identity_matches(path, before, opened, stream.fileno())):
                return {module_id: False for module_id in MODULES}, False, "identity_mismatch"
            raw = stream.read(_MAX_STATE_BYTES + 1)
            after = path.lstat()
            opened_after = os.fstat(stream.fileno())
            if (len(raw) > _MAX_STATE_BYTES or not _ordinary_file(after) or not _ordinary_file(opened_after)
                    or not _identity_matches(path, after, opened_after, stream.fileno())
                    or after.st_size != before.st_size or opened_after.st_size != before.st_size
                    or getattr(after, "st_mtime_ns", 0) != getattr(before, "st_mtime_ns", 0)):
                return {module_id: False for module_id in MODULES}, False, "changed_during_read"
    except OSError:
        return {module_id: False for module_id in MODULES}, False, "unreadable"
    try:
        value = json.loads(raw.decode("utf-8"))
    except (UnicodeError, ValueError):
        return {module_id: False for module_id in MODULES}, False, "invalid_json"
    if (not isinstance(value, dict) or value.get("schema") != _STATE_SCHEMA
            or not isinstance(value.get("enabled"), dict)
            or set(value["enabled"]) != set(MODULES)
            or any(not isinstance(enabled, bool) for enabled in value["enabled"].values())):
        return {module_id: False for module_id in MODULES}, False, "invalid_schema"
    return dict(value["enabled"]), True, "configured"


class DesktopModuleManager:
    """Manage activation of a fixed set of built-ins; never import user packages."""

    def __init__(self, data_directory: Path | str, *, is_busy=None):
        self.data_directory = Path(data_directory).expanduser().resolve(strict=False)
        self.state_file = self.data_directory / "desktop_modules.json"
        self._is_busy = is_busy or (lambda: False)

    def state(self) -> dict:
        enabled, valid, reason = _read_state(self.state_file)
        return {"enabled": enabled, "valid": valid, "reason": reason}

    def is_enabled(self, module_id: str) -> bool:
        if module_id not in MODULES:
            return False
        values, valid, _reason = _read_state(self.state_file)
        return bool(valid and values.get(module_id) is True)

    def is_disabled(self, component: str) -> bool:
        return component in MODULES and not self.is_enabled(component)

    def _write(self, enabled: dict[str, bool]) -> dict:
        if set(enabled) != set(MODULES) or any(not isinstance(value, bool) for value in enabled.values()):
            raise ValueError("Некорректное состояние встроенных модулей.")
        self.data_directory.mkdir(parents=True, exist_ok=True)
        if self.state_file.exists() or self.state_file.is_symlink():
            try:
                if not _ordinary_file(self.state_file.lstat()):
                    raise OSError("Файл состояния модулей является ссылкой или недоступен.")
            except OSError as exc:
                raise OSError("Состояние модулей не изменено: файл недоступен или небезопасен.") from exc
        temporary = self.state_file.with_name(self.state_file.name + "." + uuid.uuid4().hex + ".tmp")
        try:
            with temporary.open("xb") as stream:
                payload = json.dumps({"schema": _STATE_SCHEMA, "enabled": enabled},
                                     ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.state_file)
        finally:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
        return self.status()

    def status(self, installed: dict[str, bool] | None = None) -> dict:
        state = self.state()
        installed = installed if isinstance(installed, dict) else {module_id: True for module_id in MODULES}
        modules = []
        for module_id, metadata in MODULES.items():
            is_installed = installed.get(module_id) is True
            enabled = state["enabled"].get(module_id) is True
            modules.append({
                "id": module_id,
                "name": metadata["label"],
                "kind": "built_in",
                "installed": is_installed,
                "enabled": bool(state["valid"] and is_installed and enabled),
                "available": bool(state["valid"] and is_installed and enabled),
                "removable": False,
                "installable": False,
                "reason": ("state_invalid" if not state["valid"] else
                           "not_installed" if not is_installed else
                           "disabled_globally" if not enabled else "ready"),
                "scope": metadata["scope"],
            })
        return {"modules": modules, "state_valid": state["valid"], "state_reason": state["reason"],
                "storage": "desktop_data_only", "plugin_loading": False}

    def set_enabled(self, module_id: str, enabled: bool, *, confirmed: bool = False,
                    installed: bool = True) -> dict:
        if module_id not in MODULES or not isinstance(enabled, bool):
            raise ValueError("Выберите известный модуль и состояние включено/выключено.")
        if installed is not True:
            raise RuntimeError("Этот встроенный компонент отсутствует в поставке.")
        if self._is_busy():
            raise RuntimeError("Изменение модулей доступно после завершения активного хода.")
        if confirmed is not True:
            raise ValueError("Изменение глобального модуля требует явного подтверждения.")
        values, valid, _reason = _read_state(self.state_file)
        if not valid:
            if self.state_file.exists() or self.state_file.is_symlink():
                raise RuntimeError("Состояние модулей повреждено; оно не перезаписано. Обновите или восстановите настройки.")
            values = {item: True for item in MODULES}
        values[module_id] = enabled
        return self._write(values)

    def restore_defaults(self, *, confirmed: bool = False) -> dict:
        if confirmed is not True:
            raise ValueError("Восстановление настроек модулей требует явного подтверждения.")
        if self._is_busy():
            raise RuntimeError("Изменение модулей доступно после завершения активного хода.")
        return self._write({module_id: True for module_id in MODULES})
