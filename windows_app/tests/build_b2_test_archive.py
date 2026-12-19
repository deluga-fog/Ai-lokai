"""Create the temporary B2 source archive, without user data or dependencies."""
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[2]
FILES = (
    'B2_START.bat', 'B2_README_RU.md', 'b2_launch.py', 'agent.py', 'web_app.py',
    'web_ui.html', 'workspace_ops.py', 'workspace_metrics.py', 'arena_security.py',
    'desktop_modules.py', 'arena_ledger.py', 'project_policy.py', 'runtime_paths.py',
    'pick_model.py', 'launcher_common.py', 'LICENSE',
)
DIRECTORIES = ('web', 'windows_app/backend', 'windows_app/frontend', 'windows_app/vendor-licenses')


def main():
    files = set(FILES)
    for directory in DIRECTORIES:
        for path in (ROOT / directory).rglob('*'):
            if path.is_file() and '__pycache__' not in path.parts and path.suffix != '.pyc':
                files.add(path.relative_to(ROOT).as_posix())
    destination = ROOT / 'B2_DESKTOP_TEST.zip'
    with ZipFile(destination, 'w', ZIP_DEFLATED, compresslevel=9) as archive:
        for name in sorted(files):
            archive.write(ROOT / name, name)
    print(f'{destination}: {len(files)} files')


if __name__ == '__main__':
    main()
