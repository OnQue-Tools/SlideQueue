"""
test_work_alone.py — a SlideQueue that works alone takes no commands from other SlideQueues and sends them none
(1.16.0).

    python legacy/test_work_alone.py

Asked for on 2026-12-26: "when the main is not working or not connected, and there is an issue, so you have to
backup. If still the main controls the backup on live, that can be an issue. We need to be able to work from
each one of them separately."

Two real sides (CommandCore + RemoteServer + Fleet on 127.0.0.1, a fake player), each with the other added by
address. A command another SlideQueue passes on carries X-SlideQueue-From (fleet.command_headers, since 1.9.1);
this machine's own window, clicker, web remote page, Companion and OnQue Room Control send none.

  W1  With the switch off the main drives the backup as before.
  W2  With the switch on, every live command the main passes on is refused with words the main can show, and
      nothing moves on the backup: sent together (/fleet/send) and driven through the main's page (/m/<mid>/).
  W3  The backup's own web remote and Companion (no X-SlideQueue-From) go on working fully.
  W4  The switch is in /status and in what the other machine lists; watching the backup still works.
  W5  A machine that works alone sends nothing to the others; its own part of a "together" press still happens.
  W6  Only the machine itself switches it: another SlideQueue is refused, and it is not relayed.
  W7  The main drops out in the middle of a show and comes back: the backup's own commands are not slowed,
      the returning main is still refused, and switching off changes nothing on air by itself.
  W8  A SlideQueue older than 1.9.1 sends no X-SlideQueue-From: it cannot be told from a web remote, and is let
      in (written down, not wished for).
  W9  The web remote page has the switch.
"""
from __future__ import annotations

import http.client
import json
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

from fleet import Fleet, ALONE_NOT_SENT                         # noqa: E402
from playlist import Playlist                                   # noqa: E402
from remote_server import RemoteServer, dispatch, ALONE_REFUSED, ALONE_OWN_SWITCH   # noqa: E402
from sq_core import CommandCore                                 # noqa: E402
from test_machines import FakeMain, wait                        # noqa: E402

LIVE_COMMANDS = (("/slide/next", {}), ("/slide/prev", {}), ("/slide/goto", {"n": 9}), ("/deck/disarm", {}),
                 ("/deck/reload", {}), ("/deck/arm", {"index": 1}), ("/queue/next", {}),
                 ("/queue/remove", {"index": 1}), ("/queue/reorder", {"from": 0, "to": 1}))


class Side:
    def __init__(self, name: str, port: int):
        self.name, self.port = name, port
        self.id = name.lower() + "-id"
        self.alone = False
        self.main = FakeMain()
        self.slide = [0, 0]
        self.opened = []
        self.pl = Playlist()
        ident = lambda: {"id": self.id, "name": self.name}      # noqa: E731
        self.core = CommandCore(
            self.pl, self.main.schedule,
            open_item=self._open, close_current=lambda: None, slide=self._slide,
            live_type=lambda: "pdf", live_slide=lambda: tuple(self.slide),
            identity=ident, machines=lambda: self.fleet.snapshot(), alone=lambda: self.alone,
        )
        self.fleet = Fleet(
            identity=ident, own_port=lambda: port, own_auth=lambda: False, token_for_others=lambda: "",
            local_send=lambda path, body: dispatch(self.core, path, body),
            on_change=lambda snap: self.main.schedule(lambda: self.core.publish_machines(snap)),
            discovery_port=0, alone=lambda: self.alone,
        )
        self.server = None
        self.start_server()

    def start_server(self):
        self.server = RemoteServer(self.core, port=self.port, fleet=lambda: self.fleet,
                                   identity=lambda: {"id": self.id, "name": self.name},
                                   alone=lambda: self.alone, set_alone=self.set_alone)
        self.server.start()

    def set_alone(self, on: bool) -> dict:
        self.alone = bool(on)
        self.core.publish_state()
        return {"ok": True, "alone": self.alone}

    def _open(self, item):
        self.opened.append(item.display_name)
        self.slide = [1, 12]
        self.core.on_player_event({"type": "open_done"})
        self.core.on_player_event({"type": "slide", "current": 1, "count": 12})

    def _slide(self, action, n):
        self.slide[0] = {"next": self.slide[0] + 1, "prev": self.slide[0] - 1}.get(action, n)
        self.core.on_player_event({"type": "slide", "current": self.slide[0], "count": 12})

    def picture(self):
        st = self.core.call(self.core.status)
        return (st["live_state"], st["active_index"], tuple(self.slide), [q["name"] for q in st["queue"]])


def req(port, method, path, body=None, sender=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    h = {"Content-Type": "application/json"}
    if sender is not None:
        h["X-SlideQueue-From"] = sender
    c.request(method, path, body=json.dumps(body).encode() if body is not None else None, headers=h)
    r = c.getresponse()
    data = r.read()
    c.close()
    return r.status, json.loads(data) if data else {}


def listed(side, other):
    for m in side.fleet.snapshot()["machines"]:
        if m["online"] and m["name"] == other.name:
            return m
    return None


def main():
    tmp = tempfile.mkdtemp()
    decks = []
    for n in ("Opening.pdf", "Keynote talk.pdf"):
        decks.append(os.path.join(tmp, n))
        with open(decks[-1], "wb") as f:
            f.write(b"%PDF-1.4\n")

    a, b = Side("Main", 18771), Side("Backup", 18772)
    a.fleet.start(find=False, added=[("127.0.0.1", b.port)])
    b.fleet.start(find=False, added=[("127.0.0.1", a.port)])
    for s in (a, b):
        for d in decks:
            req(s.port, "POST", "/queue/add", {"path": d})
        req(s.port, "POST", "/deck/arm", {"index": 0})
        wait(lambda: s.picture()[0] == "LIVE", f"{s.name} live")
    bm = wait(lambda: listed(a, b), "the backup listed on the main")["mid"]
    am = wait(lambda: listed(b, a), "the main listed on the backup")["mid"]

    # W1
    st, res = req(a.port, "POST", "/fleet/send", {"targets": ["local", bm], "path": "/slide/next"})
    assert res["ok"] and (a.slide[0], b.slide[0]) == (2, 2), (res, a.slide, b.slide)
    st, res = req(a.port, "POST", f"/m/{bm}/slide/next", {})
    assert st == 200 and res.get("ok") and b.slide[0] == 3, (st, res, b.slide)
    assert a.core.call(a.core.status)["alone"] is False and listed(a, b)["alone"] is False
    print("ok  W1 switch off: the main drives the backup, together and through its page")

    # W2
    st, res = req(b.port, "POST", "/machine/alone", {"on": True})
    assert st == 200 and res == {"ok": True, "alone": True}, (st, res)
    before = b.picture()
    for path, body in LIVE_COMMANDS:
        st, res = req(a.port, "POST", "/fleet/send", {"targets": [bm], "path": path, "body": body})
        got = res["results"][bm]
        assert res["ok"] is False and got == {"ok": False, "error": ALONE_REFUSED}, (path, res)
        st, res = req(a.port, "POST", f"/m/{bm}{path}", body)
        assert st == 403 and res == {"ok": False, "error": ALONE_REFUSED}, (path, st, res)
    st, res = req(a.port, "POST", "/fleet/send", {"targets": [bm], "path": "/queue/add", "body": {"path": decks[0]}})
    assert res["results"][bm]["error"] == ALONE_REFUSED, res
    st, res = req(b.port, "POST", "/folder/upload?name=late.pdf", {}, sender=a.id)
    assert st == 403 and res["error"] == ALONE_REFUSED, (st, res)
    time.sleep(0.3)
    assert b.picture() == before, (before, b.picture())
    assert "alone" in ALONE_REFUSED and "other" in ALONE_REFUSED, ALONE_REFUSED
    print("ok  W2 switch on: every command the main passes on is refused in words; nothing moved on the backup")

    # W3
    st, res = req(b.port, "POST", "/slide/next", {})
    assert st == 200 and res.get("ok") and b.slide[0] == 4, (st, res, b.slide)
    st, res = req(b.port, "POST", "/slide/goto", {"n": 6})
    assert res.get("ok") and b.slide[0] == 6, (res, b.slide)
    print("ok  W3 the backup's own web remote and Companion go on working")

    # W4
    st, res = req(b.port, "GET", "/status")
    assert res["alone"] is True, res.get("alone")
    wait(lambda: listed(a, b) and listed(a, b)["alone"] is True, "the main lists the backup as working alone")
    st, res = req(a.port, "GET", f"/m/{bm}/status")
    assert st == 200 and res["alone"] is True and res["slide"]["current"] == 6, (st, res.get("slide"))
    print("ok  W4 the switch shows in /status and in the main's list; the main can still watch the backup")

    # W5
    was = a.picture()
    st, res = req(b.port, "POST", "/fleet/send", {"targets": ["local", am], "path": "/slide/next"})
    assert res["results"]["local"].get("ok") and b.slide[0] == 7, (res, b.slide)
    assert res["results"][am] == {"ok": False, "error": ALONE_NOT_SENT}, res
    st, res = req(b.port, "POST", f"/m/{am}/slide/next", {})
    assert st == 409 and res == {"ok": False, "error": ALONE_NOT_SENT}, (st, res)
    st, res = req(b.port, "GET", f"/m/{am}/status")
    assert st == 200 and res["machine"]["name"] == "Main", (st, res.get("machine"))
    time.sleep(0.3)
    assert a.picture() == was, (was, a.picture())
    print("ok  W5 working alone it sends nothing to the others; its own part of the press still happens")

    # W6
    st, res = req(b.port, "POST", "/machine/alone", {"on": False}, sender=a.id)
    assert st == 403 and res == {"ok": False, "error": ALONE_OWN_SWITCH} and b.alone is True, (st, res)
    st, res = req(a.port, "POST", f"/m/{bm}/machine/alone", {"on": False})
    assert st == 404 and b.alone is True, (st, res)
    st, res = req(b.port, "POST", "/machine/alone", {})
    assert st == 400 and b.alone is True, (st, res)
    print("ok  W6 only the machine itself switches it")

    # W7
    a.server.stop()                                   # the main drops out in the middle of the show
    wait(lambda: listed(b, a) is None, "the backup sees the main gone", 60)
    t0 = time.monotonic()
    st, res = req(b.port, "POST", "/slide/next", {})
    took = time.monotonic() - t0
    assert res.get("ok") and b.slide[0] == 8 and took < 1.0, (res, b.slide, took)
    a.start_server()                                  # ...and comes back, still set to drive the backup
    wait(lambda: listed(a, b), "the main sees the backup again", 20)
    before = b.picture()
    st, res = req(a.port, "POST", "/fleet/send", {"targets": ["local", bm], "path": "/slide/next"})
    assert res["results"][bm] == {"ok": False, "error": ALONE_REFUSED} and b.picture() == before, res
    st, res = req(b.port, "POST", "/machine/alone", {"on": False})
    assert res == {"ok": True, "alone": False}, res
    time.sleep(0.3)
    assert b.picture() == before, "switching off changed something on air"
    st, res = req(a.port, "POST", "/fleet/send", {"targets": [bm], "path": "/slide/next"})
    assert res["ok"] and b.slide[0] == 9, (res, b.slide)
    print(f"ok  W7 the main dropped out and came back: own command took {took*1000:.0f} ms, the main stayed "
          "refused until the switch was turned off, and turning it off moved nothing")

    # W8
    req(b.port, "POST", "/machine/alone", {"on": True})
    st, res = req(b.port, "POST", "/slide/next", {})                       # what a pre-1.9.1 SlideQueue sends
    assert res.get("ok") and b.slide[0] == 10, (res, b.slide)
    print("ok  W8 a sender that does not say it is a SlideQueue (older than 1.9.1) cannot be told apart")

    # W9: the web remote page has the switch (how it behaves in a browser is tried by hand)
    c = http.client.HTTPConnection("127.0.0.1", b.port, timeout=10)
    c.request("GET", "/")
    page = c.getresponse().read().decode("utf-8")
    c.close()
    for needle in ('id="alone"', '"/machine/alone"', 'id="alonebar"', "Work alone"):
        assert needle in page, f"the web remote page lacks {needle}"
    print("ok  W9 the web remote page carries the Work alone switch and its banner")

    for s in (a, b):
        s.fleet.stop()
        s.server.stop()
    print("\nall passed")


if __name__ == "__main__":
    main()
