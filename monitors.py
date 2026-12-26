"""
monitors.py — Enumerate connected displays (Windows and macOS).

Returns 1-based position indices for UI labels, and device_num extracted
from the Windows device name (e.g. \\\\.\\DISPLAYn) which matches PowerPoint's
DisplayMonitor property.
Uses ctypes/Win32 so no extra dependencies are needed. On macOS it reads NSScreen (PyObjC) and adds each
screen's Mac id (NSScreenNumber, what Keynote's screen map uses) and name.
"""
from __future__ import annotations

import ctypes
import re
import sys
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
    screen_id: int = 0  # macOS: NSScreenNumber (Keynote's screen map); 0 on Windows
    name: str = ""      # macOS: the screen's name ("Built-in Retina Display")


def list_monitors() -> list[MonitorInfo]:
    """Return one MonitorInfo per connected display, ordered left-to-right."""
    if sys.platform == "darwin":
        return _list_mac()
    return _list_windows()


def monitors_from_mac_frames(frames: list, main_height: float) -> list[MonitorInfo]:
    """MonitorInfos from NSScreen frames (x, y, w, h, screen_id, name) in Cocoa coordinates (origin at the
    bottom-left of the main screen, y up), turned into top-left coordinates like Windows and ordered left to
    right. The main screen (the one with the menu bar, at origin 0,0) is the primary."""
    rows = []
    for x, y, w, h, screen_id, name in frames:
        x, y, w, h = int(round(x)), int(round(y)), int(round(w)), int(round(h))
        rows.append((x, int(round(main_height)) - (y + h), w, h, x == 0 and y == 0, int(screen_id), name or ""))
    rows.sort(key=lambda r: (r[0], r[1]))
    result = []
    for i, (x, top, w, h, primary, screen_id, name) in enumerate(rows):
        tag = " (primary)" if primary else ""
        label = f"Monitor {i + 1}{tag}  {w}×{h}" + (f"  {name}" if name else "")
        result.append(MonitorInfo(index=i + 1, label=label, is_primary=primary, width=w, height=h, x=x, y=top,
                                  device_num=screen_id, screen_id=screen_id, name=name))
    return result


def _list_mac() -> list[MonitorInfo]:
    from AppKit import NSScreen
    screens = list(NSScreen.screens() or [])
    if not screens:
        return [MonitorInfo(index=1, label="Monitor 1 (primary)", is_primary=True, width=1440, height=900,
                            device_num=1, screen_id=1)]
    frames = []
    for s in screens:
        f = s.frame()
        sid = int(s.deviceDescription()["NSScreenNumber"])
        name = str(s.localizedName()) if hasattr(s, "localizedName") else ""
        frames.append((f.origin.x, f.origin.y, f.size.width, f.size.height, sid, name))
    return monitors_from_mac_frames(frames, screens[0].frame().size.height)


def _list_windows() -> list[MonitorInfo]:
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
