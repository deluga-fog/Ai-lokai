"""Load a trusted agent section into the legacy facade's shared namespace."""
from __future__ import annotations

from pathlib import Path


_ALLOWED_SECTIONS = frozenset({
    "terminal_ui",
    "prompts",
    "tool_calls",
    "tools_registry",
    "model_client",
    "web_tools",
    "permissions",
    "command_execution",
    "tools",
    "agent_loop",
})


def load_agent_section(namespace: dict, section: str) -> None:
    """Execute one repository-owned source section in ``agent``'s globals.

    This intentionally keeps functions' ``__globals__`` identical to the public
    ``agent`` module dictionary. Existing imports and test patches such as
    ``mock.patch.object(agent, '_run_live', ...)`` therefore remain authoritative.
    Sections are allowlisted and resolved relative to this package, never from a
    workspace or a user-controlled path.
    """
    if section not in _ALLOWED_SECTIONS:
        raise ValueError(f"unknown agent source section: {section!r}")
    root = Path(__file__).resolve().parent
    source_path = root / f"{section}.py"
    if source_path.is_symlink() or source_path.resolve().parent != root:
        raise RuntimeError(f"unsafe agent source section: {section}")
    source = source_path.read_text(encoding="utf-8")
    code = compile(source, str(source_path), "exec", dont_inherit=True)
    exec(code, namespace, namespace)
