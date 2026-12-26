"""B2.1 unit checks; no Windows, GPU, browser or model is required."""
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import agent
import desktop_exe
import desktop_telemetry
import windows_gpu_counters
import web_app


class B21Tests(unittest.TestCase):
    def test_missing_backends_and_bounded_history(self):
        sampler = desktop_telemetry.ResourceSampler(history=3)
        for _ in range(10): sampler.sample()
        data = sampler.snapshot()
        self.assertEqual(len(data['samples']), 3)
        self.assertIsNone(data['samples'][-1]['gpu_percent'])
        self.assertIsNone(data['samples'][-1]['ram_used'])
        self.assertIsNone(data['samples'][-1]['shared_gpu_bytes'])
        sampler.close()

    def test_repeated_resource_samples_do_not_grow_history_unbounded(self):
        import gc
        import tracemalloc
        sampler = desktop_telemetry.ResourceSampler(history=120)
        tracemalloc.start()
        try:
            for _ in range(1000): sampler.sample()
            gc.collect(); baseline = tracemalloc.get_traced_memory()[0]
            for _ in range(10000): sampler.sample()
            gc.collect(); after = tracemalloc.get_traced_memory()[0]
            self.assertEqual(len(sampler.snapshot()['samples']), 120)
            self.assertLess(after - baseline, 1_000_000)
        finally:
            tracemalloc.stop(); sampler.close()

    def test_partial_nvml_failure_preserves_other_metrics(self):
        nvml = mock.Mock()
        nvml.nvmlDeviceGetUtilizationRates.return_value.gpu = 86
        nvml.nvmlDeviceGetMemoryInfo.return_value.used = 400
        nvml.nvmlDeviceGetMemoryInfo.return_value.total = 600
        nvml.nvmlDeviceGetTemperature.side_effect = RuntimeError('unsupported')
        nvml.nvmlDeviceGetPowerUsage.return_value = 42000
        sampler = desktop_telemetry.ResourceSampler(nvml_module=nvml)
        sample = sampler.sample()
        self.assertEqual(sample['gpu_percent'], 86)
        self.assertEqual(sample['vram_total'], 600)
        self.assertEqual(sample['gpu_watts'], 42)
        self.assertIsNone(sample['gpu_temp_c'])
        self.assertIsNone(sample['gpu_compute_percent'])
        sampler.close(); nvml.nvmlShutdown.assert_called_once()

    def test_windows_pdh_aggregates_shared_and_busy_compute_engines(self):
        shared = [('luid_0x00_0xaa_phys_0', 512), ('luid_0x00_0xbb_phys_0', 128), ('_Total', 640)]
        engines = [('pid_1_luid_0x00_0xaa_phys_0_eng_1_engtype_Compute', 30),
                   ('pid_2_luid_0x00_0xaa_phys_0_eng_1_engtype_Compute', 20),
                   ('pid_3_luid_0x00_0xaa_phys_0_eng_2_engtype_Compute', 25),
                   ('pid_4_luid_0x00_0xaa_phys_0_eng_3_engtype_3D', 99)]
        values = windows_gpu_counters.summarize_gpu_counters(shared, engines)
        self.assertEqual(values['shared_gpu_bytes'], 640)
        self.assertEqual(values['gpu_compute_percent'], 50)
        self.assertEqual(windows_gpu_counters.summarize_gpu_counters([], []),
                         {'shared_gpu_bytes':None, 'gpu_compute_percent':None})

    def test_pdh_partial_failure_is_unavailable_and_does_not_hide_cpu(self):
        p = mock.Mock(); p.cpu_percent.return_value = 31
        sampler = desktop_telemetry.ResourceSampler(psutil_module=p)
        sampler.windows_gpu = mock.Mock()
        sampler.windows_gpu.sample.side_effect = OSError('counter unavailable')
        result = sampler.sample()
        self.assertEqual(result['cpu_percent'], 31)
        self.assertIsNone(result['shared_gpu_bytes'])
        self.assertIsNone(result['gpu_compute_percent'])
        gpu = sampler.windows_gpu
        sampler.close()
        gpu.close.assert_called_once()

    def test_no_gpu_or_no_nvml_does_not_break_cpu(self):
        p = mock.Mock()
        p.cpu_percent.return_value = 25
        p.cpu_freq.side_effect = OSError('missing')
        p.virtual_memory.return_value.used = 8
        p.virtual_memory.return_value.total = 32
        n = mock.Mock(); n.nvmlInit.side_effect = RuntimeError('no GPU')
        sampler = desktop_telemetry.ResourceSampler(psutil_module=p, nvml_module=n)
        sample = sampler.sample()
        self.assertEqual(sample['cpu_percent'], 25)
        self.assertEqual(sample['ram_used'], 8)
        self.assertIsNone(sample['cpu_mhz'])
        self.assertIsNone(sample['gpu_percent'])
        sampler.close()

    def test_known_tokens_not_sse_fragments_determine_speed(self):
        progress = agent._StreamProgress()
        progress.started = 10
        progress.first_at = 11
        progress.last_at = 13
        progress.ttft = 1
        progress.tokens = 20
        progress.tokens_exact = True
        progress.chunks = 4
        events = []
        with mock.patch.object(agent.time, 'perf_counter', return_value=15), \
             mock.patch.object(agent, '_ui_event', side_effect=lambda kind, **kw: events.append((kind, kw))), \
             mock.patch.object(agent.LIVE_AREA, 'clear'):
            progress.done()
        metrics = next(data for kind, data in events if kind == 'generation_metrics')
        self.assertEqual(metrics['completion_tokens'], 20)
        self.assertEqual(metrics['approx_generation_tps'], 5)
        self.assertEqual(metrics['first_chunk_seconds'], 1)
        self.assertEqual(metrics['elapsed_seconds'], 5)

    def test_live_speed_uses_incremental_usage_not_chunks_or_characters(self):
        progress = agent._StreamProgress()
        events = []
        with mock.patch.object(agent.time, 'perf_counter', side_effect=[10.0, 12.0, 13.0]), \
             mock.patch.object(agent, '_ui_event', side_effect=lambda kind, **kw: events.append((kind, kw))):
            progress.observe_usage(10)
            progress.observe_usage(30)
            progress.observe_usage(5)  # provider count reset: do not report negative speed
        self.assertNotIn('current_tps', events[0][1])
        self.assertEqual(events[1][1]['current_tps'], 10.0)
        self.assertNotIn('current_tps', events[2][1])
        self.assertEqual(events[1][1]['completion_tokens'], 30)

    def test_metrics_are_reattached_to_saved_history(self):
        session = {'messages':[{'role':'system','content':''}, {'role':'user','content':'question'},
                               {'role':'assistant','content':'answer'}], 'ui_details':[{
             'answer_hash':web_app._hash_text('answer'), 'usage':{'completion_tokens':20},
             'metrics':{'elapsed_seconds':5.0,'approx_generation_tps':5.0}, 'finish_reason':'stop'}]}
        details = web_app._history_for_ui(session)[-1]['details']
        self.assertEqual(details['metrics']['elapsed_seconds'], 5)
        self.assertEqual(details['usage']['completion_tokens'], 20)
        self.assertEqual(details['finish_reason'], 'stop')

    def test_legacy_delegation_and_reviewer_are_rendered_as_cancelled_archive(self):
        call = '<tool>' + json.dumps({'name':'run_agent','args':{'task':'old task'}}, ensure_ascii=False) + '</tool>'
        session = {
            'id':'legacy', 'interaction_mode':'Chat',
            'agent_migration':{'delegation_reviewer':'owner-cancelled'},
            'messages':[
                {'role':'system','content':'old prompt'},
                {'role':'user','content':'old request'},
                {'role':'assistant','content':call},
                {'role':'tool','content':'Результат инструмента run_agent: archived result'},
                {'role':'assistant','content':'old answer'},
            ],
            'ui_details':[{'answer_hash':web_app._hash_text('old answer'),
                           'review':'Historical Reviewer note',
                           'tools':[{'name':'run_agent','args':{'task':'old task'},
                                     'status':'owner-cancelled','result':'archived result'}]}],
        }
        original = json.loads(json.dumps(session['ui_details'], ensure_ascii=False))
        visible = web_app._history_for_ui(session)
        answer = next(item for item in visible if item.get('content') == 'old answer')
        trace = next(tool for tool in answer['details']['tools'] if tool.get('name') == 'run_agent')
        self.assertEqual(trace['status'], 'owner-cancelled')
        self.assertTrue(trace['archived'])
        self.assertIn('ИСТОРИЧЕСКИЙ РЕЗУЛЬТАТ (не возобновляется)', trace['result'])
        self.assertEqual(answer['details']['review'], 'Historical Reviewer note')
        self.assertTrue(answer['details']['review_archived'])
        self.assertEqual(session['ui_details'], original, 'projection must not rewrite archived user history')
        frontend_root = Path(agent.__file__).resolve().parent / 'windows_app' / 'frontend'
        activity = (frontend_root / 'services' / 'activity.mjs').read_text(encoding='utf-8')
        desktop_live = (frontend_root / 'services' / 'desktop-live.js').read_text(encoding='utf-8')
        self.assertIn('Архивный вызов субагента', activity)
        self.assertIn('Архивный результат Reviewer · миграция отменена', desktop_live)
        self.assertNotIn("case 'review_result'", activity + desktop_live)
        self.assertNotIn("case 'review_status'", activity + desktop_live)

    def test_native_legacy_delegation_call_and_result_render_as_archived_history(self):
        session = {
            'id':'native-legacy',
            'messages':[
                {'role':'system','content':'legacy system'},
                {'role':'user','content':'historical request'},
                {'role':'assistant','content':None,'tool_calls':[{
                    'id':'legacy-native-call','type':'function','function':{
                        'name':'run_agent','arguments':'{"task":"native legacy task"}'}}]},
                {'role':'tool','tool_call_id':'legacy-native-call','name':'run_agent',
                 'content':'native legacy child result'},
                {'role':'assistant','content':'parent answer'},
            ],
        }
        original_messages = json.loads(json.dumps(session['messages'], ensure_ascii=False))
        visible = web_app._history_for_ui(session)
        answer = next(item for item in visible if item.get('content') == 'parent answer')
        self.assertEqual(len(answer['details']['tools']), 1)
        trace = answer['details']['tools'][0]
        self.assertEqual(trace['id'], 'legacy-native-call')
        self.assertEqual(trace['status'], 'owner-cancelled')
        self.assertTrue(trace['archived'])
        self.assertEqual(trace['args'], {'task':'native legacy task'})
        self.assertIn('ИСТОРИЧЕСКИЙ РЕЗУЛЬТАТ (не возобновляется)', trace['result'])
        self.assertIn('native legacy child result', trace['result'])
        self.assertEqual(session['messages'], original_messages)

    def test_retired_reviewer_events_are_ignored_by_the_web_history_path(self):
        manager = object.__new__(web_app.WebManager)
        manager.lock = threading.RLock()
        manager.busy = True
        manager.active_request = ('chat-1','request-1')
        manager.turn_details = {'reviews':[]}
        manager.hub = mock.Mock()
        manager.on_agent_event({'type':'review_result','verdict':'ok',
                                '_request_identity':('chat-1','request-1')})
        manager.on_agent_event({'type':'review_status','status':'started',
                                '_request_identity':('chat-1','request-1')})
        self.assertEqual(manager.turn_details['reviews'], [])
        manager.hub.publish.assert_not_called()

    def test_limit_persists_and_busy_rejects_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            m = object.__new__(web_app.WebManager)
            import threading
            m.lock = threading.RLock(); m.busy = False
            m.generation_limit_file = Path(tmp) / 'config.json'
            with mock.patch.object(agent, 'MAX_ANSWER_TOKENS', -1):
                self.assertEqual(m.set_generation_limit(512), 512)
                self.assertEqual(agent.MAX_ANSWER_TOKENS, 512)
                m.busy = True
                with self.assertRaises(RuntimeError): m.set_generation_limit(1024)
                self.assertIn('512', m.generation_limit_file.read_text())
                m.busy = False
                self.assertIsNone(m.set_generation_limit(None))
                self.assertEqual(agent.MAX_ANSWER_TOKENS, -1)
                with self.assertRaises(ValueError): m.set_generation_limit(True)

    def test_close_stops_only_owned_backend(self):
        web = mock.Mock()
        backend = desktop_exe.DesktopBackend(web)
        backend.manager = mock.Mock()
        backend.server = mock.Mock()
        backend.thread = mock.Mock()
        backend.claimed = True
        manager, server = backend.manager, backend.server
        backend.close()
        manager.begin_shutdown.assert_called_once_with(server)
        manager.close.assert_called_once_with(stop_local_model=True)
        server.server_close.assert_called_once()
        web.agent_core._release_agent_instance.assert_called_once()
        backend.close()
        web.agent_core._release_agent_instance.assert_called_once()

    def test_close_confirmation_is_skipped_without_a_live_owned_server(self):
        backend = desktop_exe.DesktopBackend(mock.Mock())
        with mock.patch.object(desktop_exe, '_confirm_stop_local_model_server') as prompt:
            self.assertTrue(desktop_exe._confirm_close_if_owned_server_running(backend))
            prompt.assert_not_called()

        backend.manager = mock.Mock()
        backend.manager.local_model_lifecycle = mock.Mock()
        backend.manager.local_model_lifecycle.is_owned_process_running.return_value = False
        with mock.patch.object(desktop_exe, '_confirm_stop_local_model_server') as prompt:
            self.assertTrue(desktop_exe._confirm_close_if_owned_server_running(backend))
            prompt.assert_not_called()

        backend.manager.local_model_lifecycle.is_owned_process_running.return_value = True
        with mock.patch.object(desktop_exe, '_confirm_stop_local_model_server', return_value=False) as prompt:
            self.assertFalse(desktop_exe._confirm_close_if_owned_server_running(backend))
            prompt.assert_called_once_with()

    def test_close_can_leave_model_server_running_while_desktop_backend_stops(self):
        web = mock.Mock()
        backend = desktop_exe.DesktopBackend(web)
        backend.manager = mock.Mock()
        backend.server = mock.Mock()
        backend.thread = mock.Mock()
        manager, server = backend.manager, backend.server
        backend.close(stop_local_model=False)
        manager.begin_shutdown.assert_called_once_with(server)
        manager.close.assert_called_once_with(stop_local_model=False)
        server.server_close.assert_called_once()

    def test_close_exposes_model_server_shutdown_failure_for_user_warning(self):
        web = mock.Mock()
        backend = desktop_exe.DesktopBackend(web)
        backend.manager = mock.Mock()
        manager = backend.manager
        manager.close.return_value = False
        manager.local_model_shutdown_error = 'KoboldCpp не остановился за 8 секунд.'
        backend.server = mock.Mock()
        self.assertFalse(backend.close(stop_local_model=True))
        self.assertEqual(backend.close_error, 'KoboldCpp не остановился за 8 секунд.')
        manager.close.assert_called_once_with(stop_local_model=True)

    def test_web_manager_passes_the_close_choice_to_its_model_lifecycle(self):
        for stop_local_model in (True, False):
            with self.subTest(stop_local_model=stop_local_model):
                manager = object.__new__(web_app.WebManager)
                manager.lock = threading.RLock()
                manager.closed = False
                manager.busy = False
                manager.turn_thread = None
                manager.restart_exit = False
                manager.permission_condition = threading.Condition()
                manager.pending_permissions = {}
                manager.session = {}
                manager.local_model_lifecycle = mock.Mock()
                manager.local_model_lifecycle.close.return_value = not stop_local_model
                with mock.patch.object(web_app.agent_core, 'save_session'):
                    with mock.patch.object(web_app.agent_core, '_set_agent_activity'):
                        with mock.patch.object(web_app, '_CORE_OWNER', None):
                            result = manager.close(stop_local_model=stop_local_model)
                manager.local_model_lifecycle.close.assert_called_once_with(
                    stop_process=stop_local_model)
                self.assertEqual(result, not stop_local_model)
                if stop_local_model:
                    self.assertIn('таймаут', manager.local_model_shutdown_error)

    def test_close_prompt_defaults_to_yes_and_arrows_switch_current_choice(self):
        self.assertEqual(desktop_exe._IDYES, 6)
        self.assertEqual(desktop_exe._arrow_confirmation_target(
            desktop_exe._IDYES, desktop_exe._VK_RIGHT), desktop_exe._IDNO)
        self.assertEqual(desktop_exe._arrow_confirmation_target(
            desktop_exe._IDYES, desktop_exe._VK_DOWN), desktop_exe._IDNO)
        self.assertEqual(desktop_exe._arrow_confirmation_target(
            desktop_exe._IDNO, desktop_exe._VK_LEFT), desktop_exe._IDYES)
        self.assertEqual(desktop_exe._arrow_confirmation_target(
            desktop_exe._IDNO, desktop_exe._VK_UP), desktop_exe._IDYES)
        self.assertIsNone(desktop_exe._arrow_confirmation_target(
            desktop_exe._IDNO, 0x0D), 'Enter is handled by the button currently marked default')

        focus_api = mock.Mock()
        focus_api.GetDlgItem.side_effect = lambda _dialog, button: {
            desktop_exe._IDYES: 101, desktop_exe._IDNO: 102}[button]
        focus_api.GetFocus.return_value = 101
        self.assertTrue(desktop_exe._move_confirmation_focus(
            focus_api, 100, desktop_exe._VK_RIGHT))
        focus_api.SendMessageW.assert_called_once_with(
            100, desktop_exe._DM_SETDEFID, desktop_exe._IDNO, 0)
        focus_api.SetFocus.assert_called_once_with(102)
        focus_api.reset_mock()
        focus_api.GetFocus.return_value = 102
        self.assertTrue(desktop_exe._move_confirmation_focus(
            focus_api, 100, desktop_exe._VK_LEFT))
        focus_api.SendMessageW.assert_called_once_with(
            100, desktop_exe._DM_SETDEFID, desktop_exe._IDYES, 0)
        focus_api.SetFocus.assert_called_once_with(101)
        focus_api.reset_mock()
        self.assertFalse(desktop_exe._move_confirmation_focus(
            focus_api, 100, 0x0D), 'Enter confirms the currently selected default button')
        focus_api.SendMessageW.assert_not_called()

        user32, kernel32 = mock.Mock(), mock.Mock()
        user32.SetWindowsHookExW.return_value = None
        user32.MessageBoxW.return_value = desktop_exe._IDNO
        result = desktop_exe._native_yes_no_dialog(
            'prompt', 'title', user32=user32, kernel32=kernel32)
        self.assertEqual(result, desktop_exe._IDNO)
        flags = user32.MessageBoxW.call_args.args[3]
        self.assertTrue(flags & desktop_exe._MB_YESNO)
        self.assertTrue(flags & desktop_exe._MB_ICONQUESTION)
        self.assertEqual(flags & 0x0003, desktop_exe._MB_DEFBUTTON1)
        self.assertEqual(user32.SetWindowsHookExW.call_args.args[0], desktop_exe._WH_MSGFILTER)

    def test_close_confirmation_preserves_only_explicit_no(self):
        with mock.patch.object(desktop_exe.os, 'name', 'nt'):
            with mock.patch.object(desktop_exe, '_native_yes_no_dialog',
                                   return_value=desktop_exe._IDNO) as dialog:
                self.assertFalse(desktop_exe._confirm_stop_local_model_server())
                self.assertIn('Нет — закрыть окно', dialog.call_args.args[0])
        with mock.patch.object(desktop_exe.os, 'name', 'nt'):
            with mock.patch.object(desktop_exe, '_native_yes_no_dialog',
                                   return_value=desktop_exe._IDYES):
                self.assertTrue(desktop_exe._confirm_stop_local_model_server())
        with mock.patch.object(desktop_exe.os, 'name', 'nt'):
            with mock.patch.object(desktop_exe, '_native_yes_no_dialog',
                                   side_effect=OSError('dialog')):
                with mock.patch.object(desktop_exe, '_message'):
                    self.assertTrue(desktop_exe._confirm_stop_local_model_server())

    def test_duplicate_windows_mutex_is_rejected_and_handle_closed(self):
        kernel = mock.Mock()
        kernel.CreateMutexW.return_value = 42
        kernel.GetLastError.return_value = 183
        fake_windll = mock.Mock(kernel32=kernel)
        with mock.patch.object(desktop_exe.ctypes, 'windll', fake_windll, create=True):
            with self.assertRaisesRegex(RuntimeError, 'уже запущен'):
                desktop_exe.claim_mutex()
        kernel.CloseHandle.assert_called_once()

    def test_geometry_invalid_falls_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'window.json'
            self.assertEqual(desktop_exe._geometry(path), {'width':1360,'height':850})
            path.write_text('{"x":4,"y":8,"width":1200,"height":800}')
            self.assertEqual(desktop_exe._geometry(path)['x'], 4)

    def test_frameless_resize_style_removes_caption_and_keeps_window_controls(self):
        window = mock.Mock()
        window.native.Handle.ToInt64.return_value = 321
        user32 = mock.Mock()
        user32.GetWindowLongW.return_value = 0x00CF0000
        user32.SetWindowPos.return_value = 1

        style = desktop_exe._apply_frameless_resize_style(window, user32=user32)

        self.assertEqual(user32.GetWindowLongW.call_args.args, (321, desktop_exe._GWL_STYLE))
        self.assertEqual(user32.SetWindowLongW.call_args.args[2], style)
        self.assertEqual(style & desktop_exe._WS_CAPTION, 0)
        self.assertTrue(style & desktop_exe._WS_THICKFRAME)
        self.assertTrue(style & desktop_exe._WS_SYSMENU)
        self.assertTrue(style & desktop_exe._WS_MINIMIZEBOX)
        self.assertTrue(style & desktop_exe._WS_MAXIMIZEBOX)
        user32.SetWindowPos.assert_called_once_with(
            321, None, 0, 0, 0, 0,
            desktop_exe._SWP_NOSIZE | desktop_exe._SWP_NOMOVE | desktop_exe._SWP_NOZORDER
            | desktop_exe._SWP_NOACTIVATE | desktop_exe._SWP_FRAMECHANGED,
        )


if __name__ == '__main__': unittest.main()
