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

TOOL_ARG_KEYS = {"web_search": "query", "web_fetch": "url", "run_command": "command",
                 "run_tests": "path", "read_image": "path",
                 "write_file": "path", "download_file": "url", "blender": "action"}

FUNC_CALL_RE = re.compile(r"^\s*(web_search|web_fetch|run_command|run_tests|read_image|write_file|download_file|blender)\s*\((.*)\)\s*$", re.DOTALL)

FUNC_START_RE = re.compile(r"(web_search|web_fetch|run_command|run_tests|read_image|write_file|download_file|blender)\s*\(")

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

def _parse_function_call(text: str):
    """Парсит функциональный стиль, включая структурированные file tools."""
    m = FUNC_CALL_RE.match(text)
    if not m:
        return None
    name, inner = m.group(1), m.group(2).strip()
    if inner.startswith("{"):
        return _args_from_json(name, inner)
    parsed = None
    try:
        parsed = ast.parse(f"_f({inner})", mode="eval").body
    except SyntaxError:
        pass
    if name in ("write_file", "download_file", "blender"):
        if not isinstance(parsed, ast.Call):
            raise ValueError(f"не смог разобрать аргументы вызова {name}(...)")
        fields = (("path", "content", "mode") if name == "write_file" else
                  ("action", "blend", "code", "level", "views", "version") if name == "blender" else ("url", "path"))
        if len(parsed.args) > len(fields):
            raise ValueError("слишком много аргументов")
        obj = {}
        for field, node in zip(fields, parsed.args):
            if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
                raise ValueError("аргументы файла должны быть буквальными строками")
            obj[field] = node.value
        for keyword in parsed.keywords:
            if (keyword.arg not in fields or keyword.arg in obj or
                    not isinstance(keyword.value, ast.Constant) or
                    not isinstance(keyword.value.value, str)):
                raise ValueError("неверный аргумент файла")
            obj[keyword.arg] = keyword.value.value
        return _args_from_mapping(name, obj)

    value = None
    if parsed is not None:
        if name == "read_image":
            value = next((kw.value.value for kw in parsed.keywords
                          if kw.arg == "path" and isinstance(kw.value, ast.Constant)
                          and isinstance(kw.value.value, str)), None)
        if value is None and parsed.args and isinstance(parsed.args[0], ast.Constant):
            value = parsed.args[0].value
        elif value is None and parsed.keywords and isinstance(parsed.keywords[0].value, ast.Constant):
            value = parsed.keywords[0].value.value
    if value is None:
        m2 = re.match(r"^(?:[A-Za-z_]\w*\s*=\s*)?([\"'])(.*)\1$", inner, re.DOTALL)
        if m2:
            value = m2.group(2)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"не смог разобрать аргумент вызова {name}(...)")
    args = {TOOL_ARG_KEYS[name]: value}
    if name == "read_image" and parsed is not None:
        question = next((arg.value for arg in parsed.args[1:]
                         if isinstance(arg, ast.Constant) and isinstance(arg.value, str)), "")
        question = next((kw.value.value for kw in parsed.keywords
                         if kw.arg == "question" and isinstance(kw.value, ast.Constant)
                         and isinstance(kw.value.value, str)), question)
        if question:
            args["question"] = question[:2000]
    return {"name": name, "args": args}

NAME_JSON_RE = re.compile(
    r"^\s*(web_search|web_fetch|run_command|run_tests|read_image|write_file|download_file|blender)\s*[:=]?\s*(\{.*\})\s*$", re.DOTALL)

NAME_JSON_START_RE = re.compile(r"^\s*(web_search|web_fetch|run_command|run_tests|read_image|write_file|download_file|blender)\s*[:=]?\s*\{")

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
    key = TOOL_ARG_KEYS[name]
    value = obj.get(key)
    if value is None and len(obj) == 1 and name not in ("write_file", "download_file"):
        value = next(iter(obj.values()))
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"в вызове {name} нет поля {key}")
    if name == "blender":
        return {"name": name, "args": {k: v for k, v in obj.items() if k in ("action", "blend", "code", "level", "views", "version") and isinstance(v, str)}}
    if name == "write_file":
        content = obj.get("content")
        if not isinstance(content, str):
            raise ValueError("в write_file нет текстового поля content")
        args = {"path": value, "content": content}
        if "mode" in obj:
            if not isinstance(obj["mode"], str):
                raise ValueError("режим write_file должен быть строкой")
            args["mode"] = obj["mode"]
        return {"name": name, "args": args}
    if name == "download_file":
        path = obj.get("path")
        if not isinstance(path, str) or not path.strip():
            raise ValueError("в download_file нет поля path")
        return {"name": name, "args": {"url": value, "path": path}}
    args = {key: value}
    if name == "read_image" and isinstance(obj.get("question"), str):
        args["question"] = obj["question"][:2000]
    return {"name": name, "args": args}

def _parse_name_json(text: str):
    """Диалект вида: run_command {"command": "ls -la"}  (имя + JSON без скобок)."""
    m = NAME_JSON_RE.match(text)
    if not m:
        return None
    return _args_from_json(m.group(1), m.group(2))

def _parse_native_tool_call(text: str):
    """Диалект Qwen: <tool_call><function=run_command><parameter=command>ls</parameter></function></tool_call>."""
    m = NATIVE_FUNC_RE.search(text)
    if not m or m.group(1) not in TOOL_ARG_KEYS:
        return None
    name = m.group(1)
    key = TOOL_ARG_KEYS[name]
    params = {k: (v if name == "write_file" and k == "content" else v.strip())
              for k, v in NATIVE_PARAM_RE.findall(m.group(2))}
    if key not in params and params and name not in ("write_file", "download_file"):
        params = {key: next(iter(params.values()))}
    if not params.get(key):
        raise ValueError(f"в вызове {name} нет параметра {key}")
    if name in ("write_file", "download_file", "blender"):
        return _args_from_mapping(name, params)
    args = {key: params[key]}
    if name == "read_image" and params.get("question"):
        args["question"] = params["question"][:2000]
    return {"name": name, "args": args}

def _web_command_as_tool(command: str):
    """Модель иногда пишет web_search как команду оболочки: run_command {"command": "web_search -q \"...\""}.
    Переносим такой вызов в настоящий инструмент, иначе оболочка скажет 'not found'."""
    m = re.match(r"^(web_search|web_fetch)\b\s*(.*)$", command.strip(), re.DOTALL)
    if not m:
        return None
    name, rest = m.group(1), m.group(2).strip()
    if name == "web_fetch":
        um = re.search(r"https?://\S+", rest)
        return (name, {"url": um.group(0).strip("\"'")}) if um else None
    rest = re.sub(r"(^|\s)--?[A-Za-z][\w-]*(\s+|=)?", " ", rest)  # флаги вида -q, --query
    query = rest.strip().strip("\"'«»").strip()
    return (name, {"query": query}) if query else None

def parse_tool_call(reply: str):
    call = _parse_tool_call_raw(reply)
    if call and call.get("name") == "run_command":
        redirected = _web_command_as_tool(str((call.get("args") or {}).get("command", "")))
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

    if FUNC_START_RE.match(text):
        call = _parse_function_call(text)
        if call is not None:
            return call
        raise ValueError("вызов инструмента в виде функции обрезан или сломан")
    call = _parse_name_json(text)
    if call is not None:
        return call
    if NAME_JSON_START_RE.match(text):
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

