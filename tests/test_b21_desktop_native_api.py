"""Synthetic tests for the native folder-dialog bridge; no Windows dialog opens."""
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from desktop_exe import DesktopNativeApi


class DesktopNativeApiTests(unittest.TestCase):
    def setUp(self):
        self.webview = Mock()
        self.webview.FOLDER_DIALOG = 2
        self.webview.OPEN_DIALOG = 1
        self.api = DesktopNativeApi(self.webview)

    def test_accepts_pywebview_string_result_without_truncating_path(self):
        self.api._window = Mock()
        self.api._window.create_file_dialog.return_value = r'D:\AI\models'
        self.assertEqual(self.api.choose_model_directory(), r'D:\AI\models')
        self.api._window.create_file_dialog.assert_called_once_with(2, allow_multiple=False)

    def test_accepts_single_item_sequence_and_cancel_results(self):
        window = Mock()
        window.create_file_dialog.side_effect = ([r'D:\AI\models'], [], None)
        self.api._window = window
        self.assertEqual(self.api.choose_model_directory(), r'D:\AI\models')
        self.assertEqual(self.api.choose_model_directory(), '')
        self.assertEqual(self.api.choose_model_directory(), '')

    def test_unavailable_dialog_or_window_is_a_safe_cancel(self):
        self.assertEqual(self.api.choose_model_directory(), '')
        self.api._window = Mock()
        self.api._window.create_file_dialog.side_effect = OSError('dialog unavailable')
        self.assertEqual(self.api.choose_model_directory(), '')
        self.api._window = None
        del self.webview.FOLDER_DIALOG
        self.assertEqual(self.api.choose_model_directory(), '')

    def test_native_window_controls_minimize_toggle_close_and_track_state(self):
        self.assertFalse(self.api.minimize_window())
        self.assertFalse(self.api.toggle_maximize_window())
        self.assertFalse(self.api.close_window())

        window = Mock()
        self.api._window = window
        self.assertTrue(self.api.minimize_window())
        window.minimize.assert_called_once_with()
        self.assertFalse(self.api.is_window_maximized())

        self.assertTrue(self.api.toggle_maximize_window())
        window.maximize.assert_called_once_with()
        self.assertTrue(self.api.is_window_maximized())
        self.assertFalse(self.api.toggle_maximize_window())
        window.restore.assert_called_once_with()
        self.assertFalse(self.api.is_window_maximized())

        self.api._mark_window_maximized()
        self.assertTrue(self.api.is_window_maximized())
        self.api._mark_window_restored()
        self.assertFalse(self.api.is_window_maximized())
        self.assertTrue(self.api.close_window())
        window.destroy.assert_called_once_with()

    def test_blender_file_dialog_returns_one_selected_path_or_cancel(self):
        self.api._window = Mock()
        self.api._window.create_file_dialog.side_effect = (
            r'C:\Program Files\Blender Foundation\Blender 4.2\blender.exe',
            [r'C:\Program Files\Blender Foundation\Blender 4.3\blender.exe'],
            [], None,
        )
        self.assertEqual(self.api.choose_blender_executable(),
                         r'C:\Program Files\Blender Foundation\Blender 4.2\blender.exe')
        self.assertEqual(self.api.choose_blender_executable(),
                         r'C:\Program Files\Blender Foundation\Blender 4.3\blender.exe')
        self.assertEqual(self.api.choose_blender_executable(), '')
        self.assertEqual(self.api.choose_blender_executable(), '')
        self.api._window.create_file_dialog.assert_called_with(1, allow_multiple=False)

    def test_open_chat_workspace_opens_only_verified_current_session_folder(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / 'workspace root'
            workspace = root / 'chat_123'
            workspace.mkdir(parents=True)
            manager = SimpleNamespace(lock=threading.RLock(), session={
                'id': 'chat_123', 'cwd': str(workspace), 'workspace_root': str(root),
            })
            core = SimpleNamespace(AGENT_WORKSPACE_DIR=root)
            open_folder = Mock()
            api = DesktopNativeApi(self.webview, manager, core, platform_name='nt', open_folder=open_folder)
            self.assertEqual(api.open_chat_workspace('chat_123'),
                             {'ok': True, 'message': 'Папка текущего чата открыта.'})
            open_folder.assert_called_once_with(str(workspace.resolve()))
            self.assertFalse(api.open_chat_workspace('other')['ok'])
            open_folder.assert_called_once()

    def test_open_chat_workspace_rejects_out_of_root_and_is_unavailable_outside_windows(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / 'root'; root.mkdir()
            outside = Path(temp) / 'outside'; outside.mkdir()
            manager = SimpleNamespace(lock=threading.RLock(), session={
                'id': 'chat_123', 'cwd': str(outside), 'workspace_root': str(root),
            })
            core = SimpleNamespace(AGENT_WORKSPACE_DIR=root)
            open_folder = Mock()
            api = DesktopNativeApi(self.webview, manager, core, platform_name='nt', open_folder=open_folder)
            self.assertFalse(api.open_chat_workspace('chat_123')['ok'])
            open_folder.assert_not_called()
            api = DesktopNativeApi(self.webview, manager, core, platform_name='posix', open_folder=open_folder)
            self.assertFalse(api.open_chat_workspace('chat_123')['ok'])
            open_folder.assert_not_called()


if __name__ == '__main__':
    unittest.main()
