"""
test_views_sync.py — a saved view goes to the backup (1.16.0).

    python legacy/test_views_sync.py

Asked for on 2026-12-26: "What happens with the backup computer if you have two computers and you have the main
and the backup? How will the presenter view be saved on the backup as well?"

Real sides (CommandCore + RemoteServer + Fleet + deck_views.Store + view_sync.ViewSync on 127.0.0.1, a fake
player), each with the others added by address. A save is the player's "view_saved" answer, as after a press of
Save view in the window, on the web remote or from Companion.

  V0   The app itself is wired that way: a save goes to the machines ticked in the window, a machine that is
       ticked later gets everything, and nothing is sent while SlideQueue closes.
  V1   A save on the main: the ticked backup keeps that deck's view under the same name and marks the deck;
       only that deck's entry travels; both machines say so in their log.
  V2   Windows PowerPoint's pane sizes arrive when the deck comes off air: the entry goes again, once.
  V3   A machine that is not ticked gets nothing.
  V4   The backup has that deck on air: the view is kept, nothing on air is touched, and the main is told it
       comes the next time.
  V5   The backup has no deck of that name: kept (three-day rule), and the main is told.
  V6   A Mac's PowerPoint view to a Windows backup: not kept, with the reason; its PDF view is kept.
  V7   A SlideQueue older than 1.16.0 (no /views/put): the main says so and carries on.
  V8   Working alone: a machine that works alone still keeps a view it is sent, and still sends its own.
  V9   What is sent is checked: wrong shapes are refused, bad values are not kept, the settings are not replaced.
  V10  A view that was taken is not passed on again (two machines that tick each other do not ping-pong).
  V11  The two lose each other: a save says at once that the other is away and is not held up; when they meet
       again each gets what it missed, and of a deck both saved meanwhile the newer save is on both.
"""
from __future__ import annotations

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

import deck_views                                               # noqa: E402
import view_sync                                                # noqa: E402
from fleet import Fleet                                         # noqa: E402
from playlist import Playlist                                   # noqa: E402
from remote_server import RemoteServer, dispatch                # noqa: E402
from sq_core import CommandCore                                 # noqa: E402
from test_machines import FakeMain, wait                        # noqa: E402


class Side:
    def __init__(self, name: str, port: int, system: str = "windows", views: bool = True):
        self.name, self.port, self.system = name, port, system
        self.id = name.lower() + "-id"
        self.alone = False
        self.ticked: list = []
        self.main = FakeMain()
        self.slide = [0, 0]
        self.opened: list = []
        self.logs: list = []
        self.data: dict = {}
        self.pl = Playlist()
        self.store = deck_views.Store(self.data, lambda: None, on_put=lambda key: self.sync.saved(key))
        ident = lambda: {"id": self.id, "name": self.name}      # noqa: E731
        self.core = CommandCore(
            self.pl, self.main.schedule,
            open_item=self._open, close_current=lambda: None, slide=lambda a, n: None,
            live_type=lambda: "pdf", live_slide=lambda: tuple(self.slide),
            identity=ident, machines=lambda: self.fleet.snapshot(), alone=lambda: self.alone,
            views=self.store, save_view=lambda n: None, ui_log=self.logs.append,
            platform="darwin" if system == "mac" else "win32",
        )
        self.fleet = Fleet(
            identity=ident, own_port=lambda: port, own_auth=lambda: False, token_for_others=lambda: "",
            local_send=lambda path, body: dispatch(self.core, path, body),
            on_change=lambda snap: self.main.schedule(lambda: self.core.publish_machines(snap)),
            discovery_port=0, alone=lambda: self.alone, on_online=lambda mid: self.sync.joined(mid),
        )
        self.sync = view_sync.ViewSync(
            self.store, lambda: self.fleet, ticked=lambda: list(self.ticked), system=system,
            name=lambda: self.name,
            log=lambda msg, level="info": self.main.schedule(lambda: self.core.log("system", msg, level=level)),
            on_air=self.core.live_view_name, names_here=self.core.view_names_here,
            changed=self.core.publish_state,
        )
        self.with_views = views
        self.server = None
        self.start_server()

    def start_server(self):
        self.server = RemoteServer(self.core, port=self.port, fleet=lambda: self.fleet,
                                   identity=lambda: {"id": self.id, "name": self.name},
                                   alone=lambda: self.alone,
                                   views=self.sync.take if self.with_views else None)
        self.server.start()

    def _open(self, item):
        self.opened.append(item.display_name)
        self.slide = [1, 12]
        self.core.on_player_event({"type": "open_done"})

    def save(self, name: str, **got) -> None:
        """The player's answer to Save view for the deck of that name."""
        self.core.on_player_event({"type": "view_saved", "name": name, "text": got.pop("text", None),
                                   "error": "", **got})

    def said(self, *words) -> bool:
        return any(all(w in e["message"] for w in words) for e in list(self.logs))

    def status(self):
        return self.core.call(self.core.status)


def req(port, method, path, body=None, sender=None, raw=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    h = {"Content-Type": "application/json"}
    if sender is not None:
        h["X-SlideQueue-From"] = sender
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    c.request(method, path, body=data, headers=h)
    r = c.getresponse()
    out = r.read()
    c.close()
    return r.status, json.loads(out) if out else {}


def parts(side, name):
    """The view of that name as the side keeps it (without the three-day countdown of a name not there)."""
    return (side.store.shared(name) or {}).get("parts")


def listed(side, other):
    for m in side.fleet.snapshot()["machines"]:
        if m["online"] and m["name"] == other.name:
            return m
    return None


def meet(a, b) -> str:
    """The id *a* knows *b* by, once it sees it online."""
    return wait(lambda: listed(a, b), f"{b.name} listed on {a.name}")["mid"]


def app_wiring():
    """V0: main.SlideQueueApp, with a stand-in for the network."""
    import socket
    import threading
    from types import SimpleNamespace
    import main as app_main

    sent, logs = [], []

    class Net:
        def put_views(self, mid, body):
            sent.append((mid, body, threading.current_thread() is threading.main_thread()))
            return {"ok": True, "results": [{"kept": True, "why": "", "note": ""} for _ in body["views"]]}

        def name_of(self, mid):
            return "Backup"

    app = app_main.SlideQueueApp.__new__(app_main.SlideQueueApp)
    app._config = {"machines": {"id": "x", "id_host": socket.gethostname(), "name": "Main", "ticked": ["m1"]}}
    app._on_config_changed = lambda changes: app._config.update(changes)
    app._schedule = lambda fn: fn()
    app._fleet = Net()
    app.core = SimpleNamespace(log=lambda source, msg, level="info": logs.append(msg),
                               live_view_name=lambda: None, view_names_here=lambda: set(),
                               publish_state=lambda: None)
    keep = app_main._save_config
    app_main._save_config = lambda cfg: None
    try:
        app._make_views()
        app._views.put_pdf("Talk.pdf", 0.6, None, None)
        wait(lambda: len(sent) == 1 and logs, "the save was sent to the ticked machine")
        mid, body, on_main = sent[0]
        assert mid == "m1" and body["fresh"] is True and body["from"] == "Main" and not on_main, sent[0]
        assert [v["name"] for v in body["views"]] == ["talk.pdf"] and logs == ["view of talk.pdf sent to Backup"]
        assert app._config["presenter_views"]["talk.pdf"]["pdf_split"] == 0.6      # kept in the settings

        app._views.put_pdf("Other.pdf", 0.5, None, None)
        wait(lambda: len(sent) == 2, "the second save was sent")
        app.set_ticked(["m1", "m2"])                                             # another machine is ticked
        wait(lambda: len(sent) == 3, "the newly ticked machine was sent what is saved")
        mid, body, _ = sent[2]
        assert mid == "m2" and body["fresh"] is False, sent[2]
        assert sorted(v["name"] for v in body["views"]) == ["other.pdf", "talk.pdf"]
        app.set_ticked(["m2"])                                                   # unticking sends nothing
        app._view_sync.joined("m1")                                              # ... nor does one not ticked
        time.sleep(0.4)
        assert len(sent) == 3, sent[3:]

        res = app._view_sync.take({"views": [{"name": "In.pdf", "at": 1.0, "parts": {"pdf_split": 0.4}}],
                                   "fresh": True, "now": 2.0, "from": "Backup"})
        assert res["ok"] and res["results"][0]["kept"] and res["results"][0]["note"] == view_sync.NOT_HERE, res
        assert app._config["presenter_views"]["in.pdf"]["pdf_split"] == 0.4
        time.sleep(0.4)
        assert len(sent) == 3, "a view that was taken was passed on"

        app._shutting_down = True                                                # closing: nothing leaves
        app._views.put_panes("Slides.pptx", "0.4", "0.6")
        time.sleep(0.4)
        assert len(sent) == 3 and app._config["presenter_views"]["slides.pptx"]["split"] == "0.4"
    finally:
        app_main._save_config = keep
    print("ok  V0 the app sends a save to the ticked machines, everything to one ticked later, nothing on closing")


def main():
    app_wiring()
    tmp = tempfile.mkdtemp()
    decks = {}
    for n in ("Opening.pdf", "Keynote talk.pdf", "Closing.pdf"):
        decks[n] = os.path.join(tmp, n)
        with open(decks[n], "wb") as f:
            f.write(b"%PDF-1.4\n")

    a, b = Side("Main", 18775), Side("Backup", 18776)
    c, d = Side("MacMain", 18777, system="mac"), Side("Old", 18778, views=False)
    a.fleet.start(find=False, added=[("127.0.0.1", b.port), ("127.0.0.1", d.port)])
    b.fleet.start(find=False, added=[("127.0.0.1", a.port)])
    c.fleet.start(find=False, added=[("127.0.0.1", b.port)])
    d.fleet.start(find=False, added=[])
    for s in (a, b):
        for n in ("Opening.pdf", "Keynote talk.pdf"):
            req(s.port, "POST", "/queue/add", {"path": decks[n]})
    req(a.port, "POST", "/queue/add", {"path": decks["Closing.pdf"]})          # the backup lacks this one
    bm, dm = meet(a, b), meet(a, d)
    am = meet(b, a)
    cb = meet(c, b)

    # V3 first: nothing is ticked yet
    a.save("Keynote talk.pdf", pdf={"split": 0.55, "notes": 0.5, "text": 18})
    wait(lambda: a.said("view saved", "Keynote talk.pdf"), "the main saved")
    time.sleep(0.6)
    assert b.store.get("keynote talk.pdf") is None and not b.said("saved view"), "an unticked machine got a view"
    print("ok  V3 a machine that is not ticked gets nothing")

    # V1
    a.ticked = [bm]
    a.save("Opening.pdf", pdf={"split": 0.62, "notes": 0.4, "text": 22})
    wait(lambda: b.store.pdf_view("opening.pdf") is not None, "the backup has the view")
    assert b.store.pdf_view("Opening.pdf") == {"split": 0.62, "notes": 0.4, "text": 22}
    assert b.store.get("keynote talk.pdf") is None, "more than the saved deck's entry travelled"
    assert set(b.data) == {"opening.pdf"}
    wait(lambda: a.said("view of opening.pdf sent to Backup"), "the main says it was sent")
    wait(lambda: b.said("saved view taken from Main", "opening.pdf"), "the backup says it was taken")
    marks = {q["name"]: q["view_saved"] for q in b.status()["queue"]}
    assert marks == {"Opening.pdf": True, "Keynote talk.pdf": False}, marks
    print("ok  V1 a save on the main is kept on the ticked backup under the same name, and both say so")

    # V2
    a.logs.clear()
    a.store.put_text("Slides.pptx", 6)
    wait(lambda: parts(b, "slides.pptx") == {"text": 6}, "the notes size arrived")
    a.store.put_panes("Slides.pptx", "0.41", "0.59")                           # the deck came off air
    wait(lambda: parts(b, "slides.pptx") == {"text": 6, "split": "0.41", "notes": "0.59"}, "the panes arrived")
    wait(lambda: sum("view of slides.pptx sent to Backup" in e["message"] for e in a.logs) == 2, "two sends")
    a.store.put_panes("Slides.pptx", "0.41", "0.59")                           # off air again, nothing moved
    time.sleep(0.6)
    assert sum("view of slides.pptx" in e["message"] for e in a.logs) == 2, "the same pane sizes were sent again"
    print("ok  V2 Windows PowerPoint's pane sizes follow when the deck comes off air, once")

    # V4
    req(b.port, "POST", "/deck/arm", {"index": 0})
    wait(lambda: b.status()["live_state"] == "LIVE", "the backup is live")
    before = (list(b.opened), b.status()["live_state"], b.status()["active_index"], tuple(b.slide))
    a.logs.clear()
    a.save("Opening.pdf", pdf={"split": 0.7, "notes": 0.3, "text": 30})
    wait(lambda: a.said("view of opening.pdf sent to Backup", view_sync.ON_AIR), "the main is told: next time")
    assert b.store.pdf_view("opening.pdf") == {"split": 0.7, "notes": 0.3, "text": 30}
    assert (list(b.opened), b.status()["live_state"], b.status()["active_index"], tuple(b.slide)) == before
    print("ok  V4 the deck is on air on the backup: the view is kept for next time and nothing on air moves")

    # V5
    a.logs.clear()
    a.save("Closing.pdf", pdf={"split": 0.5, "notes": None, "text": None})
    wait(lambda: a.said("view of closing.pdf sent to Backup", view_sync.NOT_HERE), "the main is told: no such deck")
    assert b.store.pdf_view("closing.pdf") == {"split": 0.5}
    print("ok  V5 no deck of that name on the backup: kept for it, and the main is told")

    # V6
    c.ticked = [cb]
    c.save("Slides.pptx", mac={"split": 0.5, "notes": 0.5, "zoom": 133})
    wait(lambda: c.said("view of slides.pptx not kept on Backup", deck_views.OTHER_SYSTEM), "the Mac is told why")
    assert parts(b, "slides.pptx") == {"text": 6, "split": "0.41", "notes": "0.59"}, "a Mac view got in"
    c.save("Keynote talk.pdf", pdf={"split": 0.45, "notes": 0.5, "text": 16})
    wait(lambda: b.store.pdf_view("keynote talk.pdf") == {"split": 0.45, "notes": 0.5, "text": 16}, "the PDF view")
    print("ok  V6 a Mac's PowerPoint view is not kept on Windows (and says why); its PDF view is")

    # V7
    a.ticked = [dm]
    a.logs.clear()
    a.save("Opening.pdf", pdf={"split": 0.61, "notes": 0.4, "text": 22})
    wait(lambda: a.said("view of opening.pdf not sent to Old", view_sync.OLDER), "the main says: older version")
    assert not d.data
    print("ok  V7 a SlideQueue older than 1.16.0 is named as such, and nothing else changes")

    # V8
    a.ticked = [bm]
    b.alone = True
    b.core.call(b.core.publish_state)
    a.save("Opening.pdf", pdf={"split": 0.33, "notes": 0.4, "text": 22})
    wait(lambda: b.store.pdf_view("opening.pdf") == {"split": 0.33, "notes": 0.4, "text": 22},
         "a machine that works alone still keeps a view")
    b.alone = False
    a.alone = True
    a.save("Opening.pdf", pdf={"split": 0.34, "notes": 0.4, "text": 22})
    wait(lambda: b.store.pdf_view("opening.pdf") == {"split": 0.34, "notes": 0.4, "text": 22},
         "a machine that works alone still sends its view")
    a.alone = False
    for s in (a, b):
        s.core.call(s.core.publish_state)
    print("ok  V8 working alone stops commands, not saved views")

    # V9
    kept = dict(b.data)
    for body in ({}, {"views": "all"}, {"views": {"name": "x.pdf"}}, {"views": [{}] * 600}, [1, 2]):
        st, res = req(b.port, "POST", "/views/put", body, sender="main-id")
        assert st == 400 and res["ok"] is False, (body if len(str(body)) < 80 else "600", st, res)
    st, res = req(b.port, "POST", "/views/put", raw=b"x" * (view_sync.BODY_MAX + 1), sender="main-id")
    assert st == 413, st
    st, res = req(b.port, "POST", "/views/put", {"fresh": True, "now": time.time(), "from": "Main", "views": [
        {"name": "Opening.pdf", "at": time.time(), "parts": {"pdf_split": 7, "pdf_text": "big"}},
        {"name": "../config.json", "at": 1, "parts": {"presenter_views": {}, "machines": {"alone": True}}},
        "Opening.pdf"]}, sender="main-id")
    assert st == 200 and [r["kept"] for r in res["results"]] == [False, False, False], res
    assert all(r["why"] == deck_views.NOT_READ for r in res["results"]), res
    assert b.data == kept, "something that was not a view got into the saved views"
    print("ok  V9 what arrives is checked: wrong shapes refused, bad values not kept")

    # V10
    b.ticked = [am]
    a.logs.clear()
    b.logs.clear()
    a.save("Opening.pdf", pdf={"split": 0.66, "notes": 0.4, "text": 22})
    wait(lambda: b.store.pdf_view("opening.pdf") == {"split": 0.66, "notes": 0.4, "text": 22}, "the backup has it")
    time.sleep(0.8)
    assert not b.said("sent to Main") and not a.said("taken from Backup"), "a taken view was passed on again"
    b.save("Opening.pdf", pdf={"split": 0.44, "notes": 0.4, "text": 22})        # either machine can save
    wait(lambda: a.store.pdf_view("opening.pdf") == {"split": 0.44, "notes": 0.4, "text": 22}, "the main has it")
    print("ok  V10 a taken view is not passed on again; a save on the backup reaches the main the same way")

    # V11: the two lose each other (both go on running, as with a pulled network cable)
    a.server.stop()
    b.server.stop()
    wait(lambda: listed(a, b) is None and listed(b, a) is None, "the two have lost each other", timeout=90)
    a.logs.clear()
    t0 = time.monotonic()
    a.save("Keynote talk.pdf", pdf={"split": 0.52, "notes": 0.5, "text": 18})
    wait(lambda: a.said("view saved", "Keynote talk.pdf"), "the main saved while the backup was away")
    took = time.monotonic() - t0
    assert took < 1.0, f"a save waited {took:.1f} s for a machine that is away"
    wait(lambda: a.said("view of keynote talk.pdf not sent to Backup", view_sync.AWAY), "the main says: away")
    a.save("Opening.pdf", pdf={"split": 0.9, "notes": 0.4, "text": 22})         # both save Opening while apart
    time.sleep(1.2)
    b.save("Opening.pdf", pdf={"split": 0.2, "notes": 0.4, "text": 22})         # ... the backup's is the newer
    wait(lambda: b.store.pdf_view("opening.pdf") == {"split": 0.2, "notes": 0.4, "text": 22}, "the backup saved")
    assert a.store.pdf_view("opening.pdf") == {"split": 0.9, "notes": 0.4, "text": 22}
    a.start_server()
    b.start_server()
    wait(lambda: listed(a, b) is not None and listed(b, a) is not None, "the two see each other again", timeout=30)
    wait(lambda: b.store.pdf_view("keynote talk.pdf") == {"split": 0.52, "notes": 0.5, "text": 18},
         "the backup got the view it missed", timeout=30)
    wait(lambda: a.store.pdf_view("opening.pdf") == {"split": 0.2, "notes": 0.4, "text": 22},
         "the newer save of the deck both saved is on the main", timeout=30)
    time.sleep(0.8)
    assert b.store.pdf_view("opening.pdf") == {"split": 0.2, "notes": 0.4, "text": 22}, "the older save won"
    print(f"ok  V11 machines that were apart exchange their views when they meet again; the newer save wins "
          f"(a save while apart took {took * 1000:.0f} ms)")

    for s in (a, b, c, d):
        s.fleet.stop()
        s.server.stop()
    print("\nall passed")


if __name__ == "__main__":
    main()
