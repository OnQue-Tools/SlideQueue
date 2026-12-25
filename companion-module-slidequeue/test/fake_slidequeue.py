"""
Test stand-in for SlideQueue: the REAL web remote (legacy/remote_server.py) over a fake core.

    python fake_slidequeue.py <port|0> [token]

Binds 127.0.0.1 only, prints "READY <port>" once listening, and runs until killed or stdin
closes. The fake core keeps a three-deck queue in memory; it never opens PowerPoint, a
window or a screen, and never talks to a real SlideQueue.
"""
import os
import queue
import sys
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "legacy"))

from remote_server import RemoteServer  # noqa: E402


class FakeCore:
    def __init__(self):
        self._lock = threading.RLock()
        self._subs = []
        self.decks = [
            {"id": i + 1, "index": i, "name": f"{n.lower()}.pptx", "display_name": n,
             "state": "IDLE", "type": "powerpoint"}
            for i, n in enumerate(["Opening", "Keynote", "Awards"])
        ]
        self.active = -1
        self.slide = {"current": None, "count": None}

    # --- what remote_server needs ---------------------------------------------------
    def call(self, fn, timeout=8.0):
        with self._lock:
            v = fn()
        return v if isinstance(v, dict) else {"ok": True, "value": v}

    def subscribe(self):
        q = queue.Queue(maxsize=256)
        with self._lock:
            self._subs.append(q)
            q.put_nowait(self._state_event())
        return q

    def unsubscribe(self, q):
        with self._lock:
            if q in self._subs:
                self._subs.remove(q)

    def status(self):
        return {"ok": True, **self._snapshot()}

    # --- commands -------------------------------------------------------------------
    def arm(self, index, source="remote"):
        if not 0 <= index < len(self.decks):
            return {"ok": False, "error": f"no item at index {index}"}
        for d in self.decks:
            d["state"] = "IDLE"
        self.decks[index]["state"] = "LIVE"
        self.active = index
        self.slide = {"current": 1, "count": 10}
        self._publish(self._state_event())
        return {"ok": True}

    def disarm(self, source="remote"):
        for d in self.decks:
            d["state"] = "IDLE"
        self.active = -1
        self.slide = {"current": None, "count": None}
        self._publish(self._state_event())
        return {"ok": True}

    def next(self, source="remote"):
        nxt = self.active + 1
        if nxt >= len(self.decks):
            return {"ok": False, "error": "end of playlist"}
        return self.arm(nxt, source)

    def slide_next(self, source="remote"):
        return self._move(+1)

    def slide_prev(self, source="remote"):
        return self._move(-1)

    def slide_goto(self, n, source="remote"):
        if self.active < 0:
            return {"ok": False, "error": "nothing live"}
        self.slide = {"current": max(1, min(int(n), self.slide["count"])), "count": self.slide["count"]}
        self._publish({"type": "slide", "slide": dict(self.slide)})
        return {"ok": True}

    # --- helpers --------------------------------------------------------------------
    def _move(self, step):
        if self.active < 0:
            return {"ok": False, "error": "nothing live"}
        return self.slide_goto(self.slide["current"] + step)

    def _snapshot(self):
        return {
            "queue": [dict(d, index=i) for i, d in enumerate(self.decks)],
            "active_index": self.active,
            "active_id": self.decks[self.active]["id"] if self.active >= 0 else None,
            "live_type": "powerpoint" if self.active >= 0 else None,
            "live_state": "LIVE" if self.active >= 0 else "IDLE",
            "busy": False,
            "slide": dict(self.slide),
            "folder": [],
            "machine": {"id": "test", "name": "Test PC"},
            "ts": 0,
        }

    def _state_event(self):
        return {"type": "state", **self._snapshot()}

    def _publish(self, event):
        for q in list(self._subs):
            try:
                q.put_nowait(event)
            except Exception:
                self.unsubscribe(q)


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    token = sys.argv[2] if len(sys.argv) > 2 else ""
    server = RemoteServer(FakeCore(), host="127.0.0.1", port=port, token=token)
    server.start()
    print(f"READY {server.bound_port}", flush=True)
    try:
        sys.stdin.read()          # parent closes stdin (or kills us) to stop
    finally:
        server.stop()


if __name__ == "__main__":
    main()
