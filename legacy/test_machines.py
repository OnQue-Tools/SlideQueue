"""
test_machines.py — two SlideQueues in one process find, watch and drive each other.

    python legacy/test_machines.py

Each side is a real CommandCore + RemoteServer + Fleet on 127.0.0.1 with a fake player, so
it covers the HTTP API, the /m/<mid>/ relay, /fleet/send and the "machines" events without
PowerPoint. Discovery is fed a beacon by hand (UDP broadcast does not loop back reliably).
"""
from __future__ import annotations

import http.client
import json
import os
import queue
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

from fleet import Fleet                    # noqa: E402
from playlist import Playlist              # noqa: E402
from remote_server import RemoteServer, dispatch   # noqa: E402
from sq_core import CommandCore            # noqa: E402


class FakeMain:
    """A 'main thread' that runs scheduled callables in order, like root.after(0, fn)."""

    def __init__(self):
        self.q = queue.Queue()
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        while True:
            self.q.get()()

    def schedule(self, fn):
        self.q.put(fn)


class Side:
    def __init__(self, name: str, port: int, token: str = "", others_token: str = ""):
        self.name = name
        self.id = name.lower().replace(" ", "") + "-id"
        self.main = FakeMain()
        self.slide = [0, 0]
        self.pl = Playlist()
        self.events = []
        self.core = CommandCore(
            self.pl, self.main.schedule,
            open_item=self._open, close_current=lambda: None, slide=self._slide,
            live_type=lambda: "pdf", live_slide=lambda: tuple(self.slide),
            identity=lambda: {"id": self.id, "name": self.name},
            machines=lambda: self.fleet.snapshot(),
        )
        self.fleet = Fleet(
            identity=lambda: {"id": self.id, "name": self.name},
            own_port=lambda: port, own_auth=lambda: bool(token),
            token_for_others=lambda: others_token,
            local_send=lambda path, body: dispatch(self.core, path, body),
            on_change=lambda snap: self.main.schedule(lambda: self._machines(snap)),
            discovery_port=0,
        )
        self.server = RemoteServer(self.core, port=port, token=token,
                                   fleet=lambda: self.fleet,
                                   identity=lambda: {"id": self.id, "name": self.name})
        self.server.start()
        self.port = port

    def _machines(self, snap):
        self.events.append(snap)
        self.core.publish_machines(snap)

    def _open(self, item):
        self.slide = [1, 12]
        self.core.on_player_event({"type": "open_done"})
        self.core.on_player_event({"type": "slide", "current": 1, "count": 12})

    def _slide(self, action, n):
        if action == "next":
            self.slide[0] += 1
        elif action == "prev":
            self.slide[0] -= 1
        elif action == "goto":
            self.slide[0] = n
        self.core.on_player_event({"type": "slide", "current": self.slide[0], "count": 12})

    def local_move(self, n):
        """A presenter clicks in PowerPoint itself: the player reports it, nobody sent a command."""
        self.slide[0] = n
        self.core.on_player_event({"type": "slide", "current": n, "count": 12})


def req(port, method, path, body=None, token=""):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    h = {"Content-Type": "application/json"}
    if token:
        h["X-SlideQueue-Token"] = token
    c.request(method, path, body=json.dumps(body).encode() if body is not None else None, headers=h)
    r = c.getresponse()
    data = r.read()
    c.close()
    return r.status, json.loads(data) if data else {}


def wait(cond, what, timeout=8.0):
    end = time.time() + timeout
    while time.time() < end:
        try:
            v = cond()
        except Exception:
            v = None
        if v:
            return v
        time.sleep(0.05)
    raise AssertionError(f"timed out waiting for: {what}")


def read_sse(port, path, n, token=""):
    """Read the first *n* data events of an SSE stream."""
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    c.request("GET", path, headers={"X-SlideQueue-Token": token} if token else {})
    r = c.getresponse()
    assert r.status == 200, r.status
    out = []
    while len(out) < n:
        line = r.fp.readline()
        if line.startswith(b"data: "):
            out.append(json.loads(line[6:]))
    c.close()
    return out


def main():
    tmp = tempfile.mkdtemp()
    deck = os.path.join(tmp, "Intro.pdf")
    with open(deck, "wb") as f:
        f.write(b"%PDF-1.4\n")

    a = Side("FOH", 18761)
    b = Side("Stage L", 18762, token="s3cret", others_token="")
    a.fleet.start(find=False, added=[])
    b.fleet.start(find=False, added=[])
    req(b.port, "POST", "/queue/add", {"path": deck}, token="s3cret")

    # 1. discovery: B's beacon reaches A
    a.fleet.handle_datagram(json.dumps({"sq": 1, "id": b.id, "name": "Stage L", "port": b.port,
                                        "auth": True}).encode(), "127.0.0.1")
    a.fleet.handle_datagram(json.dumps({"sq": 1, "id": a.id, "name": "FOH", "port": a.port}).encode(),
                            "127.0.0.1")                      # its own beacon: ignored
    snap = wait(lambda: a.fleet.snapshot()["machines"], "B listed on A")
    assert len(snap) == 1 and snap[0]["mid"] == b.id, snap
    # B wants a token and A has none for it yet
    wait(lambda: a.fleet.snapshot()["machines"][0]["status"] == "needs token", "needs token")
    st, res = req(a.port, "POST", "/fleet/send", {"targets": [b.id], "path": "/slide/next"})
    assert res["results"][b.id]["error"] == "needs token", res
    print("ok  found on the network; a locked machine reports 'needs token'")

    # 2. give A the token: the stream comes up and carries B's queue
    a.fleet._token = lambda: "s3cret"
    wait(lambda: a.fleet.snapshot()["machines"][0]["status"] == "online", "online", 12)
    wait(lambda: a.fleet.snapshot()["machines"][0]["queue_len"] == 1, "queue seen")
    print("ok  token set: online, B's queue visible on A")

    # 3. relay: drive B through A without B's token in the browser
    st, res = req(a.port, "GET", f"/m/{b.id}/status")
    assert st == 200 and res["machine"]["name"] == "Stage L" and len(res["queue"]) == 1, (st, res)
    st, res = req(a.port, "POST", f"/m/{b.id}/deck/arm", {"index": 0})
    assert res.get("ok"), res
    m = wait(lambda: (lambda x: x if x["live_state"] == "LIVE" else None)(a.fleet.snapshot()["machines"][0]),
             "B live on A")
    assert m["live_name"] == "Intro.pdf" and m["slide"] == {"current": 1, "count": 12}, m
    st, res = req(a.port, "GET", f"/m/{b.id}/../../status")
    assert st == 404, st
    st, res = req(a.port, "GET", "/m/nobody/status")
    assert st == 404, st
    print("ok  relay /m/<mid>/ arms B; unknown machines and paths are refused")

    # 3b. Save view goes through the relay too: the page shows the button for the machine it is looking at.
    # (Build 6 and before: 404 "not found" from A, though next and previous went through; reported 2026-12-27.)
    st_b, own = req(b.port, "POST", "/deck/save-view", {}, token="s3cret")
    st, res = req(a.port, "POST", f"/m/{b.id}/deck/save-view", {})
    assert (st, res) == (st_b, own) and res.get("error") != "not found", (st, res, st_b, own)
    print("ok  relay /m/<mid>/deck/save-view reaches B: A passes on B's own answer")

    # 4. a slide change made ON B (not through SlideQueue) shows on A
    b.local_move(7)
    wait(lambda: a.fleet.snapshot()["machines"][0]["slide"]["current"] == 7, "local move seen on A")
    ev = read_sse(a.port, f"/m/{b.id}/events", 1)
    assert ev[0]["type"] == "state" and ev[0]["slide"]["current"] == 7, ev[0]
    print("ok  slide moved on B itself: A sees 7/12 (fleet + relayed events)")

    # 5. together: one command to A itself and B at once
    req(a.port, "POST", "/queue/add", {"path": deck})
    req(a.port, "POST", "/deck/arm", {"index": 0})
    wait(lambda: a.core.call(a.core.status)["live_state"] == "LIVE", "A live")
    st, res = req(a.port, "POST", "/fleet/send", {"targets": ["local", b.id], "path": "/slide/next"})
    assert res["ok"] and set(res["results"]) == {"local", b.id}, res
    assert a.slide[0] == 2 and b.slide[0] == 8, (a.slide, b.slide)
    st, res = req(a.port, "POST", "/fleet/send", {"targets": ["local"], "path": "/status"})
    assert st == 400, (st, res)
    print("ok  /fleet/send drives A and B together; non-commands refused")

    # 6. the web remote's stream carries a 'machines' event on connect
    evs = read_sse(a.port, "/events", 2)
    kinds = [e["type"] for e in evs]
    assert kinds == ["state", "machines"], kinds
    assert evs[0]["machine"] == {"id": a.id, "name": "FOH"}
    assert evs[1]["machines"][0]["name"] == "Stage L"
    print("ok  /events primes state + machines; state names this PC")

    # 7. added by address: same machine found too is listed once; an address of ourselves is dropped
    a.fleet.start(find=False, added=[("127.0.0.1", b.port), ("127.0.0.1", a.port)])
    a.fleet._token = lambda: "s3cret"
    wait(lambda: [m for m in a.fleet.snapshot()["machines"] if m["status"] == "online"], "added online", 12)
    a.fleet.handle_datagram(json.dumps({"sq": 1, "id": b.id, "name": "Stage L", "port": b.port}).encode(),
                            "127.0.0.1")
    time.sleep(1.0)
    ms = a.fleet.snapshot()["machines"]
    assert len(ms) == 1 and ms[0]["added"], ms
    print("ok  added by address: one entry per machine, never itself")

    a.fleet.stop(); b.fleet.stop()
    a.server.stop(); b.server.stop()
    print("\nALL PASS")


if __name__ == "__main__":
    main()
