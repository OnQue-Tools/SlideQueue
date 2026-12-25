"""
test_ndi_follow.py — NDI sends the screen the presentations play on (1.10.2).

    python legacy/test_ndi_follow.py

Before 1.10.2 the NDI screens were picked on their own, apart from Display Setup: NDI could send one screen
while the presentations played on another. Now there is nothing to pick: "SlideQueue Audience" is the output
screen, "SlideQueue Presenter View" (if ticked) the presenter screen, and both follow Display Setup.

  F1  The audience source is the output screen; the presenter source only when asked for, with Presenter
      View on and on another screen than the output.
  F2  A screen is matched to the capture library's list by its Windows display number; without numbers by
      its place on the desktop; without that by its size, and only when one screen has that size. Never a guess.
  F3  Settings from before 1.10.2 (a screen picked for each source) read as: on / off, presenter yes / no.
  F4  While NDI runs, a change in Display Setup moves the sources to the new screens; a change that leaves
      the same screens restarts nothing; with NDI off nothing starts.
  F5  An output screen that cannot be captured: NDI says so and sends nothing (never another screen).
  F6  The settings window and the web remote offer no screen to pick for NDI any more.
"""
from __future__ import annotations

import os
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except AttributeError:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))

import ndi_output as N  # noqa: E402

M1, M2, M3 = "Monitor 1 (primary)  1920×1080", "Monitor 2  1920×1080", "Monitor 3  3840×2160"
SCREENS = [
    {"label": M1, "device_num": 1, "x": 0, "y": 0, "width": 1920, "height": 1080, "primary": True},
    {"label": M2, "device_num": 2, "x": 1920, "y": 0, "width": 1920, "height": 1080, "primary": False},
    {"label": M3, "device_num": 5, "x": 3840, "y": 0, "width": 3840, "height": 2160, "primary": False},
]
# the capture library lists them in its own order, per graphics card
NDI = [
    {"key": "0:0", "label": "a", "device_num": 2, "x": 1920, "y": 0, "width": 1920, "height": 1080, "primary": False},
    {"key": "0:1", "label": "b", "device_num": 1, "x": 0, "y": 0, "width": 1920, "height": 1080, "primary": True},
    {"key": "1:0", "label": "c", "device_num": 5, "x": 3840, "y": 0, "width": 3840, "height": 2160, "primary": False},
]


def choice(output=M1, presenter=M1, view=True):
    return {"output": output, "presenter": presenter, "presenter_view": view}


def strip(mons, *keys):
    return [{k: v for k, v in m.items() if k not in keys} for m in mons]


def test_f1_which_screens():
    send = N.screens_to_send
    assert send(NDI, SCREENS, choice(M2, M1), False) == {"audience": "0:0", "presenter": ""}
    assert send(NDI, SCREENS, choice(M1, M1), False) == {"audience": "0:1", "presenter": ""}
    assert send(NDI, SCREENS, choice(M2, M1), True) == {"audience": "0:0", "presenter": "0:1"}
    assert send(NDI, SCREENS, choice(M3, M2), True) == {"audience": "1:0", "presenter": "0:0"}
    # one screen for both: one source, not the same picture twice
    assert send(NDI, SCREENS, choice(M2, M2), True) == {"audience": "0:0", "presenter": ""}
    # Presenter View off: PowerPoint shows nothing of its own on the presenter screen
    assert send(NDI, SCREENS, choice(M2, M1, view=False), True) == {"audience": "0:0", "presenter": ""}
    # a choice that names a screen no longer there: nothing, never another screen
    assert send(NDI, SCREENS, choice("Monitor 9  800×600", M1), True)["audience"] == ""


def test_f2_matching():
    match = N.match_monitor
    assert match(NDI, SCREENS[0])["key"] == "0:1"                      # by display number, sizes alike
    assert match(NDI, SCREENS[1])["key"] == "0:0"
    by_place = strip(NDI, "device_num")
    assert match(by_place, SCREENS[0])["key"] == "0:1" and match(by_place, SCREENS[1])["key"] == "0:0"
    by_size = strip(NDI, "device_num", "x", "y")
    assert match(by_size, SCREENS[2])["key"] == "1:0"                  # the only 3840×2160
    assert match(by_size, SCREENS[1])["key"] == "0:0"                  # 1920×1080 and not the main screen: one only
    assert match(by_size, SCREENS[0])["key"] == "0:1"                  # the main screen is one of a kind
    twins = by_size + [dict(by_size[0], key="2:0")]                    # two 1920×1080 that are not the main screen
    assert match(twins, SCREENS[1]) is None                            # which one? Never a guess
    assert match([], SCREENS[0]) is None and match(NDI, None) is None
    # the display number is what Windows calls the screen: it wins, also when the sizes read differently
    scaled = dict(SCREENS[2], width=2560, height=1440)                 # (a scaled screen read in other units)
    assert match(NDI, scaled)["key"] == "1:0"


def test_f3_old_settings():
    norm = N.normal_config
    assert norm({"enabled": True, "audience": "0:1", "presenter": "0:0"}) == {"enabled": True, "presenter": True}
    assert norm({"enabled": True, "audience": "0:1", "presenter": ""}) == {"enabled": True, "presenter": False}
    assert norm({"enabled": False, "audience": "", "presenter": ""}) == {"enabled": False, "presenter": False}
    assert norm({"enabled": True, "presenter": True}) == {"enabled": True, "presenter": True}
    assert norm({}) == {"enabled": False, "presenter": False} and norm(None) == {"enabled": False, "presenter": False}


class FakeOut:
    made: list = []

    def __init__(self, audience, presenter, log=None):
        self.audience, self.presenter = audience, presenter
        self.started = self.stopped = False
        FakeOut.made.append(self)

    def start(self):
        self.started = True
        return {"ok": True}

    def stop(self):
        self.stopped = True

    def status(self):
        return {"audience": {"state": "streaming"}, "presenter": {"state": "streaming" if self.presenter else "off"}}


def follower():
    FakeOut.made = []
    return N.Follower(make=FakeOut, monitors=lambda: list(NDI))


def test_f4_follows_display_setup():
    f = follower()
    assert f.follow(SCREENS, choice(M2, M1), True) is False and not FakeOut.made, "NDI off: nothing starts"
    res = f.start(SCREENS, choice(M2, M1), False)
    assert res["ok"] and f.out is FakeOut.made[0] and f.out.started
    assert (f.out.audience, f.out.presenter) == ("0:0", "")
    assert f.follow(SCREENS, choice(M2, M1), False) is False and len(FakeOut.made) == 1, "same screens: left alone"
    assert f.follow(SCREENS, choice(M2, M3), False) is False and len(FakeOut.made) == 1, "presenter not sent: left alone"
    assert f.follow(SCREENS, choice(M3, M1), False) is True
    assert FakeOut.made[0].stopped and f.out is FakeOut.made[1] and f.out.started
    assert (f.out.audience, f.out.presenter) == ("1:0", "")
    assert f.follow(SCREENS, choice(M3, M1), True) is True and (f.out.audience, f.out.presenter) == ("1:0", "0:1")
    assert f.follow(SCREENS, choice(M3, M1, view=False), True) is True and f.out.presenter == ""
    f.stop()
    assert f.out is None and FakeOut.made[-1].stopped
    assert f.follow(SCREENS, choice(M1, M1), True) is False and len(FakeOut.made) == 4, "stopped: stays stopped"


def test_f5_screen_that_cannot_be_captured():
    FakeOut.made = []
    f = N.Follower(make=FakeOut, monitors=lambda: [NDI[1]])            # the capture library sees one screen only
    res = f.start(SCREENS, choice(M3, M1), True)
    assert not res["ok"] and "output screen" in res["error"], res
    assert f.out is None and not FakeOut.made, "nothing is sent, never another screen"
    # the screen comes back (re-plugged): Display Setup's refresh starts it
    f2 = N.Follower(make=FakeOut, monitors=lambda: list(NDI))
    assert f2.start(SCREENS, choice(M3, M1), True)["ok"] and f2.out.audience == "1:0"
    # while running, the output screen goes: NDI stops instead of sending something else
    f3 = follower()
    f3.start(SCREENS, choice(M3, M1), False)
    f3.monitors = lambda: [NDI[1]]
    assert f3.follow(SCREENS, choice(M3, M1), False) is True and f3.out is None and FakeOut.made[0].stopped
    assert f3.wanted, "it is still wanted: it starts again when the screen is back"
    f3.monitors = lambda: list(NDI)
    assert f3.follow(SCREENS, choice(M3, M1), False) is True and f3.out is not None and f3.out.audience == "1:0"


def test_f6_nothing_to_pick():
    ui_src = open(os.path.join(HERE, "ui.py"), encoding="utf-8").read()
    web = open(os.path.join(HERE, "web_remote.py"), encoding="utf-8").read()
    for gone in ("Audience monitor", "Presenter monitor", "list_ndi_monitors"):
        assert gone not in ui_src, f"the settings window still has {gone!r}"
    for gone in ('id="n-aud"', 'id="n-pre"'):
        assert gone not in web, f"the web remote still has {gone}"
    assert 'id="n-pv"' in web and "presenter:document.getElementById(\"n-pv\").checked" in web
    import i18n
    for text in ("Also send the presenter screen (“SlideQueue Presenter View”)",):
        assert text in ui_src and i18n.HE.get(text), f"{text!r} is in the window, with its Hebrew"


def test_f7_the_app_follows_display_setup():
    """The app's own glue, on a stand-in app: nothing is started, no window, no port, no NDI."""
    import types
    import main as app_main
    mons = [types.SimpleNamespace(label=m["label"], device_num=m["device_num"], x=m["x"], y=m["y"],
                                  width=m["width"], height=m["height"], is_primary=m["primary"]) for m in SCREENS]
    state = choice(M2, M1, True)
    app = object.__new__(app_main.SlideQueueApp)
    app._ui = types.SimpleNamespace(_monitor_var=None, _monitors_cache=mons,
                                    display_state=lambda: dict(state, monitors=[]),
                                    refresh_displays=lambda: None)
    app._config = {"ndi": {"enabled": True, "audience": "0:1", "presenter": "0:0"}}    # saved before 1.10.2
    app._on_config_changed = lambda patch: app._config.update(patch)
    app._log_ndi = lambda *a, **k: None
    FakeOut.made = []
    app._ndi_run = N.Follower(make=FakeOut, monitors=lambda: list(NDI))

    assert app.get_ndi_config() == {"enabled": True, "presenter": True}
    assert app._start_ndi() == {"ok": True}
    assert (FakeOut.made[-1].audience, FakeOut.made[-1].presenter) == ("0:0", "0:1")   # the output screen, not "0:1"
    assert app._ndi is FakeOut.made[-1] and app.ndi_sends() == {"audience": M2, "presenter": M1}
    view = app._ndi_view()
    assert view["enabled"] is True and view["presenter"] is True and "monitors" not in view, view
    assert view["sends"] == {"audience": M2, "presenter": M1}

    state["output"] = M3                                    # Display Setup: another output screen
    app.on_display_changed()
    assert len(FakeOut.made) == 2 and FakeOut.made[0].stopped, "the old senders stop"
    assert (FakeOut.made[-1].audience, FakeOut.made[-1].presenter) == ("1:0", "0:1")
    app.on_display_changed()
    app.refresh_displays()
    assert len(FakeOut.made) == 2, "nothing changed: nothing restarts"

    res = app.apply_ndi_config(True, False)                 # the presenter tick off
    assert res == {"ok": True} and app._config["ndi"] == {"enabled": True, "presenter": False}
    assert (FakeOut.made[-1].audience, FakeOut.made[-1].presenter) == ("1:0", "")
    assert app.ndi_sends() == {"audience": M3, "presenter": ""}

    res = app.apply_ndi_config(False)
    assert res == {"ok": True, "running": False} and app._ndi is None and FakeOut.made[-1].stopped
    state["output"] = M1
    app.on_display_changed()
    assert app._ndi is None, "NDI off: a screen change starts nothing"


def main() -> int:
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    fails = 0
    for fn in tests:
        try:
            fn()
            print(f"ok   {fn.__name__}")
        except Exception as exc:                          # noqa: BLE001
            fails += 1
            print(f"FAIL {fn.__name__}: {type(exc).__name__}: {exc}")
    print(f"\nNDI-FOLLOW {'PASS' if not fails else 'FAIL'}: {len(tests) - fails}/{len(tests)}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
