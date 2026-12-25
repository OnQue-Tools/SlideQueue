"""
monitors.py — Enumerate connected Windows displays.

Returns 1-based position indices for UI labels, and device_num extracted
from the Windows device name (e.g. \\\\.\\DISPLAYn) which matches PowerPoint's
DisplayMonitor property.
Uses ctypes/Win32 so no extra dependencies are needed.
"""
from __future__ import annotations

import ctypes
import re
from ctypes import wintypes
from typing import NamedTuple


class MonitorInfo(NamedTuple):
    index: int          # 1-based position (leftmost = 1) — for UI labels only
    label: str          # e.g. "Monitor 1 (primary)  1920×1080"
    is_primary: bool
    width: int
    height: int
    x: int = 0          # left edge in virtual-screen coordinates
    y: int = 0          # top  edge in virtual-screen coordinates
    device_num: int = 1 # from \\\.\DISPLAYn — use for PowerPoint DisplayMonitor


def list_monitors() -> list[MonitorInfo]:
    """Return one MonitorInfo per connected display, ordered left-to-right."""

    MONITORINFOF_PRIMARY = 0x00000001

    class _MONITORINFOEX(ctypes.Structure):
        _fields_ = [
            ("cbSize",     ctypes.c_ulong),
            ("rcMonitor",  wintypes.RECT),
            ("rcWork",     wintypes.RECT),
            ("dwFlags",    ctypes.c_ulong),
            ("szDevice",   ctypes.c_wchar * 32),
        ]

    infos: list[tuple[int, int, int, int, bool, str]] = []  # (x, y, w, h, primary, device)

    MonitorEnumProc = ctypes.WINFUNCTYPE(
        ctypes.c_bool,
        ctypes.c_ulong,
        ctypes.c_ulong,
        ctypes.POINTER(wintypes.RECT),
        ctypes.c_long,
    )

    def _cb(hMonitor, _hdc, _lprc, _data):
        mi = _MONITORINFOEX()
        mi.cbSize = ctypes.sizeof(_MONITORINFOEX)
        ctypes.windll.user32.GetMonitorInfoW(hMonitor, ctypes.byref(mi))
        r = mi.rcMonitor
        w, h = r.right - r.left, r.bottom - r.top
        primary = bool(mi.dwFlags & MONITORINFOF_PRIMARY)
        device = mi.szDevice  # e.g. "\\.\DISPLAY2"
        infos.append((r.left, r.top, w, h, primary, device))
        return True

    ctypes.windll.user32.EnumDisplayMonitors(None, None, MonitorEnumProc(_cb), 0)

    # Sort left-to-right so position index 1 is leftmost
    infos.sort(key=lambda m: (m[0], m[1]))

    result: list[MonitorInfo] = []
    for i, (x, y, w, h, primary, device) in enumerate(infos):
        idx = i + 1
        # Extract Windows device number from e.g. "\\.\DISPLAY2" → 2
        # This number matches PowerPoint's DisplayMonitor property
        dm = re.search(r'DISPLAY(\d+)', device, re.IGNORECASE)
        device_num = int(dm.group(1)) if dm else idx
        tag = " (primary)" if primary else ""
        label = f"Monitor {idx}{tag}  {w}\u00d7{h}"
        result.append(MonitorInfo(
            index=idx, label=label, is_primary=primary,
            width=w, height=h, x=x, y=y, device_num=device_num,
        ))

    # Fallback: always return at least one entry
    if not result:
        result.append(MonitorInfo(
            index=1, label="Monitor 1 (primary)", is_primary=True,
            width=1920, height=1080, x=0, y=0, device_num=1,
        ))

    return result
