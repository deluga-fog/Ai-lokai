"""Selective installer support for the shipped built-in tool packages only.

This helper is called by the batch installer after it unpacks the repository
archive into a private temporary directory. It never downloads or installs
third-party Python packages.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import stat
import uuid
from pathlib import Path


_TOOL_ID_RE = re.compile(r"[a-z][a-z0-9_-]{0,63}\Z")
_TOOL_ROOT = "tools"
_MARKER = ".enabled_tools.json"
_SKIP_ROOT_FILES = {
    "0_INSTALL_ALL.bat", "agent_context.bat", "blender_path.txt",
    ".workspace_in_install_dir", "installer_tools.py",
}
_SKIP_ROOT_DIRS = {"src", "models", "python", ".git", "__pycache__", ".venv", "venv"}
_SKIP_NAMES = {"MY_NOTES.md"}


def _is_link_or_reparse(path: Path) -> bool:
    try:
        st = path.lstat()
        return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & 0x400)
    except OSError:
        return False


def _plain_directory(path: Path) -> bool:
    try:
        return stat.S_ISDIR(path.lstat().st_mode) and not _is_link_or_reparse(path)
    except OSError:
        return False


def _plain_file(path: Path, base: Path) -> bool:
    try:
        mode = path.lstat().st_mode
        resolved_base = base.resolve(strict=True)
        resolved = path.resolve(strict=True)
        return (stat.S_ISREG(mode) and not _is_link_or_reparse(path)
                and resolved_base in resolved.parents)
    except (OSError, RuntimeError):
        return False


def _read_package_manifest(folder: Path, source_root: Path) -> dict:
    tool_id = folder.name
    if not _TOOL_ID_RE.fullmatch(tool_id) or not _plain_directory(folder):
        raise ValueError(f"invalid built-in tool directory: {tool_id}")
    tools_root = source_root / _TOOL_ROOT
    if folder.resolve(strict=True).parent != tools_root.resolve(strict=True):
        raise ValueError(f"tool directory is outside the program bundle: {tool_id}")
    manifest_path = folder / "manifest.json"
    if not _plain_file(manifest_path, folder) or manifest_path.stat().st_size > 128 * 1024:
        raise ValueError(f"invalid or missing manifest: {tool_id}")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"invalid manifest: {tool_id}") from exc
    if (not isinstance(manifest, dict) or manifest.get("manifest_version") != 1
            or manifest.get("id") != tool_id):
        raise ValueError(f"manifest identity mismatch: {tool_id}")
    deps = manifest.get("dependencies", {})
    if (not isinstance(deps, dict) or set(deps) != {"python", "program_files"}
            or deps.get("python") != [] or not isinstance(deps.get("program_files"), list)):
        raise ValueError(f"unsupported dependencies in built-in package: {tool_id}")
    for rel in deps["program_files"]:
        if not isinstance(rel, str) or not rel or "\\" in rel or ":" in rel or Path(rel).is_absolute():
            raise ValueError(f"invalid program dependency in: {tool_id}")
        parts = Path(rel).parts
        if any(part in {"", ".", ".."} for part in parts):
            raise ValueError(f"invalid program dependency in: {tool_id}")
        if not _plain_file(source_root.joinpath(*parts), source_root):
            raise ValueError(f"missing program dependency in: {tool_id}")
    return manifest


def discover_builtin_tools(source_root: Path) -> dict[str, dict]:
    """Return valid package manifests found in the protected source bundle."""
    source_root = Path(source_root).resolve(strict=True)
    tools_root = source_root / _TOOL_ROOT
    if not _plain_directory(tools_root):
        return {}
    found = {}
    for folder in sorted(tools_root.iterdir(), key=lambda item: item.name):
        if folder.name.startswith("."):
            continue
        try:
            manifest = _read_package_manifest(folder, source_root)
        except (OSError, RuntimeError, ValueError):
            continue
        found[folder.name] = manifest
    return found


def parse_tool_selection(selection: str | None, available: set[str]) -> set[str]:
    """Parse 'all', 'none', or a comma-separated set of built-in tool IDs."""
    raw = (selection or "all").strip()
    if len(raw) > 2048:
        raise ValueError("tool selection is too long")
    normalized = raw.lower()
    if not raw or normalized == "all":
        return set(available)
    if normalized == "none":
        return set()
    requested = {item.strip() for item in raw.split(",") if item.strip()}
    if not requested:
        raise ValueError("choose 'all', 'none', or comma-separated tool IDs")
    invalid = requested - available
    if invalid:
        raise ValueError("unknown built-in tools: " + ", ".join(sorted(invalid)))
    return requested


def _copy_plain_package(source: Path, destination: Path) -> None:
    if not _plain_directory(source):
        raise ValueError(f"unsafe package source: {source.name}")
    destination.mkdir(parents=True, exist_ok=True)
    for current, dirs, files in os.walk(source, followlinks=False):
        current_path = Path(current)
        rel_dir = current_path.relative_to(source)
        dirs[:] = [name for name in dirs if name not in {"tests", "__pycache__", ".pytest_cache"}]
        if any(_is_link_or_reparse(current_path / name) for name in dirs):
            raise ValueError(f"link or reparse point in built-in package: {source.name}")
        target_dir = destination / rel_dir
        target_dir.mkdir(parents=True, exist_ok=True)
        for name in files:
            src = current_path / name
            if name in _SKIP_NAMES or name.endswith(".pyc"):
                continue
            if not _plain_file(src, source):
                raise ValueError(f"unsafe file in built-in package: {source.name}/{src.relative_to(source)}")
            shutil.copy2(src, target_dir / name)


def install_program_tree(source_root: Path, destination_root: Path, selection: str | None = "all") -> set[str]:
    """Copy core files plus only the selected built-ins and their declared files."""
    source_root = Path(source_root).resolve(strict=True)
    destination_root = Path(destination_root).resolve()
    manifests = discover_builtin_tools(source_root)
    selected = parse_tool_selection(selection, set(manifests))
    source_tools = source_root / _TOOL_ROOT
    dest_tools = destination_root / _TOOL_ROOT

    if dest_tools.exists() or dest_tools.is_symlink():
        if not _plain_directory(dest_tools):
            raise ValueError("destination tools directory is not a plain program directory")
        marker_path = dest_tools / _MARKER
        if marker_path.exists() or marker_path.is_symlink():
            if not _plain_file(marker_path, dest_tools):
                raise ValueError("enabled-tools marker is not a plain file")
        # Reinstall only packages whose IDs were present in the downloaded bundle.
        # Unknown directories are preserved but disabled by the generated marker.
        for tool_id in manifests:
            old = dest_tools / tool_id
            if old.exists() or old.is_symlink():
                if not _plain_directory(old):
                    raise ValueError(f"existing built-in tool path is not a plain directory: {tool_id}")
                shutil.rmtree(old)
    dest_tools.mkdir(parents=True, exist_ok=True)

    declared_files = {
        dependency
        for manifest in manifests.values()
        for dependency in manifest.get("dependencies", {}).get("program_files", [])
    }
    selected_files = {
        dependency
        for tool_id in selected
        for dependency in manifests[tool_id].get("dependencies", {}).get("program_files", [])
    }
    optional_files = declared_files - selected_files
    for dependency in sorted(optional_files):
        destination_file = destination_root.joinpath(*Path(dependency).parts)
        if destination_file.exists() or destination_file.is_symlink():
            if not _plain_file(destination_file, destination_root):
                raise ValueError(f"existing optional dependency path is unsafe: {dependency}")
            destination_file.unlink()

    for current, dirs, files in os.walk(source_root, followlinks=False):
        current_path = Path(current)
        relative_dir = current_path.relative_to(source_root)
        if relative_dir == Path("."):
            dirs[:] = [name for name in dirs if name not in _SKIP_ROOT_DIRS and name != _TOOL_ROOT]
        else:
            dirs[:] = [name for name in dirs if name not in {"__pycache__", ".pytest_cache"}]
        if any((current_path / name).is_symlink() for name in dirs):
            dirs[:] = [name for name in dirs if not (current_path / name).is_symlink()]
        target_dir = destination_root / relative_dir
        target_dir.mkdir(parents=True, exist_ok=True)
        for name in files:
            if name in _SKIP_NAMES or name.endswith(".pyc"):
                continue
            rel_file = (relative_dir / name).as_posix()
            if relative_dir == Path(".") and name in _SKIP_ROOT_FILES:
                continue
            if rel_file in optional_files:
                continue
            source_file = current_path / name
            if not _plain_file(source_file, source_root):
                continue
            shutil.copy2(source_file, target_dir / name)

    for tool_id in sorted(selected):
        _copy_plain_package(source_tools / tool_id, dest_tools / tool_id)

    marker = {"version": 1, "enabled_tools": sorted(selected)}
    marker_path = dest_tools / _MARKER
    if marker_path.exists() or marker_path.is_symlink():
        if not _plain_file(marker_path, dest_tools):
            raise ValueError("enabled-tools marker is not a plain file")
    temporary = dest_tools / ("." + _MARKER + "." + uuid.uuid4().hex + ".tmp")
    try:
        with temporary.open("x", encoding="utf-8") as stream:
            json.dump(marker, stream, ensure_ascii=False, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, marker_path)
    finally:
        temporary.unlink(missing_ok=True)
    print("Selected built-in tools: " + (", ".join(sorted(selected)) if selected else "none"))
    print("External Python package dependencies: none; no package manager was run.")
    return selected
