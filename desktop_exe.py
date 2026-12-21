"""Windows-only PyWebView shell; backend runs in the same owned process."""
from __future__ import annotations

import ctypes
import json
import os
from pathlib import Path
import re
import stat
import sys
import threading
import time
import urllib.request

from b2_launch import b2_environment
from desktop_data import desktop_data_directory


def _message(text):
    if os.name == 'nt':
        ctypes.windll.user32.MessageBoxW(None, str(text), 'Ai-lokai', 0x10)
    else:
        print(text, file=sys.stderr)


_IDYES = 6
_IDNO = 7
_MB_YESNO = 0x00000004
_MB_ICONQUESTION = 0x00000020
_MB_DEFBUTTON1 = 0x00000000
_MB_SETFOREGROUND = 0x00010000
_STOP_SERVER_DIALOG_TITLE = 'Ai-lokai'
_STOP_SERVER_DIALOG_TEXT = (
    'Завершить работу сервера?\n\n'
    'Да — остановить сервер, запущенный этим экземпляром.\n'
    'Нет — закрыть окно, оставив этот сервер работать.\n'
    'Внешние и неидентифицированные серверы не завершаются.'
)
_WM_KEYDOWN = 0x0100
_WM_USER = 0x0400
_DM_SETDEFID = _WM_USER + 1
_MSGF_DIALOGBOX = 0
_WH_MSGFILTER = -1
_GA_ROOT = 2
_VK_LEFT, _VK_UP, _VK_RIGHT, _VK_DOWN = 0x25, 0x26, 0x27, 0x28
_ARROW_KEYS = frozenset((_VK_LEFT, _VK_UP, _VK_RIGHT, _VK_DOWN))


def _arrow_confirmation_target(current_button: int, key: int) -> int | None:
    """Return the opposite Yes/No button for an arrow; other keys pass through."""
    if key not in _ARROW_KEYS:
        return None
    return _IDNO if current_button != _IDNO else _IDYES


def _move_confirmation_focus(user32, dialog, key: int) -> bool:
    yes_button = user32.GetDlgItem(dialog, _IDYES)
    no_button = user32.GetDlgItem(dialog, _IDNO)
    if not yes_button or not no_button:
        return False
    current_id = _IDNO if user32.GetFocus() == no_button else _IDYES
    target_id = _arrow_confirmation_target(current_id, key)
    if target_id is None:
        return False
    target = no_button if target_id == _IDNO else yes_button
    # Changing focus alone does not change a message box's Enter action.
    user32.SendMessageW(dialog, _DM_SETDEFID, target_id, 0)
    user32.SetFocus(target)
    return True


def _native_yes_no_dialog(message: str, title: str, *, user32=None, kernel32=None) -> int:
    """Show a default-Yes Win32 message box; arrow keys move its default to the other choice."""
    if user32 is None or kernel32 is None:
        windll = ctypes.windll
        user32 = windll.user32 if user32 is None else user32
        kernel32 = windll.kernel32 if kernel32 is None else kernel32

    hook_callback_type = getattr(ctypes, 'WINFUNCTYPE', ctypes.CFUNCTYPE)(
        ctypes.c_ssize_t, ctypes.c_int, ctypes.c_size_t, ctypes.c_ssize_t)

    class WinPoint(ctypes.Structure):
        _fields_ = [('x', ctypes.c_long), ('y', ctypes.c_long)]

    class WinMessage(ctypes.Structure):
        _fields_ = [('hwnd', ctypes.c_void_p), ('message', ctypes.c_uint),
                    ('wParam', ctypes.c_size_t), ('lParam', ctypes.c_ssize_t),
                    ('time', ctypes.c_uint), ('pt', WinPoint)]

    user32.MessageBoxW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p,
                                   ctypes.c_wchar_p, ctypes.c_uint]
    user32.MessageBoxW.restype = ctypes.c_int
    user32.FindWindowW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]
    user32.FindWindowW.restype = ctypes.c_void_p
    user32.GetAncestor.argtypes = [ctypes.c_void_p, ctypes.c_uint]
    user32.GetAncestor.restype = ctypes.c_void_p
    user32.GetDlgItem.argtypes = [ctypes.c_void_p, ctypes.c_int]
    user32.GetDlgItem.restype = ctypes.c_void_p
    user32.GetFocus.argtypes = []
    user32.GetFocus.restype = ctypes.c_void_p
    user32.SetFocus.argtypes = [ctypes.c_void_p]
    user32.SetFocus.restype = ctypes.c_void_p
    user32.SendMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint,
                                    ctypes.c_size_t, ctypes.c_ssize_t]
    user32.SendMessageW.restype = ctypes.c_ssize_t
    user32.SetWindowsHookExW.argtypes = [ctypes.c_int, hook_callback_type,
                                         ctypes.c_void_p, ctypes.c_uint]
    user32.SetWindowsHookExW.restype = ctypes.c_void_p
    user32.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int,
                                      ctypes.c_size_t, ctypes.c_ssize_t]
    user32.CallNextHookEx.restype = ctypes.c_ssize_t
    user32.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]
    user32.UnhookWindowsHookEx.restype = ctypes.c_int
    kernel32.GetCurrentThreadId.argtypes = []
    kernel32.GetCurrentThreadId.restype = ctypes.c_uint

    hook_handle = None

    @hook_callback_type
    def filter_dialog_keys(code, message_kind, message_pointer):
        if code >= 0 and message_kind == _MSGF_DIALOGBOX and message_pointer:
            native_message = ctypes.cast(
                ctypes.c_void_p(message_pointer), ctypes.POINTER(WinMessage)).contents
            if (native_message.message == _WM_KEYDOWN
                    and native_message.wParam in _ARROW_KEYS
                    and not (native_message.lParam & (1 << 30))):
                dialog = user32.FindWindowW(None, title)
                root = user32.GetAncestor(native_message.hwnd, _GA_ROOT)
                if dialog and root == dialog and _move_confirmation_focus(
                        user32, dialog, native_message.wParam):
                    return 1
        return user32.CallNextHookEx(hook_handle, code, message_kind, message_pointer)

    hook_handle = user32.SetWindowsHookExW(
        _WH_MSGFILTER, filter_dialog_keys, None, kernel32.GetCurrentThreadId())
    flags = _MB_YESNO | _MB_ICONQUESTION | _MB_DEFBUTTON1 | _MB_SETFOREGROUND
    try:
        return user32.MessageBoxW(None, message, title, flags)
    finally:
        if hook_handle:
            user32.UnhookWindowsHookEx(hook_handle)


def _confirm_stop_local_model_server() -> bool:
    """Ask before closing; failed prompts fail safe to stopping our owned child."""
    if os.name != 'nt':
        return True
    try:
        result = _native_yes_no_dialog(_STOP_SERVER_DIALOG_TEXT, _STOP_SERVER_DIALOG_TITLE)
    except Exception as exc:
        _message(f'Не удалось показать подтверждение закрытия ({type(exc).__name__}); '
                 'будет остановлен только сервер, запущенный этим экземпляром Ai-lokai.')
        return True
    # Only an explicit No preserves the server; errors/other results keep Yes as the safe default.
    return result != _IDNO


def _confirm_close_if_owned_server_running(backend) -> bool:
    """Avoid prompting for external servers or when this Desktop owns no live child."""
    if backend is None or not backend.has_running_owned_model_server():
        return True
    return _confirm_stop_local_model_server()


def claim_mutex():
    kernel = ctypes.windll.kernel32
    kernel.CreateMutexW.restype = ctypes.c_void_p
    handle = kernel.CreateMutexW(None, False, 'Local\\Ai-lokai-B21-Desktop')
    if not handle:
        raise OSError('Не удалось создать блокировку экземпляра.')
    if kernel.GetLastError() == 183:
        kernel.CloseHandle(ctypes.c_void_p(handle))
        raise RuntimeError('Ai-lokai уже запущен.')
    return handle


class DesktopNativeApi:
    """Native folder/file pickers; choosing a path never launches or copies anything."""
    def __init__(self, webview_module, manager=None, agent_core_module=None, *,
                 platform_name=None, open_folder=None):
        self._webview = webview_module
        self._manager = manager
        self._agent_core = agent_core_module
        self._window = None
        self._platform_name = platform_name or os.name
        self._open_folder = open_folder

    def choose_model_directory(self):
        window = self._window
        dialog = getattr(self._webview, 'FOLDER_DIALOG', None)
        if window is None or dialog is None:
            return ''
        try:
            selected = window.create_file_dialog(dialog, allow_multiple=False)
            if isinstance(selected, (list, tuple)):
                selected = selected[0] if selected else ''
            return str(selected) if selected else ''
        except Exception:
            return ''

    def choose_blender_executable(self):
        """Let the user select one Blender executable; selecting it never launches it."""
        window = self._window
        dialog = getattr(self._webview, 'OPEN_DIALOG', None)
        if window is None or dialog is None:
            return ''
        try:
            selected = window.create_file_dialog(dialog, allow_multiple=False)
            if isinstance(selected, (list, tuple)):
                selected = selected[0] if selected else ''
            return str(selected) if selected else ''
        except Exception:
            return ''

    def open_chat_workspace(self, session_id):
        """Open only the active chat's verified workspace in File Explorer."""
        if self._platform_name != 'nt' or self._manager is None or self._agent_core is None:
            return {'ok': False, 'message': 'Открытие папки доступно только в окне Desktop на Windows.'}
        if not isinstance(session_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,100}', session_id):
            return {'ok': False, 'message': 'Некорректный идентификатор чата.'}
        try:
            with self._manager.lock:
                session = self._manager.session
                if str(session.get('id', '')) != session_id:
                    return {'ok': False, 'message': 'Сначала выберите нужный чат.'}
                root_value = session.get('workspace_root') or self._agent_core.AGENT_WORKSPACE_DIR
                root = Path(root_value).expanduser()
                workspace = Path(str(session.get('cwd', ''))).expanduser()
                if not root.is_absolute() or not workspace.is_absolute():
                    return {'ok': False, 'message': 'Папка чата не является абсолютным путём.'}
                root_info = root.lstat()
                work_info = workspace.lstat()
                reparse = getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0x400)
                if (not stat.S_ISDIR(root_info.st_mode) or stat.S_ISLNK(root_info.st_mode)
                        or bool(getattr(root_info, 'st_file_attributes', 0) & reparse)
                        or not stat.S_ISDIR(work_info.st_mode) or stat.S_ISLNK(work_info.st_mode)
                        or bool(getattr(work_info, 'st_file_attributes', 0) & reparse)):
                    return {'ok': False, 'message': 'Папка чата недоступна или является ссылкой.'}
                resolved_root = root.resolve(strict=True)
                resolved_workspace = workspace.resolve(strict=True)
                if (resolved_workspace.parent != resolved_root or resolved_workspace.name != session_id
                        or resolved_workspace != root / session_id):
                    return {'ok': False, 'message': 'Папка не совпадает с рабочей папкой текущего чата.'}
            opener = self._open_folder or getattr(os, 'startfile', None)
            if not callable(opener):
                return {'ok': False, 'message': 'Проводник Windows недоступен.'}
            opener(str(resolved_workspace))
            return {'ok': True, 'message': 'Папка текущего чата открыта.'}
        except (OSError, RuntimeError, TypeError, ValueError):
            return {'ok': False, 'message': 'Не удалось открыть проверенную папку текущего чата.'}


class DesktopBackend:
    def __init__(self, web):
        self.web = web
        self.server = None
        self.manager = None
        self.thread = None
        self.claimed = False
        self.close_error = None

    def start(self):
        core = self.web.agent_core
        if not core._claim_agent_instance():
            raise RuntimeError('Ядро уже запущено в этой копии.')
        self.claimed = True
        try:
            core.ensure_agent_workspace()
            core.ensure_skill_files()
            self.manager = self.web.WebManager()
            self.server = self.web._create_server(self.manager)
            self.thread = threading.Thread(target=self.server.serve_forever, kwargs={'poll_interval':0.1}, daemon=True)
            self.thread.start()
            url = f'http://127.0.0.1:{self.server.server_port}/desktop/'
            for _ in range(40):
                try:
                    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                    with opener.open(url, timeout=0.5) as response:
                        if response.status == 200:
                            return url
                except OSError:
                    time.sleep(.1)
            raise RuntimeError('Локальное ядро не ответило при запуске.')
        except BaseException:
            self.close()
            raise

    def has_running_owned_model_server(self) -> bool:
        manager = self.manager
        lifecycle = getattr(manager, 'local_model_lifecycle', None) if manager is not None else None
        if lifecycle is None:
            return False
        try:
            return bool(lifecycle.is_owned_process_running())
        except Exception:
            # When ownership cannot be inspected, ask rather than silently stopping a possible child.
            return True

    def close(self, *, stop_local_model: bool = True) -> bool:
        """Stop this Desktop's HTTP runtime and optionally its owned model server."""
        manager = self.manager
        if manager is not None:
            if self.server is not None:
                try:
                    manager.begin_shutdown(self.server)
                except Exception:
                    self.close_error = self.close_error or 'Не удалось штатно отправить сигнал закрытия HTTP runtime Desktop.'
                if self.thread is not None:
                    try:
                        self.thread.join(timeout=5)
                    except Exception:
                        self.close_error = self.close_error or 'Не удалось дождаться потока HTTP runtime Desktop.'
            try:
                model_stopped = manager.close(stop_local_model=stop_local_model)
                if stop_local_model and model_stopped is False:
                    self.close_error = (getattr(manager, 'local_model_shutdown_error', None)
                                        or 'Не удалось подтвердить остановку локального сервера модели; он может продолжить работу.')
            except Exception as exc:
                self.close_error = self.close_error or (
                    f'Не удалось корректно закрыть backend Desktop ({type(exc).__name__}); '
                    'локальный сервер модели может продолжить работу.')
            finally:
                self.manager = None
        if self.server is not None:
            try:
                self.server.server_close()
            except Exception:
                self.close_error = self.close_error or 'Не удалось закрыть HTTP-сокет Desktop.'
            self.server = None
        if self.thread is not None:
            try:
                self.thread.join(timeout=5)
            except Exception:
                self.close_error = self.close_error or 'Не удалось дождаться потока HTTP runtime Desktop.'
            self.thread = None
        if self.claimed:
            try:
                self.web.agent_core._release_agent_instance()
            except Exception:
                self.close_error = self.close_error or 'Не удалось освободить блокировку ядра Ai-lokai.'
            self.claimed = False
        return self.close_error is None


def _geometry(path):
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        width, height = int(data['width']), int(data['height'])
        if not (800 <= width <= 7680 and 600 <= height <= 4320):
            raise ValueError()
        x, y = int(data['x']), int(data['y'])
        # Avoid an unrecoverable window far outside any normal desktop.
        if not (-7680 <= x <= 7680 and -4320 <= y <= 4320):
            raise ValueError()
        return dict(width=width, height=height, x=x, y=y)
    except (OSError, ValueError, KeyError, TypeError):
        return dict(width=1360, height=850)


def main():
    if os.name != 'nt':
        _message('Оконная версия предназначена для Windows и требует WebView2.')
        return 1
    mutex = None
    backend = None
    stop_local_model = True
    try:
        mutex = claim_mutex()
        root = Path(sys.executable if getattr(sys, 'frozen', False) else __file__).resolve().parent
        old = Path(r'D:\AI').resolve()
        if root == old or old in root.parents:
            raise RuntimeError('Запустите B2.1 из отдельного каталога, не из D:\\AI.')
        env = b2_environment(root, dict(os.environ))
        data = desktop_data_directory(root, dict(os.environ))
        env.update({'AI_RESOURCE_MONITOR':'1', 'AI_WEB_NO_BROWSER':'1', 'AI_DESKTOP_WINDOWED':'1',
                    'AI_DATA_DIR': str(data), 'AI_CHAT_DIR': str(data / 'chats'),
                    'AGENT_WORKSPACE_DIR': str(data / 'workspaces'), 'AI_PERMISSIONS': str(data / 'permissions.json')})
        os.environ.clear(); os.environ.update(env)
        os.chdir(root)
        # PyInstaller windowed builds have no standard streams; the agent uses
        # isatty() and logging, so give it inert file objects, not a console.
        if sys.stdin is None: sys.stdin = open(os.devnull, 'r', encoding='utf-8')
        if sys.stdout is None: sys.stdout = open(os.devnull, 'w', encoding='utf-8')
        if sys.stderr is None: sys.stderr = open(os.devnull, 'w', encoding='utf-8')
        import web_app
        import webview
        backend = DesktopBackend(web_app)
        url = backend.start()
        webview.settings['OPEN_EXTERNAL_LINKS_IN_BROWSER'] = False
        geometry = data / 'window.json'
        native_api = DesktopNativeApi(webview, backend.manager, web_app.agent_core)
        window = webview.create_window('Ai-lokai', url, min_size=(800, 600), js_api=native_api,
                                       **_geometry(geometry))
        native_api._window = window
        def save_window():
            try:
                geometry.write_text(json.dumps({'x':window.x, 'y':window.y, 'width':window.width, 'height':window.height}), encoding='utf-8')
            except (OSError, TypeError, ValueError):
                pass
        def confirm_close():
            nonlocal stop_local_model
            save_window()
            stop_local_model = _confirm_close_if_owned_server_running(backend)
            return True

        window.events.closing += confirm_close
        webview.start(gui='edgechromium', private_mode=False, storage_path=str(data / 'webview'))
        return 0
    except Exception as exc:
        _message(f'Не удалось запустить Desktop: {exc}\nПроверьте WebView2, доступ к папке и порт 18765.')
        return 1
    finally:
        try:
            if backend is not None and not backend.close(stop_local_model=stop_local_model):
                _message(backend.close_error or
                         'Не удалось подтвердить остановку принадлежащего Ai-lokai сервера; он может продолжить работу.')
        finally:
            if mutex:
                ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(mutex))


if __name__ == '__main__':
    raise SystemExit(main())
