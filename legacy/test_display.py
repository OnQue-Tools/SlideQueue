"""
test_display.py — outputs and presenter view from the web remote (SlideQueue 1.7, OnQue Room Control).

    python legacy/test_display.py              (all tests)

  D1  Which screens: a remembered choice is used while that screen exists, else the first screen for the
      output and the main screen for the presenter; Presenter View defaults on.
  D2  The window remembers the output screen, presenter screen and Presenter View across restarts, and a
      change from the remote moves them (and the slideshow options) as the window's own pickers do.
  D3  POST /display/set, /display/refresh and /ndi/set (with the token) reach the window on its thread;
      a screen that isn't there is refused; the state carries the display.
"""
from __future__ import annotations

import http.client
import json
import os
import sys
import time

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except AttributeError:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

import display                                   # noqa: E402
from monitors import MonitorInfo                 # noqa: E402
from playlist import Playlist                    # noqa: E402
from remote_server import RemoteServer           # noqa: E402
from sq_core import CommandCore                  # noqa: E402
from test_machines import FakeMain, wait         # noqa: E402

M1 = "Monitor 1 (primary)  1920×1080"
M2 = "Monitor 2  1920×1080"
M3 = "Monitor 3  1280×720"


def fake_monitors():
    return [
        MonitorInfo(index=1, label=M1, is_primary=True, x=0, y=0, width=1920, height=1080, device_num=1),
        MonitorInfo(index=2, label=M2, is_primary=False, x=1920, y=0, width=1920, height=1080, device_num=2),
        MonitorInfo(index=3, label=M3, is_primary=False, x=3840, y=0, width=1280, height=720, device_num=3),
    ]


# ======================================================================
# D1: which screens
# ======================================================================

def test_choose_remembered_screens_while_they_exist():
    labels = [M1, M2, M3]
    assert display.choose(labels, M1, {"output": M2, "presenter": M3, "presenter_view": False}) == \
        {"output": M2, "presenter": M3, "presenter_view": False}
    assert display.choose(labels, M1, {"output": "Monitor 9  640×480", "presenter": "gone"}) == \
        {"output": M1, "presenter": M1, "presenter_view": True}
    assert display.choose(labels, M1, {}) == {"output": M1, "presenter": M1, "presenter_view": True}


def test_parse_set_refuses_what_is_not_there():
    labels = [M1, M2]
    assert display.parse_set({"output": M2}, labels) == {"output": M2}
    assert display.parse_set({"presenter_view": False, "presenter": M1}, labels) == {"presenter_view": False, "presenter": M1}
    for body, msg in (({"output": M3}, "No such screen"), ({"presenter_view": "yes"}, "true or false"), ({}, "Nothing to change")):
        try:
            display.parse_set(body, labels)
        except ValueError as exc:
            assert msg in str(exc), exc
        else:
            raise AssertionError(f"{body} was accepted")


# ======================================================================
# D2: the window
# ======================================================================

def _window(config):
    import player
    import ui
    from test_layout import Controller, close, pump
    ui.list_monitors = fake_monitors                 # this PC's real screens don't matter here
    c = Controller(config)
    u = ui.PlaylistUI(Playlist(), c)
    pump(u)
    return u, c, player, close


def test_window_remembers_and_applies_a_remote_change():
    u, c, player, close = _window({"display": {"output": M2, "presenter": M1, "presenter_view": True}})
    try:
        st = u.display_state()
        assert [m["label"] for m in st["monitors"]] == [M1, M2, M3], st
        assert st["monitors"][0]["primary"] is True and st["monitors"][2]["width"] == 1280
        assert (st["output"], st["presenter"], st["presenter_view"]) == (M2, M1, True), st
        assert player.output_rect() == (1920, 0, 1920, 1080)          # remembered at start, applied
        u.set_display(output=M3, presenter_view=False)
        st = u.display_state()
        assert (st["output"], st["presenter_view"]) == (M3, False), st
        assert player.output_rect() == (3840, 0, 1280, 720)
        assert c.config["display"] == {"output": M3, "presenter": M1, "presenter_view": False}, c.config
    finally:
        close(u)


def test_window_falls_back_when_a_remembered_screen_is_gone():
    u, c, player, close = _window({"display": {"output": "Monitor 7  800×600", "presenter": M2}})
    try:
        st = u.display_state()
        assert (st["output"], st["presenter"], st["presenter_view"]) == (M1, M2, True), st
    finally:
        close(u)


# ======================================================================
# D3: the remote
# ======================================================================

class FakeDisplay:
    """The app's display door, recorded (runs on the core's main thread)."""

    def __init__(self):
        self.labels = [M1, M2]
        self.state = {"monitors": [{"label": M1}, {"label": M2}], "output": M1, "presenter": M1, "presenter_view": True,
                      "ndi": {"available": False}}
        self.calls = []

    def display_state(self):
        return dict(self.state)

    def set_display(self, **changes):
        self.calls.append(("set", changes))
        self.state.update(changes)
        return self.display_state()

    def refresh_displays(self):
        self.calls.append(("refresh",))
        return self.display_state()

    def apply_ndi_config(self, enabled, presenter=False):
        self.calls.append(("ndi", enabled, presenter))
        return {"ok": True, "running": bool(enabled)}


def post(port, path, body, token="TOKEN"):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    h = {"Content-Type": "application/json; charset=utf-8", "Content-Length": str(len(data))}
    if token:
        h["X-SlideQueue-Token"] = token
    c.request("POST", path, body=data, headers=h)
    r = c.getresponse()
    raw = r.read()
    c.close()
    return r.status, (json.loads(raw.decode("utf-8")) if raw else {})


def test_remote_display_endpoints():
    fake = FakeDisplay()
    main = FakeMain()
    core = CommandCore(Playlist(), main.schedule, open_item=lambda i: None, close_current=lambda: None,
                       slide=lambda a, n: None, display=fake.display_state, version="1.7.0-test")
    server = RemoteServer(core, port=0, token="TOKEN", display=fake)
    server.start()
    try:
        port = server.bound_port
        assert post(port, "/display/set", {"output": M2}, token="")[0] == 401
        st, res = post(port, "/display/set", {"output": M2, "presenter_view": False})
        assert st == 200 and res["ok"] and res["display"]["output"] == M2, (st, res)
        assert fake.calls[-1] == ("set", {"output": M2, "presenter_view": False}), fake.calls
        st, res = post(port, "/display/set", {"output": M3})
        assert st == 400 and "No such screen" in res["error"], (st, res)
        st, res = post(port, "/display/refresh", {})
        assert st == 200 and fake.calls[-1] == ("refresh",), fake.calls
        # 1.10.2: NDI sends the output screen; the only choice left is the presenter screen too, yes or no
        st, res = post(port, "/ndi/set", {"enabled": True, "presenter": True})
        assert st == 200 and res["ok"] and fake.calls[-1] == ("ndi", True, True), (st, res, fake.calls)
        st, res = post(port, "/ndi/set", {"enabled": True})
        assert st == 200 and fake.calls[-1] == ("ndi", True, False), (st, res, fake.calls)
        # a page from before 1.10.2 still sends the screens it picked: a picked presenter screen means yes
        st, res = post(port, "/ndi/set", {"enabled": True, "audience": "2", "presenter": ""})
        assert st == 200 and res["ok"] and fake.calls[-1] == ("ndi", True, False), (st, res, fake.calls)
        st, res = post(port, "/ndi/set", {"enabled": True, "audience": "0:0", "presenter": "0:1"})
        assert st == 200 and fake.calls[-1] == ("ndi", True, True), (st, res, fake.calls)
        st, res = post(port, "/ndi/set", {"enabled": "maybe"})
        assert st == 400, (st, res)
        wait(lambda: core.call(core.status).get("display", {}).get("output") == M2, "the state carries the display")
    finally:
        server.stop()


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
    print(f"\nDISPLAY {'PASS' if not failed else 'FAIL'}: {passed}/{passed + failed}", flush=True)
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
