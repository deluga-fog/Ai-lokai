"""Create the temporary B2 source archive, without user data or dependencies."""
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[2]
FILES = (
    'B2_START.bat', 'docs/guides/B2_README_RU.md', 'b2_launch.py', 'agent.py', 'web_app.py',
    'workspace_ops.py', 'workspace_metrics.py', 'arena_security.py',
    'desktop_modules.py', 'arena_ledger.py', 'project_policy.py', 'runtime_paths.py',
    'pick_model.py', 'LICENSE',
)
DIRECTORIES = ('windows_app/backend', 'windows_app/frontend', 'windows_app/vendor-licenses', 'agent_modules', 'prompts', 'tools')


def build_archive(destination: Path) -> tuple[Path, tuple[str, ...]]:
    """Build the exact B2 preview payload at a caller-selected temporary path."""
    destination = Path(destination).resolve()
    files = set(FILES)
    for directory in DIRECTORIES:
        for path in (ROOT / directory).rglob('*'):
            if path.is_file() and not path.is_symlink() and '__pycache__' not in path.parts and path.suffix != '.pyc':
                files.add(path.relative_to(ROOT).as_posix())
    missing = sorted(name for name in files if not (ROOT / name).is_file())
    if missing:
        raise FileNotFoundError('Missing B2 source inputs: ' + ', '.join(missing))
    destination.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(destination, 'w', ZIP_DEFLATED, compresslevel=9) as archive:
        for name in sorted(files):
            archive.write(ROOT / name, name)
    return destination, tuple(sorted(files))


def main():
    destination, files = build_archive(ROOT / 'artifacts' / 'archives' / 'B2_DESKTOP_TEST.zip')
    print(f'{destination}: {len(files)} files')


if __name__ == '__main__':
    main()
