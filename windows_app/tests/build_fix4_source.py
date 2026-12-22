"""Build a distinct Fix4 Desktop source snapshot (not the B2.1 archive)."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[2]
MANIFEST_NAME = "FIX4_SOURCE_MANIFEST.json"
FILES = (
    "docs/reports/FIX4_BUILD_RU.md",
    "desktop_exe.py", "desktop_data.py", "desktop_telemetry.py", "windows_gpu_counters.py",
    "b2_launch.py", "agent.py", "web_app.py", "desktop_modules.py", "arena_ledger.py",
    "windows_app/tests/verify_fix4_011.py",
    "windows_app/tests/build_fix4_source.py",
    "workspace_ops.py", "workspace_metrics.py", "arena_security.py", "project_policy.py",
    "runtime_paths.py", "pick_model.py",
    "blender_tools.py", "blender_render.py", "blender_inspect.py", "LICENSE",
)
DIRECTORIES = (
    "windows_app/backend", "windows_app/frontend", "windows_app/vendor-licenses", "windows_app/build",
    "agent_modules", "prompts", "tools",
)
PYINSTALLER_HIDDEN_IMPORTS = (
    "windows_app.backend.adapter", "windows_app.backend.model_lifecycle",
    "windows_app.backend.blender_lifecycle", "windows_app.backend.optional_dictionary",
    "windows_app.backend.arena_provider", "windows_app.backend.credential_store",
    "desktop_modules", "arena_ledger", "agent_modules.loader", "pick_model", "runtime_paths",
    "desktop_telemetry", "windows_gpu_counters", "psutil", "pynvml",
)
EXCLUDED_SUFFIXES = {
    ".cer", ".crt", ".db", ".der", ".dll", ".exe", ".gguf", ".key", ".p12", ".p7b",
    ".pem", ".pfx", ".pyd", ".pyc", ".safetensors", ".shm", ".sqlite", ".sqlite3",
    ".wal", ".zip",
}
EXCLUDED_NAMES = {
    ".env", ".env.local", ".env.production", "arena_usage.sqlite", "credentials.json",
    "permissions.json", "secrets.json", "token.json",
}
EXCLUDED_PATH_PARTS = {".git", "__pycache__", "chats", "models", "node_modules", "user_data", "workspaces"}


def _is_excluded(path: Path) -> bool:
    name = path.name.lower()
    return (name in EXCLUDED_NAMES
            or name == ".env" or name.startswith(".env.")
            or path.suffix.lower() in EXCLUDED_SUFFIXES
            or any(part.lower() in EXCLUDED_PATH_PARTS for part in path.parts))


def _payload_files() -> tuple[str, ...]:
    files = set(FILES)
    for directory in DIRECTORIES:
        base = ROOT / directory
        if not base.is_dir() or base.is_symlink():
            raise FileNotFoundError(f"Missing or unsafe source directory: {directory}")
        for path in base.rglob("*"):
            if not path.is_file() or path.is_symlink() or _is_excluded(path):
                continue
            resolved = path.resolve(strict=True)
            if not resolved.is_relative_to(ROOT):
                raise ValueError(f"Source path escapes repository root: {path}")
            files.add(path.relative_to(ROOT).as_posix())
    missing = sorted(name for name in files if not (ROOT / name).is_file())
    if missing:
        raise FileNotFoundError("Missing Fix4 source inputs: " + ", ".join(missing))
    for name in files:
        path = ROOT / name
        if path.is_symlink() or _is_excluded(path):
            raise ValueError(f"Refusing unsafe or excluded source input: {name}")
        if not path.resolve(strict=True).is_relative_to(ROOT):
            raise ValueError(f"Source path escapes repository root: {name}")
    return tuple(sorted(files))


def _manifest(files: tuple[str, ...]) -> bytes:
    entries = []
    for name in files:
        data = (ROOT / name).read_bytes()
        entries.append({"path": name, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()})
    value = {
        "archive_kind": "Ai-lokai Desktop Fix4 source snapshot",
        "build_label": 4,
        "manifest_version": 1,
        "includes_current_working_tree": True,
        "files": entries,
    }
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")


def build_archive(destination: Path) -> tuple[Path, tuple[str, ...]]:
    """Write a source-only archive and an in-archive file-hash manifest."""
    destination = Path(destination).resolve()
    files = _payload_files()
    manifest = _manifest(files)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(destination, "w", ZIP_DEFLATED, compresslevel=9) as archive:
        for name in files:
            archive.write(ROOT / name, name)
        archive.writestr(MANIFEST_NAME, manifest, compress_type=ZIP_DEFLATED, compresslevel=9)
    checksum = hashlib.sha256(destination.read_bytes()).hexdigest()
    destination.with_name(destination.name + ".sha256").write_text(
        f"{checksum}  {destination.name}\n", encoding="ascii"
    )
    return destination, tuple(sorted((*files, MANIFEST_NAME)))


def main() -> None:
    destination, files = build_archive(ROOT / "artifacts" / "archives" / "FIX4_BUILD_SOURCE.zip")
    print(f"{destination}: {len(files)} files")


if __name__ == "__main__":
    main()
