# Source section executed in agent.__dict__ by agent_modules.loader.
from __future__ import annotations

NATIVE_TOOLS = os.environ.get("AI_NATIVE_TOOLS", "") not in ("0", "false", "no")

NATIVE_TOOLS_OK = True  # станет False, если сервер ответит ошибкой на tools

TOOLS_SCHEMA = [
    {"type": "function", "function": {
        "name": "run_command",
        "description": "Выполнить команду в оболочке текущей ОС, указанной в системном сообщении. "
                       "Для Windows используй cmd.exe; не подменяй его Linux-командами.",
        "parameters": {"type": "object",
                       "properties": {"command": {"type": "string",
                                                  "description": "команда для оболочки текущей ОС"}},
                       "required": ["command"]}}},
    {"type": "function", "function": {
        "name": "write_file",
        "description": "Создать или записать UTF-8 текстовый файл только внутри рабочей папки текущего чата; не запускает код. Используй для обычной записи текста, а не run_command с оболочкой.",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string", "description": "относительный путь файла внутри папки чата"},
            "content": {"type": "string", "description": "точное содержимое, включая переносы строк"},
            "mode": {"type": "string", "enum": ["overwrite", "append"], "description": "overwrite по умолчанию или append"}},
            "required": ["path", "content"]}}},
    {"type": "function", "function": {
        "name": "download_file",
        "description": "Скачать публичный HTTP(S) файл прямо в рабочую папку текущего чата без запуска оболочки. Проверяются DNS и перенаправления; иные адреса не скачиваются этим инструментом.",
        "parameters": {"type": "object", "properties": {
            "url": {"type": "string", "description": "публичный HTTP(S) URL"},
            "path": {"type": "string", "description": "относительный путь назначения внутри папки чата"}},
            "required": ["url", "path"]}}},
    {"type": "function", "function": {
        "name": "web_search",
        "description": "Поиск в интернете. Возвращает список результатов с ссылками.",
        "parameters": {"type": "object",
                       "properties": {"query": {"type": "string", "description": "запрос"},
                                      "read": {"type": "string",
                                               "description": "1 = сразу прочитать лучшую страницу"}},
                       "required": ["query"]}}},
    {"type": "function", "function": {
        "name": "web_fetch",
        "description": "Прочитать текст конкретной страницы по URL. Не выполняет JavaScript.",
        "parameters": {"type": "object",
                       "properties": {"url": {"type": "string"},
                                      "links": {"type": "string",
                                                "description": "true = ещё и ссылки со страницы"}},
                       "required": ["url"]}}},
    {"type": "function", "function": {
        "name": "run_tests",
        "description": "Запустить тесты проекта по указанному пути; перед запуском программа применяет правила подтверждения.",
        "parameters": {"type": "object",
                       "properties": {"path": {"type": "string", "description": "путь к папке проекта"}},
                       "required": ["path"]}}},
    {"type": "function", "function": {
        "name": "read_image",
        "description": "Прочитать локальное изображение и передать его содержимое vision-модели, если vision включено. Файл не меняется. Внутри папки текущего чата — без подтверждения; вне неё — обязательное разовое подтверждение даже в --yolo.",
        "parameters": {"type": "object",
                       "properties": {"path": {"type": "string", "description": "путь к PNG/JPEG/WebP/GIF"},
                                      "question": {"type": "string", "description": "необязательный вопрос по изображению"}},
                       "required": ["path"]}}},
]

BLENDER_SCHEMA = {"type": "function", "function": {
    "name": "blender",
    "description": "Blender: Python API, сведения о сцене, preview-атлас с выбранными ракурсами и камерами, отдельный финальный рендер активной камеры, версии. Каждая операция требует подтверждения в чате. Выбирай action и поддерживаемый движок; разрешение, samples, denoise, CPU/GPU и лимиты берутся только из пользовательских настроек Desktop.",
    "parameters": {"type": "object", "properties": {
        "action": {"type": "string", "enum": ["python", "render", "final_render", "inspect", "snapshot", "snapshot_packed", "restore", "versions"],
                   "description": "render = preview-атлас; final_render = отдельный PNG с активной камерой сцены"},
        "blend": {"type": "string", "description": "путь существующего .blend; для новой сцены при Python оставить пустым"},
        "code": {"type": "string", "description": "Python-код для bpy при action=python"},
        "version": {"type": "string", "description": "ID версии для action=restore"},
        "level": {"type": "string", "enum": ["solid", "eevee", "cycles"],
                  "description": "выбранный движок для render/final_render; ядро проверит, поддерживается ли он Blender"},
        "views": {"type": "string", "description": "только для preview-атласа render: ракурсы через запятую; все камеры сцены добавляются автоматически"}},
        "required": ["action"]}}}

@dataclass(frozen=True)
class ToolCapability:
    """Static metadata for a built-in tool; action permissions remain in its handler."""
    id: str
    component: str
    schema: dict
    handler: str
    dispatcher: str
    permission: str
    skills: tuple[str, ...] = ()
    instructions: str = ""

_TOOL_METADATA = {
    "run_command": ("coding", "tool_run_command", "existing command policy", ("run_command/SKILL.md",)),
    "write_file": ("coding", "tool_write_file", "workspace policy", ()),
    "run_tests": ("coding", "tool_run_tests", "existing command policy", ("run_tests/SKILL.md",)),
    "download_file": ("web", "tool_download_file", "workspace and network policy", ()),
    "web_search": ("web", "tool_web_search", "existing network policy", ("web_search/SKILL.md",)),
    "web_fetch": ("web", "tool_web_fetch", "existing network policy", ("web_search/SKILL.md",)),
    "read_image": ("vision", "tool_read_image", "existing image policy", ("read_image/SKILL.md",)),
    "blender": ("blender", "tool_blender", "per-operation confirmation", ()),
}

TOOL_REGISTRY = {
    schema["function"]["name"]: ToolCapability(
        id=schema["function"]["name"], schema=schema,
        component=_TOOL_METADATA[schema["function"]["name"]][0],
        handler=_TOOL_METADATA[schema["function"]["name"]][1],
        dispatcher="_dispatch_" + schema["function"]["name"],
        permission=_TOOL_METADATA[schema["function"]["name"]][2],
        skills=_TOOL_METADATA[schema["function"]["name"]][3],
        instructions=schema["function"].get("description", ""),
    ) for schema in [*TOOLS_SCHEMA, BLENDER_SCHEMA]
}

_SESSION_DISABLED = contextvars.ContextVar("agent_session_disabled_components", default=frozenset())

_SCOPED_COMPONENTS = project_policy.COMPONENTS

_SESSION_PROJECT = contextvars.ContextVar("agent_session_project", default=None)

_REQUEST_MODE = contextvars.ContextVar("agent_request_mode", default="Agent")

CHAT_MODES = ("Chat", "Agent")

DEFAULT_CHAT_MODE_FILE = RuntimePaths.plan(AGENT_DIR).data / "desktop_default_chat_mode.txt"

def normalize_chat_mode(value) -> str:
    return value if value in CHAT_MODES else "Chat"

def default_chat_mode() -> str:
    try:
        return normalize_chat_mode(DEFAULT_CHAT_MODE_FILE.read_text(encoding="ascii").strip())
    except OSError:
        return "Chat"

def set_default_chat_mode(value: str) -> str:
    if value not in CHAT_MODES:
        raise ValueError("Допустимы только режимы Chat и Agent.")
    path = DEFAULT_CHAT_MODE_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        st = path.lstat()
    except FileNotFoundError:
        st = None
    if st is not None and (workspace_ops._is_link_or_reparse(st) or not stat.S_ISREG(st.st_mode)):
        raise ValueError("Файл режима по умолчанию недоступен для безопасного обновления.")
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        with temporary.open("x", encoding="ascii") as stream:
            stream.write(value + "\n")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
    return value

def snapshot_session_context(session: dict | None) -> dict | None:
    """Freeze mode and permission scope at request start without copying large message bodies."""
    if session is None:
        return None
    context = {"interaction_mode": normalize_chat_mode(session.get("interaction_mode", "Agent"))}
    for key in ("disabled_components", "project_disabled_components"):
        value = session.get(key)
        if isinstance(value, list):
            context[key] = list(value)
        elif key in session:
            context[key] = value
    if "project_id" in session:
        context["project_id"] = session.get("project_id")
    runtime = session.get("_b1_runtime")
    if isinstance(runtime, dict):
        context["_b1_runtime"] = runtime
    return context

def project_data_root() -> Path:
    # Dynamic for trusted per-process overrides and isolated tests.
    return RuntimePaths.plan(AGENT_DIR).data

def _disabled_component_field(session: dict | None, name: str) -> frozenset:
    if session is None or name not in session:
        return frozenset()
    raw = session[name]
    if not isinstance(raw, list) or any(not isinstance(x, str) or x not in _SCOPED_COMPONENTS for x in raw):
        # Malformed persisted restrictions fail closed, never grant access.
        return _SCOPED_COMPONENTS
    return frozenset(raw)

def _session_disabled_components(session: dict | None) -> frozenset:
    disabled = (_disabled_component_field(session, "disabled_components") |
                _disabled_component_field(session, "project_disabled_components"))
    if session is not None and "project_id" in session:
        disabled |= project_policy.read_policy(project_data_root(), session["project_id"])
    return disabled

@contextmanager
def session_tool_scope(session: dict | None):
    token = _SESSION_DISABLED.set(_session_disabled_components(session))
    project_token = _SESSION_PROJECT.set(session.get("project_id") if session and "project_id" in session else None)
    mode_token = _REQUEST_MODE.set(normalize_chat_mode(session.get("interaction_mode", "Agent")) if session else "Agent")
    try:
        yield
    finally:
        _REQUEST_MODE.reset(mode_token)
        _SESSION_PROJECT.reset(project_token)
        _SESSION_DISABLED.reset(token)

def _component_disabled(component: str) -> bool:
    if component in _SESSION_DISABLED.get():
        return True
    if DESKTOP_COMPONENT_DISABLED is not None:
        try:
            if DESKTOP_COMPONENT_DISABLED(component) is True:
                return True
        except Exception:
            # A failed global module policy must never enable a component.
            return True
    project_id = _SESSION_PROJECT.get()
    return project_id is not None and component in project_policy.read_policy(project_data_root(), project_id)

def _chat_mode_messages(messages: list) -> list[dict]:
    """Send the fixed Chat instruction plus user/assistant turns and supported images."""
    clean = [{"role": "system", "content": CHAT_SYSTEM_PROMPT}]
    internal_prefixes = ("Результат инструмента", "Твой вызов инструмента", "Ты уже вызывал",
                         "Продолжаем ту же задачу", "[КОНСПЕКТ", LOCAL_IMAGE_CONTEXT_PREFIX)
    for message in messages:
        if not isinstance(message, dict) or message.get("role") not in {"user", "assistant"}:
            continue
        role = message["role"]
        content = message.get("content")
        if isinstance(content, str):
            text = content
            if role == "user" and text.lstrip().startswith(internal_prefixes):
                continue
            if role == "assistant" and (_TOOL_MARKUP_RE.search(text) or _looks_like_tool_call(text)):
                continue
            if not text.strip():
                continue
            clean.append({"role": role, "content": text})
            continue
        if not isinstance(content, list):
            continue
        parts = []
        drop_message = False
        for part in content:
            if not isinstance(part, dict):
                continue
            if part.get("type") == "text":
                text = str(part.get("text", ""))
                if role == "user" and text.lstrip().startswith(internal_prefixes):
                    drop_message = True
                    break
                if text:
                    parts.append({"type": "text", "text": text})
            elif role == "user" and part.get("type") == "image_url":
                image = part.get("image_url")
                url = image.get("url") if isinstance(image, dict) else None
                if isinstance(url, str) and re.match(r"^data:image/(?:png|jpeg|webp|gif);base64,[A-Za-z0-9+/=]+$", url):
                    parts.append({"type": "image_url", "image_url": {"url": url}})
        if not drop_message and parts:
            clean.append({"role": role, "content": parts})
    return clean

def _model_messages_for_policy(messages: list) -> list:
    """Project Chat history before provider I/O and enforce the session vision restriction."""
    if _REQUEST_MODE.get() == "Chat":
        messages = _chat_mode_messages(messages)
    if not _component_disabled("vision"):
        return messages
    clean = []
    for message in messages:
        content = message.get("content") if isinstance(message, dict) else None
        if isinstance(content, list):
            filtered = [({"type": "text", "text": "[изображение не передано: vision отключён политикой]"}
                         if isinstance(part, dict) and part.get("type") == "image_url" else part)
                        for part in content]
            clean.append({**message, "content": filtered})
        else:
            clean.append(message)
    return clean

def _blender_mode_available() -> bool:
    """CLI Blender mode stays unchanged; B1 enables the same core tool only in its Web Agent mode."""
    return bool(BLENDER_MODE or (WEB_MODE and os.environ.get('AI_DESKTOP_B1') == '1'))

def _tool_unavailable_reason(name: str) -> str | None:
    """The shared execution/schema gate; restrictions never grant permissions."""
    tool = TOOL_REGISTRY.get(name)
    if tool is None:
        return "unknown_tool"
    if DESKTOP_COMPONENT_DISABLED is not None:
        try:
            if DESKTOP_COMPONENT_DISABLED(tool.component) is True:
                return "disabled_globally"
        except Exception:
            return "disabled_globally"
    project_id = _SESSION_PROJECT.get()
    if project_id is not None and tool.component in project_policy.read_policy(project_data_root(), project_id):
        return "disabled_for_project"
    if tool.component in _SESSION_DISABLED.get():
        return "disabled_for_session"
    if _REQUEST_MODE.get() == "Chat":
        return "disabled_in_mode"
    if name == "read_image" and not is_vision_enabled():
        return "vision_not_configured"
    if name == "blender":
        if not _blender_mode_available():
            return "disabled_in_mode"
        if not _blender_component_present():
            return "not_installed"
    return None

def _tool_available(name: str) -> bool:
    return _tool_unavailable_reason(name) is None

def capability_report() -> list[dict]:
    """Static metadata and current gate; not an action-level authorization."""
    result = []
    for tool in TOOL_REGISTRY.values():
        reason = _tool_unavailable_reason(tool.id)
        result.append({"id": tool.id, "component": tool.component,
                       "available": reason is None, "unavailable_reason": reason,
                       "schema": copy.deepcopy(tool.schema), "permission": tool.permission,
                       "skills": list(tool.skills), "instructions": tool.instructions})
    return result

def _tools_schema_for_mode() -> list:
    """Model schemas derive from the same availability gate as dispatch."""
    return [tool.schema for tool in TOOL_REGISTRY.values() if _tool_available(tool.id)]

def _tool_calls_to_text(tool_calls) -> str:
    """Превращает родные tool_calls сервера в наш канонический вид."""
    for tc in tool_calls or []:
        fn = tc.get("function") or {}
        name = fn.get("name") or tc.get("name") or ""
        if name not in TOOL_ARG_KEYS:
            continue
        raw = fn.get("arguments") or tc.get("arguments") or "{}"
        try:
            args = json.loads(raw) if isinstance(raw, str) else dict(raw)
        except (ValueError, TypeError):
            continue
        if not isinstance(args, dict):
            continue
        if isinstance(args.get("args"), dict):
            args = args["args"]
        key = TOOL_ARG_KEYS[name]
        value = args.get(key)
        if not isinstance(value, str) or not value.strip():
            continue
        call = {"name": name, "args": {k: str(v) for k, v in args.items() if isinstance(v, (str, int, float))}}
        call["args"][key] = value
        return "<tool>" + json.dumps(call, ensure_ascii=False) + "</tool>"
    return ""

