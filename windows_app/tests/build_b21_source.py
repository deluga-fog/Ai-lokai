"""Build a temporary source-only archive for an isolated Windows build."""
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[2]
FILES = ('docs/guides/B21_BUILD_RU.md', 'docs/reports/B2_1_STATUS_RU.md', 'desktop_exe.py', 'desktop_data.py', 'desktop_telemetry.py',
         'windows_gpu_counters.py', 'b2_launch.py', 'agent.py', 'web_app.py',
         'desktop_modules.py', 'arena_ledger.py',
         'windows_app/tests/verify_fix4_011.py',
         'workspace_ops.py', 'workspace_metrics.py', 'arena_security.py', 'project_policy.py',
         'runtime_paths.py', 'pick_model.py', 'blender_tools.py',
         'blender_render.py', 'blender_inspect.py', 'LICENSE')
# PyInstaller scans imports inside functions, but keep these runtime-selected
# modules explicit so a future refactor cannot silently drop them from the EXE.
PYINSTALLER_HIDDEN_IMPORTS = (
    'windows_app.backend.adapter', 'windows_app.backend.model_lifecycle',
    'windows_app.backend.blender_lifecycle', 'windows_app.backend.optional_dictionary',
    'windows_app.backend.arena_provider', 'windows_app.backend.credential_store',
    'desktop_modules', 'arena_ledger', 'agent_modules.loader',
    'pick_model', 'runtime_paths', 'desktop_telemetry',
    'windows_gpu_counters', 'psutil', 'pynvml',
)
# The Blender integration scripts ship with Desktop; the application itself is external.
OPTIONAL_EXTERNALS = ('Blender application (select an installed blender.exe)', 'KoboldCpp.exe', 'GGUF models')
DIRECTORIES = ('windows_app/backend', 'windows_app/frontend',
               'windows_app/vendor-licenses', 'windows_app/build', 'agent_modules', 'prompts', 'tools')


def build_archive(destination: Path) -> tuple[Path, tuple[str, ...]]:
    """Create the exact source payload consumed by the isolated B2.1 build."""
    destination = Path(destination).resolve()
    files = set(FILES)
    for directory in DIRECTORIES:
        for path in (ROOT / directory).rglob('*'):
            if (path.is_file() and not path.is_symlink() and '__pycache__' not in path.parts
                    and path.suffix != '.pyc'):
                files.add(path.relative_to(ROOT).as_posix())
    missing = sorted(name for name in files if not (ROOT / name).is_file())
    if missing:
        raise FileNotFoundError('Missing B2.1 source inputs: ' + ', '.join(missing))
    destination.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(destination, 'w', ZIP_DEFLATED, compresslevel=9) as archive:
        for name in sorted(files):
            archive.write(ROOT / name, name)
    return destination, tuple(sorted(files))


def main():
    destination, files = build_archive(ROOT / 'artifacts' / 'archives' / 'B21_BUILD_SOURCE.zip')
    print(f'{destination}: {len(files)} files')


if __name__ == '__main__':
    main()
