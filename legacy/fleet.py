"""
fleet.py — the other SlideQueues on the network, seen and driven from this one.

Finding them
------------
  * Every SlideQueue whose web remote listens on the LAN announces itself on UDP 8761
    ({"sq":1, "id", "name", "port", "auth", "lan":true, "rc", "v"}) every few seconds, and answers
    a probe at once. One whose remote is NOT reachable announces itself without a port
    ({"sq":1, "id", "name", "lan":false, "rc":false, "auth", "v"}) so OnQue Room Control can show
    "running, but not set up"; SlideQueues (old and new) never list a beacon without a port.
  * A machine can also be added by address (host or host:port) for networks that drop
    broadcasts. Both kinds end up as one Peer each; the same PC found twice is shown once.
  * Rooms (1.9.1): OnQue Room Control tells each PC which room it is in, and a PC in Room Control
    mode announces it ("room": key). A PC in Room Control mode lists a found PC only when that PC
    announces the same room (none yet: nobody); a SlideQueue outside Room Control mode never lists
    a Room Control PC. So one hall's operator cannot tick, and advance, another hall's PC by
    mistake. A PC added by address stays listed; the PC itself refuses a command from a SlideQueue
    of another room (remote_server: the X-SlideQueue-From / X-SlideQueue-Room headers sent here).

Watching them
-------------
  * One thread per peer holds that peer's /events stream (the same SSE feed the web remote
    uses), so this side always has the peer's live state: queue, live deck, slide n/N.
  * Every change is reported through `on_change(snapshot)` — the core publishes it to this
    PC's remotes as a "machines" event and the window redraws its Machines panel.

Driving them
------------
  * `send(targets, path, body)` posts one remote-API command (e.g. "/slide/next") to every
    target at the same time; "local" is this PC itself (through `local_send`).
  * The web remote drives a single peer through this PC's /m/<mid>/... relay (remote_server),
    so a phone only needs to reach one SlideQueue.

Threads: discovery, beacons and peer streams run on their own daemon threads; nothing here
touches tkinter. `on_change` is called from those threads — the app marshals it.
"""
from __future__ import annotations

import hashlib
import http.client
import json
import socket
import threading
import time
from typing import Callable, Optional

from machine_id import platform_name

DISCOVERY_PORT = 8761
BEACON_EVERY_S = 3.0
FOUND_TTL_S = 12.0              # a found machine with no beacon and no stream for this long goes
RECONNECT_S = 2.0
CMD_TIMEOUT_S = 4.0

# Remote-API paths a command may name (the same ones remote_server routes).
COMMAND_PATHS = (
    "/queue/add", "/queue/remove", "/queue/reorder", "/queue/next",
    "/deck/arm", "/deck/disarm", "/deck/reload",
    "/slide/next", "/slide/prev", "/slide/goto",
)

# Working alone (1.16.0): this machine takes no command from another SlideQueue (remote_server refuses them)
# and sends none. The main and the backup of a show must each be able to carry it on their own: a main that is
# half alive must not drive the backup that took over.
ALONE_NOT_SENT = "this machine works alone: nothing is sent to other machines"


def _addr_key(host: str, port: int) -> str:
    return "a" + hashlib.sha1(f"{host.lower()}:{int(port)}".encode()).hexdigest()[:10]


def parse_address(text: str, default_port: int = 8760) -> Optional[tuple]:
    """'10.0.0.5', '10.0.0.5:8760', 'stage-left' → (host, port); None if unusable."""
    t = (text or "").strip()
    for prefix in ("http://", "https://"):
        if t.lower().startswith(prefix):
            t = t[len(prefix):]
    t = t.split("/")[0]
    if not t:
        return None
    host, port = t.split(":") if t.count(":") == 1 else (t, "")
    if not host:
        return None
    try:
        p = int(port) if port else default_port
    except ValueError:
        return None
    if not (0 < p < 65536):
        return None
    return host, p


class Peer:
    def __init__(self, key: str, host: str, port: int, *, found: bool, added: bool) -> None:
        self.key = key                  # the mid used in URLs (/m/<mid>/...)
        self.host = host
        self.port = int(port)
        self.found = found              # announced itself on the network
        self.added = added              # added by address in Settings
        self.id: Optional[str] = None   # the peer's own machine id, once known
        self.name = ""
        self.auth = False               # the peer announced that it needs a token
        self.rc = False                 # it announced Room Control mode ...
        self.room = ""                  # ... and this room (fleet._lists decides whether it is shown)
        self.online = False             # its event stream is up
        self.status = "connecting"      # connecting | online | offline | needs token
        self.state: Optional[dict] = None
        self.last_seen = 0.0
        self.alive = True               # False once dropped: its stream thread exits
        self.thread: Optional[threading.Thread] = None
        self.conn: Optional[http.client.HTTPConnection] = None

    def summary(self) -> dict:
        st = self.state or {}
        queue = st.get("queue") or []
        ai = st.get("active_index", -1)
        live = queue[ai] if isinstance(ai, int) and 0 <= ai < len(queue) else None
        return {
            "mid": self.key,
            "name": self.name or self.host,
            "host": self.host,
            "port": self.port,
            "found": self.found,
            "added": self.added,
            "online": self.online,
            "status": self.status,
            "live_name": live.get("name") if live else None,
            "live_state": st.get("live_state", "IDLE") if live else "IDLE",
            "slide": st.get("slide") or {"current": 0, "count": 0},
            "busy": bool(st.get("busy")),
            "queue_len": len(queue),
            "active_index": ai if live else -1,
            "alone": bool(st.get("alone")),      # it works alone: it will refuse what this PC sends it
        }


class Fleet:
    def __init__(
        self,
        *,
        identity: Callable[[], dict],
        own_port: Callable[[], Optional[int]],
        own_auth: Callable[[], bool],
        token_for_others: Callable[[], str],
        local_send: Callable[[str, dict], dict],
        on_change: Callable[[dict], None] = lambda _s: None,
        discovery_port: int = DISCOVERY_PORT,
        own_room_control: Callable[[], bool] = lambda: False,
        version: str = "",
        own_room: Callable[[], str] = lambda: "",
        alone: Callable[[], bool] = lambda: False,
        on_online: Callable[[str], None] = lambda _mid: None,
    ) -> None:
        self._alone = alone                     # → this PC works alone: no command leaves it
        self._on_online = on_online             # a machine's stream came up (its mid); on that stream's thread
        self._identity = identity               # → {"id", "name"} of this PC
        self._own_port = own_port               # → this PC's remote port when reachable on the LAN, else None
        self._own_auth = own_auth
        self._own_rc = own_room_control         # → Room Control mode is on (beacon "rc")
        self._own_room = own_room               # → the key of the room Room Control put this PC in, or ""
        self._version = version or ""           # beacon "v"
        self._token = token_for_others
        self._local_send = local_send           # (path, body) → result, for target "local"
        self._on_change = on_change
        self._dport = int(discovery_port)

        self._peers: dict = {}
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._find = False
        self._sock: Optional[socket.socket] = None
        self._threads: list = []
        self._notify_pending = False

    # ------------------------------------------------------------------
    # lifecycle
    # ------------------------------------------------------------------
    def start(self, find: bool, added: list) -> None:
        """Start (or restart) with the given settings. `added` = [(host, port), ...]."""
        self.stop()
        self._stop = threading.Event()
        self._find = bool(find)
        for host, port in added:
            self._add_peer(_addr_key(host, port), host, port, found=False, added=True)
        if self._find:
            try:
                self._sock = self._open_socket()
            except OSError as exc:
                print(f"[fleet] discovery off — UDP {self._dport} unavailable: {exc}")
                self._sock = None
        for target in (self._listen_loop, self._beacon_loop, self._expire_loop):
            t = threading.Thread(target=target, daemon=True, name=f"fleet-{target.__name__}")
            t.start()
            self._threads.append(t)
        self._notify()

    def stop(self) -> None:
        self._stop.set()
        sock, self._sock = self._sock, None
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
        with self._lock:
            peers = list(self._peers.values())
            self._peers.clear()
        for p in peers:
            self._drop(p)
        self._threads = []

    def _open_socket(self) -> socket.socket:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        s.bind(("0.0.0.0", self._dport))
        s.settimeout(1.0)
        return s

    # ------------------------------------------------------------------
    # discovery
    # ------------------------------------------------------------------
    def _beacon(self) -> bytes:
        """What this PC announces (and answers a probe with). Sent whether or not the web remote
        is reachable, so a controller can tell a PC that runs but is not set up from one that is
        off. Only the LAN form carries "port": older SlideQueues skip a beacon without one."""
        me = self._identity()
        port = self._own_port()
        if port:
            msg = {"sq": 1, "id": me["id"], "name": me["name"], "port": int(port),
                   "auth": bool(self._own_auth()), "lan": True, "rc": bool(self._own_rc()),
                   "v": self._version}
            room = self._room()
            if room:
                msg["room"] = room
        else:                                    # our remote isn't reachable from the LAN
            msg = {"sq": 1, "id": me["id"], "name": me["name"], "lan": False, "rc": False,
                   "auth": bool(self._own_auth()), "v": self._version}
        msg["platform"] = platform_name()             # Room Control pairs only machines of one system
        if me.get("instance"):
            msg["inst"] = me["instance"]             # tells clones sharing an id apart (see main.RUN_INSTANCE)
        return json.dumps(msg).encode()

    def _broadcast(self, payload: bytes) -> None:
        sock = self._sock
        if sock is None:
            return
        for addr in _broadcast_addresses():
            try:
                sock.sendto(payload, (addr, self._dport))
            except OSError:
                pass

    def _beacon_loop(self) -> None:
        if self._find:
            self._broadcast(json.dumps({"sq": 1, "probe": True}).encode())
        while not self._stop.is_set():
            self._broadcast(self._beacon())
            self._stop.wait(BEACON_EVERY_S)

    def _listen_loop(self) -> None:
        while not self._stop.is_set():
            sock = self._sock
            if sock is None:
                self._stop.wait(1.0)
                continue
            try:
                data, (ip, _port) = sock.recvfrom(2048)
            except socket.timeout:
                continue
            except OSError:
                if self._stop.is_set():
                    return
                self._stop.wait(1.0)
                continue
            self.handle_datagram(data, ip)

    def handle_datagram(self, data: bytes, ip: str) -> None:
        try:
            msg = json.loads(data.decode("utf-8"))
        except Exception:
            return
        if not isinstance(msg, dict) or msg.get("sq") != 1:
            return
        if msg.get("probe"):
            if self._sock is not None:
                try:
                    self._sock.sendto(self._beacon(), (ip, self._dport))
                except OSError:
                    pass
            return
        pid = str(msg.get("id") or "")[:64]
        if not pid or pid == self._identity()["id"]:
            return
        try:
            port = int(msg.get("port"))
        except (TypeError, ValueError):
            return
        name = str(msg.get("name") or "")[:80]
        rc = bool(msg.get("rc"))
        room = str(msg.get("room") or "")[:64] if rc else ""
        changed = False
        with self._lock:
            dup = self._added_with_id(pid)
            if dup is not None:                  # already added by address: just refresh it
                dup.last_seen = time.time()
                return
            p = self._peers.get(pid)
            if not self._lists(rc, room):        # another room's PC (or it just moved to one)
                if p is not None:
                    self._peers.pop(pid, None)
                    self._drop(p)
                    changed = True
                p = None
            elif p is not None and (p.host != ip or p.port != port):
                self._peers.pop(pid, None)       # same machine, new address: reconnect
                self._drop(p)
                p = None
            if p is None and self._lists(rc, room):
                p = self._add_peer_locked(pid, ip, port, found=True, added=False)
                p.id = pid
                changed = True
            if p is not None:
                p.last_seen = time.time()
                if name and p.name != name:
                    p.name, changed = name, True
                p.auth = bool(msg.get("auth"))
                p.rc, p.room = rc, room
        if changed:
            self._notify()

    # ------------------------------------------------------------------
    # rooms
    # ------------------------------------------------------------------
    def _room(self) -> str:
        """This PC's room key: only in Room Control mode, and only once Room Control has set one."""
        return (self._own_room() or "") if self._own_rc() else ""

    def _lists(self, rc: bool, room: str) -> bool:
        """Is a PC that announced itself with these shown here? In Room Control mode: this room's PCs
        only (no room yet: nobody). Outside it: never a Room Control PC."""
        if self._own_rc():
            mine = self._room()
            return bool(rc and mine and room == mine)
        return not rc

    def refilter(self) -> None:
        """This PC's room changed: drop the found PCs that no longer belong, and announce the room now."""
        gone = []
        with self._lock:
            for key, p in list(self._peers.items()):
                if p.found and not p.added and not self._lists(p.rc, p.room):
                    gone.append(self._peers.pop(key))
        for p in gone:
            self._drop(p)
        self._broadcast(self._beacon())
        if self._find:
            self._broadcast(json.dumps({"sq": 1, "probe": True}).encode())   # the room's PCs answer at once
        self._notify()

    def command_headers(self) -> dict:
        """What a command to another SlideQueue carries: the token, who sends it and from which room
        (a PC in Room Control mode refuses another room's)."""
        h = dict(self._headers())
        h["X-SlideQueue-From"] = str(self._identity().get("id") or "").encode("ascii", "replace").decode()[:64]
        room = self._room()
        if room:
            h["X-SlideQueue-Room"] = room
        return h

    def _added_with_id(self, pid: str) -> Optional[Peer]:
        for p in self._peers.values():
            if p.added and p.id == pid:
                return p
        return None

    def _expire_loop(self) -> None:
        while not self._stop.wait(2.0):
            now = time.time()
            gone = []
            with self._lock:
                for key, p in list(self._peers.items()):
                    if p.found and not p.added and not p.online and now - p.last_seen > FOUND_TTL_S:
                        gone.append(self._peers.pop(key))
            for p in gone:
                self._drop(p)
            if gone:
                self._notify()

    # ------------------------------------------------------------------
    # peers + their event streams
    # ------------------------------------------------------------------
    def _add_peer(self, key, host, port, *, found, added) -> Peer:
        with self._lock:
            return self._add_peer_locked(key, host, port, found=found, added=added)

    def _add_peer_locked(self, key, host, port, *, found, added) -> Peer:
        p = Peer(key, host, port, found=found, added=added)
        p.last_seen = time.time()
        self._peers[key] = p
        p.thread = threading.Thread(target=self._stream_loop, args=(p,), daemon=True,
                                    name=f"fleet-peer-{host}")
        p.thread.start()
        return p

    def _drop(self, p: Peer) -> None:
        p.alive = False
        conn = p.conn
        if conn is not None:
            try:
                conn.close()                     # unblocks the stream thread's read
            except Exception:
                pass

    def _headers(self) -> dict:
        tok = self._token()
        return {"X-SlideQueue-Token": tok} if tok else {}

    def _stream_loop(self, p: Peer) -> None:
        while p.alive and not self._stop.is_set():
            try:
                conn = http.client.HTTPConnection(p.host, p.port, timeout=40)
                p.conn = conn
                conn.request("GET", "/events", headers=self._headers())
                resp = conn.getresponse()
                if resp.status == 401:
                    self._set_status(p, "needs token", online=False)
                    conn.close()
                    self._stop.wait(5.0)
                    continue
                if resp.status != 200:
                    raise OSError(f"HTTP {resp.status}")
                self._set_status(p, "online", online=True)
                while p.alive and not self._stop.is_set():
                    line = resp.fp.readline()
                    if not line:
                        break                    # peer closed the stream
                    if line.startswith(b"data: "):
                        self._on_event(p, line[6:])
            except Exception:
                pass
            finally:
                try:
                    if p.conn is not None:
                        p.conn.close()
                except Exception:
                    pass
                p.conn = None
            if p.alive and not self._stop.is_set():
                if p.status != "needs token":
                    self._set_status(p, "offline", online=False)
                self._stop.wait(RECONNECT_S)

    def _set_status(self, p: Peer, status: str, *, online: bool) -> None:
        if p.status != status or p.online != online:
            came = online and not p.online
            p.status, p.online = status, online
            if online:
                p.last_seen = time.time()
            self._notify()
            if came:
                try:
                    self._on_online(p.key)       # 1.16.0: it gets the saved views (view_sync.ViewSync.joined)
                except Exception as exc:         # noqa: BLE001
                    print(f"[fleet] on_online failed: {exc}")

    def _on_event(self, p: Peer, raw: bytes) -> None:
        try:
            ev = json.loads(raw.decode("utf-8"))
        except Exception:
            return
        kind = ev.get("type")
        if kind == "state":
            p.state = ev
            me = ev.get("machine") or {}
            if me.get("id"):
                if me["id"] == self._identity()["id"]:
                    # an address that points back at this PC — never list ourselves
                    with self._lock:
                        self._peers.pop(p.key, None)
                    self._drop(p)
                    self._notify()
                    return
                p.id = str(me["id"])
                if p.added:
                    self._merge_found(p)
            if me.get("name"):
                p.name = str(me["name"])[:80]
            self._notify()
        elif kind == "slide" and p.state is not None:
            p.state["slide"] = ev.get("slide") or {"current": 0, "count": 0}
            self._notify()

    def _merge_found(self, added: Peer) -> None:
        """An added address turned out to be a machine also found on the network: keep one."""
        with self._lock:
            dup = self._peers.get(added.id)
            if dup is None or dup is added or dup.added:
                return
            self._peers.pop(added.id, None)
        self._drop(dup)

    # ------------------------------------------------------------------
    # snapshot + change notification
    # ------------------------------------------------------------------
    def snapshot(self) -> dict:
        with self._lock:
            peers = list(self._peers.values())
        machines = sorted((p.summary() for p in peers), key=lambda m: (m["name"].lower(), m["mid"]))
        return {"self": dict(self._identity()), "machines": machines}

    def _notify(self) -> None:
        # Coalesce bursts (a full state + a slide event arrive together) into one report.
        with self._lock:
            if self._notify_pending:
                return
            self._notify_pending = True

        def _fire():
            time.sleep(0.05)
            with self._lock:
                self._notify_pending = False
            try:
                self._on_change(self.snapshot())
            except Exception as exc:
                print(f"[fleet] on_change failed: {exc}")
        threading.Thread(target=_fire, daemon=True).start()

    def peer(self, mid: str) -> Optional[Peer]:
        with self._lock:
            return self._peers.get(mid)

    def token(self) -> str:
        return self._token()

    # ------------------------------------------------------------------
    # commands
    # ------------------------------------------------------------------
    def post(self, mid: str, path: str, body: dict) -> dict:
        """Send one remote-API command to one peer. Blocking (≤ CMD_TIMEOUT_S)."""
        p = self.peer(mid)
        if p is None:
            return {"ok": False, "error": "unknown machine"}
        if path not in COMMAND_PATHS:
            return {"ok": False, "error": f"not a command: {path}"}
        if self._alone():
            return {"ok": False, "error": ALONE_NOT_SENT}
        try:
            conn = http.client.HTTPConnection(p.host, p.port, timeout=CMD_TIMEOUT_S)
            try:
                payload = json.dumps(body or {}).encode("utf-8")
                conn.request("POST", path, body=payload,
                             headers={"Content-Type": "application/json", **self.command_headers()})
                resp = conn.getresponse()
                raw = resp.read()
            finally:
                conn.close()
            if resp.status == 401:
                return {"ok": False, "error": "needs token"}
            res = json.loads(raw.decode("utf-8")) if raw else {}
            return res if isinstance(res, dict) else {"ok": False, "error": "bad response"}
        except Exception as exc:                 # noqa: BLE001
            return {"ok": False, "error": f"not reachable ({type(exc).__name__})"}

    def name_of(self, mid: str) -> str:
        p = self.peer(mid)
        return (p.name or p.host) if p is not None else "a machine no longer listed"

    def put_views(self, mid: str, body: dict) -> dict:
        """Hand saved views to one peer (1.16.0, view_sync). Not a command: it moves nothing there, so it is
        sent whether or not this PC works alone. Blocking (≤ CMD_TIMEOUT_S); a peer that is not online is not
        tried at all."""
        import view_sync
        p = self.peer(mid)
        if p is None or not p.online:
            return {"ok": False, "error": view_sync.AWAY}
        try:
            conn = http.client.HTTPConnection(p.host, p.port, timeout=CMD_TIMEOUT_S)
            try:
                conn.request("POST", view_sync.PATH, body=json.dumps(body).encode("utf-8"),
                             headers={"Content-Type": "application/json", **self.command_headers()})
                resp = conn.getresponse()
                raw = resp.read()
            finally:
                conn.close()
            if resp.status == 401:
                return {"ok": False, "error": "needs token"}
            if resp.status == 404:               # no such path there: a SlideQueue from before 1.16.0
                return {"ok": False, "error": view_sync.OLDER}
            res = json.loads(raw.decode("utf-8")) if raw else {}
            return res if isinstance(res, dict) else {"ok": False, "error": "bad response"}
        except Exception as exc:                 # noqa: BLE001
            return {"ok": False, "error": f"not reachable ({type(exc).__name__})"}

    def send(self, targets: list, path: str, body: Optional[dict] = None) -> dict:
        """Send one command to every target at once; returns {mid: result}. Blocking."""
        results: dict = {}
        threads = []
        for mid in dict.fromkeys(targets):       # de-duplicated, order kept
            if mid == "local":
                continue

            def _one(m=mid):
                results[m] = self.post(m, path, body or {})
            t = threading.Thread(target=_one, daemon=True)
            t.start()
            threads.append(t)
        if "local" in targets:
            try:
                results["local"] = self._local_send(path, body or {})
            except Exception as exc:             # noqa: BLE001
                results["local"] = {"ok": False, "error": str(exc)}
        for t in threads:
            t.join(CMD_TIMEOUT_S + 1)
        return results

    def send_async(self, targets: list, path: str, body: Optional[dict],
                   done: Callable[[dict], None]) -> None:
        """`send` on a worker thread (for the tk window); `done(results)` runs there too."""
        def _run():
            done(self.send(targets, path, body))
        threading.Thread(target=_run, daemon=True, name="fleet-send").start()


def _broadcast_addresses() -> list:
    """255.255.255.255 plus a /24 broadcast per local IPv4 address (Windows sends the global
    broadcast out of one adapter only, so a second network card would never hear it)."""
    out = ["255.255.255.255"]
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip.startswith("127.") or ip.startswith("169.254."):
                continue
            b = ip.rsplit(".", 1)[0] + ".255"
            if b not in out:
                out.append(b)
    except OSError:
        pass
    return out
