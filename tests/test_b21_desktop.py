"""B2.1 unit checks; no Windows, GPU, browser or model is required."""
import tempfile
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
        manager.close.assert_called_once()
        server.server_close.assert_called_once()
        web.agent_core._release_agent_instance.assert_called_once()
        backend.close()
        web.agent_core._release_agent_instance.assert_called_once()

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


if __name__ == '__main__': unittest.main()
