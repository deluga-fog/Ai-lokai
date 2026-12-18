"""Bounded, nonblocking system-wide resource sampler; optional backends."""
from __future__ import annotations

from collections import deque
import os
import threading
import time


class ResourceSampler:
    def __init__(self, *, psutil_module=None, nvml_module=None, interval=1.0, history=120):
        self.psutil = psutil_module
        self.nvml = nvml_module
        self.interval = interval
        self.samples = deque(maxlen=history)
        self.lock = threading.Lock()
        self.stop_event = threading.Event()
        self.thread = None
        self.device = None
        self.windows_gpu = None
        if os.name == 'nt':
            try:
                from windows_gpu_counters import WindowsGpuCounters
                self.windows_gpu = WindowsGpuCounters()
            except Exception:
                self.windows_gpu = None
        if self.nvml is not None:
            try:
                self.nvml.nvmlInit()
                self.device = self.nvml.nvmlDeviceGetHandleByIndex(0)
            except Exception:
                self.device = None
        if self.psutil is not None:
            try:
                self.psutil.cpu_percent(None)
                self.process = self.psutil.Process(os.getpid())
                self.process.cpu_percent(None)
            except Exception:
                self.process = None
        else:
            self.process = None

    @classmethod
    def optional(cls):
        try:
            import psutil
        except Exception:
            psutil = None
        try:
            import pynvml
        except Exception:
            pynvml = None
        return cls(psutil_module=psutil, nvml_module=pynvml)

    def sample(self):
        result = {'timestamp': time.time(), 'cpu_percent': None, 'cpu_mhz': None,
                  'ram_used': None, 'ram_total': None, 'gpu_percent': None,
                  'gpu_compute_percent': None, 'vram_used': None, 'vram_total': None,
                  'shared_gpu_bytes': None, 'gpu_temp_c': None, 'gpu_watts': None,
                  'app_ram_bytes': None, 'app_cpu_percent': None}
        def read(key, fn):
            try:
                value = fn()
                if value is not None and isinstance(value, (int, float)) and value >= 0:
                    result[key] = value
            except Exception:
                pass
        p = self.psutil
        if p:
            read('cpu_percent', lambda: p.cpu_percent(None))
            read('cpu_mhz', lambda: p.cpu_freq().current)
            read('ram_used', lambda: p.virtual_memory().used)
            read('ram_total', lambda: p.virtual_memory().total)
        if self.process:
            read('app_ram_bytes', lambda: self.process.memory_info().rss)
            read('app_cpu_percent', lambda: self.process.cpu_percent(None))
        if self.windows_gpu is not None:
            try:
                values = self.windows_gpu.sample()
                for key in ('shared_gpu_bytes', 'gpu_compute_percent'):
                    value = values.get(key)
                    if isinstance(value, (int, float)) and value >= 0:
                        result[key] = value
            except Exception:
                pass
        if self.device is not None:
            n, d = self.nvml, self.device
            read('gpu_percent', lambda: n.nvmlDeviceGetUtilizationRates(d).gpu)
            read('vram_used', lambda: n.nvmlDeviceGetMemoryInfo(d).used)
            read('vram_total', lambda: n.nvmlDeviceGetMemoryInfo(d).total)
            read('gpu_temp_c', lambda: n.nvmlDeviceGetTemperature(d, n.NVML_TEMPERATURE_GPU))
            read('gpu_watts', lambda: n.nvmlDeviceGetPowerUsage(d) / 1000.0)
        with self.lock:
            self.samples.append(result)
        return result

    def snapshot(self):
        with self.lock:
            return {'scope': 'system', 'samples': list(self.samples)}

    def start(self):
        if self.thread is None:
            def loop():
                while not self.stop_event.is_set():
                    self.sample()
                    self.stop_event.wait(self.interval)
            self.thread = threading.Thread(target=loop, name='resource-sampler', daemon=True)
            self.thread.start()
        return self

    def close(self):
        self.stop_event.set()
        if self.thread is not None:
            self.thread.join(timeout=2)
        if self.windows_gpu is not None:
            try: self.windows_gpu.close()
            except Exception: pass
        if self.nvml is not None:
            try: self.nvml.nvmlShutdown()
            except Exception: pass
