"""Stable Desktop user data, independent of executable/build directories.

The first migration copies, never moves or deletes, the former B2_DATA. A failed
or ambiguous migration must not silently start with empty permission rules.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import uuid


def _rewrite_copied_chat_metadata(copied: Path, old: Path, new: Path) -> None:
    # Only structured path metadata is changed in the copy. Conversation text,
    # file contents and the original data are deliberately left untouched.
    old_workspace = old / 'workspaces'
    new_workspace = new / 'workspaces'
    def relocate(value):
        if not isinstance(value, str) or not value:
            return value
        candidate = Path(value)
        try:
            relative = candidate.relative_to(old_workspace)
        except ValueError:
            # The user may have copied B2_DATA to a new program directory
            # before migration. Only relocate matching, actually copied paths.
            parts = candidate.parts
            matches = [i for i in range(len(parts) - 1)
                       if parts[i].casefold() == 'b2_data' and parts[i + 1].casefold() == 'workspaces']
            if len(matches) != 1:
                return value
            relative = Path(*parts[matches[0] + 2:])
            if '..' in relative.parts or not (copied / 'workspaces' / relative).exists():
                return value
        return str(new_workspace / relative)
    workspace_settings = copied / 'desktop_workspace.json'
    try:
        settings = json.loads(workspace_settings.read_text(encoding='utf-8'))
        if isinstance(settings, dict) and 'root' in settings:
            relocated = relocate(settings['root'])
            if relocated != settings['root']:
                settings['root'] = relocated
                workspace_settings.write_text(json.dumps(settings, ensure_ascii=False), encoding='utf-8')
    except (FileNotFoundError, ValueError):
        pass
    chats = copied / 'chats'
    if not chats.is_dir():
        return
    for chat in chats.rglob('*.json'):
        try:
            obj = json.loads(chat.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue  # Preserve unreadable history as-is.
        if not isinstance(obj, dict):
            continue
        changed = False
        for key in ('cwd', 'workspace_root'):
            if key in obj:
                new_value = relocate(obj[key])
                changed |= new_value != obj[key]
                obj[key] = new_value
        uploads = obj.get('uploaded_files')
        if isinstance(uploads, list):
            for item in uploads:
                if isinstance(item, dict) and 'full_path' in item:
                    new_value = relocate(item['full_path'])
                    changed |= new_value != item['full_path']
                    item['full_path'] = new_value
        if changed:
            chat.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding='utf-8')


def desktop_data_directory(program: Path, environ: dict[str, str]) -> Path:
    local = environ.get('LOCALAPPDATA', '').strip()
    if not local:
        raise RuntimeError('Не найдена папка LOCALAPPDATA. Данные не перемещены.')
    program = Path(program).resolve()
    # Keep the original on-disk folder spelling across the brand rename so
    # existing user data remains discoverable without a risky data migration.
    base = Path(local).expanduser().resolve() / 'Ai-lokai' / 'B2.1'
    destination = base / 'data'
    legacy = program / 'B2_DATA'
    if legacy.is_symlink() or (legacy.exists() and not legacy.is_dir()):
        raise RuntimeError('B2_DATA не является обычной папкой; автоматический перенос остановлен.')
    marker = destination / '.b21-data-source.json'
    if destination.exists():
        if not destination.is_dir() or destination.is_symlink():
            raise RuntimeError('Папка данных недоступна или является ссылкой.')
        if legacy.exists():
            try:
                source = json.loads(marker.read_text(encoding='utf-8')).get('legacy_source')
            except (OSError, ValueError, AttributeError):
                source = None
            if source != str(legacy):
                raise RuntimeError('Найдены две независимые папки данных B2.1. Перенос остановлен, чтобы не потерять историю или правила. См. docs/guides/B21_BUILD_RU.md.')
        return destination
    base.mkdir(parents=True, exist_ok=True)
    temporary = base / ('.migration-' + uuid.uuid4().hex)
    if legacy.exists():
        # Reject links/junctions rather than copying outside the old data tree.
        for directory, dirs, files in os.walk(legacy, followlinks=False):
            for name in dirs + files:
                entry = Path(directory) / name
                stat = entry.lstat()
                if entry.is_symlink() or getattr(stat, 'st_file_attributes', 0) & 0x400:
                    raise RuntimeError(f'Ссылка в старой папке данных: {entry}. Перенос остановлен; исходные данные сохранены.')
        shutil.copytree(legacy, temporary)
        _rewrite_copied_chat_metadata(temporary, legacy, destination)
    else:
        temporary.mkdir()
    (temporary / '.b21-data-source.json').write_text(
        json.dumps({'legacy_source': str(legacy) if legacy.exists() else None}, ensure_ascii=False), encoding='utf-8')
    # Publish only a complete copy. Do not remove a competing destination.
    os.rename(temporary, destination)
    return destination
