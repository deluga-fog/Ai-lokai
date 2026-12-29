# Source section executed in agent.__dict__ by agent_modules.loader.
from __future__ import annotations

CTX_NOW = {"n": 0, "real": 0}

CONTEXT_HINT = int(os.environ.get("AI_CONTEXT", "8192"))

COMPACT_AT = float(os.environ.get("AI_COMPACT_AT", "0.7"))

def chat_dir() -> Path:
    """Re-plan so legacy runtime overrides of AI_CHAT_DIR remain effective."""
    return RuntimePaths.plan(AGENT_DIR).chats

def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")

def _fmt_date(iso: str) -> str:
    try:
        return datetime.fromisoformat(iso).strftime("%d.%m %H:%M")
    except Exception:  # noqa: BLE001
        return (iso or "")[:16].replace("T", " ")

class SessionWorkspaceUnavailable(OSError):
    """A saved custom chat workspace cannot be accessed; never replace it silently."""

def _prepare_session_workspace(sess: dict) -> Path:
    configured_root = sess.get("workspace_root")
    try:
        workspace = ensure_chat_workspace(str(sess.get("id", "")), Path(configured_root) if configured_root else None)
    except (OSError, ValueError) as exc:
        if configured_root:
            raise SessionWorkspaceUnavailable(f"Папка чата недоступна: {configured_root}") from exc
        raise
    sess["cwd"] = str(workspace)
    messages = sess.setdefault("messages", [])
    with session_tool_scope(sess):
        prompt = system_prompt_for_workspace(workspace)
    if messages and messages[0].get("role") == "system":
        messages[0] = {"role": "system", "content": prompt}
    else:
        messages.insert(0, {"role": "system", "content": prompt})
    return workspace

def _new_session(workspace_root: Path | None = None, interaction_mode: str | None = None) -> dict:
    now = _now_iso()
    session_id = datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex
    workspace = ensure_chat_workspace(session_id, workspace_root)
    return {
        **({"workspace_root": str(workspace_root)} if workspace_root is not None else {}),
        "id": session_id,
        "interaction_mode": normalize_chat_mode(interaction_mode) if interaction_mode is not None else default_chat_mode(),
        "created": now,
        "updated": now,
        "cwd": str(workspace),
        "messages": [{"role": "system", "content": system_prompt_for_workspace(workspace)}],
        "ui_details": [],
        "uploaded_files": [],
    }

_IMAGE_PLACEHOLDER = "[картинка из исходной сессии — содержимое не сохраняется]"

def _sanitize_messages(messages: list) -> list:
    """Копия истории для диска: base64-картинки заменяем текстовой пометкой,
    иначе каждый файл чата весил бы мегабайты."""
    clean = json.loads(json.dumps(messages, ensure_ascii=False))
    for m in clean:
        content = m.get("content")
        if isinstance(content, list):
            for i, part in enumerate(content):
                if isinstance(part, dict) and part.get("type") == "image_url":
                    url = (part.get("image_url") or {}).get("url", "")
                    if url.startswith("data:"):
                        content[i] = {"type": "text", "text": _IMAGE_PLACEHOLDER}
    return clean

def save_session(sess: dict) -> bool:
    messages = sess.get("messages", [])
    uploaded_files = sess.get("uploaded_files", [])
    if (len(messages) <= 1 and not uploaded_files and "disabled_components" not in sess
            and "project_disabled_components" not in sess and "project_id" not in sess
            and "title" not in sess and "agent_migration" not in sess
            and sess.get("archived") is not True
            and normalize_chat_mode(sess.get("interaction_mode")) == default_chat_mode()
            and not (chat_dir() / (str(sess.get("id", "")) + ".json")).exists()):
        return True  # A new empty unconfigured chat does not need a file.
    try:
        d = chat_dir()
        d.mkdir(parents=True, exist_ok=True)
        sess["updated"] = _now_iso()
        data = {
            "version": 1,
            "id": sess["id"],
            "created": sess.get("created", sess["updated"]),
            "updated": sess["updated"],
            "cwd": sess.get("cwd", ""),
            "interaction_mode": normalize_chat_mode(sess.get("interaction_mode")),
            "messages": _sanitize_messages(messages),
            "ui_details": (sess.get("ui_details", [])[-300:] if isinstance(sess.get("ui_details", []), list) else []),
            "uploaded_files": (sess.get("uploaded_files", []) if isinstance(sess.get("uploaded_files", []), list) else []),
        }
        if "title" in sess:
            data["title"] = sess["title"]
        if sess.get("archived") is True:
            data["archived"] = True
        if "agent_migration" in sess:
            data["agent_migration"] = sess["agent_migration"]
        if "workspace_root" in sess:
            data["workspace_root"] = sess["workspace_root"]
        if "disabled_components" in sess:
            data["disabled_components"] = sorted(_disabled_component_field(sess, "disabled_components"))
        if "project_disabled_components" in sess:
            data["project_disabled_components"] = sorted(_disabled_component_field(sess, "project_disabled_components"))
        if "project_id" in sess:
            data["project_id"] = sess["project_id"]
        tmp = d / (sess["id"] + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, d / (sess["id"] + ".json"))
        return True
    except OSError as e:
        print(f"[не удалось сохранить чат: {e}]")
        return False

def _start_new_chat(current: dict, workspace_root: Path | None = None,
                    interaction_mode: str | None = None) -> dict:
    """Сохраняет текущую беседу и создаёт новую с чистой историей сообщений."""
    save_session(current)
    COMPACT_FAILS["n"] = 0
    CTX_NOW.update({"n": 0, "real": 0})
    return _new_session(workspace_root, interaction_mode=interaction_mode)

_SYNTHETIC_PREFIXES = ("Результат инструмента ", "Твой вызов инструмента сломан.", LOCAL_IMAGE_CONTEXT_PREFIX)

def _real_user_text(msg: dict):
    """Текст настоящего запроса пользователя; служебные сообщения пропускаем."""
    if msg.get("role") != "user":
        return None
    content = msg.get("content")
    if isinstance(content, list):
        texts, has_image = [], False
        for part in content:
            if not isinstance(part, dict):
                continue
            if part.get("type") == "image_url":
                has_image = True
            elif part.get("type") == "text":
                t = (part.get("text") or "").strip()
                if t == _IMAGE_PLACEHOLDER:
                    has_image = True
                elif t:
                    texts.append(t)
        text = " ".join(texts).strip()
        if text.startswith(_SYNTHETIC_PREFIXES):
            return None
        if has_image:
            text = (text + " [картинка]").strip()
        return text or None
    text = _message_text(content).strip()
    if not text or text.startswith(_SYNTHETIC_PREFIXES):
        return None
    return text

def _session_preview(messages: list, limit: int = 30) -> str:
    """Первые ~limit символов последнего запроса пользователя."""
    for msg in reversed(messages):
        text = _real_user_text(msg)
        if text:
            text = re.sub(r"\s+", " ", text).strip()
            return text[:limit] + ("…" if len(text) > limit else "")
    return "(без запросов)"

def _last_assistant_text(messages: list, limit: int = 300) -> str:
    for msg in reversed(messages):
        if msg.get("role") == "assistant":
            text = re.sub(r"\s+", " ", _message_text(msg.get("content"))).strip()
            if text and not _looks_like_tool_call(text):
                return text[:limit] + ("…" if len(text) > limit else "")
    return ""

_SESSION_INDEX_LOCK = threading.Lock()

_SESSION_INDEX_PATH = None

_SESSION_INDEX: dict[str, tuple[tuple, dict | None]] = {}

def list_sessions() -> list:
    """List chat metadata without reparsing unchanged chat files."""
    global _SESSION_INDEX_PATH, _SESSION_INDEX
    directory = chat_dir()
    with _SESSION_INDEX_LOCK:
        key = str(directory.absolute())
        if key != _SESSION_INDEX_PATH:
            _SESSION_INDEX_PATH, _SESSION_INDEX = key, {}
        try:
            files = list(directory.glob("*.json")) if directory.is_dir() else []
        except OSError:
            files = []
        current = {}
        for path in files:
            try:
                stat = path.stat()
                signature = (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
                cached = _SESSION_INDEX.get(path.name)
                if cached and cached[0] == signature:
                    current[path.name] = cached
                    continue
                try:
                    data = json.loads(path.read_text(encoding="utf-8"))
                    msgs = data.get("messages") or []
                except (ValueError, TypeError, AttributeError):
                    current[path.name] = (signature, None)
                    continue
                meta = {
                    "id": data.get("id") or path.stem,
                    "created": data.get("created", ""),
                    "updated": data.get("updated", ""),
                    "count": sum(1 for m in msgs if m.get("role") != "system"),
                    "preview": _session_preview(msgs),
                    "title": data.get("title", "") if isinstance(data.get("title", ""), str) else "",
                    "interaction_mode": normalize_chat_mode(data.get("interaction_mode")),
                    "archived": data.get("archived") is True,
                }
                # Never cache a file which changed while it was being read.
                after = path.stat()
                check = (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns)
                if check == signature:
                    current[path.name] = (signature, meta)
            except (OSError, ValueError, TypeError, AttributeError):
                # Invalid files are skipped, as in the legacy implementation.
                continue
        _SESSION_INDEX = current
        out = [dict(meta) for _, meta in current.values() if meta is not None]
    out.sort(key=lambda s: str(s["updated"]), reverse=True)
    return out

def _has_retired_delegation_or_reviewer_trace(data: dict) -> bool:
    """Identify archived traces without executing, rewriting, or discarding them."""
    messages = data.get("messages")
    for message in messages if isinstance(messages, list) else ():
        if not isinstance(message, dict):
            continue
        if message.get("role") == "assistant":
            content = _message_text(message.get("content"))
            try:
                call = parse_tool_call(content)
            except ValueError:
                call = None
            if isinstance(call, dict) and str(call.get("name", "")).casefold() == "run_agent":
                return True
            for tool_call in message.get("tool_calls", []) if isinstance(message.get("tool_calls"), list) else ():
                function = tool_call.get("function", {}) if isinstance(tool_call, dict) else {}
                if isinstance(function, dict) and str(function.get("name", "")).casefold() == "run_agent":
                    return True
        if message.get("role") == "tool":
            content = _message_text(message.get("content"))
            if re.match(r"\s*Результат инструмента\s+(?:run_agent|reviewer)\b", content, re.IGNORECASE):
                return True

    details = data.get("ui_details")
    for record in details if isinstance(details, list) else ():
        if not isinstance(record, dict):
            continue
        if any(isinstance(record.get(key), str) and record[key].strip()
               for key in ("review", "reviewer_result")):
            return True
        if any(isinstance(record.get(key), list) and record[key]
               for key in ("reviews", "reviewer_results")):
            return True
        tools = record.get("tools")
        if isinstance(tools, list) and any(
                isinstance(tool, dict) and str(tool.get("name", "")).casefold() in {"run_agent", "reviewer"}
                for tool in tools):
            return True
    return False

def load_session(session_id: str) -> dict:
    data = json.loads((chat_dir() / (session_id + ".json")).read_text(encoding="utf-8"))
    data.setdefault("id", session_id)
    data["messages"] = data.get("messages") or []
    data.setdefault("uploaded_files", [])
    migrated = False
    old_mode = "interaction_mode" not in data or data.get("interaction_mode") not in CHAT_MODES
    retired_trace = _has_retired_delegation_or_reviewer_trace(data)
    if old_mode or retired_trace:
        # Existing histories remain readable, but legacy delegation/reviewer turns
        # are owner-cancelled and the next request starts in the ordinary Chat mode.
        data["interaction_mode"] = "Chat"
        migration = data.get("agent_migration")
        if not isinstance(migration, dict):
            migration = {}
            data["agent_migration"] = migration
        migration["delegation_reviewer"] = "owner-cancelled"
        migrated = True
    else:
        data["interaction_mode"] = normalize_chat_mode(data.get("interaction_mode"))
    # Each session gets a fresh prompt and its own persistent command workspace.
    _prepare_session_workspace(data)
    if migrated:
        save_session(data)
    return data

def delete_session(session_id: str) -> None:
    try:
        (chat_dir() / (session_id + ".json")).unlink(missing_ok=True)
    except OSError:
        pass

TOOL_ROLE_MODE = os.environ.get("AI_TOOL_ROLE", "auto")  # auto | tool | user

def _tool_role_enabled() -> bool:
    """Результаты инструментов с ролью tool (нужно, только если шаблон модели знает роль tool).
    Принудительно: AI_TOOL_ROLE=tool или AI_TOOL_ROLE=user; по умолчанию - user."""
    return TOOL_ROLE_MODE == "tool"

def _result_msg(body: str, tail: str = "") -> dict:
    """Сообщение с результатом инструмента. Роль tool - это дополнение к ходу модели,
    а не новый запрос пользователя; для остальных моделей остаётся user с подсказкой tail."""
    if _tool_role_enabled():
        return {"role": "tool", "content": body}
    return {"role": "user", "content": body + ("\n\n" + tail if tail else "")}

def _trim_for_history(text: str, limit: int = HISTORY_TOOL_LIMIT) -> str:
    """Голова + хвост: модель видит структуру и ошибки, но не платит за всё."""
    text = str(text)
    if len(text) <= limit:
        return text
    head_len = int(limit * 0.55)
    tail_len = limit - head_len - 60
    cut = len(text) - head_len - tail_len
    return (text[:head_len] + f"\n... [обрезано {cut} символов для экономии контекста] ...\n"
            + text[-tail_len:])

def _tool_result_messages(name: str, result, tail: str = "") -> list[dict]:
    """Return normal tool text plus a transient image message, without exposing its base64."""
    display = result.display if isinstance(result, ReadImageToolResult) else str(result)
    messages = [_result_msg(f"Результат инструмента {name}:\n{_trim_for_history(display)}", tail)]
    if isinstance(result, ReadImageToolResult) and result.message is not None:
        messages.append(result.message)
    return messages

def _est_tokens(messages) -> int:
    """Грубая оценка: ~3.2 символа на токен для кода и русского текста."""
    total = 0
    for m in messages:
        content = m.get("content")
        if isinstance(content, str):
            total += len(content)
        elif isinstance(content, list):
            for part in content:
                if isinstance(part, dict):
                    total += len(str(part.get("text", "")))
                    if part.get("type") == "image_url":
                        total += 1200  # картинка стоит примерно столько токенов
    return int(total / 3.2)

def _compact_history(messages, budget_tokens: int = CONTEXT_HINT) -> int:
    """Сжимает старые результаты инструментов, чтобы префилл не разрастался.
    Возвращает, сколько токенов удалось сэкономить."""
    before = _est_tokens(messages)
    limit = int(budget_tokens * COMPACT_AT)
    if before <= limit or len(messages) < 6:
        return 0
    keep_tail = 4  # последние сообщения не трогаем: там текущий контекст задачи
    for i in range(1, max(1, len(messages) - keep_tail)):
        if _est_tokens(messages) <= limit:
            break
        m = messages[i]
        content = m.get("content")
        if not isinstance(content, str):
            continue
        if content.startswith("Результат инструмента"):
            messages[i] = {"role": m["role"],
                           "content": "[результат инструмента убран из истории для экономии "
                                      "контекста — при необходимости вызови инструмент снова]"}
        elif len(content) > 1200:
            messages[i] = {"role": m["role"], "content": _trim_for_history(content, 900)}
    return before - _est_tokens(messages)

COMPACT_TRIGGER = float(os.environ.get("AI_AUTOCOMPACT", "0.8"))  # доля контекста, после которой сжимаем конспектом

COMPACT_TAIL_SHARE = 0.3          # доля бюджета, которую оставляем дословно (последние сообщения)

COMPACT_MAX_FAILS = 3             # после стольких неудач подряд - запасной механизм

COMPACT_FAILS = {"n": 0}

CTX_CAL = {"est": 0, "real": 0}   # калибровка: реальные токены сервера / наша оценка

SYNTHETIC_PREFIXES = ("Результат инструмента", "Твой вызов", "Ты уже вызывал",
                      "Продолжаем ту же задачу", "[КОНСПЕКТ")

def _is_real_user(m) -> bool:
    content = m.get("content")
    return (m.get("role") == "user" and isinstance(content, str)
            and not content.startswith(SYNTHETIC_PREFIXES))

def _ctx_factor() -> float:
    est, real = CTX_CAL["est"], CTX_CAL["real"]
    if est <= 0 or real <= 0:
        return 1.0
    return min(2.5, max(0.8, real / est))

def _ctx_used(messages) -> int:
    return int(_est_tokens(messages) * _ctx_factor())

COMPACT_INSTRUCTION = (
    "Сожми историю выше для самой себя. Не вызывай инструменты и не пиши теги <tool>. "
    "Ответ - конспект по разделам: 1) задача пользователя и цель; 2) что сделано (файлы, команды, пути); "
    "3) важные факты и числа из результатов инструментов; 4) решения и ограничения пользователя; "
    "5) открытые вопросы и следующий шаг. Если в начале истории уже есть прежний конспект, "
    "включи его факты. Не выдумывай. До 1500 символов. /no_think"
)

def _summarize_with_model(base_url, model, messages, end: int, instructions: str = "") -> str:
    """Конспект на том же префиксе, что и обычный запрос: сервер берёт историю из кэша,
    а не обрабатывает её заново. Инструкция идёт последним сообщением."""
    instr = COMPACT_INSTRUCTION
    if instructions:
        instr += " Дополнительно от пользователя: " + instructions
    prefix = [dict(m) for m in messages[:end]]
    msgs = prefix + [{"role": "user", "content": instr}]
    return (_call_model_plain(base_url, model, msgs, timeout=300, with_tools=False,
                              max_tokens=1200, quiet=True) or "").strip()

def _auto_compact(messages, base_url, model, instructions: str = "", force: bool = False, *, manual: bool = False) -> str:
    """Сжимает историю конспектом модели. Возвращает строку статуса или пустую строку."""
    if _REQUEST_MODE.get() == "Chat":
        return ""
    limit = CONTEXT_HINT
    before = _ctx_used(messages)
    runtime = _compact_runtime()
    runtime.setdefault("n", 0)
    if manual:
        runtime.pop("compact_blocked", None)
        runtime["n"] = 0
    if not force and before < limit * COMPACT_TRIGGER:
        return ""
    if runtime.get("compact_blocked"):
        raise ModelError("Предыдущее сжатие завершилось неопределённо; автоматический повтор отключён. Проверь историю и стоимость; для явной попытки используй /compact.")
    # граница хвоста: самое раннее настоящее сообщение пользователя, которое
    # укладывается в бюджет дословного хвоста (пары вызов-результат не режем)
    keep_budget = int(limit * COMPACT_TAIL_SHARE)
    tail_start = None
    for i in range(len(messages) - 1, 0, -1):
        if _est_tokens(messages[i:]) > keep_budget:
            break
        if _is_real_user(messages[i]):
            tail_start = i
    if tail_start is None:
        # в бюджет не влезает даже текущий запрос: берём последнее настоящее сообщение
        for i in range(len(messages) - 1, 0, -1):
            if _is_real_user(messages[i]):
                tail_start = i
                break
    if tail_start is None or tail_start <= 1:
        return ""  # нечего сжимать
    if tail_start == 2 and str(messages[1].get("content", "")).startswith("[КОНСПЕКТ"):
        return ""  # в истории только прежний конспект: пересказывать его заново незачем
    if runtime["n"] >= COMPACT_MAX_FAILS:
        if _carry_over(messages):
            return "[конспект модели не удаётся трижды подряд - свернул историю механически]"
        return ""
    try:
        summary = _summarize_with_model(base_url, model, messages, tail_start, instructions)
        if len(summary) < 40:
            raise ValueError("конспект слишком короткий")
    except Exception as e:  # noqa: BLE001
        # Even loopback may proxy a paid API. Do not repeat an uncertain request
        # automatically, including on the next turn of this in-memory session.
        runtime["compact_blocked"] = True
        runtime["n"] += 1
        raise ModelError("Сжатие не завершено; автоматический повтор отключён. Стоимость может быть неизвестна; проверь историю и состояние провайдера.") from e
    runtime["n"] = 0
    new = []
    if messages and messages[0].get("role") == "system":
        new.append(messages[0])
    new.append({"role": "user", "content": "[КОНСПЕКТ ПРЕДЫДУЩЕЙ ЧАСТИ ЧАТА, сжато автоматически]\n"
                                           + summary})
    new.extend(messages[tail_start:])
    messages[:] = new
    after = _ctx_used(messages)
    return (f"[контекст {before} → {after} ток: в конспект ушло {tail_start - 1} сообщ., "
            f"дословно осталось {len(new) - 2}]")

IDLE_COMPACT_SEC = int(os.environ.get("AI_IDLE_COMPACT", "600"))  # 0 = выключено

IDLE = {"thread": None, "stop": False, "status": ""}

def _idle_compact_start(messages, base_url, model, session_context=None):
    """Пока пользователь молчит, сжимаем историю на том же сервере (как фоновое сжатие)."""
    if IDLE_COMPACT_SEC <= 0:
        return
    IDLE["stop"] = False
    IDLE["status"] = ""

    def worker():
        end = time.time() + IDLE_COMPACT_SEC
        while time.time() < end:
            if IDLE["stop"]:
                return
            time.sleep(1)
        if IDLE["stop"] or _restart_requested() or _ctx_used(messages) < CONTEXT_HINT * 0.5:
            return
        _set_agent_activity("busy")
        try:
            with turn_runtime_scope(session_context):
                IDLE["status"] = _auto_compact(messages, base_url, model, force=True)
        except Exception as e:  # noqa: BLE001
            IDLE["status"] = f"[в простое сжать не вышло: {e}]"
        finally:
            if not _restart_requested():
                _set_agent_activity("idle")

    t = threading.Thread(target=worker, daemon=True)
    IDLE["thread"] = t
    t.start()

def _idle_join():
    """Вызывается, когда пользователь ввёл что-то: дожидаемся конспекта и сообщаем результат."""
    t = IDLE.get("thread")
    if t is None:
        return
    IDLE["stop"] = True
    t.join()
    IDLE["thread"] = None
    if IDLE["status"]:
        print(_paint("[в простое] " + IDLE["status"], "90"), flush=True)
        IDLE["status"] = ""

def _context_report(messages) -> str:
    used = _ctx_used(messages)
    pct = int(100 * used / max(1, CONTEXT_HINT))
    return (f"контекст: ~{used} из {CONTEXT_HINT} ток ({pct}%), сообщений: {len(messages)}, "
            f"порог сжатия: {int(COMPACT_TRIGGER * 100)}%, неудач конспекта: {COMPACT_FAILS['n']}")

def _carry_over(messages) -> bool:
    """Контекст почти полон: схлопываем историю в короткий конспект задачи.
    Чат продолжается, но каждый ход снова стоит десятки секунд, а не минуты."""
    before = _est_tokens(messages)
    if before <= CONTEXT_HINT * 0.75:
        return False
    synthetic = ("Результат инструмента", "Твой вызов", "Ты уже вызывал", "Продолжаем ту же задачу")
    # задача = первый содержательный запрос пользователя (не «продолжай»)
    requests = [str(m.get("content", "")) for m in messages
                if m.get("role") == "user"
                and not str(m.get("content", "")).startswith(synthetic)]
    last_request = ""
    for text in requests:
        if len(text.strip()) > 25:
            last_request = text[:600]
            break
    if not last_request and requests:
        last_request = requests[0][:600]
    # итог = последний ответ модели обычным текстом
    last_answer = ""
    for m in reversed(messages):
        content = str(m.get("content", ""))
        if m.get("role") == "assistant" and not content.startswith("<tool>"):
            last_answer = content[:800]
            break
    keep = []
    if messages and messages[0].get("role") == "system":
        keep.append(messages[0])
    keep.append({"role": "user", "content":
                 "Продолжаем ту же задачу, история свёрнута из-за размера контекста.\n"
                 f"Запрос пользователя: {last_request or '(нет)'}\n"
                 f"Последний итог: {last_answer or '(нет)'}\n"
                 "Действуй дальше с этого места."})
    messages[:] = keep
    after = _est_tokens(messages)
    print(_paint(f"[контекст был {before} ток — свернул историю в конспект "
                 f"({after} ток), продолжаю с того же места]", "33"), flush=True)
    return True

LOCAL_PATH_RE = re.compile(
    r"(?:[A-Za-z]:\\\S*)"
    r"|(?:(?<![\w/])~/\S+)"
    r"|(?:(?<![\w:])/(?:home|storage|data|sdcard|tmp|usr|etc|var|opt)/\S*)"
    r"|(?:\b[^\s\"'<>|]+\.(?:png|jpe?g|webp|gif)\b)"
    r"|(?:\b(?:папк\w*|проект\w*|файл\w*|архив\w*|директор\w*|каталог\w*|рабочн\w* стол\w*|документ\w*)\b)",
    re.IGNORECASE)

LOCAL_VERB_RE = re.compile(
    r"\b(посмотр\w*|провер\w*|найд\w*|открой|открыть|прочита\w*|возьми|ошибк\w*|"
    r"опиш\w*|проанализ\w*|визуал\w*|describe|analy[sz]e|look at|what(?:'s| is)|что на|кто на|что изображ\w*|"
    r"список|что (?:внутри|в папке)|сканир\w*|аудит\w*|запусти\w*)\b",
    re.IGNORECASE)

DENIAL_RE = re.compile(
    r"(?:не могу|не может|не в состоянии)\s+(?:напрямую\s+)?(?:проверить|получить|открыть|прочитать|"
    r"посмотреть|просмотреть|получить доступ|иметь доступ|работать с|обратиться)"
    r"|(?:у меня|я)\s+(?:нет|не имею)\s+доступа"
    r"|нет доступа к (?:файлов|вашей|твоей|локальн)"
    r"|доступ к (?:файловой системе|вашему компьютеру|компьютеру)",
    re.IGNORECASE)

INTERNET_RE = re.compile(
    r"интернет|в сети|онлайн|гугл|google|яндекс|поищи в|найди в сети|найди в web|web\b|"
    r"сайт|ссылк|новост|курс\s+(?:доллар|евро|валют)|погод|https?://", re.IGNORECASE)

def _is_local_image_request(text: str) -> bool:
    text = str(text or "")
    has_image_path = bool(re.search(r"\.(?:png|jpe?g|webp|gif)(?=$|[\s\"'<>|,;:)])", text, re.IGNORECASE))
    has_image_action = bool(re.search(
        r"\b(?:посмотр\w*|опиш\w*|проанализ\w*|что на|кто на|что изображ\w*|"
        r"describe|analy[sz]e|look at|what(?:'s| is) (?:in|shown|depicted))\b",
        text, re.IGNORECASE))
    return has_image_path and has_image_action

def _is_local_task(text):
    """Задача про файлы и папки этой машины, а не про интернет."""
    text = str(text or "")
    if not text or text.startswith("Результат инструмента"):
        return False
    if INTERNET_RE.search(text):
        return False   # пользователь явно просит интернет: web_search здесь нормален
    if _is_local_image_request(text):
        return True
    if re.search(r"[A-Za-z]:\\", text):
        return True
    return bool(LOCAL_PATH_RE.search(text) and LOCAL_VERB_RE.search(text))

def _local_nudge(bad_tool, image_task: bool = False):
    if image_task and not _tool_available("read_image"):
        return ("Запрос касается локального изображения, но просмотр изображения сейчас недоступен. "
                "Не обходи ограничения, не выдумывай содержание и честно сообщи об этом пользователю.")
    if not image_task and not _tool_available("run_command"):
        return ("Запрос касается локальных файлов, но выполнение команд сейчас недоступно. "
                "Не обходи ограничения и не утверждай, что файлы проверены.")
    if image_task:
        return ("Ты вызвал " + str(bad_tool) + ", но запрос касается локального изображения. "
                "Вызови read_image с точным путём и вопросом из запроса пользователя, чтобы передать "
                "содержимое vision-модели. Не используй run_command для чтения бинарных данных и не "
                "обходи выключенное vision. Если зрение не включено, объясни это пользователю; "
                "внешний путь система сама проверит разовым подтверждением.")
    if os.name == "nt":
        ex = 'run_command {"command": "dir \\"<путь из задачи>\\""}'
        how = "Это Windows: используй dir, type, findstr (не ls, cat, grep)."
    else:
        ex = 'run_command {"command": "ls \\"<путь из задачи>\\""}'
        how = "Используй ls, cat, grep."
    return ("Ты вызвал " + str(bad_tool) + ", но задача касается файлов и папок НА ЭТОЙ машине, "
            "а не интернета. Поиск в интернете здесь не поможет, он тебе НЕ нужен. "
            "Вызови run_command прямо сейчас. Пример: " + ex + ". " + how + " "
            "Путь бери из задачи пользователя, в кавычках. "
            "Не отвечай, что у тебя нет доступа: доступ есть через run_command. "
            "Сначала открой папку, потом читай нужные файлы.")

_CHAT_TURN_LOCK = threading.Lock()

MAX_TOOL_CALLS_PER_TURN = 24
MAX_BLOCKED_TOOL_REPEATS = 2
MAX_CONSECUTIVE_TOOL_ERRORS = 3


def _stop_tool_loop(messages: list[dict], error: str) -> None:
    messages.append({"role": "assistant", "content": error})
    _ui_event("model_error", error=error)
    print(_paint("[ОСТАНОВЛЕНО] " + error, "33"), flush=True)


def chat_turn(base_url, model, messages, yolo, workspace_dir: Path | str | None = None,
              session_context: dict | None = None):
    """Reject simultaneous use of the legacy process-wide state; scope restrictions."""
    if not _CHAT_TURN_LOCK.acquire(blocking=False):
        raise RuntimeError("Ядро уже выполняет другой ход; параллельные ходы не поддерживаются.")
    request_context = snapshot_session_context(session_context)
    try:
        with session_tool_scope(request_context), turn_runtime_scope(request_context):
            # Existing system message is restored after the turn; user history is not
            # rewritten just to apply a session-specific tool restriction.
            original = messages[0] if messages and messages[0].get("role") == "system" else None
            if original is not None and session_context is not None:
                messages[0] = {"role": "system", "content": system_prompt_for_workspace(
                    Path(workspace_dir) if workspace_dir else None, base_url=base_url, model=model)}
            try:
                return _chat_turn_impl(base_url, model, messages, yolo, workspace_dir=workspace_dir)
            finally:
                if original is not None and messages and messages[0].get("role") == "system":
                    messages[0] = original

    finally:
        _CHAT_TURN_LOCK.release()

def _chat_turn_impl(base_url, model, messages, yolo, workspace_dir: Path | str | None = None):
    workspace_dir = Path(workspace_dir).expanduser().resolve() if workspace_dir else ensure_agent_workspace()
    workspace_dir.mkdir(parents=True, exist_ok=True)
    if _restart_requested():
        if messages and messages[-1].get("role") == "user":
            messages.append({"role": "assistant", "content": "[ответ не начат: агент остановлен для безопасного переключения моделей]"})
        return
    seen_calls = set()   # подписи уже выполненных вызовов в этом ответе
    local_task = False   # задача про файлы этой машины: интернет тут не нужен
    local_image_task = False
    if _REQUEST_MODE.get() != "Chat":
        for _m in reversed(messages):
            if _m.get("role") == "user":
                request_text = _real_user_text(_m) or str(_m.get("content", ""))
                local_image_task = _is_local_image_request(request_text)
                local_task = local_image_task or _is_local_task(request_text)
                break
    blocked_repeats = 0  # подряд заблокированные точные повторы
    consecutive_tool_errors = 0
    action_nudges = 0    # сколько раз переспросили "выполни сам, а не советуй"
    wrong_tool = 0       # сколько раз возвращали из web_search в run_command
    tools_run = 0        # сколько инструментов реально выполнено в этом ходе
    force = False        # включён режим "!!" - не спрашивать и не советовать
    if _REQUEST_MODE.get() != "Chat" and messages and messages[-1].get("role") == "user":
        content = str(messages[-1].get("content", ""))
        if content.startswith("!!"):
            force = True
            messages[-1]["content"] = content[2:].strip()
    turn_compacts = 0
    tool_format_errors = 0
    while True:  # bounded by tool-call, repeat, and malformed-call guards below
        saved = 0 if _REQUEST_MODE.get() == "Chat" else _compact_history(messages)
        if saved > 200:
            print(_paint(f"[сжал историю: -{saved} ток, чтобы ход не длился вечность]", "90"),
                  flush=True)
        CTX_CAL["real"] = LAST_STATS.get("prompt_tokens", 0)  # калибровка по ответу сервера
        try:
            status = _auto_compact(messages, base_url, model)
        except ModelError as exc:
            _ui_event("model_error", error=str(exc))
            print(_paint(f"[ОШИБКА] {exc}", "31"), flush=True)
            return
        if status:
            turn_compacts += 1
            print(_paint(status, "33"), flush=True)
        CTX_CAL["est"] = _est_tokens(messages)
        try:
            try:
                reply = call_model(base_url, model, messages)
            except ContextOverflow:
                status = _auto_compact(messages, base_url, model, force=True)
                if not status:
                    message = "сервер сообщил о переполнении, а сжать нечего. Сделай /reset или уменьши CONTEXT."
                    print(_paint("[ОШИБКА] " + message, "31"), flush=True)
                    _ui_event("model_error", error=message)
                    return
                print(_paint("[сервер: контекст переполнен, сжимаю и повторяю] " + status, "33"),
                      flush=True)
                reply = call_model(base_url, model, messages)
        except ModelError as e:
            print(_paint(f"\n[ОШИБКА] {e}", "31"), flush=True)
            _ui_event("model_error", error=str(e))
            return
        except KeyboardInterrupt:
            _INTERRUPTED["flag"] = True
            reply = ""
        _note_ctx(messages)
        if not INJECT["queue"] and not _INTERRUPTED["flag"]:
            # строка контекста сразу под строкой скорости: промпт + только что написанный ответ
            print(_paint(_ctx_fmt(LAST_STATS["prompt_tokens"] + LAST_STATS["answer_tokens"]), "90"), flush=True)
        interrupt_reason = consume_interrupt_reason()
        if interrupt_reason:
            raw_partial = _strip_code_fences(reply or "").strip()
            partial = _strip_tool_attempt(raw_partial).strip()
            discarded_tool = partial != raw_partial or bool(_TOOL_MARKUP_RE.search(raw_partial))
            if interrupt_reason == "restart":
                note = "[ответ прерван при переключении моделей; частичный текст сохранён]"
                if partial:
                    messages.append({"role": "assistant", "content": partial + "\n" + note})
                elif discarded_tool:
                    messages.append({"role": "assistant", "content": "[вызов инструмента прерван и отброшен; инструмент не запускался]"})
                elif messages and messages[-1].get("role") == "user":
                    messages.append({"role": "assistant", "content": "[ход прерван при переключении моделей до получения текста]"})
                print(_paint("\n[переключение моделей: поток остановлен; чат и полученный частичный текст будут сохранены]\n", "33"), flush=True)
            else:
                if partial:
                    messages.append({"role": "assistant", "content": partial + "\n[прервано пользователем]"})
                elif discarded_tool:
                    messages.append({"role": "assistant", "content": "[вызов инструмента прерван и отброшен; инструмент не запускался]"})
                if partial and len(partial) < 4000:
                    print(_paint(f"\nМодель (прервано): {_render_colors(partial)}\n", "90"), flush=True)
                else:
                    print(_paint("\n[остановлено пользователем — можно писать дальше]\n", "33"), flush=True)
            return
        if INJECT["queue"]:
            # пользователь написал во время ответа: частичный вызов инструмента не сохраняем
            was_cut = INJECT.pop("was_cut", False)
            raw_kept = (reply or "").rstrip()
            kept = _strip_tool_attempt(raw_kept)
            if kept:
                note = "\n[ответ прерван: пользователь дописал сообщение]" if was_cut else ""
                messages.append({"role": "assistant", "content": kept + note})
            elif _TOOL_MARKUP_RE.search(raw_kept):
                messages.append({"role": "assistant", "content": "[вызов инструмента прерван и отброшен; инструмент не запускался]"})
            for text in INJECT["queue"]:
                messages.append({"role": "user", "content": text})
            INJECT["queue"].clear()
            print(_paint("  ↪ новое сообщение учтено, продолжаю", "36"), flush=True)
            continue
        INJECT.pop("was_cut", None)
        if not str(reply or "").strip():
            # Even localhost may forward to a paid service; an empty response
            # must not silently produce another request.
            error = "Пустой ответ провайдера; автоматический повтор отключён, стоимость может быть неизвестна."
            messages.append({"role": "assistant", "content": error})
            _ui_event("model_error", error=error)
            return
        messages.append({"role": "assistant", "content": reply})
        try:
            call = parse_tool_call(reply)
        except ValueError as e:
            if _REQUEST_MODE.get() == "Chat":
                messages[-1]["content"] = "Инструменты отключены в режиме Chat; вызов не выполнен. Переключитесь на Agent, если нужно разрешить инструменты."
                return
            if _potentially_paid_provider(base_url):
                messages[-1]["content"] = "[некорректный вызов инструмента отброшен]"
                _ui_event("model_error", error="Некорректный вызов инструмента провайдера; автоматический повтор отключён.")
                return
            # Не оставляем частичный <tool> в истории: SmartCache мог сохранить KV/RNN
            # прямо на этом фрагменте, и повторный запрос иначе продолжит старый вызов.
            tool_format_errors += 1
            if messages and messages[-1].get("role") == "assistant":
                raw_reply = str(messages[-1].get("content", ""))
                problem = _tool_markup_problem(raw_reply)
                prefix = _strip_incomplete_tool_markup(raw_reply).strip() if problem else ""
                discarded = "[незакрытый или некорректный вызов инструмента отброшен; инструмент не запускался]"
                messages[-1]["content"] = (prefix + "\n" + discarded) if prefix else discarded
            if tool_format_errors >= 2:
                format_error = (
                    "KoboldCpp дважды вернул незакрытый или некорректный вызов инструмента. "
                    "Инструмент не запускался; проверь лог KoboldCpp и завершение тегов вызова."
                )
                messages.append({"role": "assistant", "content": format_error})
                _ui_event("model_error", error=format_error)
                print(_paint("[ОШИБКА] " + format_error, "31"), flush=True)
                return
            messages.append({
                "role": "user",
                "content": (
                    f"Твой вызов инструмента не принят. Ошибка: {e}. "
                    "Предыдущий вызов удалён из контекста, чтобы не продолжать его из середины. "
                    "Начни новый вызов целиком и закрой все теги; для текстового формата обязательно "
                    "поставь </tool> после полного JSON и используй только доступные инструменты."
                ),
            })
            continue
        tool_format_errors = 0
        if call is not None and _REQUEST_MODE.get() == "Chat":
            messages[-1]["content"] = "Инструменты и фоновые задачи отключены в режиме Chat; вызов не выполнен. Переключитесь на Agent, если нужно разрешить инструменты."
            print(_paint("[Chat: модель запросила инструмент; сервер заблокировал вызов]", "33"), flush=True)
            return
        if call is None:
            offered, why, cmds = _looks_like_offered_action(reply)
            # Защита от «советов» включается только в режиме !! (по запросу пользователя)
            if force and action_nudges < 3:
                action_nudges += 1
                if not offered:
                    why = "включён режим действия: отвечай вызовом инструмента"
                print(_paint(f"[агент] это совет, а не работа ({why}) - требую выполнить", "33"), flush=True)
                messages.append({"role": "user", "content": _action_nudge(why, cmds)})
                continue
            if local_task and wrong_tool < 2 and (DENIAL_RE.search(reply or "") or tools_run == 0):
                wrong_tool += 1
                why = ("ответ про нет доступа - доступ есть через run_command"
                       if DENIAL_RE.search(reply or "") else
                       "задача про файлы этой машины, а ты ответил без run_command")
                print(_paint(f"[агент] {why} - возвращаю к работе", "33"), flush=True)
                messages.append({"role": "user", "content": _local_nudge("run_command", local_image_task)})
                continue
            used = LAST_STATS["prompt_tokens"] + LAST_STATS["answer_tokens"]
            if CONTEXT_HINT and used > CONTEXT_HINT * 0.6:
                print(_paint(f"[контекст занят на {used * 100 // CONTEXT_HINT}% "
                             f"({used} из {CONTEXT_HINT} ток): и чтение, и генерация идут "
                             f"медленнее. Поможет /reset или /compact]", "33"), flush=True)
            print(f"\nМодель: {_render_colors(reply)}\n")
            return
        if _restart_requested():
            return
        # Модель ушла в интернет вместо работы на машине - возвращаем к run_command.
        if local_task and call.get("name") in ("web_search", "web_fetch") and wrong_tool < 2:
            wrong_tool += 1
            print(_paint("[агент] нужен run_command, а не поиск в интернете - возвращаю к работе", "33"),
                  flush=True)
            messages.append({"role": "user", "content": _local_nudge(call.get("name"), local_image_task)})
            continue
        # Анти-цикл: тот же инструмент с теми же аргументами повторно не выполняем.
        sig = json.dumps(call, ensure_ascii=False, sort_keys=True, default=str)
        if sig in seen_calls:
            blocked_repeats += 1
            # Не сохраняем неподтверждённую моделью повторную команду как действующий вызов.
            messages.pop()
            if blocked_repeats >= MAX_BLOCKED_TOOL_REPEATS:
                error = (
                    "Ход остановлен: модель повторно запросила уже выполненный вызов инструмента. "
                    "Повтор не запускался. Проверьте результаты операций и уточните, как продолжить."
                )
                _stop_tool_loop(messages, error)
                return
            messages.append({"role": "user", "content": "Этот вызов с теми же аргументами уже выполнялся, повторно он не запускается. Можешь вызвать инструмент с другими аргументами или продолжить работу."})
            continue
        if tools_run >= MAX_TOOL_CALLS_PER_TURN:
            messages.pop()  # the next operation was not run
            error = (
                f"Ход остановлен: достигнут лимит {MAX_TOOL_CALLS_PER_TURN} вызовов инструментов за запрос. "
                "Последнее действие не выполнялось; проверьте результаты выше и уточните, как продолжить."
            )
            _stop_tool_loop(messages, error)
            return
        seen_calls.add(sig)
        blocked_repeats = 0  # новая операция означает прогресс после заблокированного повтора
        # Приводим вызов в истории к каноническому <tool>{...}</tool> виду:
        # иначе модель закрепляет диалект вроде run_command("ls") и повторяет его.
        messages[-1] = {"role": "assistant",
                        "content": "<tool>" + json.dumps(call, ensure_ascii=False) + "</tool>"}
        tools_run += 1
        try:
            result = run_tool(call, yolo, workspace_dir=workspace_dir)
        except KeyboardInterrupt:
            # вызов не состоялся - убираем его из истории, чтобы не висел без результата
            while messages and messages[-1].get("role") == "assistant" \
                    and "<tool>" in str(messages[-1].get("content")):
                messages.pop()
            print(_paint("\n[команда прервана пользователем — управление у тебя]\n", "33"), flush=True)
            return
        messages.extend(_tool_result_messages(str(call.get("name") or "инструмент"), result))
        if WEB_MODE and _INTERRUPTED["flag"]:
            reason = consume_interrupt_reason()
            marker = ("[команда/ход прерваны при переключении моделей]" if reason == "restart"
                      else "[команда/ход остановлены пользователем]")
            messages.append({"role": "assistant", "content": marker})
            _ui_event("turn_interrupted", reason=reason)
            return
        result_text = result.display if isinstance(result, ReadImageToolResult) else str(result or "")
        status = _tool_event_status(str(call.get("name") or "инструмент"), result_text)
        consecutive_tool_errors = consecutive_tool_errors + 1 if status == "error" else 0
        if consecutive_tool_errors >= MAX_CONSECUTIVE_TOOL_ERRORS:
            error = (
                f"Ход остановлен после {MAX_CONSECUTIVE_TOOL_ERRORS} последовательных ошибок инструментов. "
                "Проверьте результаты операций и уточните, как продолжить."
            )
            _stop_tool_loop(messages, error)
            return

