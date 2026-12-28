"""
test_rooms.py — a room's PCs see and drive each other only (1.9.1).

    python legacy/test_rooms.py              (all tests)
    python legacy/test_rooms.py test_beacon_names_the_room ...   (some)

OnQue Room Control tells each SlideQueue which room it is in (POST /room/set, the Room Control token
only). From then on:

  * the beacon names the room ("room": key) while Room Control mode is on;
  * a PC in Room Control mode lists a found PC only when that PC announces the same room; with no
    room yet it lists nobody; a SlideQueue outside Room Control mode never lists a room's PC;
  * a PC added by address stays listed (someone typed it), but
  * a PC in Room Control mode refuses a command sent by a SlideQueue of another room (or of none).
    Room Control itself, Companion and this PC's own remote page are not SlideQueues: unaffected.

Real Fleet + CommandCore + RemoteServer on 127.0.0.1, fake player; beacons are fed by hand and
nothing binds or sends on UDP.
"""
from __future__ import annotations

import copy
import http.client
import json
import os
import sys
import tempfile
import time

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except AttributeError:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

import room_control                         # noqa: E402
from fleet import Fleet                     # noqa: E402
from playlist import Playlist               # noqa: E402
from remote_server import RemoteServer, dispatch   # noqa: E402
from sq_core import CommandCore             # noqa: E402
from test_machines import FakeMain, wait    # noqa: E402

TOKEN = "K7Q2M9XA"
OTHER_ROOM = "this PC takes commands only from its own room's PCs and from Room Control"


def beacon(mid, port, *, rc=True, room=None, name=None):
    msg = {"sq": 1, "id": mid, "name": name or mid, "port": port, "auth": True, "lan": True, "rc": rc,
           "v": "1.9.1"}
    if room:
        msg["room"] = room
    return json.dumps(msg).encode()


def closed_port() -> int:
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class Pc:
    """One SlideQueue PC. `room` is a dict the test changes ({"key", "name"}), as the app's config would."""

    def __init__(self, name, *, rc=True, room="", token=TOKEN, extra_tokens=()):
        self.name, self.id = name, name.lower().replace(" ", "-") + "-id"
        self.rc = rc
        self.room = {"key": room, "name": room and f"Room {room}"}
        self.main = FakeMain()
        self.moves: list = []
        self.core = CommandCore(
            Playlist(), self.main.schedule,
            open_item=lambda item: self.core.on_player_event({"type": "open_done"}),
            close_current=lambda: None,
            slide=lambda action, n: self.moves.append(action),
            live_type=lambda: "pdf", live_slide=lambda: (1, 9),
            identity=lambda: {"id": self.id, "name": self.name},
            machines=lambda: self.fleet.snapshot(),
            room_control=lambda: self.rc,
            room=lambda: dict(self.room) if self.rc else {"key": "", "name": ""},
        )
        self.server = RemoteServer(self.core, port=0, token=token, fleet=lambda: self.fleet,
                                   identity=lambda: {"id": self.id, "name": self.name},
                                   extra_tokens=extra_tokens,
                                   room=lambda: {"enabled": self.rc, "key": self.room["key"]},
                                   set_room=self.set_room)
        self.server.start()
        self.port = self.server.bound_port
        self.fleet = Fleet(
            identity=lambda: {"id": self.id, "name": self.name},
            own_port=lambda: self.port, own_auth=lambda: bool(token),
            token_for_others=lambda: token,
            local_send=lambda path, body: dispatch(self.core, path, body),
            own_room_control=lambda: self.rc, own_room=lambda: self.room["key"] if self.rc else "",
            version="1.9.1", discovery_port=0,
        )
        self.fleet.start(find=False, added=[])
        # a deck on screen, so there are slides to advance
        deck = os.path.join(tempfile.mkdtemp(prefix="sq_rooms_"), "Talk.pdf")
        with open(deck, "wb") as f:
            f.write(b"%PDF-1.4\n")
        assert dispatch(self.core, "/queue/add", {"path": deck}).get("ok")
        assert dispatch(self.core, "/deck/arm", {"index": 0}).get("ok")
        wait(lambda: self.core.call(self.core.status)["live_state"] == "LIVE", f"{name}: deck live")

    def set_room(self, key, name):
        if not self.rc:
            return {"ok": False, "error": "Room Control mode is off"}
        self.room = {"key": key, "name": name}
        self.fleet.refilter()
        return {"ok": True, "room": dict(self.room)}

    def hears(self, other, *, rc=None, room=None):
        """`other`'s beacon reaches this PC (as `other` would announce it, unless overridden)."""
        rc = other.rc if rc is None else rc
        room = (other.room["key"] if other.rc else "") if room is None else room
        self.fleet.handle_datagram(beacon(other.id, other.port, rc=rc, room=room, name=other.name), "127.0.0.1")

    def listed(self):
        return [m["name"] for m in self.fleet.snapshot()["machines"]]

    def close(self):
        self.fleet.stop()
        self.server.stop()


def req(port, method, path, body=None, token="", headers=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    h = {"Content-Type": "application/json; charset=utf-8", **(headers or {})}
    if token:
        h["X-SlideQueue-Token"] = token
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    c.request(method, path, body=data, headers=h)
    r = c.getresponse()
    raw = r.read()
    c.close()
    return r.status, (json.loads(raw.decode("utf-8")) if raw else {})


def fleet_of(*, rc, room=""):
    return Fleet(identity=lambda: {"id": "me", "name": "Me"}, own_port=lambda: 8760, own_auth=lambda: True,
                 token_for_others=lambda: "", local_send=lambda path, body: {"ok": True},
                 own_room_control=lambda: rc, own_room=lambda: room, version="1.9.1", discovery_port=0)


# ======================================================================
# the beacon
# ======================================================================

def test_beacon_names_the_room():
    msg = json.loads(fleet_of(rc=True, room="room_a1")._beacon())
    assert msg["room"] == "room_a1" and msg["rc"] is True, msg
    assert "room" not in json.loads(fleet_of(rc=True)._beacon()), "no room yet: no room in the beacon"
    assert "room" not in json.loads(fleet_of(rc=False, room="room_a1")._beacon()), "Room Control mode off"


# ======================================================================
# who is listed
# ======================================================================

def _names(fleet):
    return sorted(m["name"] for m in fleet.snapshot()["machines"])


def test_room_pc_lists_only_its_own_room():
    f = fleet_of(rc=True, room="room_a1")
    f.start(find=False, added=[])
    try:
        port = closed_port()
        f.handle_datagram(beacon("mate", port, room="room_a1", name="A Backup"), "127.0.0.1")
        f.handle_datagram(beacon("other", port, room="room_b2", name="B Main"), "127.0.0.2")
        f.handle_datagram(beacon("roomless", port, name="No room"), "127.0.0.3")
        f.handle_datagram(beacon("plain", port, rc=False, name="Not Room Control"), "127.0.0.4")
        f.handle_datagram(beacon("old", port, rc=False, room="room_a1", name="Liar"), "127.0.0.5")
        assert _names(f) == ["A Backup"], _names(f)
    finally:
        f.stop()


def test_room_pc_without_a_room_lists_nobody():
    f = fleet_of(rc=True, room="")
    f.start(find=False, added=[])
    try:
        port = closed_port()
        f.handle_datagram(beacon("a", port, room="room_a1", name="A Main"), "127.0.0.1")
        f.handle_datagram(beacon("b", port, name="No room"), "127.0.0.2")
        f.handle_datagram(beacon("c", port, rc=False, name="Plain"), "127.0.0.3")
        assert _names(f) == [], _names(f)
    finally:
        f.stop()


def test_outside_slidequeue_never_lists_a_room_pc():
    f = fleet_of(rc=False)
    f.start(find=False, added=[])
    try:
        port = closed_port()
        f.handle_datagram(beacon("a", port, room="room_a1", name="A Main"), "127.0.0.1")
        f.handle_datagram(beacon("b", port, name="Room Control, no room"), "127.0.0.2")
        f.handle_datagram(beacon("c", port, rc=False, name="Plain"), "127.0.0.3")
        legacy = {"sq": 1, "id": "d", "name": "1.4 PC", "port": port, "auth": False}   # no "rc" at all
        f.handle_datagram(json.dumps(legacy).encode(), "127.0.0.4")
        assert _names(f) == ["1.4 PC", "Plain"], _names(f)
    finally:
        f.stop()


def test_a_pc_that_changes_room_leaves_the_list():
    f = fleet_of(rc=True, room="room_a1")
    f.start(find=False, added=[])
    try:
        port = closed_port()
        f.handle_datagram(beacon("mate", port, room="room_a1", name="A Backup"), "127.0.0.1")
        assert _names(f) == ["A Backup"]
        f.handle_datagram(beacon("mate", port, room="room_b2", name="A Backup"), "127.0.0.1")
        assert _names(f) == [], "moved to another room: gone at its next beacon"
        f.handle_datagram(beacon("mate", port, room="room_a1", name="A Backup"), "127.0.0.1")
        assert _names(f) == ["A Backup"], "and back"
    finally:
        f.stop()


def test_my_room_changes_the_list_is_filtered_again():
    room = {"key": "room_a1"}
    f = Fleet(identity=lambda: {"id": "me", "name": "Me"}, own_port=lambda: 8760, own_auth=lambda: True,
              token_for_others=lambda: "", local_send=lambda path, body: {"ok": True},
              own_room_control=lambda: True, own_room=lambda: room["key"], version="1.9.1", discovery_port=0)
    f.start(find=False, added=[])
    try:
        port = closed_port()
        f.handle_datagram(beacon("mate", port, room="room_a1", name="A Backup"), "127.0.0.1")
        assert _names(f) == ["A Backup"]
        room["key"] = "room_b2"
        f.refilter()
        assert _names(f) == [], "this PC moved to room B: room A's PC is dropped at once"
        f.handle_datagram(beacon("mate", port, room="room_a1", name="A Backup"), "127.0.0.1")
        assert _names(f) == []
        f.handle_datagram(beacon("b", port, room="room_b2", name="B Backup"), "127.0.0.2")
        assert _names(f) == ["B Backup"]
        room["key"] = ""
        f.refilter()
        assert _names(f) == [], "taken out of its room: nobody"
    finally:
        f.stop()


def test_added_by_address_stays_listed():
    port = closed_port()
    f = fleet_of(rc=True, room="room_a1")
    f.start(find=False, added=[("127.0.0.1", port)])
    try:
        assert len(f.snapshot()["machines"]) == 1
        f.refilter()
        assert len(f.snapshot()["machines"]) == 1, "typed by hand: kept"
    finally:
        f.stop()


# ======================================================================
# Room Control sets the room
# ======================================================================

def test_room_control_sets_the_room():
    pc = Pc("A Main", extra_tokens=("old",))
    try:
        st, res = req(pc.port, "GET", "/status", token=TOKEN)
        assert res["room"] == {"key": "", "name": ""}, res.get("room")
        st, res = req(pc.port, "POST", "/room/set", {"key": "room_a1", "name": "אולם א"}, token=TOKEN)
        assert st == 200 and res["ok"] is True and res["room"] == {"key": "room_a1", "name": "אולם א"}, (st, res)
        st, res = req(pc.port, "GET", "/status", token=TOKEN)
        assert res["room"] == {"key": "room_a1", "name": "אולם א"}, res["room"]
        assert json.loads(pc.fleet._beacon())["room"] == "room_a1"
        # only the Room Control token: not Companion's older access, not no token
        st, res = req(pc.port, "POST", "/room/set", {"key": "room_x", "name": "X"}, token="old")
        assert st == 401, (st, res)
        st, res = req(pc.port, "POST", "/room/set", {"key": "room_x", "name": "X"})
        assert st == 401, (st, res)
        assert pc.room["key"] == "room_a1"
        # out of its room
        st, res = req(pc.port, "POST", "/room/set", {"key": "", "name": ""}, token=TOKEN)
        assert st == 200 and res["room"] == {"key": "", "name": ""}, (st, res)
        assert "room" not in json.loads(pc.fleet._beacon())
        # a key is short text
        st, res = req(pc.port, "POST", "/room/set", {"key": 7, "name": "X"}, token=TOKEN)
        assert st == 400 and res["ok"] is False, (st, res)
        st, res = req(pc.port, "POST", "/room/set", {"key": "k" * 65, "name": "X"}, token=TOKEN)
        assert st == 400 and res["ok"] is False, (st, res)
    finally:
        pc.close()


def test_room_is_refused_while_room_control_mode_is_off():
    pc = Pc("Plain", rc=False)
    try:
        st, res = req(pc.port, "POST", "/room/set", {"key": "room_a1", "name": "A"}, token=TOKEN)
        assert res["ok"] is False and res["error"] == "Room Control mode is off", (st, res)
        st, res = req(pc.port, "GET", "/status", token=TOKEN)
        assert res["room"] == {"key": "", "name": ""}, res["room"]
    finally:
        pc.close()


# ======================================================================
# commands between PCs
# ======================================================================

def test_command_from_another_room_is_refused():
    a = Pc("A Main", room="room_a1")
    b = Pc("B Main", room="room_b2")
    mate = Pc("B Backup", room="room_b2")
    try:
        # A's operator typed B's address by hand (a found PC of another room is not even listed)
        a.fleet.start(find=False, added=[("127.0.0.1", b.port)])
        mid = wait(lambda: [m for m in a.fleet.snapshot()["machines"] if m["online"]], "B online on A")[0]["mid"]
        res = a.fleet.post(mid, "/slide/next", {})
        assert res == {"ok": False, "error": OTHER_ROOM}, res
        time.sleep(0.3)
        assert b.moves == [], b.moves
        # through A's own remote page (a phone on A): the relay carries who is asking too
        st, res = req(a.port, "POST", f"/m/{mid}/slide/next", {}, token=TOKEN)
        assert st == 403 and res == {"ok": False, "error": OTHER_ROOM}, (st, res)
        st, res = req(a.port, "POST", "/fleet/send", {"targets": [mid], "path": "/queue/next"}, token=TOKEN)
        assert res["results"][mid] == {"ok": False, "error": OTHER_ROOM}, res
        time.sleep(0.3)
        assert b.moves == [], b.moves
        # ... while B's own Backup drives it
        mate.hears(b)
        mid2 = wait(lambda: [m for m in mate.fleet.snapshot()["machines"] if m["online"]], "B online on its Backup")[0]["mid"]
        res = mate.fleet.post(mid2, "/slide/next", {})
        assert res.get("ok") is True, res
        wait(lambda: b.moves == ["next"], "B moved one slide")
    finally:
        a.close(); b.close(); mate.close()


def test_room_control_and_this_pcs_own_remote_are_not_refused():
    b = Pc("B Main", room="room_b2")
    try:
        st, res = req(b.port, "POST", "/slide/next", {}, token=TOKEN)          # Room Control, a phone, Companion
        assert st == 200 and res.get("ok") is True, (st, res)
        wait(lambda: b.moves == ["next"], "moved")
    finally:
        b.close()


def test_a_slidequeue_outside_room_control_is_refused_by_a_room_pc():
    b = Pc("B Main", room="room_b2")
    try:
        hdr = {"X-SlideQueue-From": "foh-id"}                                  # no room: not a room's PC
        st, res = req(b.port, "POST", "/slide/next", {}, token=TOKEN, headers=hdr)
        assert st == 403 and res == {"ok": False, "error": OTHER_ROOM}, (st, res)
        hdr = {"X-SlideQueue-From": "x-id", "X-SlideQueue-Room": "room_b2"}
        st, res = req(b.port, "POST", "/slide/next", {}, token=TOKEN, headers=hdr)
        assert st == 200 and res.get("ok") is True, (st, res)
        # a room PC with no room yet takes no SlideQueue's commands (and "" never matches "")
        b.room = {"key": "", "name": ""}
        st, res = req(b.port, "POST", "/slide/next", {}, token=TOKEN, headers={"X-SlideQueue-From": "x-id"})
        assert st == 403, (st, res)
        st, res = req(b.port, "POST", "/slide/next", {}, token=TOKEN,
                      headers={"X-SlideQueue-From": "x-id", "X-SlideQueue-Room": ""})
        assert st == 403, (st, res)
        time.sleep(0.2)
        assert b.moves == ["next"], b.moves
    finally:
        b.close()


def test_outside_room_control_nothing_changes():
    foh = Pc("FOH", rc=False)
    stage = Pc("Stage", rc=False)
    try:
        foh.hears(stage)
        mid = wait(lambda: [m for m in foh.fleet.snapshot()["machines"] if m["online"]], "Stage online on FOH")[0]["mid"]
        res = foh.fleet.post(mid, "/slide/next", {})
        assert res.get("ok") is True, res
        wait(lambda: stage.moves == ["next"], "Stage moved")
    finally:
        foh.close(); stage.close()


# ======================================================================
# one clicker for the room's PCs (1.9.2)
# ======================================================================

def test_one_clicker_moves_the_rooms_backup_and_never_another_hall():
    import main as app_main
    player = app_main.player                                 # the Mac's own player on a Mac (clicker: 1.16.0)
    a = Pc("A Main", room="room_a1")
    backup = Pc("A Backup", room="room_a1")
    other = Pc("B Main", room="room_b2")
    real = player.deck_handles_key
    player.deck_handles_key = lambda key: False              # another program is in front on A Main
    try:
        a.hears(backup)
        a.hears(other)                                       # another hall: never listed
        mid = wait(lambda: [m for m in a.fleet.snapshot()["machines"] if m["online"]], "Backup online on Main")[0]["mid"]
        assert a.listed() == ["A Backup"], a.listed()
        app = app_main.SlideQueueApp.__new__(app_main.SlideQueueApp)
        app._config = {"machines": {"together": True, "ticked": [mid, other.id]}}   # a stale tick on hall B's PC
        app.core, app._fleet = a.core, a.fleet
        app._schedule = lambda fn: fn()
        app._on_clicker("next", "page down")
        wait(lambda: a.moves == ["next"] and backup.moves == ["next"], "Main and its Backup both moved one slide")
        app._on_clicker("prev", "page up")
        wait(lambda: a.moves == ["next", "prev"] and backup.moves == ["next", "prev"], "and back")
        time.sleep(0.3)
        assert other.moves == [], other.moves
    finally:
        player.deck_handles_key = real
        a.close(); backup.close(); other.close()


# ======================================================================
# the saved setting (room_control.py)
# ======================================================================

def test_the_room_is_saved_with_room_control_mode():
    cfg = room_control.turn_on({}, TOKEN)
    assert room_control.room_of(cfg) == {"key": "", "name": ""}
    cfg2 = room_control.set_room(cfg, "room_a1", "  אולם א ")
    assert room_control.room_of(cfg2) == {"key": "room_a1", "name": "אולם א"}
    assert room_control.room_of(cfg) == {"key": "", "name": ""}, "the config given is never changed"
    # a new token keeps the room; turning the mode off forgets it
    again = room_control.turn_on(cfg2, "NEWTOKEN")
    assert room_control.room_of(again) == {"key": "room_a1", "name": "אולם א"}
    off = room_control.turn_off(again)
    assert room_control.room_of(off) == {"key": "", "name": ""}
    assert room_control.room_of(room_control.turn_on(off, TOKEN)) == {"key": "", "name": ""}
    # not in Room Control mode: nothing to belong to
    for bad in ({}, off):
        try:
            room_control.set_room(bad, "room_a1", "A")
        except ValueError as exc:
            assert str(exc) == "Room Control mode is off", exc
        else:
            raise AssertionError("set_room outside Room Control mode must be refused")
    assert room_control.room_of(room_control.set_room(cfg2, "", "x")) == {"key": "", "name": ""}


def test_app_set_room():
    """SlideQueueApp.set_room, without its window: saves, filters the list again, tells the remotes."""
    import types
    import main as app_main
    saved, calls = [], []
    real_save = app_main._save_config
    app_main._save_config = lambda data: saved.append(copy.deepcopy(data))   # never the real config
    try:
        app = app_main.SlideQueueApp.__new__(app_main.SlideQueueApp)
        app._config = room_control.turn_on({}, TOKEN)
        app._fleet = types.SimpleNamespace(refilter=lambda: calls.append("refilter"))
        app.core = types.SimpleNamespace(publish_state=lambda: calls.append("state"))
        assert app.get_room() == {"key": "", "name": ""}
        res = app.set_room("room_a1", "Hall A")
        assert res == {"ok": True, "room": {"key": "room_a1", "name": "Hall A"}}, res
        assert app.get_room() == {"key": "room_a1", "name": "Hall A"}
        assert saved[-1]["room_control"]["room"] == {"key": "room_a1", "name": "Hall A"}, saved[-1]
        assert calls == ["refilter", "state"], calls
        n = len(saved)
        assert app.set_room("room_a1", "Hall A")["ok"] is True
        assert len(saved) == n and calls == ["refilter", "state"], "the same room again: nothing to do"
        app._config = {}
        assert app.set_room("room_a1", "Hall A") == {"ok": False, "error": "Room Control mode is off"}
        assert app.get_room() == {"key": "", "name": ""}
    finally:
        app_main._save_config = real_save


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
    print(f"\nROOMS {'PASS' if not failed else 'FAIL'}: {passed}/{passed + failed}", flush=True)
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
