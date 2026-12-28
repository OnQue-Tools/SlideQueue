"""
test_window_start.py — SlideQueue's window is built once, at the screen's scaling (1.16.0, Windows).

    python legacy/test_window_start.py

Reported 2026-12-27: "On the Windows, it takes too long to throw the app windows." Measured that day on a
3840x2400 screen at 150 %: the window appeared, and was then frozen for 2.4 to 4.7 s while every widget in it
was resized. SlideQueue started without telling Windows that it handles each screen's scaling itself, built
its window at 100 %, and was switched over a moment later by the NDI check (it loads dxcam, which makes the
switch); the watch in scaling_guard.py then resized the whole window to 150 %. With Windows told before the
first window exists, the window is built at 150 % straight away: frozen for 0.5 s.

  1. A fresh Python that has only loaded main.py (no window yet) already handles per-screen scaling.
  2. Text given in points keeps its size. Tk, started in a process that handles per-screen scaling, sizes a
     point by the main screen's scaling (2.0 px at 150 %); until now it always started at 96 dpi (1.33 px).
     The PDF presenter screen's notes, and a saved notes text size, are in points. (On a screen at 100 % this
     test cannot fail; it did on the 150 % screen it was written on: 2.001.)
"""
from __future__ import annotations

import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

from testkit import run_tests  # noqa: E402

PER_MONITOR = 2          # PROCESS_PER_MONITOR_DPI_AWARE


def test_windows_is_told_about_per_screen_scaling_before_any_window():
    if sys.platform != "win32":
        print("     NOT RUN: Windows only")
        return
    code = ("import ctypes, sys\n"
            f"sys.path[:0] = [{HERE!r}, {os.path.dirname(HERE)!r}]\n"
            "import main\n"
            "v = ctypes.c_int(-1)\n"
            "ctypes.windll.shcore.GetProcessDpiAwareness(None, ctypes.byref(v))\n"
            "print('AWARENESS', v.value)\n")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120,
                         env={**os.environ, "APPDATA": os.path.join(HERE, "__no_such_settings__")})
    line = [ln for ln in out.stdout.splitlines() if ln.startswith("AWARENESS")]
    assert line, (out.stdout[-300:], out.stderr[-600:])
    assert line[0] == f"AWARENESS {PER_MONITOR}", (
        f"{line[0]}: main.py is loaded and Windows still scales SlideQueue itself, so the window would be "
        "built at 100 % and resized a moment later")


def test_text_in_points_keeps_its_size():
    if sys.platform != "win32":
        print("     NOT RUN: Windows only")
        return
    code = ("import sys\n"
            f"sys.path[:0] = [{HERE!r}, {os.path.dirname(HERE)!r}]\n"
            "import main, ui\n"
            "from playlist import Playlist\n"
            "from test_layout import Controller\n"
            "u = ui.PlaylistUI(Playlist(), Controller({}))\n"
            "u._root.update_idletasks()\n"
            "print('SCALING %.3f' % float(u._root.tk.call('tk', 'scaling')))\n"
            "u._root.destroy()\n")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=180,
                         env={**os.environ, "APPDATA": os.path.join(HERE, "__no_such_settings__")})
    line = [ln for ln in out.stdout.splitlines() if ln.startswith("SCALING")]
    assert line, (out.stdout[-300:], out.stderr[-800:])
    got = float(line[0].split()[1])
    assert abs(got - 96.0 / 72.0) < 0.01, f"a point is {got} px in SlideQueue's windows, it was 1.333"


if __name__ == "__main__":
    sys.exit(run_tests(globals(), sys.argv[1:], "WINDOW-START"))
