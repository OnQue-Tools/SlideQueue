"""
test_scaling_guard.py — a window that changes screen is resized once, when it has come to rest, and is never
made see-through (1.14.2).

    python legacy/test_scaling_guard.py

Field report on 1.14.2: "now it happens in the main window" (it turns see-through when dragged and stays so).
Measured on that PC (screens at 150 % and 125 %):

  * SlideQueue becomes aware of per-screen scaling about three seconds after it starts: the NDI check imports
    dxcam, and dxcam switches the whole process over. From then on CustomTkinter resizes every widget of a
    window whenever the window is on a screen with another scaling, and at the start.
  * While it does that, CustomTkinter makes the window 15 % opaque. With a full queue the resize takes
    seconds, and a drag across the edge of the screens starts it again and again. If anything fails half way,
    the window stays see-through for good.

scaling_guard replaces CustomTkinter's check: the window stays solid, the resize waits until the window has
stopped (and the mouse button is up), and one widget that fails does not stop the others or the watch.

  G1  a change of scaling resizes the window's widgets, once, after the window has come to rest
  G2  the window's opacity is never touched
  G3  nothing happens while the mouse button is held; it happens after the release
  G4  a window that goes back before it came to rest is not resized at all
  G5  a widget that fails does not stop the others, and nothing is raised
  G6  the watch keeps running afterwards
  G7  the guard is what CustomTkinter runs once ui is imported

The change of scaling is simulated: no window is moved between real screens, no mouse is read.
"""
from __future__ import annotations

import os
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
import ui                                       # noqa: E402,F401  (importing it installs the guard)
import scaling_guard                            # noqa: E402
from test_layout import pump                    # noqa: E402
from test_look import shut                      # noqa: E402
from test_settings_fit import make              # noqa: E402

T = ctk.ScalingTracker


class Moved:
    """One window reports another scaling; the clock and the mouse button are the test's."""

    def __init__(self, win, factor: float = 1.2):
        self.win, self.now, self.held = win, 100.0, False
        self.was = T.window_dpi_scaling_dict[win]
        self.reading = self.was * factor
        self.alpha_calls, self.armed, self.calls = [], [], []
        self._real = T.__dict__["get_window_dpi_scaling"]
        self._clock, self._button = scaling_guard.clock, scaling_guard.button_down

    def __enter__(self):
        me = self

        def fake(cls, window):
            return me.reading if window is me.win else T.window_dpi_scaling_dict.get(window, 1.0)

        T.get_window_dpi_scaling = classmethod(fake)
        scaling_guard.clock = lambda: me.now
        scaling_guard.button_down = lambda: me.held
        scaling_guard.forget()
        real_attr, real_after = self.win.attributes, self.win.after

        def attributes(*a, **k):
            if a and a[0] == "-alpha" and len(a) > 1:
                me.alpha_calls.append(a[1])
            return real_attr(*a, **k)

        def after(ms, fn=None, *a):
            me.armed.append(fn)
            return real_after(ms, fn, *a)

        self.win.attributes, self.win.after = attributes, after
        probe = lambda *_a: me.calls.append(1)                     # noqa: E731
        self._probe = probe
        T.window_widgets_dict[self.win].append(probe)
        return self

    def __exit__(self, *exc):
        T.get_window_dpi_scaling = self._real
        scaling_guard.clock, scaling_guard.button_down = self._clock, self._button
        scaling_guard.forget()
        for name in ("attributes", "after"):
            try:
                delattr(self.win, name)
            except AttributeError:
                pass
        try:
            T.window_widgets_dict[self.win].remove(self._probe)
        except (KeyError, ValueError):
            pass

    def check(self, later: float = 0.0):
        self.now += later
        T.check_dpi_scaling()

    @property
    def resized(self) -> bool:
        return T.window_dpi_scaling_dict[self.win] == self.reading


def _forget_closed_windows():
    for window in list(T.window_widgets_dict):
        try:
            alive = bool(window.winfo_exists())
        except Exception:                                       # noqa: BLE001
            alive = False
        if not alive:
            T.window_widgets_dict.pop(window, None)
            T.window_dpi_scaling_dict.pop(window, None)


def _app():
    _forget_closed_windows()
    u = make()
    pump(u, 5)
    return u


def test_a_change_of_scaling_resizes_once_after_the_window_came_to_rest():
    u = _app()
    try:
        with Moved(u._root) as m:
            m.check()
            assert not m.resized and not m.calls, "resized at once, while the window may still be moving"
            m.check(scaling_guard.SETTLE_S / 2)
            assert not m.resized, "resized before the window had come to rest"
            m.check(scaling_guard.SETTLE_S)
            assert m.resized, "never resized"
            assert len(m.calls) == 1, f"the widgets were resized {len(m.calls)} times"
            m.check(5.0)
            assert len(m.calls) == 1, "resized again with nothing changed"
    finally:
        shut(u._root)


def test_the_window_is_never_made_see_through():
    u = _app()
    try:
        with Moved(u._root) as m:
            m.check()
            m.check(1.0)
            assert m.resized
            assert not m.alpha_calls, f"the window's opacity was set to {m.alpha_calls}"
            assert float(u._root.attributes("-alpha")) == 1.0
    finally:
        shut(u._root)


def test_nothing_happens_while_the_mouse_button_is_held():
    u = _app()
    try:
        with Moved(u._root) as m:
            m.held = True
            for _ in range(6):
                m.check(1.0)
            assert not m.resized and not m.calls, "resized in the middle of a drag"
            m.held = False
            m.check(0.1)
            assert not m.resized, "resized at the release, before it came to rest"
            m.check(scaling_guard.SETTLE_S)
            assert m.resized and len(m.calls) == 1
    finally:
        shut(u._root)


def test_a_window_that_goes_back_is_not_resized():
    u = _app()
    try:
        with Moved(u._root) as m:
            m.check()
            m.reading = m.was                                   # dragged back over the edge
            m.check(1.0)
            m.check(1.0)
            assert not m.calls, "resized although the window is back where it was"
            assert T.window_dpi_scaling_dict[u._root] == m.was
    finally:
        shut(u._root)


def test_a_widget_that_fails_does_not_stop_the_others():
    u = _app()
    try:
        with Moved(u._root) as m:
            def broken(*_a):
                raise RuntimeError("this widget is gone")
            T.window_widgets_dict[u._root].insert(0, broken)
            try:
                m.check()
                m.check(1.0)                                    # must not raise
            finally:
                T.window_widgets_dict[u._root].remove(broken)
            assert m.resized and len(m.calls) == 1, "the widgets after the broken one were not resized"
            assert float(u._root.attributes("-alpha")) == 1.0
            assert u._root._block_update_dimensions_event is False, "the window was left blocked"
    finally:
        shut(u._root)


def test_the_watch_keeps_running():
    u = _app()
    try:
        with Moved(u._root) as m:
            m.check()
            assert T.check_dpi_scaling in m.armed, "did not re-arm while waiting for the window to rest"
            del m.armed[:]
            m.check(1.0)
            assert T.check_dpi_scaling in m.armed, "did not re-arm after the resize"
    finally:
        shut(u._root)


def test_the_guard_is_what_customtkinter_runs():
    assert scaling_guard.installed(), "ui did not install the guard"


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
    print(f"\nSCALING-GUARD {'PASS' if not failed else 'FAIL'}: {passed}/{passed + failed}", flush=True)
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
