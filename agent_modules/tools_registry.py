# Source section executed in agent.__dict__ by agent_modules.loader.
from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import stat
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

NATIVE_TOOLS = os.environ.get("AI_NATIVE_TOOLS", "") not in ("0", "false", "no")
NATIVE_TOOLS_OK = True  # станет False, если сервер ответит ошибкой на tools

TOOL_PACKAGE_MANIFEST_VERSION = 1
TOOL_PROMPT_PROFILES = ("small", "medium", "api")
_TOOL_ID_RE = re.compile(r"[a-z][a-z0-9_-]{0,63}\Z")
_TOOL_REFERENCE_RE = re.compile(r"[a-z][a-z0-9_-]{0,63}/SKILL\.md\Z")
_CORE_TOOL_COMPONENTS = {
    "run_command": "coding",
    "write_file": "coding",
    "download_file": "web",
    "web_search": "web",
    "web_fetch": "web",
    "run_tests": "coding",
    "read_image": "vision",
    "blender": "blender",
}
BUILTIN_TOOLS_DIR = Path(__file__).resolve().parent / "tools"
_SCOPED_COMPONENTS = project_policy.COMPONENTS


@dataclass(frozen=True)
class ToolCapability:
    """Manifest-derived metadata plus a handler loaded from the protected app tree."""
    id: str
    component: str
    schema: dict
    handler: Callable
    permission: str
    skills: tuple[str, ...] = ()
    instructions: str = ""
    profile_prompts: dict[str, str] | None = None
    example: dict | None = None
    availability: dict | None = None
    output_kind: str = ""
    dependencies: dict | None = None
    parser: dict | None = None


def _path_is_link_or_reparse(path: Path) -> bool:
    try:
        st = path.lstat()
        return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & 0x400)
    except OSError:
        return False


def _safe_relative_path(value: object) -> tuple[str, ...]:
    if not isinstance(value, str) or not value or "\\" in value or ":" in value or "\x00" in value:
        raise ValueError("invalid relative path")
    path = Path(value)
    if path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
        raise ValueError("invalid relative path")
    return path.parts


def _contained_file(base: Path, relative: str, *, max_bytes: int) -> tuple[Path, bytes]:
    parts = _safe_relative_path(relative)
    path = base
    for part in parts:
        path = path / part
        try:
            mode = path.lstat().st_mode
        except OSError as exc:
            raise ValueError("required file is missing") from exc
        if _path_is_link_or_reparse(path):
            raise ValueError("symlinks and reparse points are not allowed in built-in tool packages")
    try:
        base_resolved = base.resolve(strict=True)
        resolved = path.resolve(strict=True)
        if base_resolved not in resolved.parents or not stat.S_ISREG(path.lstat().st_mode):
            raise ValueError("required path is not a regular child file")
        if path.stat().st_size > max_bytes:
            raise ValueError("built-in tool file exceeds size limit")
        data = path.read_bytes()
    except (OSError, RuntimeError) as exc:
        raise ValueError("required file is not available") from exc
    return path, data


def _validate_tool_schema(tool_id: str, schema: object) -> tuple[dict, str]:
    if not isinstance(schema, dict) or set(schema) != {"type", "function"} or schema.get("type") != "function":
        raise ValueError("invalid tool schema envelope")
    function = schema.get("function")
    if not isinstance(function, dict) or function.get("name") != tool_id:
        raise ValueError("tool schema ID mismatch")
    description = function.get("description")
    parameters = function.get("parameters")
    if not isinstance(description, str) or not description.strip() or len(description) > 10_000:
        raise ValueError("invalid tool description")
    if not isinstance(parameters, dict) or parameters.get("type") != "object":
        raise ValueError("invalid tool parameters schema")
    properties = parameters.get("properties")
    required = parameters.get("required", [])
    if (not isinstance(properties, dict) or not properties
            or not isinstance(required, list)
            or any(not isinstance(key, str) or key not in properties for key in required)
            or len(required) != len(set(required))):
        raise ValueError("invalid required tool arguments")
    if any(not isinstance(key, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key)
           or not isinstance(value, dict) for key, value in properties.items()):
        raise ValueError("invalid tool property")
    if any(value.get("type") not in {"string", "integer", "number", "boolean", "array", "object"}
           for value in properties.values()):
        raise ValueError("unsupported tool property type")
    # A detached JSON copy ensures handlers cannot mutate source metadata objects.
    normalized = json.loads(json.dumps(schema, ensure_ascii=False))
    primary = function.get("primary_argument") or (required[0] if required else next(iter(properties)))
    if not isinstance(primary, str) or primary not in properties:
        raise ValueError("invalid primary tool argument")
    return normalized, primary


def _load_tool_package(program_root: Path, folder: Path) -> ToolCapability:
    tool_id = folder.name
    if not _TOOL_ID_RE.fullmatch(tool_id):
        raise ValueError("invalid built-in tool ID")
    try:
        folder_mode = folder.lstat().st_mode
        if _path_is_link_or_reparse(folder) or not stat.S_ISDIR(folder_mode):
            raise ValueError("tool package is not a plain directory")
        resolved_root = (program_root / "tools").resolve(strict=True)
        resolved_folder = folder.resolve(strict=True)
        if resolved_folder.parent != resolved_root:
            raise ValueError("tool package escapes the protected program directory")
    except (OSError, RuntimeError) as exc:
        raise ValueError("tool package directory is unavailable") from exc

    manifest_path, raw = _contained_file(folder, "manifest.json", max_bytes=128 * 1024)
    try:
        manifest = json.loads(raw.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("tool manifest is not valid UTF-8 JSON") from exc
    if not isinstance(manifest, dict) or manifest.get("manifest_version") != TOOL_PACKAGE_MANIFEST_VERSION:
        raise ValueError("unsupported tool manifest version")
    if manifest.get("id") != tool_id:
        raise ValueError("tool manifest ID does not match its directory")
    component = manifest.get("component")
    if (not isinstance(component, str) or component not in _SCOPED_COMPONENTS
            or _CORE_TOOL_COMPONENTS.get(tool_id) != component):
        raise ValueError("tool component does not match the core-owned policy scope")
    permission = manifest.get("permission")
    if not isinstance(permission, str) or not permission.strip() or len(permission) > 1000:
        raise ValueError("invalid core permission description")

    schema, _primary = _validate_tool_schema(tool_id, manifest.get("schema"))
    if manifest.get("handler") != "handler.py" or manifest.get("entrypoint") != "handle":
        raise ValueError("built-in handler must use the fixed handler.py:handle entrypoint")
    handler_path, handler_source = _contained_file(folder, "handler.py", max_bytes=256 * 1024)
    try:
        compile(handler_source.decode("utf-8"), str(handler_path), "exec", dont_inherit=True)
    except (UnicodeError, SyntaxError) as exc:
        raise ValueError("built-in tool handler is not valid Python") from exc

    skills = manifest.get("skills", [])
    if (not isinstance(skills, list)
            or any(not isinstance(item, str) or not _TOOL_REFERENCE_RE.fullmatch(item) for item in skills)
            or len(skills) != len(set(skills))):
        raise ValueError("invalid tool skill references")

    availability = manifest.get("availability", {})
    if not isinstance(availability, dict) or set(availability) - {"requires_vision", "requires_blender_mode"}:
        raise ValueError("unsupported tool availability rule")
    if any(not isinstance(value, bool) for value in availability.values()):
        raise ValueError("invalid tool availability flag")

    parser_options = manifest.get("parser", {})
    preserve_whitespace = parser_options.get("preserve_whitespace", []) if isinstance(parser_options, dict) else None
    property_names = set(schema["function"]["parameters"]["properties"])
    if (not isinstance(parser_options, dict) or set(parser_options) - {"preserve_whitespace"}
            or not isinstance(preserve_whitespace, list)
            or any(not isinstance(name, str) or name not in property_names for name in preserve_whitespace)
            or len(preserve_whitespace) != len(set(preserve_whitespace))):
        raise ValueError("invalid parser options")

    output_kind = manifest.get("output_kind", "")
    if output_kind not in {"", "command", "file", "web", "image", "blender"}:
        raise ValueError("unsupported tool output kind")

    dependencies = manifest.get("dependencies", {"python": [], "program_files": []})
    if (not isinstance(dependencies, dict) or set(dependencies) != {"python", "program_files"}
            or dependencies.get("python") != []):
        # Built-in packages currently use only Python's standard library. Do not
        # turn arbitrary manifest strings into pip installs or network requests.
        raise ValueError("unsupported external Python dependency declaration")
    program_files = dependencies.get("program_files")
    if not isinstance(program_files, list) or len(program_files) != len(set(program_files)):
        raise ValueError("invalid program-file dependency list")
    for dependency in program_files:
        dependency_path, dependency_bytes = _contained_file(program_root, dependency, max_bytes=64 * 1024 * 1024)
        if dependency_path.suffix == ".py":
            try:
                compile(dependency_bytes.decode("utf-8"), str(dependency_path), "exec", dont_inherit=True)
            except (UnicodeError, SyntaxError) as exc:
                raise ValueError("built-in program dependency is not valid Python") from exc
    normalized_dependencies = {"python": [], "program_files": list(program_files)}

    prompts = manifest.get("prompts")
    if not isinstance(prompts, dict) or set(prompts) != set(TOOL_PROMPT_PROFILES):
        raise ValueError("tool must provide small, medium and api prompts")
    profile_prompts = {}
    for profile in TOOL_PROMPT_PROFILES:
        expected = f"prompts/{profile}.md"
        if prompts.get(profile) != expected:
            raise ValueError("tool prompt path must stay in its fixed profile directory")
        _path, prompt_bytes = _contained_file(folder, expected, max_bytes=32 * 1024)
        try:
            prompt = prompt_bytes.decode("utf-8")
        except UnicodeError as exc:
            raise ValueError("tool prompt is not UTF-8") from exc
        if not prompt.strip():
            raise ValueError("tool prompt is empty")
        profile_prompts[profile] = prompt.strip()

    example = manifest.get("prompt_example")
    if (not isinstance(example, dict) or not all(isinstance(k, str) and isinstance(v, str)
                                                  for k, v in example.items())):
        raise ValueError("tool prompt example must contain string values")
    required = schema["function"]["parameters"].get("required", [])
    if any(key not in example for key in required):
        raise ValueError("tool prompt example misses a required argument")
    try:
        json.dumps(example, ensure_ascii=False)
    except (TypeError, ValueError) as exc:
        raise ValueError("tool prompt example is not serializable") from exc

    module_digest = hashlib.sha256(str(handler_path.resolve()).encode("utf-8")).hexdigest()[:16]
    module_name = f"_ai_lokai_builtin_tool_{tool_id}_{module_digest}"
    spec = importlib.util.spec_from_file_location(module_name, handler_path)
    if spec is None or spec.loader is None:
        raise ValueError("built-in handler cannot be loaded")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    try:
        spec.loader.exec_module(module)
        handler = getattr(module, "handle", None)
        if not callable(handler):
            raise ValueError("built-in handler has no callable handle(context, args)")
    except BaseException:
        sys.modules.pop(module_name, None)
        raise

    return ToolCapability(
        id=tool_id, component=component, schema=schema, handler=handler,
        permission=permission, skills=tuple(skills), instructions=schema["function"]["description"],
        profile_prompts=profile_prompts, example=dict(example), availability=dict(availability),
        output_kind=output_kind, dependencies=normalized_dependencies,
        parser={"preserve_whitespace": list(preserve_whitespace)})


def _read_enabled_tool_ids(root: Path) -> tuple[set[str] | None, str | None]:
    marker = root / ".enabled_tools.json"
    try:
        mode = marker.lstat().st_mode
    except FileNotFoundError:
        return None, None  # source/dev checkout: use every valid built-in package
    except OSError:
        return set(), "cannot_read_enabled_tool_marker"
    if _path_is_link_or_reparse(marker) or not stat.S_ISREG(mode):
        return set(), "unsafe_enabled_tool_marker"
    try:
        raw = marker.read_bytes()
        if len(raw) > 16 * 1024:
            raise ValueError("enabled tool marker too large")
        value = json.loads(raw.decode("utf-8"))
        ids = value.get("enabled_tools") if isinstance(value, dict) and value.get("version") == 1 else None
        if (not isinstance(ids, list) or any(not isinstance(item, str) or not _TOOL_ID_RE.fullmatch(item) for item in ids)
                or len(ids) != len(set(ids))):
            raise ValueError("invalid enabled tool list")
        return set(ids), None
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError, TypeError):
        return set(), "invalid_enabled_tool_marker"


def _load_tool_registry_from(package_root: Path) -> tuple[dict[str, ToolCapability], dict[str, str]]:
    """Testable loader implementation for one fixed tools directory."""
    package_root = Path(package_root)
    registry: dict[str, ToolCapability] = {}
    errors: dict[str, str] = {}
    try:
        root_mode = package_root.lstat().st_mode
        if _path_is_link_or_reparse(package_root) or not stat.S_ISDIR(root_mode):
            return registry, {"tools": "unsafe_tool_root"}
        resolved_root = package_root.resolve(strict=True)
    except FileNotFoundError:
        return registry, errors
    except (OSError, RuntimeError):
        return registry, {"tools": "tool_root_unavailable"}

    enabled_ids, marker_error = _read_enabled_tool_ids(package_root)
    if marker_error:
        return registry, {"tools": marker_error}
    try:
        entries = sorted(package_root.iterdir(), key=lambda item: item.name)
    except OSError:
        return registry, {"tools": "tool_root_unreadable"}
    discovered = set()
    for folder in entries:
        if folder.name.startswith(".") or not _TOOL_ID_RE.fullmatch(folder.name):
            continue
        if enabled_ids is not None and folder.name not in enabled_ids:
            continue
        discovered.add(folder.name)
        try:
            capability = _load_tool_package(resolved_root.parent, folder)
            if capability.id in registry:
                raise ValueError("duplicate built-in tool ID")
            registry[capability.id] = capability
        except (Exception, SystemExit) as exc:  # noqa: BLE001 - one bad optional package must not stop startup
            errors[folder.name] = f"{type(exc).__name__}: {str(exc)[:180]}"
    if enabled_ids is not None:
        for missing in sorted(enabled_ids - discovered):
            errors[missing] = "package_missing"
    return registry, errors


def load_builtin_tool_registry() -> tuple[dict[str, ToolCapability], dict[str, str]]:
    """Load only from the fixed program-owned folder, never the current workspace."""
    return _load_tool_registry_from(BUILTIN_TOOLS_DIR)


TOOL_REGISTRY, TOOL_REGISTRY_LOAD_ERRORS = load_builtin_tool_registry()
TOOLS_SCHEMA = [item.schema for item in TOOL_REGISTRY.values()]
BLENDER_SCHEMA = TOOL_REGISTRY["blender"].schema if "blender" in TOOL_REGISTRY else None
TOOL_ARG_KEYS = {}
for _tool in TOOL_REGISTRY.values():
    _parameters = _tool.schema["function"]["parameters"]
    _required = _parameters.get("required", [])
    _properties = _parameters.get("properties", {})
    if _properties:
        TOOL_ARG_KEYS[_tool.id] = _required[0] if _required else next(iter(_properties))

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
    """Shared availability gate; package metadata can only narrow core controls."""
    tool = TOOL_REGISTRY.get(name)
    if tool is None:
        return "not_installed" if name in TOOL_REGISTRY_LOAD_ERRORS else "unknown_tool"
    core_services = globals().get("_CORE_TOOL_SERVICES", {})
    service_name = core_services.get(name) if isinstance(core_services, dict) else None
    if not isinstance(service_name, str) or not callable(globals().get(service_name)):
        return "core_service_missing"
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
    availability = tool.availability or {}
    if availability.get("requires_vision") and not is_vision_enabled():
        return "vision_not_configured"
    if availability.get("requires_blender_mode"):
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

