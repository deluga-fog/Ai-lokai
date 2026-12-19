"""Persistent, conservative Arena usage and reservation ledger.

Only request metadata, bounded usage counters and provider-reported exact cost
are stored. Prompts, responses, keys, URLs and provider error bodies are never
accepted by this module. Local reservations are application-side throttles, not
provider-enforced price guarantees.
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import stat
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path


_REPARSE_FLAG = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
_MAX_COST = Decimal("1000000000")
_MAX_USAGE = 2**53 - 1


class BudgetBlocked(Exception):
    """Fail-closed local request or spend reservation limit."""


def money(value):
    if isinstance(value, (float, bool)):
        raise ValueError("money must be a decimal string, integer or Decimal, not float")
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError("invalid monetary amount") from exc
    if not result.is_finite() or result < 0 or result > _MAX_COST:
        raise ValueError("money must be finite, nonnegative and within the ledger range")
    return result


def _json_default(value):
    if isinstance(value, Decimal):
        return str(value)
    raise TypeError("not JSON serializable")


def parse_api_json(text):
    """Parse JSON fractional numbers as Decimal so reported USD cost stays exact."""
    return json.loads(text, parse_float=Decimal)


def _safe_file(info) -> bool:
    return (stat.S_ISREG(info.st_mode) and not stat.S_ISLNK(info.st_mode)
            and not bool(getattr(info, "st_file_attributes", 0) & _REPARSE_FLAG))


def _safe_id(value, maximum=160):
    return (isinstance(value, str) and 0 < len(value) <= maximum
            and not any(ord(char) < 32 or ord(char) == 127 for char in value))


def _usage_integer(value):
    return (isinstance(value, int) and not isinstance(value, bool)
            and 0 <= value <= _MAX_USAGE)


class Ledger:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._assert_safe_path()
        with self._database() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS requests (
                id TEXT PRIMARY KEY, created_utc TEXT NOT NULL, day_utc TEXT NOT NULL,
                chat_id TEXT NOT NULL, turn_id TEXT NOT NULL, requested_model TEXT NOT NULL,
                returned_model TEXT, status TEXT NOT NULL, reservation TEXT NOT NULL,
                cost TEXT, usage_json TEXT, finish_reason TEXT,
                reserved_output_tokens INTEGER NOT NULL DEFAULT 0)""")
            columns = {row[1] for row in db.execute("PRAGMA table_info(requests)")}
            if "reserved_output_tokens" not in columns:
                db.execute("ALTER TABLE requests ADD COLUMN reserved_output_tokens INTEGER NOT NULL DEFAULT 0")
        self._assert_safe_path()
        if os.name != "nt":
            try:
                os.chmod(self.path, 0o600)
            except OSError:
                # Later I/O will fail closed if the ledger cannot be protected.
                raise

    def _assert_safe_path(self):
        try:
            info = self.path.lstat()
        except FileNotFoundError:
            return
        except OSError as exc:
            raise OSError("Arena ledger path is unavailable") from exc
        if not _safe_file(info):
            raise OSError("Arena ledger must be a regular, non-link file")

    def _connect(self):
        self._assert_safe_path()
        conn = sqlite3.connect(str(self.path), timeout=30, isolation_level=None)
        conn.execute("PRAGMA busy_timeout = 30000")
        try:
            self._assert_safe_path()
        except Exception:
            conn.close()
            raise
        return conn

    @contextmanager
    def _database(self):
        connection = self._connect()
        try:
            yield connection
        finally:
            connection.close()

    def begin(self, chat_id, turn_id, model, reservation, limits, now=None, *,
              token_reservation=0, max_requests_per_day=None,
              max_output_tokens_per_day=None):
        """Atomically reserve an API call before network I/O.

        `reservation` is a local estimate supplied by an explicit Desktop
        setting. It cannot make the provider enforce a dollar ceiling. `limits`
        accepts turn/chat/day/total USD reservations. Optional token and request
        ceilings count maximum output tokens and every API call, including
        internal follow-up calls in one turn. Pending/unknown requests block the
        ledger until the user reconciles provider-side usage.
        """
        if not _safe_id(chat_id) or not _safe_id(turn_id) or not _safe_id(model, 300):
            raise ValueError("invalid ledger request identity")
        if not isinstance(limits, dict):
            raise ValueError("invalid ledger limits")
        now = now or datetime.now(timezone.utc)
        if not isinstance(now, datetime):
            raise ValueError("invalid ledger clock")
        now = now.astimezone(timezone.utc)
        day = now.date().isoformat()
        amount = money(reservation)
        parsed_limits = {key: money(value) for key, value in limits.items()
                         if key in {"turn", "chat", "day", "total"} and value is not None}
        if isinstance(token_reservation, bool) or not isinstance(token_reservation, int) or not 0 <= token_reservation <= 131072:
            raise ValueError("invalid token reservation")
        if max_requests_per_day is not None and (
                isinstance(max_requests_per_day, bool) or not isinstance(max_requests_per_day, int)
                or not 1 <= max_requests_per_day <= 100):
            raise ValueError("invalid daily request limit")
        if max_output_tokens_per_day is not None and (
                isinstance(max_output_tokens_per_day, bool) or not isinstance(max_output_tokens_per_day, int)
                or not 1 <= max_output_tokens_per_day <= 131072):
            raise ValueError("invalid daily output token limit")
        with self._database() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                rows = db.execute("SELECT chat_id,turn_id,day_utc,status,cost,reservation,"
                                  "reserved_output_tokens,usage_json FROM requests").fetchall()
                if len(rows) >= 10000:
                    raise BudgetBlocked("Журнал Arena заполнен; платные запросы заблокированы.")
                if any(status in {"unknown", "pending"} for _, _, _, status, _, _, _, _ in rows):
                    raise BudgetBlocked("Есть запрос с неизвестным результатом или неразрешённым резервированием; проверьте кабинет Arena.")
                today_rows = [row for row in rows if row[2] == day]
                if max_requests_per_day is not None and len(today_rows) >= max_requests_per_day:
                    raise BudgetBlocked("Достигнут дневной лимит запросов Arena")
                if max_output_tokens_per_day is not None:
                    output_used = 0
                    for row in today_rows:
                        status, reserved_tokens, usage_json = row[3], row[6], row[7]
                        consumed = None
                        if status == "complete" and usage_json:
                            try:
                                usage = json.loads(usage_json)
                                candidate = usage.get("completion_tokens") if isinstance(usage, dict) else None
                                if _usage_integer(candidate):
                                    consumed = candidate
                            except (ValueError, TypeError):
                                consumed = None
                        output_used += consumed if consumed is not None else max(0, int(reserved_tokens or 0))
                    if output_used + token_reservation > max_output_tokens_per_day:
                        raise BudgetBlocked("Достигнут дневной лимит выходных токенов Arena")
                totals = {key: Decimal(0) for key in ("turn", "chat", "day", "total")}
                for chat, turn, row_day, status, cost, reserve, _tokens, _usage in rows:
                    value = money(reserve if status == "pending" else cost) if status == "complete" else money(reserve)
                    totals["total"] += value
                    if row_day == day:
                        totals["day"] += value
                    if chat == chat_id:
                        totals["chat"] += value
                    if chat == chat_id and turn == turn_id:
                        totals["turn"] += value
                for key, limit in parsed_limits.items():
                    if totals[key] >= limit or totals[key] + amount > limit:
                        raise BudgetBlocked("Достигнут локальный резервный лимит " + key)
                ident = uuid.uuid4().hex
                db.execute("INSERT INTO requests "
                           "(id,created_utc,day_utc,chat_id,turn_id,requested_model,returned_model,status,"
                           "reservation,cost,usage_json,finish_reason,reserved_output_tokens) "
                           "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                           (ident, now.isoformat(timespec="seconds"), day, chat_id, turn_id, model,
                            None, "pending", str(amount), None, None, None, token_reservation))
                db.execute("COMMIT")
                return ident
            except BaseException:
                db.execute("ROLLBACK")
                raise

    def finish(self, ident, returned_model, usage, finish_reason):
        """Finalize exactly once; absent cost remains unknown, never zero."""
        if not isinstance(ident, str) or not re.fullmatch(r"[a-f0-9]{32}", ident):
            raise ValueError("invalid ledger request id")
        usage = usage if isinstance(usage, dict) else {}
        raw_cost = usage.get("cost")
        cost = None if raw_cost is None else str(money(raw_cost))
        status = "unknown" if cost is None else "complete"
        filtered = {}
        for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
            value = usage.get(key)
            if _usage_integer(value):
                filtered[key] = value
        for key, wanted in (("completion_tokens_details", ("reasoning_tokens",)),
                            ("prompt_tokens_details", ("cached_tokens",))):
            details = usage.get(key)
            if isinstance(details, dict):
                selected = {name: details[name] for name in wanted if _usage_integer(details.get(name))}
                if selected:
                    filtered[key] = selected
        details = usage.get("cost_details")
        if isinstance(details, dict):
            selected = {}
            for key, value in details.items():
                if (isinstance(key, str) and key.replace("_", "").isalnum() and len(key) <= 64
                        and isinstance(value, (Decimal, int, str)) and not isinstance(value, bool)):
                    try:
                        selected[key] = str(money(value))
                    except ValueError:
                        continue
            if selected:
                filtered["cost_details"] = selected
        payload = json.dumps(filtered, default=_json_default, ensure_ascii=True, separators=(",", ":"))
        if len(payload) > 4096:
            raise ValueError("usage record is too large")
        if not isinstance(returned_model, str) or len(returned_model) > 300 \
                or any(ord(char) < 32 or ord(char) == 127 for char in returned_model):
            returned_model = None
        allowed_finish = {"stop", "length", "tool_calls", "connection_error", "cancelled", "unknown"}
        if finish_reason not in allowed_finish:
            finish_reason = "unknown"
        with self._database() as db:
            cur = db.execute("UPDATE requests SET returned_model=?,status=?,cost=?,usage_json=?,finish_reason=? "
                             "WHERE id=? AND status=?",
                             (returned_model, status, cost, payload, finish_reason, ident, "pending"))
            if cur.rowcount != 1:
                raise ValueError("unknown request or already finalized")
        return status

    def totals(self):
        with self._database() as db:
            rows = db.execute("SELECT status,cost,reservation FROM requests").fetchall()
        known = sum((money(cost) for status, cost, _reserve in rows if status == "complete" and cost is not None), Decimal(0))
        return {"known_cost": str(known),
                "unknown_requests": sum(status == "unknown" for status, _, _ in rows),
                "pending_requests": sum(status == "pending" for status, _, _ in rows)}

    def snapshot(self, *, now=None, max_requests_per_day=None,
                 max_output_tokens_per_day=None, usd_limit_per_day=None):
        now = now or datetime.now(timezone.utc)
        day = now.astimezone(timezone.utc).date().isoformat()
        with self._database() as db:
            rows = db.execute("SELECT id,created_utc,day_utc,requested_model,returned_model,status,"
                              "reservation,cost,usage_json,finish_reason,reserved_output_tokens "
                              "FROM requests ORDER BY created_utc DESC LIMIT 10000").fetchall()
        today = [row for row in rows if row[2] == day]
        known_costs = [money(row[7]) for row in today if row[5] == "complete" and row[7] is not None]
        all_costs_known = bool(today) and all(row[5] == "complete" and row[7] is not None for row in today)
        token_reserved = 0
        recent = []
        for row in rows[:50]:
            usage = {}
            if row[8]:
                try:
                    raw = json.loads(row[8])
                    if isinstance(raw, dict):
                        usage = raw
                except (ValueError, TypeError):
                    usage = {}
            recent.append({"time": row[1], "model": row[4] or row[3], "status": row[5],
                           "reserved_output_tokens": max(0, int(row[10] or 0)),
                           "usage": usage, "cost_usd": row[7], "finish_reason": row[9] or "unknown"})
        for row in today:
            token_count = max(0, int(row[10] or 0))
            if row[5] == "complete" and row[8]:
                try:
                    usage = json.loads(row[8])
                    actual = usage.get("completion_tokens") if isinstance(usage, dict) else None
                    if _usage_integer(actual):
                        token_count = actual
                except (ValueError, TypeError):
                    pass
            token_reserved += token_count
        known_total = sum(known_costs, Decimal(0))
        return {
            "day_utc": day,
            "requests_today": len(today),
            "requests_limit": max_requests_per_day,
            "pending_requests": sum(row[5] == "pending" for row in rows),
            "unknown_requests": sum(row[5] == "unknown" for row in rows),
            "output_tokens_reserved_today": token_reserved,
            "output_tokens_limit": max_output_tokens_per_day,
            "known_cost_usd_today": format(known_total, "f"),
            "exact_cost_usd_today": format(known_total, "f") if all_costs_known else None,
            "cost_complete_today": all_costs_known,
            "cost_status": "exact" if all_costs_known else "unknown_or_not_reported",
            "usd_limit_per_day": usd_limit_per_day,
            "usd_spend_cap_enforced": False,
            "recent": recent,
            "contains_prompts": False,
        }
