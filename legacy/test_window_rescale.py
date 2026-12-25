"""
test_window_rescale.py — a window moved to a screen with another display scaling stays solid (1.14.2).

    python legacy/test_window_rescale.py

Field report on 1.14.1: the Settings window is dragged, turns see-through and stays that way, "not all the
times". It happens when the window lands on a screen with another display scaling (say 150 % and 125 %).
CustomTkinter then rescales every widget of that window: it sets the window to 15 % opacity, calls
block_update_dimensions_event() on it, rescales, and sets it back to 100 %. A plain tk.Toplevel has no such
method, so the call failed right after the window was made see-through, and nothing ever set it back. The
same failure also ended CustomTkinter's scaling watch for every window. The main window has had the two
methods since 1.3; the pop-up windows did not.

  W1  Settings: after a change of scaling it is solid again, and nothing raised.
  W2  The same for the Room Control question and the Google Slides reminder.
  W3  The scaling watch is still running afterwards (it re-arms itself).
  W4  ui.py opens no bare tk.Toplevel: every window it makes has the two methods.

The scaling change is simulated: no window is moved between real screens.
"""
from __future__ import annotations

import os
import re
import sys
import time

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except AttributeError:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))

import customtkinter as ctk                     # noqa: E402
import ui                                       # noqa: E402
import scaling_guard                            # noqa: E402
from test_layout import pump                    # noqa: E402
from test_look import new_toplevel, shut        # noqa: E402
from test_settings_fit import make              # noqa: E402

T = ctk.ScalingTracker


def move_to_a_screen_with_another_scaling(win):
    """Run CustomTkinter's own check exactly as its timer does, with *win* reporting a new scaling.
    Returns (error or None, the window's opacity afterwards, whether the watch re-armed itself)."""
    real = T.__dict__["get_window_dpi_scaling"]
    was = T.window_dpi_scaling_dict[win]
    armed = []
    real_after = win.after

    def fake(cls, window):
        return was * 1.2 if window is win else real.__get__(None, cls)(window)

    T.get_window_dpi_scaling = classmethod(fake)
    error = None
    try:
        for w in T.window_widgets_dict:
            try:
                w._sq_after = w.after
                w.after = lambda ms, fn=None, *a, _w=w: (armed.append(fn), _w._sq_after(ms, fn, *a))[1]
            except Exception:                                   # noqa: BLE001
                pass
        # Since scaling_guard (1.14.2) a window is resized once it has rested on its new screen: look twice,
        # with the guard's clock moved on in between and no mouse button held.
        now = [100.0]
        clock, button = scaling_guard.clock, scaling_guard.button_down
        scaling_guard.clock, scaling_guard.button_down = (lambda: now[0]), (lambda: False)
        scaling_guard.forget()
        try:
            T.check_dpi_scaling()
            now[0] += 1.0
            T.check_dpi_scaling()
        except Exception as exc:                                # noqa: BLE001
            error = f"{type(exc).__name__}: {exc}"
        finally:
            scaling_guard.clock, scaling_guard.button_down = clock, button
            scaling_guard.forget()
        if error is None and T.window_dpi_scaling_dict[win] == was:
            error = "the window was never resized (the test proves nothing)"
    finally:
        T.get_window_dpi_scaling = real
        for w in T.window_widgets_dict:
            if hasattr(w, "_sq_after"):
                try:
                    del w.after
                    del w._sq_after
                except Exception:                               # noqa: BLE001
                    pass
    alpha = float(win.attributes("-alpha"))
    return error, alpha, any(fn == T.check_dpi_scaling for fn in armed)


def _forget_closed_windows():
    """Each check builds its own app. CustomTkinter keeps the windows of the earlier ones on its list;
    asking a destroyed window anything raises, which would hide what this test is about."""
    for window in list(T.window_widgets_dict):
        try:
            alive = bool(window.winfo_exists())
        except Exception:                                       # noqa: BLE001
            alive = False
        if not alive:
            T.window_widgets_dict.pop(window, None)
            T.window_dpi_scaling_dict.pop(window, None)


def _each(open_it):
    _forget_closed_windows()
    u = make()
    try:
        dlg = new_toplevel(u, lambda: open_it(u))
        assert dlg is not None, "the window did not open"
        pump(u, 5)
        assert dlg in T.window_widgets_dict, "this window is not watched for scaling (the test proves nothing)"
        return move_to_a_screen_with_another_scaling(dlg)
    finally:
        shut(u._root)


def test_settings_stays_solid_after_a_change_of_scaling():
    error, alpha, _armed = _each(lambda u: u._open_settings())
    assert error is None, f"{error} (the window is left at {alpha:.2f} opacity)"
    assert alpha == 1.0, f"the window is left at {alpha:.2f} opacity"


def test_the_room_control_question_stays_solid():
    error, alpha, _armed = _each(lambda u: u.prompt_room_control())
    assert error is None and alpha == 1.0, (error, alpha)


def test_the_google_slides_reminder_stays_solid():
    error, alpha, _armed = _each(
        lambda u: u._show_slides_warning("https://docs.google.com/presentation/d/x", lambda _u: None))
    assert error is None and alpha == 1.0, (error, alpha)


def test_the_scaling_watch_keeps_running():
    error, _alpha, armed = _each(lambda u: u._open_settings())
    assert error is None, error
    assert armed, "CustomTkinter's scaling check did not re-arm itself"


def test_ui_opens_no_bare_toplevel():
    with open(os.path.join(HERE, "ui.py"), encoding="utf-8") as fh:
        src = fh.read()
    bare = [m.start() for m in re.finditer(r"\btk\.Toplevel\(", src)]
    assert not bare, f"{len(bare)} window(s) are made with a bare tk.Toplevel( in ui.py"
    w = ui._Window
    assert callable(getattr(w, "block_update_dimensions_event", None))
    assert callable(getattr(w, "unblock_update_dimensions_event", None))


# ======================================================================

def main(argv) -> int:
    tests = [(n, f) for n, f in globals().items() if n.startswith("test_") and callable(f)]
    if argv:
        tests = [(n, f) for n, f in tests if n in argv]
    passed = failed = 0
    for name, fn in tests:
        t0 = time.time()
        try:
            fn()
        except Exception as exc:                                   # noqa: BLE001
            failed += 1
            print(f"FAIL {name}: {type(exc).__name__}: {exc}", flush=True)
        else:
            passed += 1
            print(f"ok   {name}  ({time.time() - t0:.1f} s)", flush=True)
    print(f"\nWINDOW-RESCALE {'PASS' if not failed else 'FAIL'}: {passed}/{passed + failed}", flush=True)
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
