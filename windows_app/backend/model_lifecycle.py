"""Explicit local GGUF selection and safe ownership of an optional KoboldCpp process tree.

The module never downloads binaries/models, edits a legacy installation, or
claims ownership from a process name or PID file. A server is controllable only
while this object still holds the Popen handle that launched its process tree.
"""
from __future__ import annotations

import errno
import json
import os
from pathlib import Path
import re
import socket
import stat
import subprocess
import threading
import time
import urllib.error
import urllib.request
import uuid
from urllib.parse import urlsplit


PRIMARY_PORT = 5001
STARTUP_TIMEOUT_SECONDS = 360
_MAX_SETTINGS_BYTES = 8192
_REPARSE_FLAG = getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0x400)
_FILE_ATTRIBUTE_DIRECTORY = 0x10
_FILE_ATTRIBUTE_REPARSE_POINT = 0x400
_FILE_FLAG_OPEN_REPARSE_POINT = 0x00200000
_FILE_FLAG_BACKUP_SEMANTICS = 0x02000000
_FILE_FLAG_SEQUENTIAL_SCAN = 0x08000000
_GENERIC_READ = 0x80000000
_FILE_READ_ATTRIBUTES = 0x0080
_FILE_SHARE_READ = 0x00000001
_FILE_SHARE_WRITE = 0x00000002
_FILE_SHARE_DELETE = 0x00000004
_OPEN_EXISTING = 3


def _stat_identity(info) -> tuple[int, int] | None:
    """Return an OS file identity only when the stat API supplied one.

    Windows CPython 3.11's ``DirEntry.stat`` can report a zero inode for some
    entries even though an opened descriptor has a real file ID.  The caller
    must not compare such a sentinel and must not silently treat it as a match.
    """
    try:
        device, inode = int(info.st_dev), int(info.st_ino)
    except (AttributeError, TypeError, ValueError, OverflowError):
        return None
    return (device, inode) if inode else None


def _windows_api():
    """CreateFile/GetFileInformation bindings, imported lazily on Windows."""
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    create_file = kernel.CreateFileW
    create_file.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                            wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD,
                            wintypes.HANDLE]
    create_file.restype = wintypes.HANDLE

    class FILETIME(ctypes.Structure):
        _fields_ = [('low', wintypes.DWORD), ('high', wintypes.DWORD)]

    class BY_HANDLE_FILE_INFORMATION(ctypes.Structure):
        _fields_ = [('attributes', wintypes.DWORD), ('creation', FILETIME),
                    ('access', FILETIME), ('write', FILETIME),
                    ('volume', wintypes.DWORD), ('size_high', wintypes.DWORD),
                    ('size_low', wintypes.DWORD), ('links', wintypes.DWORD),
                    ('index_high', wintypes.DWORD), ('index_low', wintypes.DWORD)]

    get_info = kernel.GetFileInformationByHandle
    get_info.argtypes = [wintypes.HANDLE, ctypes.POINTER(BY_HANDLE_FILE_INFORMATION)]
    get_info.restype = wintypes.BOOL

    class FILE_ID_128(ctypes.Structure):
        _fields_ = [('identifier', ctypes.c_ubyte * 16)]

    class FILE_ID_INFO(ctypes.Structure):
        _fields_ = [('volume', ctypes.c_uint64), ('file_id', FILE_ID_128)]

    get_info_ex = kernel.GetFileInformationByHandleEx
    get_info_ex.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    get_info_ex.restype = wintypes.BOOL
    return ctypes, kernel, create_file, get_info, get_info_ex, BY_HANDLE_FILE_INFORMATION, FILE_ID_INFO


def _windows_extended_path(path: Path) -> str:
    raw = os.path.abspath(os.fspath(path))
    if raw.startswith('\\\\?\\'):
        return raw
    if raw.startswith('\\\\'):
        return '\\\\?\\UNC\\' + raw[2:]
    return '\\\\?\\' + raw


def _windows_open_handle(path: Path, *, access: int, read_content: bool):
    """Open a Windows path without following its final symlink/reparse point."""
    import ctypes

    ctypes_mod, kernel, create_file, _get_info, _get_info_ex, _by_handle, _file_id = _windows_api()
    flags = _FILE_FLAG_OPEN_REPARSE_POINT | _FILE_FLAG_BACKUP_SEMANTICS
    if read_content:
        flags |= _FILE_FLAG_SEQUENTIAL_SCAN
    handle = create_file(_windows_extended_path(path), access,
                         _FILE_SHARE_READ | _FILE_SHARE_WRITE | _FILE_SHARE_DELETE,
                         None, _OPEN_EXISTING, flags, None)
    invalid = ctypes.c_void_p(-1).value
    handle_value = handle if isinstance(handle, int) else getattr(handle, 'value', None)
    if handle_value is None or handle_value == invalid:
        error = ctypes.get_last_error()
        raise ctypes.WinError(error)
    if not read_content:
        return handle_value, ctypes_mod, kernel
    try:
        import msvcrt
        flags = os.O_RDONLY | getattr(os, 'O_BINARY', 0)
        fd = msvcrt.open_osfhandle(int(handle_value), flags)
        return os.fdopen(fd, 'rb')
    except Exception:
        kernel.CloseHandle(handle_value)
        raise


def _windows_handle_file_info(handle) -> dict | None:
    """Read reparse attributes and a nonzero volume/file ID from a Win32 handle."""
    ctypes, kernel, _create, get_info, get_info_ex, BY_HANDLE, FILE_ID = _windows_api()
    basic = BY_HANDLE()
    if not get_info(handle, ctypes.byref(basic)):
        error = ctypes.get_last_error()
        raise ctypes.WinError(error)
    identity = None
    # FILE_ID_INFO is supported on current Windows and preserves IDs that do
    # not fit in the legacy 64-bit nFileIndex fields.
    extended = FILE_ID()
    if get_info_ex(handle, 18, ctypes.byref(extended), ctypes.sizeof(extended)):
        raw_id = bytes(extended.file_id.identifier)
        if any(raw_id):
            identity = (int(extended.volume), raw_id)
    if identity is None:
        file_id = (int(basic.index_high) << 32) | int(basic.index_low)
        if file_id:
            identity = (int(basic.volume), file_id)
    return {'identity': identity, 'attributes': int(basic.attributes)}


def _windows_identity_from_path(path: Path) -> tuple | None:
    """Get the ID of the path object itself, opening reparse points, not targets."""
    import ctypes

    handle, _ctypes, kernel = _windows_open_handle(path, access=_FILE_READ_ATTRIBUTES,
                                                    read_content=False)
    try:
        result = _windows_handle_file_info(handle)
        if result['attributes'] & _FILE_ATTRIBUTE_REPARSE_POINT:
            return None
        return result['identity']
    finally:
        kernel.CloseHandle(handle)


def _windows_identity_from_fd(fd: int) -> tuple | None:
    import ctypes
    import msvcrt

    _ctypes, kernel, _create, _get_info, _get_info_ex, _by_handle, _file_id = _windows_api()
    handle = msvcrt.get_osfhandle(fd)
    result = _windows_handle_file_info(handle)
    if result['attributes'] & _FILE_ATTRIBUTE_REPARSE_POINT:
        return None
    return result['identity']


def _path_identity(path: Path, info, *, platform: str | None = None) -> tuple | None:
    identity = _stat_identity(info)
    if identity is not None:
        return identity
    if (os.name if platform is None else platform) == 'nt':
        try:
            return _windows_identity_from_path(path)
        except OSError:
            return None
    return None


def _same_path_descriptor_identity(path: Path, path_info, opened_info, fd: int,
                                   *, platform: str | None = None) -> bool | None:
    """Compare a non-following path stat to the descriptor, with Win32 file-ID fallback.

    ``None`` means neither the stat APIs nor the native fallback yielded a
    trustworthy identity.  Callers must fail closed for that case.
    """
    platform = os.name if platform is None else platform
    path_id, descriptor_id = _stat_identity(path_info), _stat_identity(opened_info)
    if path_id is not None and descriptor_id is not None:
        return path_id == descriptor_id
    if platform == 'nt':
        try:
            path_id = _windows_identity_from_path(path)
            descriptor_id = _windows_identity_from_fd(fd)
        except OSError:
            return None
        if path_id is not None and descriptor_id is not None:
            return path_id == descriptor_id
    return None


def _open_plain_file(path: Path):
    """Open a file read-only without following a final symlink when possible."""
    if os.name == 'nt':
        return _windows_open_handle(path, access=_GENERIC_READ, read_content=True)
    flags = os.O_RDONLY | getattr(os, 'O_BINARY', 0)
    nofollow = getattr(os, 'O_NOFOLLOW', None)
    if nofollow is not None:
        flags |= nofollow
    fd = os.open(path, flags)
    try:
        return os.fdopen(fd, 'rb')
    except Exception:
        os.close(fd)
        raise


def _system_error_code(exc: OSError) -> dict:
    result = {}
    if isinstance(getattr(exc, 'errno', None), int):
        result['errno'] = exc.errno
    if isinstance(getattr(exc, 'winerror', None), int):
        result['winerror'] = exc.winerror
    return result


def _gguf_error_reason(exc: OSError) -> str:
    if isinstance(exc, FileNotFoundError):
        return 'disappeared'
    if isinstance(exc, PermissionError) or exc.errno in (errno.EACCES, errno.EPERM) or getattr(exc, 'winerror', None) == 5:
        return 'access_denied'
    return 'io_error'


def _gguf_result(reason: str = '', *, size_bytes: int | None = None,
                 version: int | None = None, system_error: dict | None = None) -> dict:
    messages = {
        '': 'Заголовок GGUF прочитан; путь и открытый файл совпадают.',
        'empty': 'Файл пустой; модель ещё не загружена или запись не завершена.',
        'invalid_header': 'Первые 8 байт не образуют корректный заголовок GGUF.',
        'unsupported_version': 'В заголовке указана недопустимая версия GGUF (0).',
        'access_denied': 'Нет разрешения прочитать файл; проверьте ACL и блокировку.',
        'disappeared': 'Файл исчез или был переименован во время проверки.',
        'io_error': 'Windows не смог прочитать файл; проверьте диск, ACL и занятость.',
        'not_regular': 'Это не обычный файл GGUF.',
        'reparse_point': 'Ссылка или reparse point запрещён; файл не открывался.',
        'identity_mismatch': 'Путь был подменён: открытый файл не совпал с объектом пути.',
        'identity_unavailable': 'ОС не предоставила надёжный ID файла; проверка остановлена.',
        'changed_during_scan': 'Файл или путь изменился во время проверки; обновите каталог.',
    }
    result = {'valid': not reason, 'reason': reason, 'diagnostic': messages.get(reason, 'Файл не прошёл проверку.')}
    if size_bytes is not None:
        result['size_bytes'] = max(0, int(size_bytes))
    if version is not None:
        result['version'] = int(version)
    if system_error:
        result['system_error'] = system_error
    return result


def inspect_gguf_file(path: Path) -> dict:
    """Safely inspect only a GGUF header; never copy or modify the model.

    The actual descriptor is opened with no-follow semantics.  Path and file
    descriptor identities are compared before and after the read.  Windows
    falls back from zero ``st_ino`` values to native volume/file IDs.
    """
    path = Path(path)
    if path.suffix.casefold() != '.gguf':
        return _gguf_result('invalid_header')
    try:
        before = path.stat(follow_symlinks=False)
    except OSError as exc:
        return _gguf_result(_gguf_error_reason(exc), system_error=_system_error_code(exc))
    if getattr(before, 'st_file_attributes', 0) & _REPARSE_FLAG or stat.S_ISLNK(before.st_mode):
        return _gguf_result('reparse_point', size_bytes=before.st_size)
    if not stat.S_ISREG(before.st_mode):
        return _gguf_result('not_regular', size_bytes=before.st_size)
    if before.st_size <= 0:
        return _gguf_result('empty', size_bytes=0)

    try:
        with _open_plain_file(path) as stream:
            opened = os.fstat(stream.fileno())
            if (getattr(opened, 'st_file_attributes', 0) & _REPARSE_FLAG
                    or stat.S_ISLNK(opened.st_mode)):
                return _gguf_result('reparse_point', size_bytes=opened.st_size)
            if not stat.S_ISREG(opened.st_mode):
                return _gguf_result('not_regular', size_bytes=opened.st_size)
            matched = _same_path_descriptor_identity(path, before, opened, stream.fileno())
            if matched is False:
                return _gguf_result('identity_mismatch', size_bytes=opened.st_size)
            if matched is None:
                return _gguf_result('identity_unavailable', size_bytes=opened.st_size)
            if (int(getattr(before, 'st_size', -1)) != int(getattr(opened, 'st_size', -2))
                    or int(getattr(before, 'st_mtime_ns', 0)) != int(getattr(opened, 'st_mtime_ns', 0))):
                return _gguf_result('changed_during_scan', size_bytes=opened.st_size)
            header = stream.read(8)
            opened_after = os.fstat(stream.fileno())
            try:
                after = path.stat(follow_symlinks=False)
            except OSError:
                return _gguf_result('changed_during_scan', size_bytes=opened_after.st_size)
            if (getattr(after, 'st_file_attributes', 0) & _REPARSE_FLAG
                    or stat.S_ISLNK(after.st_mode) or not stat.S_ISREG(after.st_mode)):
                return _gguf_result('changed_during_scan', size_bytes=opened_after.st_size)
            matched_after = _same_path_descriptor_identity(path, after, opened_after, stream.fileno())
            if matched_after is False:
                return _gguf_result('identity_mismatch', size_bytes=opened_after.st_size)
            if matched_after is None:
                return _gguf_result('identity_unavailable', size_bytes=opened_after.st_size)
            if (int(getattr(after, 'st_size', -1)) != int(getattr(opened_after, 'st_size', -2))
                    or int(getattr(after, 'st_mtime_ns', 0)) != int(getattr(opened_after, 'st_mtime_ns', 0))):
                return _gguf_result('changed_during_scan', size_bytes=opened_after.st_size)
    except OSError as exc:
        return _gguf_result(_gguf_error_reason(exc), system_error=_system_error_code(exc))

    if len(header) < 8 or header[:4] != b'GGUF':
        return _gguf_result('invalid_header', size_bytes=opened_after.st_size)
    version = int.from_bytes(header[4:8], 'little')
    if version < 1:
        return _gguf_result('unsupported_version', size_bytes=opened_after.st_size, version=version)
    return _gguf_result(size_bytes=opened_after.st_size, version=version)


def _plain_directory(path: Path) -> bool:
    try:
        info = path.stat(follow_symlinks=False)
    except OSError:
        return False
    return stat.S_ISDIR(info.st_mode) and not (getattr(info, 'st_file_attributes', 0) & _REPARSE_FLAG)


def _plain_file(path: Path, *, min_size: int = 1) -> bool:
    try:
        info = path.stat(follow_symlinks=False)
    except OSError:
        return False
    return (stat.S_ISREG(info.st_mode) and info.st_size >= min_size
            and not (getattr(info, 'st_file_attributes', 0) & _REPARSE_FLAG))


def _loopback_port(base_url: str) -> int | None:
    try:
        parsed = urlsplit(str(base_url or ''))
        if (parsed.scheme != 'http' or parsed.hostname not in {'127.0.0.1', 'localhost', '::1'}
                or parsed.username or parsed.password or parsed.query or parsed.fragment):
            return None
        port = parsed.port or 80
        return port if 1 <= port <= 65535 else None
    except (TypeError, ValueError):
        return None


def _port_in_use(port: int) -> bool:
    for host in ('127.0.0.1', '::1'):
        family = socket.AF_INET6 if ':' in host else socket.AF_INET
        try:
            with socket.socket(family, socket.SOCK_STREAM) as probe:
                probe.settimeout(0.15)
                if probe.connect_ex((host, port)) == 0:
                    return True
        except OSError:
            continue
    return False


def _terminate_process_tree(process, *, platform: str, timeout: float) -> bool:
    """Stop only the Popen-owned process tree, never discover processes by name/port."""
    if process.poll() is not None:
        return True
    if platform != 'nt':
        process.terminate()
        return True
    pid = getattr(process, 'pid', None)
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return False
    try:
        result = subprocess.run(
            ['taskkill', '/PID', str(pid), '/T', '/F'],
            capture_output=True, text=True, timeout=max(1.0, float(timeout)),
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        return result.returncode == 0
    except (OSError, subprocess.SubprocessError, TypeError, ValueError):
        return False


def _wait_for_port_release(port_probe, port: int, timeout: float = 2.0) -> bool:
    deadline = time.monotonic() + max(0.0, timeout)
    while port_probe(port):
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.1)
    return True


def _http_ready(port: int, timeout: float = 0.25) -> bool:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for path in ('/v1/models', '/api/v1/model', '/'):
        request = urllib.request.Request(
            f'http://127.0.0.1:{port}{path}', headers={'User-Agent': 'Ai-lokai-desktop-model-manager'})
        try:
            with opener.open(request, timeout=timeout) as response:
                if 200 <= response.status < 400:
                    return True
        except urllib.error.HTTPError as exc:
            if 200 <= exc.code < 400:
                return True
        except Exception:
            continue
    return False


class LocalModelLifecycle:
    """Read-only model-directory selection plus explicit, in-process child control."""

    def __init__(self, data_directory: Path, program_directory: Path,
                 default_models_directory: Path | None = None, *,
                 popen_factory=None, platform: str | None = None,
                 readiness_probe=None, port_probe=None):
        self.data_directory = Path(data_directory).expanduser().resolve()
        self.program_directory = Path(program_directory).expanduser().resolve()
        self.default_models_directory = (Path(default_models_directory).expanduser()
                                         if default_models_directory is not None else None)
        self.settings_file = self.data_directory / 'desktop_local_models.json'
        self._popen = popen_factory or subprocess.Popen
        self._platform = os.name if platform is None else platform
        self._readiness_probe = readiness_probe or _http_ready
        self._port_probe = port_probe or _port_in_use
        self._lock = threading.RLock()
        self._owned_process = None
        self._owned_port: int | None = None
        self._owned_model = ''
        self._owned_executable: Path | None = None
        self._startup_deadline = 0.0
        self._last_failure = ''
        self._last_exit_code: int | None = None

    def _read_settings(self) -> dict:
        try:
            if not _plain_file(self.settings_file, min_size=0):
                return {}
            info = self.settings_file.stat(follow_symlinks=False)
            if info.st_size > _MAX_SETTINGS_BYTES:
                return {}
            with self.settings_file.open('r', encoding='utf-8') as stream:
                value = json.load(stream)
            return value if isinstance(value, dict) else {}
        except (OSError, ValueError, UnicodeError):
            return {}

    def _write_settings(self, **updates) -> dict:
        current = self._read_settings()
        current.update(updates)
        self.data_directory.mkdir(parents=True, exist_ok=True)
        temporary = self.settings_file.with_name(self.settings_file.name + '.' + uuid.uuid4().hex + '.tmp')
        try:
            with temporary.open('x', encoding='utf-8') as stream:
                json.dump(current, stream, ensure_ascii=False)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.settings_file)
        finally:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
        return current

    def models_directory(self) -> Path:
        value = self._read_settings().get('models_directory')
        if isinstance(value, str) and value and len(value) <= 2048:
            candidate = Path(value).expanduser()
            if candidate.is_absolute() and '\x00' not in value:
                return candidate
        if self.default_models_directory is not None:
            return self.default_models_directory
        import pick_model
        return Path(pick_model.MODELS)

    def launch_options(self) -> dict:
        saved = self._read_settings().get('last_launch_options')
        if not isinstance(saved, dict):
            return {}
        checked = {key: value for key, value in saved.items() if key != 'gpu_layers_resolved'}
        try:
            return self._validate_options(checked)
        except ValueError:
            return {}

    def set_models_directory(self, value: str) -> dict:
        if not isinstance(value, str) or not value.strip() or len(value) > 2048 or '\x00' in value:
            raise ValueError('Укажите существующую абсолютную папку с моделями.')
        raw = Path(value.strip()).expanduser()
        if not raw.is_absolute() or not _plain_directory(raw):
            raise ValueError('Папка должна существовать и не быть ссылкой или junction.')
        resolved = raw.resolve(strict=True)
        if not _plain_directory(resolved):
            raise ValueError('Папка моделей недоступна.')
        self._write_settings(models_directory=str(resolved))
        return {'models_directory': str(resolved), 'read_only_models': True,
                'settings_written_to': str(self.settings_file)}

    @staticmethod
    def _valid_gguf(path: Path) -> bool:
        return bool(inspect_gguf_file(path).get('valid'))

    def _find_executable(self, models_directory: Path, requested: str = '') -> Path:
        candidates = []
        if requested:
            if not isinstance(requested, str) or len(requested) > 2048 or '\x00' in requested:
                raise ValueError('Некорректный путь к KoboldCpp.')
            selected = Path(requested).expanduser()
            if not selected.is_absolute():
                raise ValueError('Путь к KoboldCpp должен быть абсолютным.')
            candidates.append(selected)
        else:
            names = ('koboldcpp-oldpc.exe', 'koboldcpp.exe')
            for directory in (models_directory.parent, self.program_directory, self.data_directory):
                candidates.extend(directory / name for name in names)
        for candidate in candidates:
            if candidate.suffix.lower() != '.exe' or not _plain_file(candidate, min_size=1):
                continue
            return candidate.resolve(strict=True)
        if requested:
            raise ValueError('Указанный файл KoboldCpp.exe не найден или небезопасен.')
        raise FileNotFoundError(
            'KoboldCpp не входит в Desktop. Укажите существующий KoboldCpp.exe или выберите папку моделей рядом с ним; скачивание не выполняется.')

    @staticmethod
    def _validate_options(options: dict | None) -> dict:
        import pick_model

        if options is None:
            options = {}
        if not isinstance(options, dict):
            raise ValueError('Параметры запуска должны быть объектом.')
        allowed = {'context_tokens', 'gpu_layers', 'gpu_backend', 'threads', 'batch_size',
                   'kv_quant', 'flash_attention', 'mmproj_enabled', 'smartcache_slots',
                   'jinja_mode', 'executable_path'}
        if set(options) - allowed:
            raise ValueError('Передан неподдерживаемый параметр запуска.')
        context = options.get('context_tokens', 8192)
        if (not isinstance(context, int) or isinstance(context, bool)
                or not pick_model.CTX_MIN <= context <= pick_model.CTX_MAX
                or context % pick_model.CTX_STEP):
            raise ValueError('Контекст должен быть кратен 256 и находиться в диапазоне 512–32768.')
        layers = options.get('gpu_layers', 'auto')
        if layers != 'auto' and (not isinstance(layers, int) or isinstance(layers, bool) or not 0 <= layers <= 99):
            raise ValueError('GPU offload: выберите авторасчёт или целое число слоёв от 0 до 99.')
        backend = options.get('gpu_backend', 'auto')
        if not isinstance(backend, str) or backend not in {'auto', 'cuda', 'vulkan', 'cpu'}:
            raise ValueError('Поддерживаются backend auto, CUDA, Vulkan или CPU.')
        threads = options.get('threads', 4)
        if not isinstance(threads, int) or isinstance(threads, bool) or not 1 <= threads <= 256:
            raise ValueError('Число потоков должно быть от 1 до 256.')
        batch = options.get('batch_size', 512)
        if not isinstance(batch, int) or isinstance(batch, bool) or not 8 <= batch <= 8192:
            raise ValueError('Размер batch должен быть от 8 до 8192.')
        kv_quant = options.get('kv_quant', 1)
        if not isinstance(kv_quant, int) or isinstance(kv_quant, bool) or kv_quant not in {0, 1, 2}:
            raise ValueError('KV-квантизация должна быть 0 (F16), 1 (Q8) или 2 (Q4).')
        smartcache = options.get('smartcache_slots', 2)
        if not isinstance(smartcache, int) or isinstance(smartcache, bool) or not 0 <= smartcache <= 8:
            raise ValueError('SmartCache должен быть целым числом от 0 до 8.')
        flash = options.get('flash_attention', True)
        mmproj = options.get('mmproj_enabled', True)
        if not isinstance(flash, bool) or not isinstance(mmproj, bool):
            raise ValueError('Переключатели Flash Attention и mmproj должны быть логическими.')
        jinja = options.get('jinja_mode', 'auto')
        if not isinstance(jinja, str) or jinja not in {'auto', 'on', 'off'}:
            raise ValueError('Jinja: auto, on или off.')
        executable = options.get('executable_path', '')
        if not isinstance(executable, str) or len(executable) > 2048 or '\x00' in executable:
            raise ValueError('Некорректный путь к KoboldCpp.')
        if backend == 'cpu' and layers not in {'auto', 0}:
            raise ValueError('Для CPU выберите авто или 0 GPU-слоёв.')
        return {'context_tokens': context, 'gpu_layers': layers, 'gpu_backend': backend,
                'threads': threads, 'batch_size': batch, 'kv_quant': kv_quant,
                'flash_attention': flash, 'mmproj_enabled': mmproj,
                'smartcache_slots': smartcache, 'jinja_mode': jinja,
                'executable_path': executable}

    @staticmethod
    def _build_command(model: Path, executable: Path, options: dict, port: int) -> tuple[list[str], int, list[str]]:
        import pick_model

        context = options['context_tokens']
        warnings = []
        if options['gpu_layers'] == 'auto':
            plan = pick_model.plan(model, context, models_directory=model.parent)
            layers = int(plan.get('layers', 0))
            if not plan.get('vram_known'):
                layers = 0
                warnings.append('VRAM не измерена; авторасчёт выбрал CPU (0 GPU-слоёв).')
            if not plan.get('ram_known'):
                warnings.append('RAM не измерена; авторасчёт не подтверждает безопасную загрузку.')
        else:
            layers = options['gpu_layers']
        backend = options['gpu_backend']
        if backend == 'cpu':
            layers = 0
        args = [str(executable)]
        if backend == 'auto':
            if executable.name.lower() == 'koboldcpp-oldpc.exe':
                args += ['--usevulkan', '--failsafe']
            else:
                args += ['--usecuda']
        elif backend == 'cuda':
            args += ['--usecuda']
        elif backend == 'vulkan':
            args += ['--usevulkan']
            if executable.name.lower() == 'koboldcpp-oldpc.exe':
                args += ['--failsafe']
        args += ['--model', str(model.resolve(strict=True))]
        projector = (pick_model.find_mmproj(model, respect_setting=False, models_directory=model.parent)
                     if options['mmproj_enabled'] else None)
        if projector:
            inspection = inspect_gguf_file(projector)
            if inspection.get('valid'):
                args += ['--mmproj', str(projector.resolve(strict=True)), '--mmprojcpu']
            else:
                warnings.append(f'mmproj «{projector.name[:255]}» не подключён: {inspection["diagnostic"]}')
        elif options['mmproj_enabled']:
            candidates = [path for path in model.parent.glob('*.gguf') if pick_model.is_mmproj_file(path.name)]
            if candidates:
                warnings.append('mmproj не был подключён: совпадающий файл не найден в безопасном виде.')
        args += ['--gpulayers', str(layers), '--contextsize', str(context),
                 '--quantkv', str(options['kv_quant']), '--batchsize', str(options['batch_size']),
                 '--threads', str(options['threads']), '--smartcache', str(options['smartcache_slots'])]
        if options['flash_attention']:
            args.append('--flashattention')
        jinja = options['jinja_mode'] == 'on' or (
            options['jinja_mode'] == 'auto' and re.search(r'qwen3\.8', model.name, re.IGNORECASE) is not None)
        if jinja:
            args.append('--jinja')
        args += ['--host', '127.0.0.1', '--port', str(port)]
        return args, layers, warnings

    def _endpoint_state(self, current_base_url: str) -> dict:
        ports = []
        current_port = _loopback_port(current_base_url)
        if current_port is not None:
            ports.append(current_port)
        if PRIMARY_PORT not in ports:
            ports.append(PRIMARY_PORT)
        for port in ports:
            if self._readiness_probe(port):
                return {'state': 'running_external', 'origin': 'external_or_unmanaged',
                        'port': port, 'can_start': False, 'can_stop': False,
                        'message': 'На локальном порту уже отвечает сервер, не запущенный этим Desktop. Он остаётся нетронутым; модель не переключается.'}
            if self._port_probe(port):
                return {'state': 'port_in_use_unmanaged', 'origin': 'external_or_unmanaged',
                        'port': port, 'can_start': False, 'can_stop': False,
                        'message': 'Локальный порт занят, но сервер не идентифицирован. Не запускаю второй экземпляр и не завершаю процесс.'}
        executable_available = self._executable_available(self.models_directory())
        return {'state': 'stopped', 'origin': 'none', 'port': PRIMARY_PORT,
                'can_start': executable_available, 'can_stop': False,
                'executable_available': executable_available,
                'message': ('Готов к явному запуску выбранной модели.' if executable_available else
                            'KoboldCpp не включён в Desktop. Для запуска нужен существующий KoboldCpp.exe; установка/скачивание не выполняется.')}

    def _executable_available(self, models_directory: Path) -> bool:
        names = ('koboldcpp-oldpc.exe', 'koboldcpp.exe')
        return any(_plain_file(directory / name, min_size=1)
                   for directory in (models_directory.parent, self.program_directory, self.data_directory)
                   for name in names)

    def status(self, current_base_url: str = '') -> dict:
        with self._lock:
            process = self._owned_process
            if process is not None:
                code = process.poll()
                if code is not None:
                    self._last_exit_code = code
                    failed_start = self._startup_deadline > 0 and not self._readiness_probe(self._owned_port or PRIMARY_PORT)
                    self._owned_process = None
                    self._owned_port = None
                    self._owned_executable = None
                    self._owned_model = ''
                    self._startup_deadline = 0.0
                    if failed_start:
                        self._last_failure = f'KoboldCpp завершился с кодом {code}; проверьте локальный лог.'
                    base = self._endpoint_state(current_base_url)
                    if failed_start and base['state'] == 'stopped':
                        base.update({'state': 'failed', 'origin': 'none', 'can_start': False,
                                     'message': self._last_failure})
                    elif failed_start:
                        base['launch_warning'] = self._last_failure
                    return base
                port = self._owned_port or PRIMARY_PORT
                if self._readiness_probe(port):
                    return {'state': 'running_owned', 'origin': 'ai_lokai', 'port': port,
                            'model_name': self._owned_model, 'can_start': False, 'can_stop': True,
                            'message': 'KoboldCpp запущен этим экземпляром Ai-lokai.'}
                if time.monotonic() >= self._startup_deadline:
                    self._last_failure = 'KoboldCpp не стал готов за отведённое время; останавливаю только дерево процесса, запущенное этим Desktop.'
                    self._terminate_owned(timeout=2)
                    return {'state': 'failed', 'origin': 'none', 'port': port,
                            'can_start': False, 'can_stop': False, 'message': self._last_failure}
                return {'state': 'starting', 'origin': 'ai_lokai', 'port': port,
                        'model_name': self._owned_model, 'can_start': False, 'can_stop': True,
                        'message': 'Ai-lokai запустил KoboldCpp; ожидается готовность API.'}
            return self._endpoint_state(current_base_url)

    def _validate_model_path(self, model_path: Path) -> Path:
        directory = self.models_directory().resolve(strict=True)
        candidate = Path(model_path)
        if (not candidate.name or candidate.name in {'.', '..'}
                or candidate.parent.resolve(strict=True) != directory):
            raise ValueError('Модель должна находиться непосредственно в выбранной папке.')
        inspection = inspect_gguf_file(candidate)
        if not inspection.get('valid'):
            name = candidate.name[:255]
            raise ValueError(f'Модель «{name}» не прошла проверку: {inspection["diagnostic"]}')
        return candidate.resolve(strict=True)

    def start(self, model_path: Path, options: dict | None = None,
              *, current_base_url: str = '') -> dict:
        if self._platform != 'nt':
            raise RuntimeError('Запуск KoboldCpp доступен только в Windows Desktop; Linux E2E не запускает модель.')
        with self._lock:
            current = self.status(current_base_url)
            if current['state'] == 'running_owned' or current['state'] == 'starting':
                raise RuntimeError('Экземпляр Ai-lokai уже запустил сервер. Остановите его перед новым запуском модели.')
            if current['state'] != 'stopped':
                raise RuntimeError(current.get('message') or 'Сервер или порт уже занят; второй экземпляр не запускается.')
            directory = self.models_directory().resolve(strict=True)
            model = self._validate_model_path(model_path)
            checked = self._validate_options(options)
            executable = self._find_executable(directory, checked['executable_path'])
            args, layers, warnings = self._build_command(model, executable, checked, PRIMARY_PORT)
            # Persist only this Desktop's explicit choice in its data directory.
            checked['gpu_layers_resolved'] = layers
            self._write_settings(models_directory=str(directory), last_launch_options=checked)
            self.data_directory.mkdir(parents=True, exist_ok=True)
            log_directory = self.data_directory / 'server_logs'
            log_directory.mkdir(parents=True, exist_ok=True)
            log_path = log_directory / f'koboldcpp_{PRIMARY_PORT}.log'
            flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0) if self._platform == 'nt' else 0
            try:
                with log_path.open('ab', buffering=0) as log_stream:
                    log_stream.write(f'\n--- Ai-lokai-owned launch {time.strftime("%Y-%m-%d %H:%M:%S")} ---\n'.encode('ascii'))
                    process = self._popen(args, cwd=str(self.data_directory), stdout=log_stream,
                                          stderr=subprocess.STDOUT, close_fds=True, creationflags=flags)
            except OSError as exc:
                self._last_failure = 'Не удалось запустить выбранный KoboldCpp.exe.'
                raise RuntimeError(self._last_failure) from exc
            self._owned_process = process
            self._owned_port = PRIMARY_PORT
            self._owned_model = model.name
            self._owned_executable = executable
            self._startup_deadline = time.monotonic() + STARTUP_TIMEOUT_SECONDS
            self._last_failure = ''
            return {'state': 'starting', 'origin': 'ai_lokai', 'port': PRIMARY_PORT,
                    'model_name': model.name, 'gpu_layers': layers, 'warnings': warnings,
                    'connection_base_url': f'http://127.0.0.1:{PRIMARY_PORT}/v1',
                    'message': 'Запущен выбранный экземпляр; ожидается готовность локального API.'}

    def is_owned_process_running(self) -> bool:
        """Return whether this manager still owns a live child, without probing the API."""
        with self._lock:
            process = self._owned_process
            if process is None:
                return False
            code = process.poll()
            if code is None:
                return True
            self._last_exit_code = code
            self._owned_process = None
            self._owned_port = None
            self._owned_executable = None
            self._owned_model = ''
            self._startup_deadline = 0.0
            return False

    def _terminate_owned(self, timeout: float = 8.0) -> bool:
        process = self._owned_process
        if process is None:
            return False
        try:
            if process.poll() is None:
                tree_stopped = False
                try:
                    tree_stopped = _terminate_process_tree(process, platform=self._platform, timeout=timeout)
                except (OSError, subprocess.SubprocessError):
                    tree_stopped = False
                if not tree_stopped and process.poll() is None:
                    process.terminate()
                process.wait(timeout=timeout)
            self._last_exit_code = process.poll()
            return process.poll() is not None
        except (OSError, subprocess.SubprocessError):
            return False
        finally:
            if process.poll() is not None:
                self._owned_process = None
                self._owned_port = None
                self._owned_executable = None
                self._owned_model = ''
                self._startup_deadline = 0.0

    def stop(self) -> dict:
        with self._lock:
            if self._owned_process is None:
                raise RuntimeError('Этот Desktop не удерживает Popen-процесс сервера; внешний или неидентифицированный процесс не остановлен.')
            if not self._terminate_owned():
                raise RuntimeError('Не удалось остановить дерево процесса Ai-lokai; внешний или неидентифицированный процесс не затронут.')
            if not _wait_for_port_release(self._port_probe, PRIMARY_PORT):
                ready = self._readiness_probe(PRIMARY_PORT)
                return {'state': 'running_external' if ready else 'port_in_use_unmanaged',
                        'origin': 'external_or_unmanaged', 'port': PRIMARY_PORT,
                        'can_stop': False, 'can_start': False,
                        'message': 'Дерево процессов Ai-lokai завершено, но порт 5001 всё ещё занят. Оставшийся или внешний сервер не остановлен автоматически.'}
            return {'state': 'stopped', 'origin': 'none', 'can_stop': False,
                    'can_start': True,
                    'message': 'Остановлено дерево процессов, запущенное этим экземпляром Ai-lokai.'}

    def close(self, *, stop_process: bool = True) -> bool:
        """Release ownership; return whether shutdown succeeded or preservation was requested."""
        with self._lock:
            if self._owned_process is None:
                return True
            if stop_process:
                stopped = self._terminate_owned(timeout=8.0)
                if stopped:
                    stopped = _wait_for_port_release(self._port_probe, PRIMARY_PORT)
                if not stopped:
                    self._last_failure = (
                        'Не удалось подтвердить остановку дерева процессов KoboldCpp этого Desktop '
                        'за отведённое время; сервер может продолжить работу.')
                return stopped
            # The Desktop is closing but the user chose to keep this server alive.
            # Drop our Popen handle without signaling the external process.
            self._owned_process = None
            self._owned_port = None
            self._owned_executable = None
            self._owned_model = ''
            self._startup_deadline = 0.0
            return True
