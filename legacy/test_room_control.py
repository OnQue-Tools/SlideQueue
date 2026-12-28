"""
test_room_control.py — what OnQue Room Control needs from SlideQueue (M1).

    python legacy/test_room_control.py              (all tests)
    python legacy/test_room_control.py test_arm_unknown_file ...   (some)

Each side is a real CommandCore + RemoteServer + WatchFolder on 127.0.0.1 with a fake player (no
PowerPoint, no window) over a temp watch folder holding real files, Hebrew names included.

  S1  arm a deck by its file name: Hebrew, NFC/NFD, any case; a file in the folder but not in the
      queue is added first; arming the live deck again is a no-op; unknown names are refused; the
      index form still works. /status (and the stream's state) name the watch folder, Room Control
      and the version. The event stream pings every 2 s when idle.
  S2  the discovery beacon is always sent: on the LAN it carries the port plus lan/rc/v; off the LAN
      it has no port (older SlideQueues ignore it) so a controller can tell "running, not set up"
      from "switched off".
  S3  Room Control mode: one switch puts the web remote on the LAN with the event token and turns on
      discovery; off restores exactly what was there; a blank token is refused; the one-time prompt
      shows until answered. Also the app's switch (without its window): saves, restarts the
      remote and discovery.
"""
from __future__ import annotations

import copy
import http.client
import json
import os
import re
import shutil
import socket
import sys
import tempfile
import time
import unicodedata

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")   # messages contain Hebrew
except AttributeError:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

from fleet import Fleet                    # noqa: E402
from playlist import Playlist              # noqa: E402
from remote_server import RemoteServer     # noqa: E402
from sq_core import CommandCore            # noqa: E402
from test_machines import FakeMain, wait   # noqa: E402
from watch_folder import WatchFolder       # noqa: E402

HEB = "04_הרצאה.pdf"
KEY = "11-00_Keynote.pdf"
NOTES = "notes.pdf"
# Typed on Windows: a precomposed é and Hebrew points in typing order (shin dot before qamats), so the
# name on disk is neither NFC nor NFD. A Mac (or the manager) sends it normalised; it is the same file.
MIXED = "07_Café שָׁלוֹם.pdf"
# Pointed Hebrew is the same in NFC and NFD (its points have no precomposed forms), so the real
# difference is a presentation-form letter: שׁ as ONE code point (U+FB2A) on disk, which NFC/NFD
# spell as ש + shin dot (U+05E9 U+05C1).
SHIN = "05_שׁלום.pdf"
CAFE = "Café.pdf"                                  # NFC on disk
FILES = (HEB, KEY, NOTES, MIXED, SHIN, CAFE)
VERSION = "1.5.0-test"


def req(port, method, path, body=None, token=""):
    """One HTTP request; JSON bodies go out as UTF-8 (not \\u escapes)."""
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    h = {"Content-Type": "application/json; charset=utf-8"}
    if token:
        h["X-SlideQueue-Token"] = token
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    c.request(method, path, body=data, headers=h)
    r = c.getresponse()
    raw = r.read()
    c.close()
    return r.status, (json.loads(raw.decode("utf-8")) if raw else {})


class Side:
    """One SlideQueue PC: real core + HTTP server + watch folder, fake player."""

    def __init__(self, files=FILES, token: str = "", room_control: bool = False):
        self.dir = tempfile.mkdtemp(prefix="sq_rc_")
        for name in files:
            with open(os.path.join(self.dir, name), "wb") as f:
                f.write(b"%PDF-1.4\n")
        self.main = FakeMain()
        self.pl = Playlist()
        self.opened: list = []
        self.opened_paths: list = []
        self.slide = [0, 0]
        self.core = CommandCore(
            self.pl, self.main.schedule,
            open_item=self._open, close_current=lambda: None, slide=lambda a, n: None,
            live_type=lambda: "pdf", live_slide=lambda: tuple(self.slide),
            folder_provider=lambda: self.watcher.list_files(),
            identity=lambda: {"id": "rc-test", "name": "Room A Main"},
            watch_folder=lambda: self.watcher.folder,
            room_control=lambda: room_control,
            version=VERSION,
        )
        self.watcher = WatchFolder(self.core, self.main.schedule, poll_interval=0.5)
        self.server = RemoteServer(self.core, port=0, token=token,
                                   upload_dir=lambda: self.watcher.folder)
        self.server.start()
        self.port = self.server.bound_port
        self.watcher.set_folder(self.dir)
        wait(lambda: len(self.status()["queue"]) == len(files), "the folder's files queued")

    def _open(self, item):
        self.opened.append(item.display_name)
        self.opened_paths.append(item.path_or_url)
        self.slide = [1, 12]
        self.core.on_player_event({"type": "open_done"})

    def status(self) -> dict:
        return self.core.call(self.core.status)

    def wait_live(self, name: str) -> dict:
        def _live():
            st = self.status()
            q, i = st["queue"], st["active_index"]
            if st["live_state"] == "LIVE" and 0 <= i < len(q) and q[i]["display_name"] == name:
                return st
            return None
        return wait(_live, f"{name} live")

    def close(self):
        self.server.stop()
        self.watcher.stop()
        shutil.rmtree(self.dir, ignore_errors=True)


def arm(side, body):
    st, res = req(side.port, "POST", "/deck/arm", body)
    assert st == 200, (st, res)
    return res


# ======================================================================
# S1: arm by filename, status fields, 2 s heartbeat
# ======================================================================

def test_arm_by_filename_hebrew():
    s = Side()
    try:
        res = arm(s, {"filename": HEB})
        assert res.get("ok") is True, res
        st = s.wait_live(HEB)
        assert st["queue"][st["active_index"]]["display_name"] == HEB
        assert s.opened == [HEB], s.opened
    finally:
        s.close()


def test_arm_by_filename_nfd():
    s = Side()
    try:
        res = arm(s, {"filename": unicodedata.normalize("NFD", HEB)})   # (identical for unpointed Hebrew)
        assert res.get("ok") is True, res
        s.wait_live(HEB)

        asked = "11-00_keynote.PDF"
        assert asked != KEY
        res = arm(s, {"filename": asked})
        assert res.get("ok") is True, res
        s.wait_live(KEY)

        asked = "05_שׁלום.pdf"          # ש + shin dot; on disk U+FB2A
        assert asked != SHIN and unicodedata.normalize("NFD", SHIN) == asked
        res = arm(s, {"filename": asked})
        assert res.get("ok") is True, res
        st = s.wait_live(SHIN)
        assert st["queue"][st["active_index"]]["display_name"] == SHIN    # the name as it is on disk

        asked = unicodedata.normalize("NFD", CAFE)                 # "Café.pdf"
        assert asked != CAFE
        res = arm(s, {"filename": asked})
        assert res.get("ok") is True, res
        s.wait_live(CAFE)

        asked = unicodedata.normalize("NFD", MIXED.upper())        # "07_CAFÉ שָׁלוֹם.PDF", decomposed
        assert asked != MIXED and unicodedata.normalize("NFC", asked) != MIXED
        res = arm(s, {"filename": asked})
        assert res.get("ok") is True, res
        st = s.wait_live(MIXED)
        assert st["queue"][st["active_index"]]["display_name"] == MIXED
        assert s.opened == [HEB, KEY, SHIN, CAFE, MIXED], s.opened
    finally:
        s.close()


def test_arm_file_not_queued_adds_it():
    s = Side()
    try:
        q = s.status()["queue"]
        i = [it["display_name"] for it in q].index(NOTES)
        st, res = req(s.port, "POST", "/queue/remove", {"index": i})
        assert res.get("ok"), res
        st = s.status()
        assert NOTES not in [it["display_name"] for it in st["queue"]]
        listed = [f for f in st["folder"] if f["filename"] == NOTES]
        assert listed and listed[0]["ready"] and not listed[0]["already_queued"], listed

        res = arm(s, {"filename": NOTES})
        assert res.get("ok") is True, res
        st = s.wait_live(NOTES)
        assert [it["display_name"] for it in st["queue"]].count(NOTES) == 1, st["queue"]
    finally:
        s.close()


def test_arm_same_file_twice_is_noop():
    s = Side()
    try:
        res = arm(s, {"filename": KEY})
        assert res.get("ok") is True, res
        st = s.wait_live(KEY)
        res = arm(s, {"filename": KEY})
        assert res.get("ok") is True and res.get("already") is True, res
        assert res.get("index") == st["active_index"], (res, st["active_index"])
        time.sleep(0.3)
        assert s.opened == [KEY], s.opened                      # opened once, not reloaded
        s.wait_live(KEY)
    finally:
        s.close()


def test_arm_unknown_file():
    s = Side()
    try:
        res = arm(s, {"filename": "nope.pdf"})
        assert res == {"ok": False, "error": "no such file: nope.pdf"}, res
        st = s.status()
        assert st["live_state"] == "IDLE" and st["active_index"] == -1 and not s.opened, st
    finally:
        s.close()


def test_arm_index_form_unchanged():
    s = Side()
    try:
        first = s.status()["queue"][0]["display_name"]
        res = arm(s, {"index": 0})
        assert res.get("ok") is True and res.get("index") == 0, res
        s.wait_live(first)
        res = arm(s, {"index": 0, "filename": KEY})             # filename wins when both are given
        assert res.get("ok") is True, res
        s.wait_live(KEY)
        res = arm(s, {})
        assert res == {"ok": False, "error": "index required"}, res
    finally:
        s.close()


def test_status_has_room_control_fields():
    s = Side()
    try:
        st, res = req(s.port, "GET", "/status")
        assert st == 200 and res.get("ok"), (st, res)
        assert res["watch_folder"] == os.path.abspath(s.dir), res["watch_folder"]
        assert res["room_control"] is False, res["room_control"]
        assert res["version"] == VERSION, res["version"]
        assert res["platform"] == THIS_SYSTEM, res.get("platform")
        import version                                         # which build this is, beside the version
        assert res["build"] == version.BUILD, res.get("build")
        ev = read_first_event(s.port)
        assert ev["type"] == "state" and ev["watch_folder"] == os.path.abspath(s.dir), ev
        assert ev["room_control"] is False and ev["version"] == VERSION, ev
        import version
        assert re.fullmatch(r"\d+\.\d+\.\d+", version.__version__), version.__version__
    finally:
        s.close()


def read_first_event(port) -> dict:
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    c.request("GET", "/events")
    r = c.getresponse()
    assert r.status == 200, r.status
    try:
        while True:
            line = r.fp.readline()
            if line.startswith(b"data: "):
                return json.loads(line[6:].decode("utf-8"))
            if not line:
                raise AssertionError("stream closed")
    finally:
        c.close()


def test_sse_heartbeat_two_seconds():
    s = Side()
    c = http.client.HTTPConnection("127.0.0.1", s.port, timeout=10)
    try:
        c.request("GET", "/events")
        sock = c.sock                       # getresponse() lets go of it (the stream has no length)
        r = c.getresponse()
        assert r.status == 200, r.status
        first = r.fp.readline()
        assert first.startswith(b"data: ") and json.loads(first[6:])["type"] == "state", first[:80]
        assert r.fp.readline() in (b"\n", b"\r\n")
        sock.settimeout(3.0)
        t0 = time.time()
        try:
            while True:
                line = r.fp.readline()
                if not line:
                    raise AssertionError("stream closed")
                if line.startswith(b": ping"):
                    break
        except (TimeoutError, OSError):
            raise AssertionError("no ping within 3 s") from None
        took = time.time() - t0
        assert took <= 3.0, took
    finally:
        c.close()
        s.close()


# ======================================================================
# S2: the beacon says whether this PC is reachable
# ======================================================================

def make_fleet(port, *, mid="pc-a", name="אולם א · Main", rc=False, auth=False):
    return Fleet(identity=lambda: {"id": mid, "name": name},
                 own_port=lambda: port, own_auth=lambda: auth,
                 token_for_others=lambda: "", local_send=lambda path, body: {"ok": True},
                 own_room_control=lambda: rc, version=VERSION, discovery_port=0)


def closed_port() -> int:
    """A local TCP port nothing listens on (so a peer stream to it just fails)."""
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


THIS_SYSTEM = "mac" if sys.platform == "darwin" else "windows"


def test_platform_name():
    from machine_id import platform_name
    assert platform_name("darwin") == "mac"
    assert platform_name("win32") == "windows"


def test_beacon_on_lan_has_flags():
    b = make_fleet(8760, rc=True, auth=True)._beacon()
    assert isinstance(b, bytes), b
    msg = json.loads(b.decode("utf-8"))
    assert msg == {"sq": 1, "id": "pc-a", "name": "אולם א · Main", "port": 8760, "auth": True,
                   "lan": True, "rc": True, "v": VERSION, "platform": THIS_SYSTEM}, msg
    msg = json.loads(make_fleet(9000, rc=False)._beacon().decode("utf-8"))
    assert msg["lan"] is True and msg["rc"] is False and msg["port"] == 9000 and msg["auth"] is False, msg


def test_beacon_off_lan_has_no_port():
    b = make_fleet(None, rc=False, auth=True)._beacon()
    assert isinstance(b, bytes), b
    msg = json.loads(b.decode("utf-8"))
    assert msg == {"sq": 1, "id": "pc-a", "name": "אולם א · Main", "lan": False, "rc": False,
                   "auth": True, "v": VERSION, "platform": THIS_SYSTEM}, msg
    assert "port" not in msg


def test_old_side_ignores_portless_beacon():
    other = make_fleet(None, mid="pc-b", name="Room B Main")
    f = make_fleet(8760)
    try:
        f.handle_datagram(other._beacon(), "127.0.0.1")
        time.sleep(0.2)
        assert f.snapshot()["machines"] == [], f.snapshot()
        # control: the same PC beaconing from the LAN is listed (its stream just fails here)
        on_lan = make_fleet(closed_port(), mid="pc-b", name="Room B Main")
        f.handle_datagram(on_lan._beacon(), "127.0.0.1")
        ms = wait(lambda: f.snapshot()["machines"], "LAN beacon listed")
        assert [m["mid"] for m in ms] == ["pc-b"], ms
    finally:
        f.stop()


# ======================================================================
# S3: Room Control mode
# ======================================================================

BASE_CFG = {
    "remote": {"enabled": True, "host": "127.0.0.1", "port": 8760, "token": "old"},
    "machines": {"id": "abc", "name": "Room A Main", "find": False, "token": "", "added": ["10.0.0.9"],
                 "ticked": []},
    "watch_folder": "D:\\הרצאות",
}


def test_room_control_on_off_restores():
    import room_control as rc
    cfg = copy.deepcopy(BASE_CFG)
    on = rc.turn_on(cfg, "K7Q2M9XA")
    assert cfg == BASE_CFG, cfg                                   # pure: the given config is untouched
    assert on["remote"] == {"enabled": True, "host": "0.0.0.0", "port": 8760, "token": "K7Q2M9XA"}, on
    assert on["machines"] == {**BASE_CFG["machines"], "find": True}, on["machines"]
    assert on["room_control"] == {"enabled": True, "asked": True, "prev_remote": BASE_CFG["remote"],
                                  "prev_find": False}, on["room_control"]
    assert on["watch_folder"] == BASE_CFG["watch_folder"]
    off = rc.turn_off(on)
    assert off["room_control"] == {"enabled": False, "asked": True}, off["room_control"]
    assert {k: v for k, v in off.items() if k != "room_control"} == BASE_CFG, off

    # turned on again with a new token: off still restores what was there before the first switch
    off = rc.turn_off(rc.turn_on(rc.turn_on(BASE_CFG, "AAAA"), "BBBB"))
    assert off["remote"] == BASE_CFG["remote"] and off["machines"] == BASE_CFG["machines"], off
    # a config that never had a remote section (or a find choice) goes back to having none
    off = rc.turn_off(rc.turn_on({}, "T"))
    assert "remote" not in off and "find" not in off.get("machines", {}), off
    # turning off while off changes nothing but the answer
    assert {k: v for k, v in rc.turn_off(BASE_CFG).items() if k != "room_control"} == BASE_CFG


def test_room_control_blank_token_refused():
    import room_control as rc
    for blank in ("", "   ", None):
        try:
            rc.turn_on(BASE_CFG, blank)
        except ValueError as exc:
            assert str(exc) == "Enter the Room Control token", exc
        else:
            raise AssertionError(f"token {blank!r} was accepted")
    assert rc.turn_on(BASE_CFG, "  K7Q2  ")["remote"]["token"] == "K7Q2"


def test_room_control_keeps_custom_port():
    import room_control as rc
    cfg = copy.deepcopy(BASE_CFG)
    cfg["remote"]["port"] = 9123
    assert rc.turn_on(cfg, "T")["remote"]["port"] == 9123
    assert rc.turn_on({}, "T")["remote"]["port"] == 8760
    assert rc.turn_on({}, "T", port=8800)["remote"]["port"] == 8800
    assert rc.turn_off(rc.turn_on(cfg, "T"))["remote"] == cfg["remote"]


def test_room_control_prompt_once():
    import room_control as rc
    assert rc.needs_prompt({}) is True
    assert rc.needs_prompt({"room_control": None}) is True
    asked = rc.mark_asked({})
    assert rc.needs_prompt(asked) is False and asked["room_control"]["enabled"] is False, asked
    assert rc.needs_prompt(rc.turn_on({}, "T")) is False
    assert rc.needs_prompt(rc.turn_off(rc.turn_on({}, "T"))) is False
    cfg = {"remote": {"port": 8760}}
    rc.mark_asked(cfg)
    assert cfg == {"remote": {"port": 8760}}, cfg                # pure


def test_app_apply_room_control():
    """SlideQueueApp's switch, without its window: saves, restarts the remote + discovery."""
    import types
    import main as app_main
    saved, started, finds = [], [], []
    real_save = app_main._save_config
    app_main._save_config = lambda data: saved.append(copy.deepcopy(data))   # never the real config
    try:
        app = app_main.SlideQueueApp.__new__(app_main.SlideQueueApp)
        app._config = copy.deepcopy(BASE_CFG)
        app._remote = None
        app._tray = None

        def _start_remote():
            started.append(dict(app.get_remote_config()))
            return {"ok": True, "running": True}
        app._start_remote = _start_remote                       # nothing binds the LAN in a test
        app._fleet = types.SimpleNamespace(start=lambda find, added: finds.append((find, added)))

        assert app.room_control_needs_prompt() is True
        assert app.get_room_control() == {"enabled": False, "token": ""}
        res = app.apply_room_control(True, "  ")
        assert res == {"ok": False, "error": "Enter the Room Control token"}, res
        assert not saved and not started and not finds and app._config == BASE_CFG

        res = app.apply_room_control(True, "K7Q2M9XA")
        assert res.get("ok") is True, res
        assert app.get_room_control() == {"enabled": True, "token": "K7Q2M9XA"}
        lan = {"enabled": True, "host": "0.0.0.0", "port": 8760, "token": "K7Q2M9XA"}
        assert started[-1] == lan and saved[-1]["remote"] == lan, (started, saved)
        assert finds[-1] == (True, [("10.0.0.9", 8760)]), finds
        assert app.remote_access() == {"extra_tokens": ["old"], "open_loopback": False}, app.remote_access()
        assert app.room_control_needs_prompt() is False

        res = app.apply_room_control(False, "")
        assert res.get("ok") is True, res
        assert app.get_room_control() == {"enabled": False, "token": ""}
        assert started[-1] == BASE_CFG["remote"] and saved[-1]["remote"] == BASE_CFG["remote"], started
        assert finds[-1][0] is False, finds
        assert app.room_control_needs_prompt() is False

        app._config = {}
        app.mark_room_control_asked()
        assert app.room_control_needs_prompt() is False and saved[-1]["room_control"]["asked"] is True
    finally:
        app_main._save_config = real_save


# ======================================================================
# Review fixes
# ======================================================================

def test_arm_by_filename_takes_todays_folder():
    """One folder per day: yesterday's deck with the same name stays queued after the switch, but the
    name means the file in the folder the PC is on now."""
    s = Side(files=("09-00_Opening.pdf",))
    day2 = tempfile.mkdtemp(prefix="sq_rc_day2_")
    try:
        assert arm(s, {"filename": "09-00_Opening.pdf"}).get("ok") is True
        s.wait_live("09-00_Opening.pdf")
        with open(os.path.join(day2, "09-00_Opening.pdf"), "wb") as f:
            f.write(b"%PDF-1.4 day two\n")
        s.main.schedule(lambda: s.watcher.set_folder(day2))
        wait(lambda: len(s.status()["queue"]) == 2, "day two's deck queued too")
        res = arm(s, {"filename": "09-00_Opening.pdf"})
        assert res.get("ok") is True and not res.get("already"), res
        wait(lambda: len(s.opened_paths) == 2, "day two's deck opened")
        assert os.path.normcase(os.path.dirname(s.opened_paths[-1])) == os.path.normcase(os.path.abspath(day2)), s.opened_paths
    finally:
        s.close()
        shutil.rmtree(day2, ignore_errors=True)


def test_room_control_keeps_previous_access():
    """Room Control on: the token Companion/other PCs used before still works, and a token-less
    web remote stays token-less for clients on this PC only."""
    import room_control
    from room_control import legacy_access
    assert legacy_access({}) == {"extra_tokens": [], "open_loopback": False}
    on = room_control.turn_on({"remote": {"enabled": True, "host": "127.0.0.1", "port": 8760, "token": ""}}, "RCTOKEN")
    assert legacy_access(on) == {"extra_tokens": [], "open_loopback": True}, legacy_access(on)
    on2 = room_control.turn_on({"remote": {"enabled": True, "host": "0.0.0.0", "port": 8760, "token": "OLD"}}, "RCTOKEN")
    assert legacy_access(on2) == {"extra_tokens": ["OLD"], "open_loopback": False}, legacy_access(on2)
    off = room_control.turn_on({"remote": {"enabled": False, "host": "127.0.0.1", "port": 8760, "token": ""}}, "RCTOKEN")
    assert legacy_access(off) == {"extra_tokens": [], "open_loopback": False}
    assert legacy_access(room_control.turn_off(on2)) == {"extra_tokens": [], "open_loopback": False}

    core = Side(files=(HEB,))
    try:
        srv = RemoteServer(core.core, port=0, token="RCTOKEN", extra_tokens=["OLD"], open_loopback=True)
        srv.start()
        try:
            for tok in ("", "OLD", "RCTOKEN"):
                st, _ = req(srv.bound_port, "GET", "/status", token=tok)
                assert st == 200, (tok, st)
        finally:
            srv.stop()
        strict = RemoteServer(core.core, port=0, token="RCTOKEN")
        strict.start()
        try:
            assert req(strict.bound_port, "GET", "/status")[0] == 401
            assert req(strict.bound_port, "GET", "/status", token="OLD")[0] == 401
        finally:
            strict.stop()
    finally:
        core.close()


def test_remote_port_is_exclusive():
    """A second server can never bind the port a running one listens on (Windows lets two share it
    with SO_REUSEADDR, and connections then land on either)."""
    s = Side(files=(HEB,))
    try:
        other = RemoteServer(s.core, port=s.port, token="")
        try:
            other.start()
        except OSError:
            pass
        else:
            other.stop()
            raise AssertionError(f"a second server bound port {s.port}")
    finally:
        s.close()


def test_command_never_runs_after_its_deadline():
    """now or never: a command the UI thread reaches only after the caller gave up is dropped."""
    import threading
    ran = []
    pl = Playlist()

    def slow_schedule(fn):
        threading.Timer(0.8, fn).start()               # a UI thread busy for 0.8 s

    core = CommandCore(pl, slow_schedule, open_item=lambda it: None, close_current=lambda: None,
                       slide=lambda a, n: None)
    res = core.call(lambda: ran.append(1) or {"ok": True}, timeout=0.3)
    assert res == {"ok": False, "error": "timeout waiting for UI thread"}, res
    time.sleep(1.2)
    assert ran == [], "the command ran after its deadline"
    res = core.call(lambda: {"ok": True, "v": 2}, timeout=2.0)
    assert res == {"ok": True, "v": 2}, res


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
    print(f"\nROOM-CONTROL {'PASS' if not failed else 'FAIL'}: {passed}/{passed + failed}", flush=True)
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
