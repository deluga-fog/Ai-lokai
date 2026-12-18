"""Windows-only PyWebView shell; backend runs in the same owned process."""
from __future__ import annotations

import ctypes
import json
import os
from pathlib import Path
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
    def __init__(self, webview_module):
        self._webview = webview_module
        self._window = None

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


class DesktopBackend:
    def __init__(self, web):
        self.web = web
        self.server = None
        self.manager = None
        self.thread = None
        self.claimed = False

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

    def close(self):
        if self.manager is not None:
            if self.server is not None:
                self.manager.begin_shutdown(self.server)
                if self.thread is not None:
                    self.thread.join(timeout=5)
            self.manager.close()
            self.manager = None
        if self.server is not None:
            self.server.server_close()
            self.server = None
        if self.thread is not None:
            self.thread.join(timeout=5)
            self.thread = None
        if self.claimed:
            self.web.agent_core._release_agent_instance()
            self.claimed = False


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
        native_api = DesktopNativeApi(webview)
        window = webview.create_window('Ai-lokai', url, min_size=(800, 600), js_api=native_api,
                                       **_geometry(geometry))
        native_api._window = window
        def save_window():
            try:
                geometry.write_text(json.dumps({'x':window.x, 'y':window.y, 'width':window.width, 'height':window.height}), encoding='utf-8')
            except (OSError, TypeError, ValueError):
                pass
        window.events.closing += save_window
        webview.start(gui='edgechromium', private_mode=False, storage_path=str(data / 'webview'))
        return 0
    except Exception as exc:
        _message(f'Не удалось запустить Desktop: {exc}\nПроверьте WebView2, доступ к папке и порт 18765.')
        return 1
    finally:
        if backend is not None:
            backend.close()
        if mutex:
            ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(mutex))


if __name__ == '__main__':
    raise SystemExit(main())
