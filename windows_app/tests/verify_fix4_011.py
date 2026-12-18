r"""Read-only Windows reproduction helper for Fix4 item 011.

Example (PowerShell):
    py -3.11 windows_app/tests/verify_fix4_011.py --models-dir 'D:\AI\models'

The script reads only directory metadata and at most the first 8 bytes of each
candidate GGUF. It does not copy, rename, delete, or write into model files.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pick_model  # noqa: E402
from windows_app.backend.adapter import BackendAdapter  # noqa: E402
from windows_app.backend.model_lifecycle import (  # noqa: E402
    LocalModelLifecycle,
    _open_plain_file,
    inspect_gguf_file,
)


class _CatalogOnlyManager:
    def __init__(self, lifecycle):
        self.local_model_lifecycle = lifecycle


def _stat_ids(info):
    return {'device': int(getattr(info, 'st_dev', 0) or 0),
            'file_id': int(getattr(info, 'st_ino', 0) or 0)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--models-dir', required=True, help='existing model directory; read-only')
    args = parser.parse_args()
    models_dir = Path(args.models_dir).expanduser()
    if not models_dir.is_absolute():
        parser.error('--models-dir must be an absolute path')

    entries = []
    zero_direntry_ids = []
    stat_fstat_mismatches = []
    try:
        with os.scandir(models_dir) as listing:
            for entry in listing:
                if not entry.name.casefold().endswith('.gguf'):
                    continue
                item = {'name': entry.name}
                try:
                    dir_info = entry.stat(follow_symlinks=False)
                    item['direntry_stat'] = _stat_ids(dir_info)
                    item['kind'] = ('reparse' if getattr(dir_info, 'st_file_attributes', 0) &
                                    getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0x400)
                                    else 'regular' if stat.S_ISREG(dir_info.st_mode) else 'other')
                    if not item['direntry_stat']['file_id']:
                        zero_direntry_ids.append(entry.name)
                    if item['kind'] == 'regular':
                        path = models_dir / entry.name
                        path_info = path.stat(follow_symlinks=False)
                        item['path_stat'] = _stat_ids(path_info)
                        with _open_plain_file(path) as stream:
                            descriptor_info = os.fstat(stream.fileno())
                            item['descriptor_fstat'] = _stat_ids(descriptor_info)
                            header = stream.read(8)
                        item['header'] = 'GGUF' if header[:4] == b'GGUF' else 'invalid'
                        if (item['path_stat']['file_id'] and item['descriptor_fstat']['file_id']
                                and item['path_stat'] != item['descriptor_fstat']):
                            stat_fstat_mismatches.append(entry.name)
                except OSError as exc:
                    item['diagnostic'] = {'type': type(exc).__name__,
                                          'errno': getattr(exc, 'errno', None),
                                          'winerror': getattr(exc, 'winerror', None)}
                entries.append(item)
    except OSError as exc:
        print(json.dumps({'ok': False, 'stage': 'scandir', 'error': type(exc).__name__,
                          'errno': getattr(exc, 'errno', None),
                          'winerror': getattr(exc, 'winerror', None)}, ensure_ascii=False, indent=2))
        return 2

    with tempfile.TemporaryDirectory(prefix='ai-lokai-fix4-readonly-') as scratch:
        scratch_path = Path(scratch)
        lifecycle = LocalModelLifecycle(scratch_path / 'data', ROOT, models_dir)
        manager = _CatalogOnlyManager(lifecycle)
        # Prevent the diagnostic from reading or using the CLI's last-model file.
        with (mock.patch.object(pick_model, 'LAST', scratch_path / 'last_model.txt'),
              mock.patch.object(pick_model, 'ROOT', scratch_path)):
            catalog = BackendAdapter(manager).local_models()
            per_file = []
            for entry in entries:
                if entry['name'].casefold().endswith('.gguf'):
                    inspection = inspect_gguf_file(models_dir / entry['name'])
                    per_file.append({'name': entry['name'], 'valid': inspection['valid'],
                                     'reason': inspection['reason'],
                                     'diagnostic': inspection['diagnostic'],
                                     'size_bytes': inspection.get('size_bytes'),
                                     'version': inspection.get('version')})

    if os.name != 'nt':
        platform_warning = 'Сценарий запущен не в Windows; это только синтетическая POSIX-проверка.'
    elif sys.version_info[:3] != (3, 11, 18):
        platform_warning = f'Ожидался CPython 3.11.18; обнаружен {sys.version.split()[0]}.'
    else:
        platform_warning = None

    result = {
        'ok': bool(catalog.get('ok')),
        'python': sys.version,
        'platform': sys.platform,
        'models_directory': str(models_dir),
        'directory_entries': len(entries),
        'direntry_zero_ids': zero_direntry_ids,
        'path_fstat_mismatches': stat_fstat_mismatches,
        'catalog': ({key: catalog.get(key) for key in
                     ('directory_exists', 'scanned_entries', 'truncated', 'models',
                      'projectors', 'ignored', 'ignored_by_reason', 'directory_error', 'scan_error')}
                    if catalog.get('ok') else catalog.get('error')),
        'per_file_diagnostics': per_file,
        'warning': platform_warning,
        'read_only': True,
        'model_bytes_changed': False,
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if not result['ok']:
        return 1
    if platform_warning:
        return 3
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
