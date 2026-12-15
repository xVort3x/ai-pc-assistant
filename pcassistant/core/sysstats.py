"""System dashboard data. Windows via ctypes, optional psutil when it happens to be installed."""
from __future__ import annotations

import ctypes
import os
import shutil
import sys
import time
from dataclasses import dataclass


@dataclass
class Stats:
    cpu_percent: float | None = None
    cpu_count: int = 0
    mem_used: int | None = None
    mem_total: int | None = None
    disk_used: int | None = None
    disk_total: int | None = None
    disk_root: str = ""
    battery_percent: int | None = None
    battery_plugged: bool | None = None
    net_sent: int | None = None
    net_recv: int | None = None
    uptime_seconds: int | None = None
    processes: int | None = None


def human_bytes(n: float | int | None) -> str:
    if n is None:
        return "—"
    n = float(n)
    for unit, f in (("TB", 1024 ** 4), ("GB", 1024 ** 3), ("MB", 1024 ** 2), ("KB", 1024)):
        if n >= f:
            return f"{n / f:.1f} {unit}"
    return f"{n:.0f} B"


def human_uptime(seconds: int | None) -> str:
    if seconds is None:
        return "—"
    d, rem = divmod(int(seconds), 86400)
    h, rem = divmod(rem, 3600)
    m, _s = divmod(rem, 60)
    if d:
        return f"{d}d {h}h"
    if h:
        return f"{h}h {m}m"
    return f"{m}m"


# ---- Windows helpers -----------------------------------------------------
class _FILETIME(ctypes.Structure):
    _fields_ = [("dwLowDateTime", ctypes.c_ulong), ("dwHighDateTime", ctypes.c_ulong)]


class _MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]


class _POWERSTATUS(ctypes.Structure):
    _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte),
                ("BatteryLifePercent", ctypes.c_ubyte), ("Reserved1", ctypes.c_ubyte),
                ("BatteryLifeTime", ctypes.c_ulong), ("BatteryFullLifeTime", ctypes.c_ulong)]


def _ft(value: _FILETIME) -> int:
    return (int(value.dwHighDateTime) << 32) | int(value.dwLowDateTime)


def _windows_cpu() -> float | None:
    idle, kernel, user = _FILETIME(), _FILETIME(), _FILETIME()
    fn = ctypes.windll.kernel32.GetSystemTimes  # type: ignore[attr-defined]
    if not fn(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
        return None
    i, k, u = _ft(idle), _ft(kernel), _ft(user)
    total = k + u
    if total <= 0:
        return None
    return round(max(0.0, min(100.0, (total - i) * 100.0 / total)), 1)


def _windows_memory() -> tuple[int | None, int | None]:
    st = _MEMORYSTATUSEX()
    st.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):  # type: ignore[attr-defined]
        return None, None
    total = int(st.ullTotalPhys)
    return max(0, total - int(st.ullAvailPhys)), total


def _windows_battery() -> tuple[int | None, bool | None]:
    st = _POWERSTATUS()
    if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(st)):  # type: ignore[attr-defined]
        return None, None
    pct = int(st.BatteryLifePercent)
    return (None if pct == 255 else pct), st.ACLineStatus == 1


def _windows_uptime() -> int | None:
    try:
        fn = ctypes.windll.kernel32.GetTickCount64  # type: ignore[attr-defined]
        fn.restype = ctypes.c_ulonglong
        return int(fn() // 1000)
    except Exception:
        return None


def _psutil():
    try:
        import psutil  # type: ignore
        return psutil
    except Exception:
        return None


def snapshot() -> Stats:
    """Best-effort system snapshot. Individual fields are None when unavailable."""
    s = Stats(cpu_count=os.cpu_count() or 0)
    ps = _psutil()
    if ps is not None:
        try:
            s.cpu_percent = round(float(ps.cpu_percent(interval=None)), 1)
        except Exception:
            pass
        try:
            vm = ps.virtual_memory()
            s.mem_used, s.mem_total = int(vm.used), int(vm.total)
        except Exception:
            pass
        try:
            s.processes = len(ps.pids())
        except Exception:
            pass
        try:
            net = ps.net_io_counters()
            s.net_sent, s.net_recv = int(net.bytes_sent), int(net.bytes_recv)
        except Exception:
            pass
        try:
            s.uptime_seconds = max(0, int(time.time() - ps.boot_time()))
        except Exception:
            pass

    if sys.platform == "win32":
        if s.cpu_percent is None:
            try:
                s.cpu_percent = _windows_cpu()
            except Exception:
                pass
        if s.mem_total is None:
            try:
                s.mem_used, s.mem_total = _windows_memory()
            except Exception:
                pass
        if s.battery_percent is None:
            try:
                s.battery_percent, s.battery_plugged = _windows_battery()
            except Exception:
                pass
        if s.uptime_seconds is None:
            try:
                s.uptime_seconds = _windows_uptime()
            except Exception:
                pass

    root = os.environ.get("SystemDrive", "C:") + ("\\" if sys.platform == "win32" else "/")
    try:
        du = shutil.disk_usage(root)
        s.disk_used, s.disk_total, s.disk_root = int(du.used), int(du.total), root
    except Exception:
        pass
    return s
