"""Optional Windows PDH GPU counters. No subprocesses or NVIDIA dependency.

Values are system-wide. Compute is the busiest observed physical compute
engine after summing its per-process counters, not a single process's usage.
"""
from __future__ import annotations

import ctypes
import math
import re
from ctypes import wintypes


def summarize_gpu_counters(shared_rows, engine_rows):
    """Summarize named valid PDH instances; absent counters remain unknown."""
    adapters = {}
    for name, value in shared_rows:
        if not isinstance(name, str) or not name.lower().startswith('luid_'):
            continue
        if isinstance(value, (int, float)) and math.isfinite(value) and value >= 0:
            adapters[name.casefold()] = value
    engines = {}
    pattern = re.compile(r'^(?:pid_\d+_)?(luid_.+?_phys_\d+_eng_\d+)_engtype_compute(?:_\d+)?$', re.I)
    for name, value in engine_rows:
        match = pattern.fullmatch(name) if isinstance(name, str) else None
        if match and isinstance(value, (int, float)) and math.isfinite(value) and value >= 0:
            key = match.group(1).casefold()
            engines[key] = engines.get(key, 0) + value
    return {'shared_gpu_bytes': int(sum(adapters.values())) if adapters else None,
            'gpu_compute_percent': min(100.0, max(engines.values())) if engines else None}


class _ValueUnion(ctypes.Union):
    _fields_ = [('long_value', wintypes.LONG), ('double_value', ctypes.c_double),
                ('large_value', ctypes.c_longlong), ('string_value', wintypes.LPCWSTR)]


class _CounterValue(ctypes.Structure):
    _fields_ = [('status', wintypes.DWORD), ('value', _ValueUnion)]


class _CounterItem(ctypes.Structure):
    _fields_ = [('name', wintypes.LPWSTR), ('formatted', _CounterValue)]


class WindowsGpuCounters:
    def __init__(self):
        self.pdh = ctypes.WinDLL('pdh', use_last_error=True)
        self.pdh.PdhOpenQueryW.argtypes = [wintypes.LPCWSTR, ctypes.c_size_t, ctypes.POINTER(ctypes.c_void_p)]
        self.pdh.PdhAddEnglishCounterW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR, ctypes.c_size_t, ctypes.POINTER(ctypes.c_void_p)]
        self.pdh.PdhCollectQueryData.argtypes = [ctypes.c_void_p]
        self.pdh.PdhGetFormattedCounterArrayW.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
        self.pdh.PdhCloseQuery.argtypes = [ctypes.c_void_p]
        self.query = ctypes.c_void_p()
        self.counters = {}
        if self.pdh.PdhOpenQueryW(None, 0, ctypes.byref(self.query)) != 0:
            raise OSError('PDH query unavailable')
        for key, path in [('shared', r'\GPU Adapter Memory(*)\Shared Usage'),
                          ('engine', r'\GPU Engine(*)\Utilization Percentage')]:
            counter = ctypes.c_void_p()
            if self.pdh.PdhAddEnglishCounterW(self.query, path, 0, ctypes.byref(counter)) == 0:
                self.counters[key] = counter
        if not self.counters:
            self.close()
            raise OSError('GPU performance counters unavailable')
        self.pdh.PdhCollectQueryData(self.query)  # prime rate counters

    def _rows(self, name):
        counter = self.counters.get(name)
        if not counter:
            return []
        size, count = wintypes.DWORD(), wintypes.DWORD()
        status = self.pdh.PdhGetFormattedCounterArrayW(counter, 0x00000200, ctypes.byref(size), ctypes.byref(count), None)
        if (status & 0xffffffff) != 0x800007d2 or not 0 < size.value <= 4 * 1024 * 1024:
            return []
        buffer = ctypes.create_string_buffer(size.value)
        status = self.pdh.PdhGetFormattedCounterArrayW(counter, 0x00000200, ctypes.byref(size), ctypes.byref(count), buffer)
        if status != 0 or count.value > size.value // ctypes.sizeof(_CounterItem):
            return []
        items = ctypes.cast(buffer, ctypes.POINTER(_CounterItem))
        return [(items[i].name, items[i].formatted.value.double_value) for i in range(count.value)
                if items[i].formatted.status in (0, 1) and items[i].name]

    def sample(self):
        if not self.query or self.pdh.PdhCollectQueryData(self.query) != 0:
            return {'shared_gpu_bytes': None, 'gpu_compute_percent': None}
        return summarize_gpu_counters(self._rows('shared'), self._rows('engine'))

    def close(self):
        if self.query:
            self.pdh.PdhCloseQuery(self.query)
            self.query = ctypes.c_void_p()
