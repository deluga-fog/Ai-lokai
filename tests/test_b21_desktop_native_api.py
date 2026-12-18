"""Synthetic tests for the native folder-dialog bridge; no Windows dialog opens."""
import unittest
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


if __name__ == '__main__':
    unittest.main()
