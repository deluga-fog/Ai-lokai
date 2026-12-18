"""Explicit local GGUF selection and safe ownership of an optional KoboldCpp child.

The module never downloads binaries/models, edits a legacy installation, or
claims ownership from a process name or PID file. A server is controllable only
while this object still holds the Popen handle that launched it.
"""
from __future__ import annotations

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
        if path.suffix.lower() != '.gguf' or not _plain_file(path, min_size=8):
            return False
        try:
            with path.open('rb') as stream:
                info = os.fstat(stream.fileno())
                current = path.stat(follow_symlinks=False)
                if (info.st_dev, info.st_ino) != (current.st_dev, current.st_ino):
                    return False
                header = stream.read(8)
            return header[:4] == b'GGUF' and int.from_bytes(header[4:8], 'little') > 0
        except OSError:
            return False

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
        if projector and LocalModelLifecycle._valid_gguf(projector):
            args += ['--mmproj', str(projector.resolve(strict=True)), '--mmprojcpu']
        elif options['mmproj_enabled']:
            candidates = [path for path in model.parent.glob('*.gguf') if pick_model.is_mmproj_file(path.name)]
            if candidates:
                warnings.append('mmproj не был подключён: файл отсутствует, повреждён или не совпадает по имени.')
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
                    self._last_failure = 'KoboldCpp не стал готов за отведённое время; останавливаю только сохранённый Popen-процесс.'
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
        if not self._valid_gguf(candidate):
            raise ValueError('Модель недоступна или не прошла проверку GGUF-заголовка.')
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

    def _terminate_owned(self, timeout: float = 8.0) -> bool:
        process = self._owned_process
        if process is None:
            return False
        try:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=timeout)
            self._last_exit_code = process.poll()
            return True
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
                raise RuntimeError('Не удалось штатно остановить сохранённый Popen-процесс Ai-lokai; внешний процесс не затронут.')
            return {'state': 'stopped', 'origin': 'none', 'can_stop': False,
                    'can_start': not self._port_probe(PRIMARY_PORT),
                    'message': 'Остановлен только процесс, запущенный этим экземпляром Ai-lokai.'}

    def close(self) -> None:
        """Stop only a direct child whose live Popen handle this object still owns."""
        with self._lock:
            if self._owned_process is not None:
                self._terminate_owned(timeout=8.0)
