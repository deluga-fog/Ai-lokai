"""Desktop Arena provider settings; API keys live only in a secure credential store."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import stat
from decimal import Decimal, InvalidOperation
import uuid

from arena_ledger import BudgetBlocked, Ledger, money
from windows_app.backend.credential_store import (
    MAX_SECRET_BYTES, CredentialStoreError, CredentialStoreUnavailable, WindowsCredentialStore,
)

ARENA_BASE_URL = "https://api.arena.ai/v1"
_DEFAULTS = {
    "schema": 1,
    "enabled": False,
    "model": "arena-auto",
    "max_requests_per_day": 5,
    "max_output_tokens_per_request": 1024,
    "max_output_tokens_per_day": 4096,
    "usd_reservation_per_request": "0.00",
    "usd_limit_per_turn": "0.00",
    "usd_limit_per_day": "0.00",
    "external_data_consent": False,
}
_MAX_CONFIG_BYTES = 16 * 1024
_REPARSE_FLAG = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
_MODEL_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/+-]{0,299}\Z")
_MONEY_RE = re.compile(r"(?:0|[1-9][0-9]{0,3})(?:\.[0-9]{1,6})?\Z")


class ArenaConfigurationError(RuntimeError):
    pass


class ArenaRequestBlocked(RuntimeError):
    pass


def _ordinary_file(info) -> bool:
    return (stat.S_ISREG(info.st_mode) and not stat.S_ISLNK(info.st_mode)
            and not bool(getattr(info, "st_file_attributes", 0) & _REPARSE_FLAG))


def _same_identity(path: Path, before, opened, fd: int) -> bool:
    before_id = (int(getattr(before, "st_dev", 0) or 0), int(getattr(before, "st_ino", 0) or 0))
    opened_id = (int(getattr(opened, "st_dev", 0) or 0), int(getattr(opened, "st_ino", 0) or 0))
    if before_id[1] and opened_id[1]:
        return before_id == opened_id
    if os.name == "nt":
        try:
            from windows_app.backend.model_lifecycle import _same_path_descriptor_identity
            return _same_path_descriptor_identity(path, before, opened, fd) is True
        except (ImportError, OSError, ValueError, TypeError):
            return False
    return False


def validate_model(value) -> str:
    if not isinstance(value, str):
        raise ValueError("Выберите допустимый ID модели Arena.")
    value = value.strip()
    if not _MODEL_RE.fullmatch(value):
        raise ValueError("ID модели Arena должен содержать 1–300 латинских букв, цифр или . _ : / + -.")
    return value


def _bounded_int(value, name: str, minimum: int, maximum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= maximum:
        raise ValueError(f"Параметр «{name}» должен быть целым числом от {minimum} до {maximum}.")
    return value


def _money_string(value, name: str, *, allow_zero: bool = True) -> str:
    if not isinstance(value, str) or len(value) > 16 or not _MONEY_RE.fullmatch(value):
        raise ValueError(f"Параметр «{name}» должен быть суммой от 0 до 1000 USD с точностью до 6 знаков.")
    try:
        result = money(value)
    except ValueError as exc:
        raise ValueError(f"Параметр «{name}» некорректен.") from exc
    if not allow_zero and result <= 0:
        raise ValueError(f"Параметр «{name}» должен быть больше нуля.")
    return format(result, "f")


def _safe_time_budget(config: dict) -> bool:
    try:
        per_request = money(config["usd_reservation_per_request"])
        per_turn = money(config["usd_limit_per_turn"])
        per_day = money(config["usd_limit_per_day"])
        return (per_request > 0 and per_turn >= per_request and per_day >= per_turn)
    except (ValueError, KeyError, TypeError):
        return False


class DesktopArenaProvider:
    """Persist non-secret provider choices and reserve bounded, consented requests."""

    def __init__(self, data_directory: Path | str, *, credential_store=None, ledger=None):
        self.data_directory = Path(data_directory).expanduser().resolve(strict=False)
        self.config_file = self.data_directory / "desktop_arena.json"
        self.credential_store = credential_store or WindowsCredentialStore()
        self.ledger = ledger
        self.ledger_initialization_error = ""
        if self.ledger is None:
            try:
                self.ledger = Ledger(self.data_directory / "arena_usage_ledger.sqlite3")
            except Exception:
                # An unsafe or corrupt ledger must not prevent the local Desktop
                # from starting; Arena stays blocked and status reports the failure.
                self.ledger_initialization_error = "ledger_unavailable"

    def _empty(self):
        return dict(_DEFAULTS)

    def _load_config(self) -> tuple[dict, bool, str]:
        try:
            before = self.config_file.lstat()
        except FileNotFoundError:
            return self._empty(), True, "defaults"
        except OSError:
            return dict(_DEFAULTS, enabled=False), False, "unreadable"
        if not _ordinary_file(before) or before.st_size < 0 or before.st_size > _MAX_CONFIG_BYTES:
            return dict(_DEFAULTS, enabled=False), False, "unsafe_or_oversized"
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        try:
            fd = os.open(self.config_file, flags)
            with os.fdopen(fd, "rb") as stream:
                opened = os.fstat(stream.fileno())
                if (not _ordinary_file(opened) or opened.st_size != before.st_size
                        or not _same_identity(self.config_file, before, opened, stream.fileno())):
                    raise ValueError("identity")
                raw = stream.read(_MAX_CONFIG_BYTES + 1)
                after = self.config_file.lstat()
                opened_after = os.fstat(stream.fileno())
                if (len(raw) > _MAX_CONFIG_BYTES or not _ordinary_file(after)
                        or not _ordinary_file(opened_after)
                        or not _same_identity(self.config_file, after, opened_after, stream.fileno())
                        or after.st_size != before.st_size or opened_after.st_size != before.st_size
                        or getattr(after, "st_mtime_ns", 0) != getattr(before, "st_mtime_ns", 0)):
                    raise ValueError("changed")
        except (OSError, ValueError):
            return dict(_DEFAULTS, enabled=False), False, "unsafe_or_changed"
        try:
            value = json.loads(raw.decode("utf-8"))
            if not isinstance(value, dict) or set(value) != set(_DEFAULTS):
                raise ValueError("schema")
            if value.get("schema") != 1 or not isinstance(value.get("enabled"), bool):
                raise ValueError("version")
            if not isinstance(value.get("external_data_consent"), bool):
                raise ValueError("consent")
            if value.get("enabled") and not value.get("external_data_consent"):
                raise ValueError("consent_required")
            if validate_model(value.get("model")) != value.get("model"):
                raise ValueError("model")
            _bounded_int(value.get("max_requests_per_day"), "число запросов", 1, 100)
            _bounded_int(value.get("max_output_tokens_per_request"), "максимум ответа", 32, 8192)
            _bounded_int(value.get("max_output_tokens_per_day"), "дневной лимит ответа", 32, 131072)
            if value["max_output_tokens_per_day"] < value["max_output_tokens_per_request"]:
                raise ValueError("token_limits")
            value["usd_reservation_per_request"] = _money_string(value.get("usd_reservation_per_request"), "резерв на запрос")
            value["usd_limit_per_turn"] = _money_string(value.get("usd_limit_per_turn"), "лимит на ход")
            value["usd_limit_per_day"] = _money_string(value.get("usd_limit_per_day"), "лимит на день")
            if value["enabled"] and not _safe_time_budget(value):
                raise ValueError("usd_limits")
        except (UnicodeError, ValueError, TypeError):
            return dict(_DEFAULTS, enabled=False), False, "invalid_config"
        return value, True, "configured"

    def read_config(self) -> tuple[dict, bool, str]:
        return self._load_config()

    def _write_config(self, value: dict) -> dict:
        self.data_directory.mkdir(parents=True, exist_ok=True)
        try:
            info = self.config_file.lstat()
        except FileNotFoundError:
            info = None
        except OSError as exc:
            raise ArenaConfigurationError("Файл настроек Arena недоступен; настройки не изменены.") from exc
        if info is not None and not _ordinary_file(info):
            raise ArenaConfigurationError("Файл настроек Arena является ссылкой или небезопасен.")
        temporary = self.config_file.with_name(self.config_file.name + "." + uuid.uuid4().hex + ".tmp")
        try:
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
            fd = os.open(temporary, flags, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump(value, stream, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.config_file)
        except OSError as exc:
            raise ArenaConfigurationError("Не удалось сохранить настройки Arena.") from exc
        finally:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
        return dict(value)

    def get_key(self) -> str | None:
        if not bool(getattr(self.credential_store, "available", False)):
            raise CredentialStoreUnavailable("Windows Credential Manager недоступен на этой платформе.")
        try:
            return self.credential_store.get()
        except CredentialStoreError:
            raise
        except Exception as exc:
            raise CredentialStoreError("Не удалось безопасно прочитать ключ Arena.") from exc

    def save_key(self, secret, *, confirmed: bool) -> dict:
        if confirmed is not True:
            raise ValueError("Подтвердите сохранение ключа в Windows Credential Manager.")
        if not isinstance(secret, str) or not secret or len(secret) > MAX_SECRET_BYTES \
                or any(ord(char) < 33 or ord(char) > 126 for char in secret):
            raise ValueError("Введите корректный ключ без пробелов и переводов строки.")
        if not bool(getattr(self.credential_store, "available", False)):
            raise CredentialStoreUnavailable("Безопасное сохранение ключа доступно только в Desktop для Windows.")
        self.credential_store.set(secret)
        return {"key_configured": True, "key_returned": False}

    def delete_key(self, *, confirmed: bool) -> dict:
        if confirmed is not True:
            raise ValueError("Подтвердите удаление ключа из Windows Credential Manager.")
        if not bool(getattr(self.credential_store, "available", False)):
            raise CredentialStoreUnavailable("Удаление ключа доступно только в Desktop для Windows.")
        self.credential_store.delete()
        return {"key_configured": False, "key_returned": False}

    def configure(self, *, enabled, model, max_requests_per_day,
                  max_output_tokens_per_request, max_output_tokens_per_day,
                  usd_reservation_per_request, usd_limit_per_turn, usd_limit_per_day,
                  consent_to_external_data=False) -> dict:
        if not isinstance(enabled, bool):
            raise ValueError("Неверное состояние подключения Arena.")
        config, valid, _reason = self.read_config()
        if not valid and (self.config_file.exists() or self.config_file.is_symlink()):
            raise ArenaConfigurationError("Настройки Arena повреждены; они не перезаписаны. Восстановите их явно.")
        if enabled:
            if consent_to_external_data is not True:
                raise ValueError("Для выбора Arena подтвердите отправку данных во внешний сервис и возможные платные запросы.")
            if not bool(getattr(self.credential_store, "available", False)):
                raise CredentialStoreUnavailable("Безопасное подключение Arena доступно только в Desktop для Windows.")
            if not self.get_key():
                raise ValueError("Сначала сохраните ключ Arena в Windows Credential Manager.")
        selected_model = validate_model(model)
        request_limit = _bounded_int(max_requests_per_day, "число запросов в день", 1, 100)
        per_request = _bounded_int(max_output_tokens_per_request, "максимум токенов ответа", 32, 8192)
        per_day = _bounded_int(max_output_tokens_per_day, "дневной лимит выходных токенов", 32, 131072)
        if per_day < per_request:
            raise ValueError("Дневной лимит выходных токенов не может быть меньше лимита одного ответа.")
        cost_reservation = _money_string(usd_reservation_per_request, "резерв на запрос")
        turn_limit = _money_string(usd_limit_per_turn, "лимит на ход")
        day_limit = _money_string(usd_limit_per_day, "лимит на день")
        value = {
            "schema": 1, "enabled": enabled, "model": selected_model,
            "max_requests_per_day": request_limit,
            "max_output_tokens_per_request": per_request,
            "max_output_tokens_per_day": per_day,
            "usd_reservation_per_request": cost_reservation,
            "usd_limit_per_turn": turn_limit,
            "usd_limit_per_day": day_limit,
            "external_data_consent": bool(enabled and consent_to_external_data is True),
        }
        if enabled:
            if not _safe_time_budget(value):
                raise ValueError("Укажите денежный резерв запроса и лимиты на ход/день: дневной ≥ на ход ≥ на запрос.")
            if not self.ledger:
                raise ArenaConfigurationError("Журнал расходов Arena недоступен; платные запросы заблокированы.")
        return self._write_config(value)

    def restore_defaults(self, *, confirmed: bool) -> dict:
        if confirmed is not True:
            raise ValueError("Восстановление настроек Arena требует явного подтверждения.")
        if self.config_file.exists() or self.config_file.is_symlink():
            try:
                if not _ordinary_file(self.config_file.lstat()):
                    raise ArenaConfigurationError("Настройки Arena являются ссылкой или небезопасны.")
            except OSError as exc:
                raise ArenaConfigurationError("Настройки Arena недоступны; данные не изменены.") from exc
        return self._write_config(self._empty())

    def reserve_request(self, model: str, payload: dict, *, chat_id: str, turn_id: str,
                        module_enabled: bool) -> dict:
        config, valid, _reason = self.read_config()
        if not valid or not config["enabled"]:
            raise ArenaRequestBlocked("Провайдер Arena выключен или настройки некорректны.")
        if module_enabled is not True:
            raise ArenaRequestBlocked("Модуль Arena отключён; запрос не отправлен.")
        if model != config["model"]:
            raise ArenaRequestBlocked("Модель Arena изменилась; сохраните настройки до отправки.")
        if not bool(getattr(self.credential_store, "available", False)) or not self.get_key():
            raise ArenaRequestBlocked("Ключ Arena не найден в Windows Credential Manager; запрос не отправлен.")
        if not isinstance(payload, dict):
            raise ValueError("Некорректный запрос Arena.")
        try:
            encoded_size = len(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
        except (TypeError, ValueError, UnicodeError) as exc:
            raise ValueError("Не удалось проверить размер запроса Arena.") from exc
        if encoded_size > 6 * 1024 * 1024:
            raise ValueError("Запрос Arena превышает защитный лимит 6 МиБ; уменьшите историю или размер вложений.")
        if self.ledger is None:
            raise ArenaRequestBlocked("Журнал Arena недоступен; запрос не отправлен.")
        maximum = config["max_output_tokens_per_request"]
        requested = payload.get("max_tokens")
        if isinstance(requested, bool) or not isinstance(requested, int) or requested < 1:
            requested = maximum
        output_cap = min(maximum, requested)
        try:
            reservation_id = self.ledger.begin(
                chat_id, turn_id, model, config["usd_reservation_per_request"],
                {"turn": config["usd_limit_per_turn"], "day": config["usd_limit_per_day"]},
                token_reservation=output_cap,
                max_requests_per_day=config["max_requests_per_day"],
                max_output_tokens_per_day=config["max_output_tokens_per_day"],
            )
        except BudgetBlocked as exc:
            raise ArenaRequestBlocked(str(exc)) from exc
        return {"id": reservation_id, "max_output_tokens": output_cap}

    def finish_request(self, reservation: str, usage=None, *, error: str | None = None,
                       returned_model=None, finish_reason="unknown") -> None:
        if error and finish_reason == "unknown":
            finish_reason = "connection_error"
        if self.ledger is None:
            raise ArenaConfigurationError("Журнал Arena недоступен.")
        self.ledger.finish(reservation, returned_model, usage, finish_reason)

    def status(self, *, module_enabled=True) -> dict:
        config, valid, reason = self.read_config()
        key_configured = False
        credential_error = ""
        try:
            key_configured = bool(self.get_key())
        except CredentialStoreUnavailable:
            credential_error = "credential_store_unsupported"
        except CredentialStoreError:
            credential_error = "credential_store_unavailable"
        ledger_snapshot = None
        ledger_error = self.ledger_initialization_error
        if self.ledger is not None:
            try:
                ledger_snapshot = self.ledger.snapshot(
                    max_requests_per_day=config["max_requests_per_day"],
                    max_output_tokens_per_day=config["max_output_tokens_per_day"],
                    usd_limit_per_day=config["usd_limit_per_day"],
                )
            except Exception:
                ledger_error = "ledger_unavailable"
        elif not ledger_error:
            ledger_error = "ledger_unavailable"
        selected = bool(valid and config["enabled"])
        budget_blocked = bool(ledger_snapshot and (
            ledger_snapshot.get("pending_requests", 0) or ledger_snapshot.get("unknown_requests", 0)
            or ledger_snapshot.get("requests_today", 0) >= config["max_requests_per_day"]
            or ledger_snapshot.get("output_tokens_reserved_today", 0) >= config["max_output_tokens_per_day"]
            or (ledger_snapshot.get("known_cost_usd_today") is not None
                and money(ledger_snapshot["known_cost_usd_today"]) >= money(config["usd_limit_per_day"])
                and money(config["usd_limit_per_day"]) > 0)))
        request_ready = bool(selected and module_enabled is True and key_configured
                             and not credential_error and not ledger_error
                             and _safe_time_budget(config) and not budget_blocked)
        return {
            "provider": "arena",
            "base_url": ARENA_BASE_URL,
            "enabled": request_ready,
            "selected": selected,
            "ready": request_ready,
            "module_enabled": bool(module_enabled),
            "config_valid": valid,
            "config_reason": reason,
            "model": config["model"],
            "key_configured": key_configured,
            "credential_store_available": bool(getattr(self.credential_store, "available", False)),
            "credential_error": credential_error,
            "max_requests_per_day": config["max_requests_per_day"],
            "max_output_tokens_per_request": config["max_output_tokens_per_request"],
            "max_output_tokens_per_day": config["max_output_tokens_per_day"],
            "usd_reservation_per_request": config["usd_reservation_per_request"],
            "usd_limit_per_turn": config["usd_limit_per_turn"],
            "usd_limit_per_day": config["usd_limit_per_day"],
            "ledger": ledger_snapshot,
            "ledger_error": ledger_error,
            "budget_blocked": budget_blocked,
            "usd_spend_cap_enforced": False,
            "usd_cost_source": "exact_provider_report_only",
            "usd_reservation_policy": "local_reservations_not_provider_hard_limit",
            "secret_storage": "windows_credential_manager",
        }
