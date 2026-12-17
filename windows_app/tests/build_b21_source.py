"""Build a temporary source-only archive for an isolated Windows build."""
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[2]
FILES = ('B21_BUILD_RU.md', 'B2_1_STATUS_RU.md', 'desktop_exe.py', 'desktop_data.py', 'desktop_telemetry.py',
         'windows_gpu_counters.py', 'b2_launch.py', 'agent.py', 'web_app.py', 'web_ui.html',
         'workspace_ops.py', 'workspace_metrics.py', 'arena_security.py', 'project_policy.py',
         'runtime_paths.py', 'LICENSE')
DIRECTORIES = ('web', 'windows_app/backend', 'windows_app/frontend',
               'windows_app/vendor-licenses', 'windows_app/build')


def main():
    files = set(FILES)
    for directory in DIRECTORIES:
        for path in (ROOT / directory).rglob('*'):
            if path.is_file() and not path.is_symlink() and '__pycache__' not in path.parts and path.suffix != '.pyc':
                files.add(path.relative_to(ROOT).as_posix())
    destination = ROOT / 'B21_BUILD_SOURCE.zip'
    with ZipFile(destination, 'w', ZIP_DEFLATED, compresslevel=9) as archive:
        for name in sorted(files):
            archive.write(ROOT / name, name)
    print(f'{destination}: {len(files)} files')


if __name__ == '__main__': main()
