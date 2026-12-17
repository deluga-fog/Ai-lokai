"""Built-in restrictive project policies, independent of individual chats.

Only trusted adapter code writes policies. No module discovery or code loading.
Missing, invalid or unsafe files deny all optional components. Workspace helpers
provide no-follow checks and atomic replacement; they are not an OS sandbox.
"""
from __future__ import annotations

import json
import os
import re
import stat
import uuid
from pathlib import Path

import workspace_ops

COMPONENTS = frozenset({'blender', 'coding', 'vision', 'web'})
_PROJECT_ID = re.compile(r'[a-f0-9]{32}\Z')
_MAX_BYTES = 65536


def validate_id(project_id: str) -> str:
    if not isinstance(project_id, str) or not _PROJECT_ID.fullmatch(project_id):
        raise ValueError('Некорректный идентификатор проекта.')
    return project_id


def validate_disabled(disabled: list[str]) -> list[str]:
    if not isinstance(disabled, list) or any(not isinstance(x, str) or x not in COMPONENTS for x in disabled):
        raise ValueError('Неизвестный компонент проекта.')
    return sorted(set(disabled))


def read_policy(data_root: Path, project_id: str) -> frozenset[str]:
    """Read only a static JSON policy. Invalid/missing files always fail closed."""
    try:
        validate_id(project_id)
        with workspace_ops.WorkspaceParent(data_root, f'projects/{project_id}.json', create_parents=False) as parent:
            before = parent._stat_leaf()
            if before is None or not stat.S_ISREG(before.st_mode) or before.st_size > _MAX_BYTES:
                raise ValueError('Проект недоступен.')
            flags = os.O_RDONLY | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0)
            fd = os.open(parent.leaf, flags, dir_fd=parent.fd) if parent._use_dirfd else os.open(str(parent.path), flags)
            with os.fdopen(fd, 'rb') as f:
                current = os.fstat(f.fileno())
                if not stat.S_ISREG(current.st_mode) or current.st_size > _MAX_BYTES:
                    raise ValueError('Проект недоступен.')
                raw = f.read(_MAX_BYTES + 1)
            data = json.loads(raw.decode('utf-8'))
            if not isinstance(data, dict) or data.get('version') != 1 or data.get('id') != project_id:
                raise ValueError('Неверный формат проекта.')
            return frozenset(validate_disabled(data.get('disabled_components')))
    except (OSError, ValueError, TypeError, UnicodeError, workspace_ops.WorkspaceError):
        return COMPONENTS


def write_policy(data_root: Path, project_id: str, disabled: list[str], *, create: bool = False):
    validate_id(project_id)
    values = validate_disabled(disabled)
    root = Path(data_root)
    root.mkdir(parents=True, exist_ok=True)
    payload = json.dumps({'version':1, 'id':project_id, 'disabled_components':values}, ensure_ascii=False).encode('utf-8')
    with workspace_ops.WorkspaceParent(root, f'projects/{project_id}.json', create_parents=True) as parent:
        # Modifying an unknown or malformed policy is never an implicit create.
        if not create:
            if parent._stat_leaf() is None:
                raise ValueError('Проект не найден.')
        parent.atomic_write(lambda stream: stream.write(payload), overwrite=not create)
    return values


def create_policy(data_root: Path, disabled: list[str]) -> tuple[str, list[str]]:
    project_id = uuid.uuid4().hex
    return project_id, write_policy(data_root, project_id, disabled, create=True)


def list_policies(data_root: Path) -> list[dict]:
    """List static policy IDs; each policy is read using the fail-closed gate."""
    root = Path(data_root)
    if not root.exists() or not (root / 'projects').exists():
        return []
    # Hold the checked directory open on POSIX; Windows uses the existing
    # best-effort reparse checks in WorkspaceParent, not an OS sandbox.
    with workspace_ops.WorkspaceParent(root, 'projects/_listing', create_parents=False) as parent:
        names = os.listdir(parent.fd if parent._use_dirfd else parent.dirpath)
    result = []
    for name in names:
        if not name.endswith('.json'):
            continue
        pid = name[:-5]
        if not _PROJECT_ID.fullmatch(pid):
            continue
        result.append({'id': pid, 'disabled_components': sorted(read_policy(root, pid))})
    return sorted(result, key=lambda item: item['id'])
