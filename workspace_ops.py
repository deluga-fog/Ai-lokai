# -*- coding: utf-8 -*-
"""Small, conservative file operations for a single chat workspace.

These helpers do not execute a shell. On POSIX they walk directories using
O_NOFOLLOW and dir_fd and replace a file atomically, rather than modifying a
possibly hard-linked file in place. Windows has a best-effort reparse-point
check. This is a consent aid, not an OS sandbox or protection against a
privileged concurrent process moving the workspace itself.
"""
from __future__ import annotations

import ipaddress
import os
import re
import shlex
import stat
import urllib.parse
import uuid
from pathlib import Path


class WorkspaceError(ValueError):
    pass


class WorkspaceCancelled(Exception):
    pass


def _is_link_or_reparse(st) -> bool:
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & 0x400)


def workspace_relative_path(workspace: Path | str, value: str) -> tuple[Path, tuple[str, ...]]:
    """Validate one literal destination without creating it or resolving symlinks."""
    if not isinstance(value, str) or not value or any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
        raise WorkspaceError("пустой или некорректный путь")
    if value.startswith("~") or any(ch in value for ch in ("$", "`", "*", "?", "[", "]")):
        raise WorkspaceError("переменные, подстановки и маски в пути неоднозначны")
    if re.search(r"%[^%]+%|![A-Za-z_][A-Za-z0-9_]*!", value):
        raise WorkspaceError("переменная окружения в пути неоднозначна")
    if os.name != "nt" and "\\" in value:
        raise WorkspaceError("неоднозначный разделитель пути")
    root = Path(workspace).expanduser().resolve(strict=True)
    if not root.is_dir():
        raise WorkspaceError("рабочая папка недоступна")
    path = Path(value)
    if ".." in path.parts:
        raise WorkspaceError("переход '..' запрещён для автоматической записи")
    if os.name == "nt":
        if value.startswith(("\\\\?\\", "\\\\.\\")) or (path.drive and not path.is_absolute()):
            raise WorkspaceError("нестандартный или неполный путь Windows")
        # Exclude NTFS alternate streams, device names, and surprising name aliases.
        for part in path.parts[1:] if path.is_absolute() else path.parts:
            if ":" in part or part.endswith((".", " ")) or Path(part).is_reserved():
                raise WorkspaceError("небезопасное имя файла Windows")
    absolute = Path(os.path.abspath(str(path if path.is_absolute() else root / path)))
    try:
        common = os.path.commonpath([os.path.normcase(str(root)), os.path.normcase(str(absolute))])
        if common != os.path.normcase(str(root)):
            raise WorkspaceError("путь находится вне папки текущего чата")
        relative = absolute.relative_to(root)
    except ValueError as exc:
        if isinstance(exc, WorkspaceError):
            raise
        raise WorkspaceError("путь находится вне папки текущего чата") from exc
    parts = tuple(part for part in relative.parts if part not in ("", "."))
    if not parts:
        raise WorkspaceError("нужно указать файл или подпапку, а не корень чата")
    current = root
    for index, part in enumerate(parts):
        current = current / part
        try:
            entry = current.lstat()
        except FileNotFoundError:
            break
        except OSError as exc:
            raise WorkspaceError(f"не удалось проверить путь: {exc}") from exc
        if _is_link_or_reparse(entry):
            raise WorkspaceError("символическая ссылка или точка повторной обработки в пути")
        if index < len(parts) - 1 and not stat.S_ISDIR(entry.st_mode):
            raise WorkspaceError("промежуточная часть пути не является папкой")
    return root, parts


class WorkspaceParent:
    """Open/hold the validated parent; create parents only when explicitly requested."""

    def __init__(self, workspace: Path | str, value: str, *, create_parents: bool):
        self.root, self.parts = workspace_relative_path(workspace, value)
        self.leaf = self.parts[-1]
        self.path = self.root.joinpath(*self.parts)
        self.create_parents = create_parents
        self.fd = None
        self.dirpath = self.path.parent
        self._use_dirfd = (os.name != "nt" and hasattr(os, "O_NOFOLLOW") and hasattr(os, "O_DIRECTORY") and
                           os.open in os.supports_dir_fd and os.mkdir in os.supports_dir_fd and
                           os.stat in os.supports_dir_fd and os.unlink in os.supports_dir_fd and
                           os.link in os.supports_dir_fd)

    def __enter__(self):
        try:
            if self._use_dirfd:
                flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
                self.fd = os.open(str(self.root), flags)
                for part in self.parts[:-1]:
                    try:
                        newfd = os.open(part, flags, dir_fd=self.fd)
                    except FileNotFoundError:
                        if not self.create_parents:
                            raise WorkspaceError("родительская папка не существует")
                        try:
                            os.mkdir(part, dir_fd=self.fd)
                        except FileExistsError:
                            pass
                        newfd = os.open(part, flags, dir_fd=self.fd)
                    os.close(self.fd)
                    self.fd = newfd
            else:
                # Windows: reject existing symlinks/junctions at each step. This
                # is best-effort and is not a substitute for an OS sandbox.
                current = self.root
                for part in self.parts[:-1]:
                    current = current / part
                    try:
                        st = current.lstat()
                    except FileNotFoundError:
                        if not self.create_parents:
                            raise WorkspaceError("родительская папка не существует")
                        current.mkdir()
                        st = current.lstat()
                    if _is_link_or_reparse(st) or not stat.S_ISDIR(st.st_mode):
                        raise WorkspaceError("в пути есть ссылка или не папка")
            return self
        except BaseException:
            self.close()
            raise

    def __exit__(self, *_args):
        self.close()

    def close(self):
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None

    def _stat_leaf(self):
        try:
            if self._use_dirfd:
                st = os.stat(self.leaf, dir_fd=self.fd, follow_symlinks=False)
            else:
                st = self.path.lstat()
        except FileNotFoundError:
            return None
        if _is_link_or_reparse(st):
            raise WorkspaceError("цель является ссылкой или точкой повторной обработки")
        return st

    def mkdir(self, *, exist_ok: bool = False):
        st = self._stat_leaf()
        if st is not None:
            if exist_ok and stat.S_ISDIR(st.st_mode):
                return
            raise WorkspaceError("цель уже существует")
        if self._use_dirfd:
            os.mkdir(self.leaf, dir_fd=self.fd)
        else:
            self.path.mkdir()

    def atomic_write(self, writer, *, append: bool = False, overwrite: bool = True, cancelled=lambda: False):
        """Write atomically; optionally fail rather than replacing an existing file."""
        existing = self._stat_leaf()
        if existing is not None and not stat.S_ISREG(existing.st_mode):
            raise WorkspaceError("цель не является обычным файлом")
        if existing is not None and not overwrite:
            raise WorkspaceError("файл с таким именем уже существует")
        temp_name = ".agent-tmp-" + uuid.uuid4().hex
        temp_path = self.dirpath / temp_name
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        tmp_fd = None
        created = False
        try:
            if cancelled():
                raise WorkspaceCancelled()
            if self._use_dirfd:
                tmp_fd = os.open(temp_name, flags, 0o600, dir_fd=self.fd)
            else:
                tmp_fd = os.open(str(temp_path), flags, 0o600)
            created = True
            if existing is not None and hasattr(os, "fchmod"):
                os.fchmod(tmp_fd, stat.S_IMODE(existing.st_mode) & 0o777)
            with os.fdopen(tmp_fd, "wb") as output:
                tmp_fd = None
                if append and existing is not None:
                    read_flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
                    source_fd = (os.open(self.leaf, read_flags, dir_fd=self.fd) if self._use_dirfd
                                 else os.open(str(self.path), read_flags))
                    with os.fdopen(source_fd, "rb") as source:
                        if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
                            raise WorkspaceError("цель не является обычным файлом")
                        while True:
                            if cancelled():
                                raise WorkspaceCancelled()
                            block = source.read(256 * 1024)
                            if not block:
                                break
                            output.write(block)
                result = writer(output)
                output.flush()
            if cancelled():
                raise WorkspaceCancelled()
            current = self._stat_leaf()
            if current is not None and not stat.S_ISREG(current.st_mode):
                raise WorkspaceError("цель изменилась и больше не является обычным файлом")
            if overwrite:
                if self._use_dirfd:
                    os.replace(temp_name, self.leaf, src_dir_fd=self.fd, dst_dir_fd=self.fd)
                else:
                    # Recheck all components immediately before the Windows replace.
                    workspace_relative_path(self.root, str(self.path))
                    os.replace(str(temp_path), str(self.path))
            else:
                if current is not None:
                    raise WorkspaceError("файл с таким именем уже существует")
                try:
                    if self._use_dirfd:
                        os.link(temp_name, self.leaf, src_dir_fd=self.fd, dst_dir_fd=self.fd)
                        os.unlink(temp_name, dir_fd=self.fd)
                    else:
                        workspace_relative_path(self.root, str(self.path))
                        os.link(str(temp_path), str(self.path))
                        temp_path.unlink()
                except FileExistsError as exc:
                    raise WorkspaceError("файл с таким именем уже существует") from exc
            created = False
            return result
        finally:
            if tmp_fd is not None:
                os.close(tmp_fd)
            if created:
                try:
                    if self._use_dirfd:
                        os.unlink(temp_name, dir_fd=self.fd)
                    else:
                        temp_path.unlink(missing_ok=True)
                except OSError:
                    pass


def write_bytes(workspace, path: str, data: bytes, *, append=False, overwrite=True,
                create_parents=True, cancelled=lambda: False):
    with WorkspaceParent(workspace, path, create_parents=create_parents) as parent:
        return parent.atomic_write(lambda output: output.write(data), append=append,
                                  overwrite=overwrite, cancelled=cancelled)


def create_directory(workspace, path: str, *, parents=False):
    with WorkspaceParent(workspace, path, create_parents=parents or os.name == "nt") as parent:
        parent.mkdir(exist_ok=parents)


def _literal_tokens(command: str):
    """Accept only a small shell-neutral subset; never execute the command text."""
    if not isinstance(command, str) or not command.strip():
        return None
    if any(ch in command for ch in ("\n", "\r", "\0", "&", "|", ";", "`", "$", "^", "!", "#")):
        return None
    if re.search(r"%[^%]+%", command):
        return None
    if os.name != "nt" and "\\" in command:
        return None
    if os.name == "nt" and "'" in command:
        return None
    try:
        lexer = shlex.shlex(command, posix=os.name != "nt", punctuation_chars="<>")
        lexer.whitespace_split = True
        lexer.commenters = ""
        tokens = list(lexer)
    except ValueError:
        return None
    if not tokens:
        return None
    if os.name == "nt":
        # shlex(posix=False) preserves cmd double quotes. No embedded quotes.
        for token in tokens:
            if '"' in token and not (token.startswith('"') and token.endswith('"') and token.count('"') == 2):
                return None
    return tokens


def _unquote(token: str) -> str:
    if os.name == "nt" and len(token) >= 2 and token[0] == token[-1] == '"':
        return token[1:-1]
    return token


def _potential_public_url(url: str) -> bool:
    """Cheap syntax/literal-IP check; the actual download checks DNS and redirects."""
    try:
        parsed = urllib.parse.urlsplit(url)
        host, port = parsed.hostname, parsed.port
        scheme = parsed.scheme.lower()
        if scheme not in ("http", "https") or not host or parsed.username is not None or parsed.password is not None:
            return False
        if port is not None and port != (443 if scheme == "https" else 80):
            return False
        host = host.rstrip(".").encode("idna").decode("ascii").lower()
        if "%" in host or host == "localhost" or host.endswith((".localhost", ".local", ".internal")):
            return False
        try:
            return ipaddress.ip_address(host).is_global
        except ValueError:
            return bool(host)
    except (ValueError, UnicodeError):
        return False


def _download_filename(url: str) -> str | None:
    """Return one safe basename for curl -O / wget's default output mode."""
    try:
        raw = urllib.parse.urlsplit(url).path.rsplit("/", 1)[-1]
        name = urllib.parse.unquote(raw, errors="strict")
    except (UnicodeError, ValueError):
        return None
    if (not name or name in {".", ".."} or "/" in name or "\\" in name
            or name.endswith((" ", "."))
            or any(ord(ch) < 32 or ord(ch) == 127 or ch in '<>:"|?*' for ch in name)):
        return None
    if os.name == "nt" and Path(name).is_reserved():
        return None
    return name


def recognize(command: str, workspace: Path | str):
    """Return a safe internal action or None; never approve composite shell code."""
    tokens = _literal_tokens(command)
    if not tokens:
        return None
    prog = tokens[0].lower()
    if prog in ("mkdir", "md"):
        args = [_unquote(x) for x in tokens[1:]]
        parents = os.name == "nt"
        if os.name != "nt" and args and args[0] in ("-p", "--parents"):
            parents, args = True, args[1:]
        if len(args) != 1 or args[0].startswith("-"):
            return None
        try:
            workspace_relative_path(workspace, args[0])
        except (WorkspaceError, OSError):
            return None
        return {"kind": "mkdir", "path": args[0], "parents": parents}
    if prog == "touch" and os.name != "nt":
        args = [_unquote(x) for x in tokens[1:]]
        if len(args) != 1 or args[0].startswith("-"):
            return None
        try:
            workspace_relative_path(workspace, args[0])
        except (WorkspaceError, OSError):
            return None
        return {"kind": "touch", "path": args[0]}
    if prog == "echo":
        redirs = [i for i, token in enumerate(tokens) if token in (">", ">>")]
        if len(redirs) != 1:
            return None
        index = redirs[0]
        if index < 2 or index != len(tokens) - 2 or tokens[1].startswith("-"):
            return None
        if any(token in ("<", ">", ">>", "<<") for token in tokens[1:index]):
            return None
        path = _unquote(tokens[-1])
        try:
            workspace_relative_path(workspace, path)
        except (WorkspaceError, OSError):
            return None
        # In cmd.exe echo prints its quote characters; POSIX shlex strips them.
        content = " ".join(tokens[1:index]) + ("\r\n" if os.name == "nt" else "\n")
        return {"kind": "write", "path": path, "data": content.encode("utf-8"),
                "append": tokens[index] == ">>"}
    if prog not in ("curl", "curl.exe", "wget", "wget.exe"):
        return None
    is_curl = prog.startswith("curl")
    args = [_unquote(x) for x in tokens[1:]]
    output = None
    url = None
    remote_name = False
    end_options = False
    i = 0
    while i < len(args):
        arg = args[i]
        if not end_options and arg == "--":
            end_options = True
        elif not end_options and is_curl and arg in ("-O", "--remote-name"):
            if remote_name or output is not None:
                return None
            remote_name = True
        elif not end_options and arg in (("-o", "--output") if is_curl else ("-O", "--output-document")):
            i += 1
            if i >= len(args) or output is not None or remote_name:
                return None
            output = args[i]
        elif not end_options and ((is_curl and arg.startswith("--output=")) or
                                  (not is_curl and arg.startswith("--output-document="))):
            if output is not None or remote_name:
                return None
            output = arg.split("=", 1)[1]
        elif not end_options and is_curl and arg.startswith("-") and not arg.startswith("--") and len(arg) > 1 and set(arg[1:]) <= set("fsSL"):
            pass
        elif not end_options and ((is_curl and arg in ("--disable", "--location", "--fail", "--silent", "--show-error")) or
                                  (not is_curl and arg in ("-q", "--quiet", "--no-verbose", "--no-config"))):
            # These flags are either ignored presentation/config controls, or
            # explicitly disable external config; the internal downloader never
            # executes curl/wget and does not honor resume/no-clobber semantics.
            pass
        elif not end_options and arg == ">" and i == len(args) - 2 and output is None and not remote_name:
            i += 1
            output = args[i]
        elif arg.startswith(("http://", "https://")) and url is None:
            url = arg
        else:
            return None
        i += 1
    if not url or not _potential_public_url(url):
        return None
    if output is None:
        if not is_curl or remote_name:
            output = _download_filename(url)
        else:
            return None
    if not output or output == "-":
        return None
    try:
        workspace_relative_path(workspace, output)
    except (WorkspaceError, OSError):
        return None
    return {"kind": "download", "path": output, "url": url}
