"""Synthetic lifecycle safety tests; never launch KoboldCpp or a real model."""
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pick_model
from windows_app.backend import model_lifecycle as model_lifecycle_module
from windows_app.backend.model_lifecycle import LocalModelLifecycle, inspect_gguf_file


def write_gguf(path: Path, version=3):
    path.write_bytes(b'GGUF' + int(version).to_bytes(4, 'little') + b'fixture-header-only')


class FakeProcess:
    def __init__(self, args, **kwargs):
        self.args = list(args)
        self.kwargs = kwargs
        self.exit_code = None
        self.terminated = 0

    def poll(self):
        return self.exit_code

    def terminate(self):
        self.terminated += 1
        self.exit_code = 0

    def wait(self, timeout=None):
        return self.exit_code


class LocalModelLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='model-lifecycle-')
        self.root = Path(self.temp.name)
        self.app_data = self.root / 'desktop-data'
        self.app_data.mkdir()
        self.legacy = self.root / 'D_AI' / 'models'
        self.legacy.mkdir(parents=True)
        self.model = self.legacy / 'fixture-Q4.gguf'
        write_gguf(self.model)
        self.projector = self.legacy / 'mmproj-fixture-F16.gguf'
        write_gguf(self.projector, 2)
        self.exe = self.legacy.parent / 'koboldcpp.exe'
        self.exe.write_bytes(b'not-an-executable-test-fixture')

    def tearDown(self):
        self.temp.cleanup()

    def lifecycle(self, **kwargs):
        return LocalModelLifecycle(self.app_data, self.root / 'desktop-program', self.root / 'default-models', **kwargs)

    def test_existing_model_directory_is_selected_in_desktop_data_without_copy_or_legacy_writes(self):
        original_model = self.model.read_bytes()
        lifecycle = self.lifecycle()
        result = lifecycle.set_models_directory(str(self.legacy))
        self.assertEqual(Path(result['models_directory']), self.legacy.resolve())
        self.assertEqual(lifecycle.models_directory(), self.legacy.resolve())
        config = self.app_data / 'desktop_local_models.json'
        self.assertTrue(config.is_file())
        self.assertEqual(json.loads(config.read_text(encoding='utf-8'))['models_directory'], str(self.legacy.resolve()))
        self.assertEqual(self.model.read_bytes(), original_model)
        self.assertEqual(self.projector.read_bytes()[:8], b'GGUF\x02\x00\x00\x00')
        self.assertEqual(sorted(path.name for path in self.legacy.iterdir()),
                         ['fixture-Q4.gguf', 'mmproj-fixture-F16.gguf'])
        self.assertFalse((self.legacy.parent / 'last_model.txt').exists())

    def test_directory_rejects_missing_paths_symlinks_and_non_absolute_values(self):
        lifecycle = self.lifecycle()
        for value in ('', 'relative/models', str(self.root / 'missing')):
            with self.subTest(value=value), self.assertRaises(ValueError):
                lifecycle.set_models_directory(value)
        linked = self.root / 'models-alias'
        try:
            linked.symlink_to(self.legacy, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest('symlink creation is unavailable')
        with self.assertRaises(ValueError):
            lifecycle.set_models_directory(str(linked))

    def test_gguf_inspection_reports_corruption_access_errors_and_unicode_paths(self):
        unicode_model = self.legacy / 'модель с пробелами-Q4.gguf'
        write_gguf(unicode_model)
        self.assertTrue(inspect_gguf_file(unicode_model)['valid'])
        self.assertTrue(LocalModelLifecycle._valid_gguf(unicode_model))

        empty = self.legacy / 'empty.gguf'
        empty.write_bytes(b'')
        self.assertEqual(inspect_gguf_file(empty)['reason'], 'empty')
        broken = self.legacy / 'broken.gguf'
        broken.write_bytes(b'not a GGUF header')
        broken_result = inspect_gguf_file(broken)
        self.assertEqual(broken_result['reason'], 'invalid_header')
        self.assertIn('заголов', broken_result['diagnostic'].casefold())
        missing = inspect_gguf_file(self.legacy / 'gone.gguf')
        self.assertEqual(missing['reason'], 'disappeared')
        denied = self.legacy / 'denied.gguf'
        write_gguf(denied)
        with mock.patch.object(model_lifecycle_module, '_open_plain_file',
                               side_effect=PermissionError(13, 'access denied')):
            denied_result = inspect_gguf_file(denied)
        self.assertEqual(denied_result['reason'], 'access_denied')
        self.assertEqual(denied_result['system_error']['errno'], 13)

    def test_gguf_inspection_detects_a_real_path_substitution_during_open(self):
        target = self.legacy / 'replace-me.gguf'
        replacement = self.legacy / 'replacement.gguf'
        write_gguf(target, 3)
        write_gguf(replacement, 2)
        original = target.read_bytes()
        replacement_bytes = replacement.read_bytes()
        open_plain = model_lifecycle_module._open_plain_file

        def replace_then_open(path):
            os.replace(replacement, path)
            return open_plain(path)

        with mock.patch.object(model_lifecycle_module, '_open_plain_file', side_effect=replace_then_open):
            result = inspect_gguf_file(target)
        self.assertEqual(result['reason'], 'identity_mismatch')
        self.assertEqual(target.read_bytes(), replacement_bytes)
        self.assertNotEqual(target.read_bytes(), original)

    def test_zero_stat_ids_use_windows_native_path_and_handle_file_ids(self):
        zero = SimpleNamespace(st_dev=0, st_ino=0)
        path = self.model
        with (mock.patch.object(model_lifecycle_module, '_windows_identity_from_path',
                                return_value=(17, b'file-id-00000001')),
              mock.patch.object(model_lifecycle_module, '_windows_identity_from_fd',
                                return_value=(17, b'file-id-00000001'))):
            self.assertTrue(model_lifecycle_module._same_path_descriptor_identity(
                path, zero, zero, 123, platform='nt'))
        with (mock.patch.object(model_lifecycle_module, '_windows_identity_from_path',
                                return_value=(17, b'file-id-00000001')),
              mock.patch.object(model_lifecycle_module, '_windows_identity_from_fd',
                                return_value=(17, b'file-id-00000002'))):
            self.assertFalse(model_lifecycle_module._same_path_descriptor_identity(
                path, zero, zero, 123, platform='nt'))

    def test_launch_arguments_keep_manual_context_backend_offload_and_supported_options(self):
        options = LocalModelLifecycle._validate_options({
            'context_tokens': 6144, 'gpu_layers': 7, 'gpu_backend': 'vulkan',
            'threads': 6, 'batch_size': 256, 'kv_quant': 2, 'smartcache_slots': 3,
            'flash_attention': False, 'mmproj_enabled': True, 'jinja_mode': 'off',
        })
        command, layers, warnings = LocalModelLifecycle._build_command(
            self.model, self.exe, options, 5001)
        self.assertEqual(layers, 7)
        self.assertEqual(warnings, [])
        self.assertEqual(command[0], str(self.exe))
        self.assertIn('--usevulkan', command)
        self.assertNotIn('--usecuda', command)
        self.assertEqual(command[command.index('--model') + 1], str(self.model.resolve()))
        self.assertEqual(command[command.index('--mmproj') + 1], str(self.projector.resolve()))
        self.assertIn('--mmprojcpu', command)
        self.assertEqual(command[command.index('--gpulayers') + 1], '7')
        self.assertEqual(command[command.index('--contextsize') + 1], '6144')
        self.assertEqual(command[command.index('--threads') + 1], '6')
        self.assertEqual(command[command.index('--batchsize') + 1], '256')
        self.assertEqual(command[command.index('--quantkv') + 1], '2')
        self.assertNotIn('--flashattention', command)
        self.assertNotIn('--jinja', command)
        self.assertEqual(command[command.index('--host') + 1], '127.0.0.1')
        self.assertEqual(command[command.index('--port') + 1], '5001')

    def test_auto_offload_uses_legacy_memory_planner_for_selected_directory(self):
        options = LocalModelLifecycle._validate_options({'context_tokens': 4096, 'gpu_layers': 'auto'})
        plan = {'layers': 13, 'vram_known': True, 'ram_known': True}
        with mock.patch.object(pick_model, 'plan', return_value=plan) as planner:
            command, layers, warnings = LocalModelLifecycle._build_command(
                self.model, self.exe, options, 5001)
        self.assertEqual(layers, 13)
        self.assertEqual(warnings, [])
        self.assertEqual(planner.call_args.kwargs['models_directory'], self.legacy)
        self.assertEqual(command[command.index('--gpulayers') + 1], '13')

    def test_unknown_or_external_server_blocks_launch_and_is_never_stopped(self):
        processes = []
        lifecycle = self.lifecycle(
            popen_factory=lambda *args, **kwargs: processes.append(FakeProcess(*args, **kwargs)) or processes[-1],
            platform='nt', readiness_probe=lambda port: port == 5001,
            port_probe=lambda port: False)
        lifecycle.set_models_directory(str(self.legacy))
        status = lifecycle.status('http://127.0.0.1:5001/v1')
        self.assertEqual(status['state'], 'running_external')
        self.assertEqual(status['origin'], 'external_or_unmanaged')
        self.assertFalse(status['can_stop'])
        with self.assertRaises(RuntimeError):
            lifecycle.start(self.model, {'context_tokens': 4096, 'gpu_layers': 0,
                                         'gpu_backend': 'cpu'}, current_base_url='http://127.0.0.1:5001/v1')
        self.assertEqual(processes, [])
        with self.assertRaises(RuntimeError):
            lifecycle.stop()
        self.assertEqual(processes, [])

        occupied = self.lifecycle(
            popen_factory=lambda *args, **kwargs: processes.append(FakeProcess(*args, **kwargs)) or processes[-1],
            platform='nt', readiness_probe=lambda _port: False, port_probe=lambda _port: True)
        occupied.set_models_directory(str(self.legacy))
        self.assertEqual(occupied.status()['state'], 'port_in_use_unmanaged')
        with self.assertRaises(RuntimeError):
            occupied.start(self.model, {'gpu_layers': 0, 'gpu_backend': 'cpu'})
        self.assertEqual(processes, [])

    def test_only_this_objects_live_popen_handle_can_start_and_stop_a_server(self):
        processes = []
        ready = {'value': False}
        lifecycle = self.lifecycle(
            popen_factory=lambda *args, **kwargs: processes.append(FakeProcess(*args, **kwargs)) or processes[-1],
            platform='nt', readiness_probe=lambda _port: ready['value'],
            port_probe=lambda _port: False)
        lifecycle.set_models_directory(str(self.legacy))
        result = lifecycle.start(self.model, {
            'context_tokens': 6144, 'gpu_layers': 0, 'gpu_backend': 'cpu',
            'threads': 3, 'batch_size': 128, 'kv_quant': 1, 'flash_attention': False,
        })
        self.assertEqual(result['state'], 'starting')
        self.assertEqual(result['origin'], 'ai_lokai')
        self.assertEqual(len(processes), 1)
        child = processes[0]
        self.assertEqual(child.kwargs['cwd'], str(self.app_data))
        self.assertEqual(child.args[child.args.index('--contextsize') + 1], '6144')
        self.assertEqual(child.args[child.args.index('--gpulayers') + 1], '0')
        self.assertEqual(lifecycle.status()['state'], 'starting')
        ready['value'] = True
        status = lifecycle.status()
        self.assertEqual(status['state'], 'running_owned')
        self.assertEqual(status['origin'], 'ai_lokai')
        self.assertTrue(status['can_stop'])
        stopped = lifecycle.stop()
        self.assertEqual(stopped['state'], 'stopped')
        self.assertEqual(child.terminated, 1)
        self.assertEqual(len(processes), 1)
        ready['value'] = False
        self.assertEqual(lifecycle.status()['state'], 'stopped')

    def test_new_manager_does_not_claim_or_stop_a_previous_unidentified_process(self):
        old_processes = []
        old = self.lifecycle(
            popen_factory=lambda *args, **kwargs: old_processes.append(FakeProcess(*args, **kwargs)) or old_processes[-1],
            platform='nt', readiness_probe=lambda _port: False, port_probe=lambda _port: False)
        old.set_models_directory(str(self.legacy))
        old.start(self.model, {'gpu_layers': 0, 'gpu_backend': 'cpu'})
        child = old_processes[0]

        new_processes = []
        new = self.lifecycle(
            popen_factory=lambda *args, **kwargs: new_processes.append(FakeProcess(*args, **kwargs)) or new_processes[-1],
            platform='nt', readiness_probe=lambda port: port == 5001, port_probe=lambda _port: True)
        self.assertEqual(new.status()['state'], 'running_external')
        with self.assertRaises(RuntimeError):
            new.stop()
        self.assertEqual(child.terminated, 0)
        self.assertEqual(new_processes, [])
        old.close()
        self.assertEqual(child.terminated, 1)

    def test_close_prompt_state_only_reports_a_live_owned_popen_child(self):
        processes = []
        lifecycle = self.lifecycle(
            popen_factory=lambda *args, **kwargs: processes.append(FakeProcess(*args, **kwargs)) or processes[-1],
            platform='nt', readiness_probe=lambda _port: False, port_probe=lambda _port: False)
        lifecycle.set_models_directory(str(self.legacy))
        self.assertFalse(lifecycle.is_owned_process_running())
        lifecycle.start(self.model, {'gpu_layers': 0, 'gpu_backend': 'cpu'})
        child = processes[0]
        self.assertTrue(lifecycle.is_owned_process_running())
        child.exit_code = 0
        self.assertFalse(lifecycle.is_owned_process_running())
        self.assertIsNone(lifecycle._owned_process)

    def test_close_reports_timeout_instead_of_hiding_a_running_server(self):
        processes = []
        lifecycle = self.lifecycle(
            popen_factory=lambda *args, **kwargs: processes.append(FakeProcess(*args, **kwargs)) or processes[-1],
            platform='nt', readiness_probe=lambda _port: False, port_probe=lambda _port: False)
        lifecycle.set_models_directory(str(self.legacy))
        lifecycle.start(self.model, {'gpu_layers': 0, 'gpu_backend': 'cpu'})
        child = processes[0]
        child.terminate = mock.Mock()
        child.wait = mock.Mock(side_effect=model_lifecycle_module.subprocess.TimeoutExpired('koboldcpp.exe', 8))
        self.assertFalse(lifecycle.close(stop_process=True))
        self.assertIs(lifecycle._owned_process, child)
        self.assertIn('может продолжить работу', lifecycle._last_failure)

    def test_close_can_relinquish_an_owned_server_without_stopping_it(self):
        processes = []
        lifecycle = self.lifecycle(
            popen_factory=lambda *args, **kwargs: processes.append(FakeProcess(*args, **kwargs)) or processes[-1],
            platform='nt', readiness_probe=lambda _port: False, port_probe=lambda _port: False)
        lifecycle.set_models_directory(str(self.legacy))
        lifecycle.start(self.model, {'gpu_layers': 0, 'gpu_backend': 'cpu'})
        child = processes[0]

        lifecycle.close(stop_process=False)
        self.assertEqual(child.terminated, 0, 'No must leave the model server running')
        self.assertIsNone(lifecycle._owned_process, 'the closing Desktop relinquishes its Popen ownership')

        replacement = self.lifecycle(platform='nt', readiness_probe=lambda port: port == 5001,
                                     port_probe=lambda _port: True)
        self.assertEqual(replacement.status()['state'], 'running_external')
        with self.assertRaises(RuntimeError):
            replacement.stop()
        self.assertEqual(child.terminated, 0, 'a later Desktop must not stop an unowned process')

    def test_supported_option_validation_is_strict(self):
        bad_options = (
            {'context_tokens': True}, {'context_tokens': 1000}, {'gpu_layers': -1},
            {'gpu_backend': 'unknown'}, {'threads': 0}, {'batch_size': 1},
            {'kv_quant': 9}, {'flash_attention': 1}, {'gpu_backend': 'cpu', 'gpu_layers': 2},
            {'unexpected': True},
        )
        for options in bad_options:
            with self.subTest(options=options), self.assertRaises(ValueError):
                LocalModelLifecycle._validate_options(options)


if __name__ == '__main__':
    unittest.main()
