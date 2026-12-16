# -*- coding: utf-8 -*-
"""Shared process and PID helpers used by the Windows launchers."""
import os
import subprocess
import urllib.error
import urllib.request
from pathlib import Path


def process_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        try:
            import ctypes
            kernel32 = ctypes.windll.kernel32
            kernel32.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
            kernel32.OpenProcess.restype = ctypes.c_void_p
            kernel32.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
            kernel32.GetExitCodeProcess.restype = ctypes.c_int
            kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
            handle = kernel32.OpenProcess(0x1000, False, pid)
            if not handle:
                return False
            code = ctypes.c_ulong()
            ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
            kernel32.CloseHandle(handle)
            return bool(ok and code.value == 259)
        except Exception:
            try:
                result = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"],
                                        capture_output=True, text=True, timeout=5)
                return str(pid) in result.stdout
            except Exception:
                return False
    try:
        os.kill(pid, 0)
        stat = Path(f"/proc/{pid}/stat")
        if stat.exists():
            try:
                if stat.read_text(encoding="ascii").split()[2] == "Z":
                    return False
            except (OSError, IndexError):
                pass
        return True
    except OSError:
        return False



def read_pid(path: Path) -> int:
    try:
        return int(path.read_text(encoding="ascii").strip())
    except (OSError, ValueError):
        return 0



def legacy_agent_running() -> bool:
    if os.name != "nt":
        return False
    command = ('Get-CimInstance Win32_Process | Where-Object { $_.ProcessId -ne $PID -and '
               '$_.CommandLine -match "(?i)agent[.]py" } | ForEach-Object { $_.ProcessId }')
    try:
        result = subprocess.run(["powershell.exe", "-NoProfile", "-Command", command],
                                capture_output=True, text=True, timeout=8)
        return any(line.strip().isdigit() for line in result.stdout.splitlines())
    except Exception:
        try:
            result = subprocess.run(["wmic", "process", "get", "CommandLine,ProcessId", "/FORMAT:CSV"],
                                    capture_output=True, text=True, timeout=8)
            return any("agent.py" in line.lower() for line in result.stdout.splitlines())
        except Exception:
            return False




def http_ready(port: int, timeout: float = 1.5, *, user_agent: str | None = None) -> bool:
    """Check KoboldCpp loopback directly, never through a system proxy."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for path in ("/v1/models", "/api/v1/model", "/"):
        try:
            url = f"http://127.0.0.1:{port}{path}"
            request = urllib.request.Request(url, headers={"User-Agent": user_agent}) if user_agent else url
            with opener.open(request, timeout=timeout) as response:
                if 200 <= response.status < 400:
                    return True
        except urllib.error.HTTPError as exc:
            if 200 <= exc.code < 400:
                return True
        except Exception:
            pass
    return False
