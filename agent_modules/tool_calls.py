# Source section executed in agent.__dict__ by agent_modules.loader.
from __future__ import annotations

def _balance_json(candidate: str) -> str:
    """Дописывает недостающие закрывающие скобки/кавычку в конце JSON."""
    stack, in_str, esc = [], False, False
    for ch in candidate:
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
        else:
            if ch == '"':
                in_str = True
            elif ch in "{[":
                stack.append("}" if ch == "{" else "]")
            elif ch in "}]" and stack and stack[-1] == ch:
                stack.pop()
    if in_str:
        candidate += '"'
    while stack:
        candidate += stack.pop()
    return candidate

def _parse_json_object(snippet: str):
    """Терпимый разбор JSON-объекта с начала snippet: лишние } в конце,
    висячие запятые, недостающие скобки, переносы внутри строк."""
    no_trailing = re.sub(r",\s*([}\]])", r"\1", snippet)
    decoder = json.JSONDecoder(strict=False)
    last_error = None
    for attempt in (snippet, no_trailing, _balance_json(no_trailing)):
        try:
            obj, _ = decoder.raw_decode(attempt.lstrip())
            if isinstance(obj, dict):
                return obj
            raise ValueError("вызов инструмента не является объектом")
        except Exception as e:  # noqa: BLE001
            last_error = e
    raise ValueError(str(last_error))

# Filled from protected built-in manifests later in agent.py's startup sequence.
TOOL_ARG_KEYS = {}


def _known_tool_names() -> tuple[str, ...]:
    keys = globals().get("TOOL_ARG_KEYS", {})
    if not isinstance(keys, dict):
        return ()
    return tuple(sorted((name for name in keys if isinstance(name, str)), key=lambda name: (-len(name), name)))


def _tool_call_pattern(*, start_only=False, named_json=False):
    names = _known_tool_names()
    if not names:
        return None
    alternatives = "|".join(re.escape(name) for name in names)
    if named_json:
        pattern = r"^\s*(" + alternatives + r")\s*[:=]?\s*\{"
    elif start_only:
        pattern = r"(" + alternatives + r")\s*\("
    else:
        pattern = r"^\s*(" + alternatives + r")\s*\((.*)\)\s*$"
    return re.compile(pattern, re.DOTALL)

TOOL_CALLS_TEXT_RE = re.compile(r"\[TOOL_CALLS\]\s*([A-Za-z_]\w*)\s*(\{)", re.IGNORECASE)

NATIVE_FUNC_RE = re.compile(r"<function=([A-Za-z_]\w*)>(.*?)</function>", re.DOTALL)

NATIVE_PARAM_RE = re.compile(r"<parameter=([A-Za-z_]\w*)>(.*?)</parameter>", re.DOTALL)

def _strip_code_fences(text: str) -> str:
    t = text.strip()
    if t.startswith("```"):
        t = re.sub(r"^```[A-Za-z0-9_-]*\s*", "", t)
        t = re.sub(r"\s*```$", "", t)
    return t.strip()

_TOOL_MARKUP_RE = re.compile(
    r"</(?P<closing>tool_call|tool|function|parameter)>|"
    r"<(?P<plain>tool_call|tool)>|"
    r"<(?P<named>function|parameter)=[^>]*>",
    re.IGNORECASE,
)

def _tool_markup_problem(text: str):
    """Возвращает (позиция, причина), если XML-вызов инструмента не закрыт/повреждён."""
    text = str(text or "")
    has_opening = re.search(r"<(?:tool_call|tool)>|<(?:function|parameter)=[^>]*>", text, re.IGNORECASE)
    if not has_opening:
        # Одинокий завершающий токен встречается при восстановлении оборванного SmartCache-ответа.
        # Не трактуем упоминание </tool> внутри обычного предложения как вызов.
        closing = re.search(r"</(?:tool_call|tool|function|parameter)>", text, re.IGNORECASE)
        if closing and not text[:closing.start()].strip():
            name = closing.group(0)[2:-1].lower()
            return closing.start(), f"закрывающий тег </{name}> не соответствует открытому вызову"
        return None

    stack = []
    for match in _TOOL_MARKUP_RE.finditer(text):
        closing = match.group("closing")
        if closing:
            name = closing.lower()
            if not stack or stack[-1][0] != name:
                position = stack[0][1] if stack else match.start()
                return position, f"закрывающий тег </{name}> не соответствует открытому вызову"
            stack.pop()
            continue
        name = (match.group("plain") or match.group("named") or "").lower()
        stack.append((name, match.start(), match.group(0)))
    if stack:
        name, position, opening = stack[0]
        return position, f"открывающий тег {opening} не закрыт"
    return None

def _strip_incomplete_tool_markup(text: str) -> str:
    """Убирает незакрытый/осиротевший фрагмент вызова из оборванного ответа."""
    problem = _tool_markup_problem(text)
    return str(text or "")[:problem[0]].rstrip() if problem else str(text or "")

def _strip_tool_attempt(text: str) -> str:
    """Не сохраняет вызов инструмента, если генерация была прервана до его исполнения."""
    text = str(text or "")
    match = _TOOL_MARKUP_RE.search(text)
    return text[:match.start()].rstrip() if match else text.rstrip()

def _tool_schema(name: str) -> dict:
    registry = globals().get("TOOL_REGISTRY", {})
    capability = registry.get(name) if isinstance(registry, dict) else None
    if capability is None:
        raise ValueError(f"неизвестный инструмент: {name}")
    return capability.schema["function"]["parameters"]


def _parse_function_call(text: str):
    """Parse manifest-listed function syntax without a core-owned tool-name list."""
    pattern = _tool_call_pattern()
    match = pattern.match(text) if pattern else None
    if not match:
        return None
    name, inner = match.group(1), match.group(2).strip()
    if inner.startswith("{"):
        return _args_from_json(name, inner)
    try:
        parsed = ast.parse(f"_f({inner})", mode="eval").body
    except SyntaxError as exc:
        raise ValueError(f"не смог разобрать аргументы вызова {name}(...)") from exc
    if not isinstance(parsed, ast.Call):
        raise ValueError(f"не смог разобрать аргументы вызова {name}(...)")
    properties = _tool_schema(name).get("properties", {})
    fields = list(properties)
    if len(parsed.args) > len(fields):
        raise ValueError("слишком много аргументов")
    values = {}
    for field, node in zip(fields, parsed.args):
        if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
            raise ValueError("аргументы инструмента должны быть буквальными строками")
        values[field] = node.value
    for keyword in parsed.keywords:
        if (keyword.arg not in properties or keyword.arg in values
                or not isinstance(keyword.value, ast.Constant)
                or not isinstance(keyword.value.value, str)):
            raise ValueError("неверный аргумент инструмента")
        values[keyword.arg] = keyword.value.value
    return _args_from_mapping(name, values)


def _name_json_pattern(*, start_only=False):
    names = _known_tool_names()
    if not names:
        return None
    alternatives = "|".join(re.escape(name) for name in names)
    if start_only:
        suffix = r"\s*[:=]?\s*\{"
    else:
        suffix = r"\s*[:=]?\s*(\{.*\})\s*$"
    return re.compile(r"^\s*(" + alternatives + ")" + suffix, re.DOTALL)

def _args_from_json(name: str, blob: str) -> dict:
    """Достаёт поля инструмента из JSON-объекта или обёртки args/arguments."""
    obj = _parse_json_object(blob)
    if not isinstance(obj, dict):
        raise ValueError(f"аргументы {name} - не объект JSON")
    for wrapper in ("args", "arguments", "parameters"):
        inner = obj.get(wrapper)
        if isinstance(inner, dict):
            obj = inner
            break
    return _args_from_mapping(name, obj)

def _args_from_mapping(name: str, obj: dict) -> dict:
    if name not in TOOL_ARG_KEYS or not isinstance(obj, dict):
        raise ValueError(f"неизвестный инструмент или неверные аргументы: {name}")
    parameters = _tool_schema(name)
    properties = parameters.get("properties", {})
    required = parameters.get("required", [])
    key = TOOL_ARG_KEYS[name]
    supplied = dict(obj)
    if (key not in supplied and len(supplied) == 1 and len(required) == 1
            and key == required[0]):
        supplied = {key: next(iter(supplied.values()))}
    unknown = set(supplied) - set(properties)
    if unknown:
        raise ValueError(f"неизвестные параметры для {name}: {', '.join(sorted(map(str, unknown)))}")
    for field in required:
        if field not in supplied:
            raise ValueError(f"в вызове {name} нет обязательного поля {field}")

    normalized = {}
    for field, value in supplied.items():
        spec = properties[field]
        expected = spec.get("type", "string")
        valid = {
            "string": isinstance(value, str),
            "integer": isinstance(value, int) and not isinstance(value, bool),
            "number": isinstance(value, (int, float)) and not isinstance(value, bool),
            "boolean": isinstance(value, bool),
            "array": isinstance(value, list),
            "object": isinstance(value, dict),
        }.get(expected, False)
        if not valid:
            raise ValueError(f"параметр {field} инструмента {name} должен иметь тип {expected}")
        if "enum" in spec and value not in spec["enum"]:
            raise ValueError(f"параметр {field} инструмента {name} имеет недопустимое значение")
        if isinstance(value, str):
            maximum = spec.get("maxLength")
            if isinstance(maximum, int) and maximum >= 0:
                value = value[:maximum]
            if field == key and not value.strip():
                raise ValueError(f"в вызове {name} нет поля {key}")
        normalized[field] = value
    return {"name": name, "args": normalized}

def _parse_name_json(text: str):
    """Диалект вида: run_command {"command": "ls -la"}  (имя + JSON без скобок)."""
    pattern = _name_json_pattern()
    m = pattern.match(text) if pattern else None
    if not m:
        return None
    return _args_from_json(m.group(1), m.group(2))

def _parse_native_tool_call(text: str):
    """Parse a native function call only when its name comes from a manifest."""
    match = NATIVE_FUNC_RE.search(text)
    if not match or match.group(1) not in TOOL_ARG_KEYS:
        return None
    name = match.group(1)
    capability = TOOL_REGISTRY.get(name)
    preserve = set((capability.parser or {}).get("preserve_whitespace", ())) if capability else set()
    params = {key: (value if key in preserve else value.strip())
              for key, value in NATIVE_PARAM_RE.findall(match.group(2))}
    return _args_from_mapping(name, params)

def _web_command_as_tool(command: str):
    """Redirect a web-tool-shaped shell string only to an installed web package."""
    web_tools = [tool for tool in TOOL_REGISTRY.values() if tool.output_kind == "web"]
    names = sorted((tool.id for tool in web_tools), key=lambda value: (-len(value), value))
    if not names:
        return None
    pattern = re.compile(r"^(" + "|".join(re.escape(name) for name in names) + r")\b\s*(.*)$", re.DOTALL)
    match = pattern.match(command.strip())
    if not match:
        return None
    name, rest = match.group(1), match.group(2).strip()
    key = TOOL_ARG_KEYS.get(name)
    if key == "url":
        url = re.search(r"https?://\S+", rest)
        value = url.group(0).strip("\"'") if url else ""
    elif key:
        rest = re.sub(r"(^|\s)--?[A-Za-z][\w-]*(\s+|=)?", " ", rest)
        value = rest.strip().strip("\"'«»").strip()
    else:
        return None
    if not value:
        return None
    try:
        normalized = _args_from_mapping(name, {key: value})
    except (KeyError, ValueError):
        return None
    return name, normalized["args"]

def parse_tool_call(reply: str):
    call = _parse_tool_call_raw(reply)
    call_name = call.get("name") if isinstance(call, dict) else None
    capability = TOOL_REGISTRY.get(call_name) if isinstance(call_name, str) else None
    primary = TOOL_ARG_KEYS.get(capability.id) if capability else None
    if call and primary == "command":
        redirected = _web_command_as_tool(str((call.get("args") or {}).get(primary, "")))
        if redirected:
            return {"name": redirected[0], "args": redirected[1]}
    return call

def _parse_tool_call_raw(reply: str):
    """Достает вызов инструмента из ответа модели. Понимает несколько диалектов:
      1) <tool>{"name": ..., "args": {...}}</tool>  - основной, из системного промпта
      2) run_command("ls -la") / web_search(query="...")  - функциональный стиль
      3) голый JSON {"name": ..., "args": {...}} без тегов
      4) <tool_call><function=...><parameter=...> - нативный стиль Qwen
      5) run_command {"command": "..."} - имя и JSON без скобок (частый диалект 4B)
    Возвращает dict, None если вызова нет, ValueError если вызов похож, но сломан."""
    markup_problem = _tool_markup_problem(reply)
    if markup_problem:
        raise ValueError(markup_problem[1])

    tag = reply.find("<tool>")
    if tag >= 0:
        close = reply.find("</tool>", tag + len("<tool>"))
        start = reply.find("{", tag + len("<tool>"))
        if start < 0 or close < 0 or start >= close:
            raise ValueError("после <tool> не найден закрытый объект {...}</tool>")
        return _parse_json_object(reply[start:close])

    if "<tool_call>" in reply or "<function=" in reply:
        return _parse_native_tool_call(reply)

    text = _strip_code_fences(reply)

    # KoboldCpp can place a native call inside plain content as:
    # [TOOL_CALLS]web_search{"query": "..."}
    # Some models prepend a sentence; parse the marker wherever it appears.
    marker = TOOL_CALLS_TEXT_RE.search(text)
    if marker:
        name = marker.group(1).lower()
        if name not in TOOL_ARG_KEYS:
            raise ValueError(f"неизвестный инструмент в [TOOL_CALLS]: {name}")
        return _args_from_json(name, text[marker.start(2):])

    function_start = _tool_call_pattern(start_only=True)
    if function_start and function_start.match(text):
        call = _parse_function_call(text)
        if call is not None:
            return call
        raise ValueError("вызов инструмента в виде функции обрезан или сломан")
    call = _parse_name_json(text)
    if call is not None:
        return call
    name_json_start = _name_json_pattern(start_only=True)
    if name_json_start and name_json_start.match(text):
        raise ValueError("вызов вида run_command {...} обрезан: не хватает закрывающей }")
    if text.startswith("{"):
        try:
            obj = _parse_json_object(text)
        except ValueError:
            return None  # просто текст, похожий на JSON
        if isinstance(obj, dict) and obj.get("name"):
            return obj
    return None

def _looks_like_tool_call(text: str) -> bool:
    try:
        return parse_tool_call(text) is not None
    except ValueError:
        return True

THINK_RE = re.compile(r"<think>\s*(.*?)\s*</think>\s*", re.DOTALL | re.IGNORECASE)

def _message_text(value) -> str:
    """Приводит content/reasoning из ответа API к обычной строке."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        parts = []
        for item in value:
            if isinstance(item, dict):
                parts.append(str(item.get("text") or item.get("content") or ""))
            else:
                parts.append(str(item))
        return "".join(parts)
    return str(value)

def _split_reasoning(message: dict):
    """Отделяет текст reasoning-поля и <think>...</think> от обычного ответа."""
    content = _message_text(message.get("content"))
    reasoning = next((value for key in ("reasoning_content", "reasoning")
                      if isinstance((value := message.get(key)), str) and value), "")

    def _take_think(m):
        nonlocal reasoning
        chunk = m.group(1).strip()
        reasoning = f"{reasoning}\n{chunk}".strip() if reasoning else chunk
        return ""

    content = THINK_RE.sub(_take_think, content).strip()
    return content, reasoning.strip()

def _apply_desktop_generation(payload, *, explicit_limit=False):
    if not WEB_MODE or DESKTOP_GENERATION_OPTIONS is None:
        return
    options = DESKTOP_GENERATION_OPTIONS
    for key in ("temperature", "top_p", "top_k", "repetition_penalty"):
        value = options.get(key)
        if value is None:
            payload.pop(key, None)
        else:
            payload[key] = value
    if not explicit_limit:
        limit = options.get("max_tokens")
        if limit is None:
            payload.pop("max_tokens", None)
        else:
            payload["max_tokens"] = limit

