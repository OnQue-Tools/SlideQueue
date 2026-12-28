"""
view_sync.py — a saved view goes to the other machines (SlideQueue 1.16.0).

A show runs on a main and a backup. A view saved on one must be on the other, or the backup comes up with
PowerPoint's default panes on the night the main fails.

  * What travels is the saved view of ONE deck: its values, under the deck's name (deck_views.Store.shared).
    Never a "save now" command (the other machine may show another slide, or nothing), never the settings file.
  * It goes to the machines ticked in this window, at the press of Save and again whenever the entry changes
    (Windows PowerPoint's pane sizes arrive when the deck comes off air). It is sent off the main thread: a
    save, and everything on air, never wait for another machine.
  * The other machine keeps it for the next time that deck goes on air. It is never applied to a deck that is
    on air there: a presenter screen that rearranges itself in front of a speaker is worse than one that is a
    rehearsal behind.
  * Each machine answers for each view whether it kept it, and the sender logs that per machine.
  * Which save wins. A press of Save always wins on the machines it is sent to ("fresh"). When a ticked
    machine comes (back) online, each sends the other everything it has, not fresh: of two saves of the same
    deck the newer is kept (deck_views.Store.take), so machines that were apart end up alike. A view that was
    taken is never passed on again, so two machines that tick each other do not send one back and forth.
  * Working alone stops commands, not this: a view is only kept, it moves nothing.
"""
from __future__ import annotations

import threading
import time
from typing import Callable, Iterable, Optional

from deck_views import NEWER_HERE, NOT_READ, OTHER_SYSTEM, deck_key

PATH = "/views/put"
BODY_MAX = 512 * 1024           # bytes of one request (a Keynote layout is a few thousand)
VIEWS_MAX = 500                 # views in one request
ON_AIR = "that deck is on air there: it gets the view the next time it goes on air"
NOT_HERE = "no deck of that name there: the view is kept three days for it"
AWAY = "it is not reachable: it gets the saved views when it is back"
OLDER = "its SlideQueue is older than 1.16.0 and cannot take a saved view"
BAD_REQUEST = "views: a list of saved views"


class ViewSync:
    def __init__(self, store, fleet: Callable[[], object], *, ticked: Callable[[], Iterable[str]], system: str,
                 name: Callable[[], str], log: Callable[..., None],
                 on_air: Callable[[], Optional[str]] = lambda: None,
                 names_here: Callable[[], Iterable[str]] = lambda: (),
                 changed: Callable[[], None] = lambda: None) -> None:
        self._store = store              # deck_views.Store
        self._fleet = fleet              # → fleet.Fleet (or None while there is none)
        self._ticked = ticked            # → the machines ticked in the window
        self._system = system            # "windows" or "mac": this computer (deck_views.USABLE)
        self._name = name                # → this machine's name, for the other one's log
        self._log = log                  # log(message, level="info"); any thread
        self._on_air = on_air            # → the name the deck on air files its view under, or None. Main thread
        self._names_here = names_here    # → the names a view can belong to here. Main thread
        self._changed = changed          # a view was taken: the marks in the queue are out of date. Main thread

    # ── sending (called on the main thread; the sending itself is done on a thread of its own) ───────────────
    def saved(self, key: str) -> None:
        """A view was saved on this machine (deck_views.Store's on_put): its entry goes to the ticked ones."""
        targets = list(self._ticked())
        entry = self._store.shared(key)
        if targets and entry is not None:
            self._start(targets, [entry], True)

    def joined(self, mid: str) -> None:
        """A machine came online (fleet's on_online), or was just ticked: if it is ticked it is sent every
        saved view, and keeps the ones that are newer than its own."""
        if mid in set(self._ticked()):
            entries = self._store.shared_all()
            if entries:
                self._start([mid], entries, False)

    def _start(self, targets: list, entries: list, fresh: bool) -> None:
        sender = str(self._name() or "")[:80]               # read here: the settings belong to the main thread
        threading.Thread(target=self._send, args=(targets, entries, fresh, sender), daemon=True,
                         name="view-sync").start()

    def _send(self, targets: list, entries: list, fresh: bool, sender: str) -> None:
        try:
            fleet = self._fleet()
            if fleet is None:
                return
            body = {"views": entries, "fresh": fresh, "now": time.time(), "from": sender}
            results: dict = {}

            def one(mid: str) -> None:
                results[mid] = fleet.put_views(mid, body)
            threads = [threading.Thread(target=one, args=(m,), daemon=True) for m in dict.fromkeys(targets)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(15)
            for mid in dict.fromkeys(targets):
                self._report(fleet.name_of(mid), entries, fresh, results.get(mid) or {"ok": False, "error": AWAY})
        except Exception as exc:                            # noqa: BLE001  never the save's problem
            print(f"[views] saved views not sent: {exc}")

    def _report(self, machine: str, entries: list, fresh: bool, res: dict) -> None:
        got = res.get("results") if res.get("ok") else None
        if not isinstance(got, list) or len(got) != len(entries):
            why = str(res.get("error") or "no answer")
            if fresh:
                for e in entries:
                    self._log(f"view of {e['name']} not sent to {machine}: {why}", "error")
            elif why not in (AWAY,):
                self._log(f"saved views not sent to {machine}: {why}", "error")
            return
        if fresh:
            for e, r in zip(entries, got):
                r = r if isinstance(r, dict) else {}
                if r.get("kept"):
                    note = str(r.get("note") or "")
                    self._log(f"view of {e['name']} sent to {machine}" + (f" ({note})" if note else ""))
                else:
                    self._log(f"view of {e['name']} not kept on {machine}: {r.get('why') or 'no reason given'}",
                              "error")
            return
        kept = sum(1 for r in got if isinstance(r, dict) and r.get("kept"))
        if kept:                                            # met again: say it only when something moved
            self._log(f"saved views sent to {machine}: {kept} kept there")

    # ── receiving (main thread, through core.call) ───────────────────────────────────────────────────────────
    def take(self, body) -> dict:
        """POST /views/put from another machine. Keeps what this computer can use; touches nothing on air."""
        views = body.get("views") if isinstance(body, dict) else None
        if not isinstance(views, list) or not views or len(views) > VIEWS_MAX:
            return {"ok": False, "error": BAD_REQUEST, "_status": 400}
        fresh = body.get("fresh") is True
        sender = body.get("from")
        sender = sender.strip()[:80] if isinstance(sender, str) and sender.strip() else "another machine"
        live = deck_key(self._on_air() or "")
        here = {deck_key(n) for n in self._names_here()}
        results, names = [], []
        for entry in views:
            kept, why = self._store.take(entry, fresh=fresh, system=self._system, sender_now=body.get("now"))
            name = entry.get("name") if isinstance(entry, dict) and isinstance(entry.get("name"), str) else ""
            note = ""
            if kept:
                key = deck_key(name)
                names.append(key)
                note = ON_AIR if key == live else ("" if key in here else NOT_HERE)
            results.append({"name": name[:300], "kept": kept, "why": why, "note": note})
        if names:
            shown = ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "")
            self._log(f"saved view taken from {sender}: {shown}")
            self._changed()
        return {"ok": True, "results": results}


__all__ = ["ViewSync", "PATH", "BODY_MAX", "VIEWS_MAX", "ON_AIR", "NOT_HERE", "AWAY", "OLDER", "BAD_REQUEST",
           "NEWER_HERE", "NOT_READ", "OTHER_SYSTEM"]
