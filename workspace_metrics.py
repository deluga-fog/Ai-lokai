"""Filesystem metrics for chat workspaces (no symlink traversal)."""
import os
from pathlib import Path


def workspace_size_bytes(path: Path | str | None) -> int:
    """Сумма размеров обычных файлов в дереве папки чата; ссылки не обходятся."""
    if not path:
        return 0
    try:
        root = Path(path).expanduser()
        if not root.is_dir():
            return 0
    except (OSError, TypeError, ValueError):
        return 0
    total = 0
    pending = [root]
    while pending:
        current = pending.pop()
        try:
            with os.scandir(current) as entries:
                for entry in entries:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            pending.append(Path(entry.path))
                        elif entry.is_file(follow_symlinks=False):
                            total += entry.stat(follow_symlinks=False).st_size
                    except OSError:
                        continue
        except OSError:
            continue
    return total


