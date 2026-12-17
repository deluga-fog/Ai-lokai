"""Persistent Arena usage ledger and conservative budget reservations.

Foundation only: callers must integrate it into every paid request before relying
on its limits. Never place prompts, response text, API keys, or tool output here.
"""
import json
import sqlite3
import uuid
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path


class BudgetBlocked(Exception):
    pass


def money(value):
    if isinstance(value, (float, bool)):
        raise ValueError('money must be a decimal string, integer or Decimal, not float')
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError('invalid monetary amount') from exc
    if not result.is_finite() or result < 0:
        raise ValueError('money must be finite and nonnegative')
    return result


def _json_default(value):
    if isinstance(value, Decimal):
        return str(value)
    raise TypeError('not JSON serializable')


def parse_api_json(text):
    return json.loads(text, parse_float=Decimal)


class Ledger:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.execute('''CREATE TABLE IF NOT EXISTS requests (
                id TEXT PRIMARY KEY, created_utc TEXT NOT NULL, day_utc TEXT NOT NULL,
                chat_id TEXT NOT NULL, turn_id TEXT NOT NULL, requested_model TEXT NOT NULL,
                returned_model TEXT, status TEXT NOT NULL, reservation TEXT NOT NULL,
                cost TEXT, usage_json TEXT, finish_reason TEXT)''')

    def _connect(self):
        conn = sqlite3.connect(str(self.path), timeout=30, isolation_level=None)
        conn.execute('PRAGMA busy_timeout = 30000')
        return conn

    def begin(self, chat_id, turn_id, model, reservation, limits, now=None):
        """Atomically reserve; any unresolved cost blocks new autonomous requests.

        Limits: turn, chat, day, total. Empty/missing values mean no limit. Caller
        supplies a conservative reservation; it is not a guarantee against overspend.
        """
        now = now or datetime.now(timezone.utc)
        now = now.astimezone(timezone.utc)
        day = now.date().isoformat()
        amount = money(reservation)
        parsed_limits = {key: money(value) for key, value in limits.items()
                         if key in {'turn', 'chat', 'day', 'total'} and value is not None}
        with self._connect() as db:
            db.execute('BEGIN IMMEDIATE')
            try:
                rows = db.execute('SELECT chat_id,turn_id,day_utc,status,cost,reservation FROM requests').fetchall()
                if any(status == 'unknown' for _, _, _, status, _, _ in rows):
                    raise BudgetBlocked('Есть запрос с неизвестной стоимостью: требуется сверка.')
                totals = {key: Decimal(0) for key in ('turn', 'chat', 'day', 'total')}
                for chat, turn, row_day, status, cost, reserve in rows:
                    value = money(reserve if status == 'pending' else cost)
                    totals['total'] += value
                    if row_day == day: totals['day'] += value
                    if chat == chat_id: totals['chat'] += value
                    if chat == chat_id and turn == turn_id: totals['turn'] += value
                for key, limit in parsed_limits.items():
                    if totals[key] >= limit or totals[key] + amount > limit:
                        raise BudgetBlocked('Достигнут лимит ' + key)
                ident = uuid.uuid4().hex
                db.execute('INSERT INTO requests VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
                           (ident, now.isoformat(), day, chat_id, turn_id, model, None, 'pending', str(amount), None, None, None))
                db.execute('COMMIT')
                return ident
            except BaseException:
                db.execute('ROLLBACK')
                raise

    def finish(self, ident, returned_model, usage, finish_reason):
        """Finalize exactly once; missing cost is unknown, never zero."""
        usage = usage if isinstance(usage, dict) else {}
        raw_cost = usage.get('cost')
        cost = None if raw_cost is None else str(money(raw_cost))
        status = 'unknown' if cost is None else 'complete'
        # Only allow known numeric usage fields, never arbitrary provider strings.
        filtered = {}
        for key in ('prompt_tokens', 'completion_tokens', 'total_tokens'):
            val = usage.get(key)
            if isinstance(val, int) and not isinstance(val, bool) and val >= 0:
                filtered[key] = val
        for key, wanted in (('completion_tokens_details', ('reasoning_tokens',)),
                            ('prompt_tokens_details', ('cached_tokens',))):
            details = usage.get(key)
            if isinstance(details, dict):
                filtered[key] = {k: details[k] for k in wanted if isinstance(details.get(k), int)
                                 and not isinstance(details[k], bool) and details[k] >= 0}
        # cost_details can evolve; accept only finite numeric values under safe names.
        if isinstance(usage.get('cost_details'), dict):
            filtered['cost_details'] = {k: str(money(v)) for k, v in usage['cost_details'].items()
                                        if isinstance(k, str) and k.replace('_', '').isalnum()
                                        and isinstance(v, (Decimal, int, str)) and not isinstance(v, bool)}
        payload = json.dumps(filtered, default=_json_default, ensure_ascii=True)
        with self._connect() as db:
            cur = db.execute('UPDATE requests SET returned_model=?,status=?,cost=?,usage_json=?,finish_reason=? WHERE id=? AND status=?',
                             (returned_model, status, cost, payload, finish_reason, ident, 'pending'))
            if cur.rowcount != 1:
                raise ValueError('unknown request or already finalized')
        return status

    def totals(self):
        with self._connect() as db:
            rows = db.execute('SELECT status,cost FROM requests').fetchall()
        known = sum((money(cost) for status, cost in rows if status == 'complete'), Decimal(0))
        return {'known_cost': str(known), 'unknown_requests': sum(status == 'unknown' for status, _ in rows),
                'pending_requests': sum(status == 'pending' for status, _ in rows)}
