"""
serve_headless.py — a SlideQueue with no window and no PowerPoint, for rehearsing OnQue Room Control.

    python legacy/serve_headless.py --folder DIR --port 8760 --name "Room A Main" --token T
                                    [--id ID] [--beacon-to 127.0.0.1[:8761]] [--host 127.0.0.1]

Runs the real CommandCore + RemoteServer (the whole HTTP/SSE API) + WatchFolder + Fleet, with a fake
player: every deck "opens" 300 ms after it is armed and has 12 slides. It stands in for a PC in Room
Control mode (status "room_control": true, beacon "lan": true / "rc": true).

  --folder      the watch folder (decks in it are queued in number order, as in the app)
  --host        address the HTTP server binds: 127.0.0.1 (default, this PC only) or 0.0.0.0 (LAN)
  --id          machine id (default: derived from --name and --port, so it is the same every run)
  --beacon-to   host[:port]: send the discovery beacon unicast there every 3 s (port default 8761;
                testing on one PC: the manager listens there). Without it the beacon is broadcast on
                UDP 8761 and probes are answered, as in the app (that binds UDP 8761).

On a PC where the real SlideQueue runs, it holds 127.0.0.1:8760 and listens on UDP 8761: use other
ports (e.g. --port 18760 --beacon-to 127.0.0.1:18761) or it will list these servers under Machines.

Ctrl+C stops it.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import socket
import sys
import threading
import time

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")  # Hebrew file names in the log
    except AttributeError:
        pass

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

from fleet import BEACON_EVERY_S, DISCOVERY_PORT, Fleet, parse_address   # noqa: E402
from playlist import Playlist                              # noqa: E402
from remote_server import RemoteServer, dispatch           # noqa: E402
from sq_core import CommandCore                            # noqa: E402
from test_machines import FakeMain                         # noqa: E402
from version import __version__                            # noqa: E402
from watch_folder import WatchFolder                       # noqa: E402

SLIDES = 12
OPEN_S = 0.3


class FakePlayer:
    """Stands in for player.py: opens take OPEN_S, every deck has SLIDES slides. Called on the
    (fake) main thread; completions come back through core.on_player_event, like the real one."""

    def __init__(self):
        self.core = None
        self.item = None
        self.slide = [0, 0]
        self._gen = 0                       # a stale open (deck replaced meanwhile) is ignored

    def open(self, item) -> None:
        self._gen += 1
        gen = self._gen
        self.item = item
        self.slide = [0, 0]
        threading.Timer(OPEN_S, self._opened, args=(gen,)).start()

    def _opened(self, gen: int) -> None:
        if gen != self._gen:
            return
        self.slide = [1, SLIDES]
        self.core.on_player_event({"type": "open_done"})
        self.core.on_player_event({"type": "slide", "current": 1, "count": SLIDES})

    def close(self) -> None:
        self._gen += 1
        self.item = None
        self.slide = [0, 0]

    def go(self, action: str, n: int) -> None:
        cur, count = self.slide
        if not count:
            return
        if action == "next":
            cur += 1
        elif action == "prev":
            cur -= 1
        elif action == "goto":
            cur = n
        self.slide = [min(max(cur, 1), count), count]
        self.core.on_player_event({"type": "slide", "current": self.slide[0], "count": count})

    def live_type(self):
        return self.item.item_type if self.item is not None else None


def _safe_scheduler(main_thread: FakeMain):
    """FakeMain's thread ends if a callable raises; a long rehearsal must survive one bad event."""
    def schedule(fn):
        def run():
            try:
                fn()
            except Exception as exc:                               # noqa: BLE001
                print(f"[error] {type(exc).__name__}: {exc}", flush=True)
        main_thread.schedule(run)
    return schedule


def _port_in_use(host: str, port: int) -> bool:
    """Something already accepts connections on host:port (0.0.0.0 is checked on loopback)."""
    probe = "127.0.0.1" if host in ("", "0.0.0.0") else host
    try:
        with socket.create_connection((probe, int(port)), timeout=0.5):
            return True
    except OSError:
        return False


def _default_id(name: str, port: int) -> str:
    return "headless-" + hashlib.sha1(f"{name}:{port}".encode("utf-8")).hexdigest()[:12]


def _beacon_unicast(fleet: Fleet, host: str, port: int, stop: threading.Event) -> None:
    """Send this PC's beacon to host:port every BEACON_EVERY_S (no socket on UDP 8761 is bound)."""
    loopback = host in ("localhost", "::1") or host.startswith("127.")
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    if loopback:
        s.bind(("127.0.0.1", 0))            # stay on loopback: nothing listens on the LAN
    try:
        while not stop.is_set():
            try:
                s.sendto(fleet._beacon(), (host, port))
            except OSError:
                pass                        # nobody listening yet (Windows reports it): keep going
            stop.wait(BEACON_EVERY_S)
    finally:
        s.close()


class HeadlessDisplay:
    """Display Setup with no screens to drive (no window): two pretend monitors, kept in memory, so the
    web remote's Display panel can be tried. NDI isn't available."""

    def __init__(self):
        self.monitors = [
            {"label": "Monitor 1 (primary)  1920\u00d71080", "primary": True, "width": 1920, "height": 1080, "x": 0, "y": 0},
            {"label": "Monitor 2  1920\u00d71080", "primary": False, "width": 1920, "height": 1080, "x": 1920, "y": 0},
        ]
        self.output = self.monitors[1]["label"]
        self.presenter = self.monitors[0]["label"]
        self.presenter_view = True
        self.on_change = lambda: None

    def display_state(self):
        return {"monitors": [dict(m) for m in self.monitors], "output": self.output, "presenter": self.presenter,
                "presenter_view": self.presenter_view,
                "ndi": {"available": False, "enabled": False, "audience": "", "presenter": "", "monitors": [],
                        "status": {"audience": "off", "presenter": "off"}}}

    def set_display(self, output=None, presenter=None, presenter_view=None):
        if output is not None:
            self.output = output
        if presenter is not None:
            self.presenter = presenter
        if presenter_view is not None:
            self.presenter_view = bool(presenter_view)
        self.on_change()
        return self.display_state()

    def refresh_displays(self):
        return self.display_state()

    def apply_ndi_config(self, enabled, audience, presenter):
        return {"ok": False, "error": "NDI isn't available on this PC"}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Headless SlideQueue (real API, fake player).")
    ap.add_argument("--folder", required=True)
    ap.add_argument("--port", type=int, default=8760)
    ap.add_argument("--name", default="SlideQueue (headless)")
    ap.add_argument("--token", default="")
    ap.add_argument("--id", default="")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--beacon-to", default="", metavar="HOST[:PORT]")
    ap.add_argument("--settings-dir", default="", help="where the background between talks is kept "
                    "(default: a new temporary folder)")
    args = ap.parse_args(argv)
    beacon_to = None
    if args.beacon_to:
        beacon_to = parse_address(args.beacon_to, default_port=DISCOVERY_PORT)
        if beacon_to is None or ":" in beacon_to[0]:
            print(f"--beacon-to: not host[:port]: {args.beacon_to}", file=sys.stderr)
            return 2
    if _port_in_use(args.host, args.port):
        # Python's HTTP server sets SO_REUSEADDR, which on Windows would let it bind NEXT TO a running
        # SlideQueue on the same port and take some of its connections. Refuse instead.
        print(f"port {args.port} is in use (is SlideQueue running?) — choose another --port",
              file=sys.stderr)
        return 1

    folder = os.path.abspath(args.folder)
    if not os.path.isdir(folder):
        print(f"not a folder: {folder}", file=sys.stderr)
        return 2
    ident = {"id": args.id or _default_id(args.name, args.port), "name": args.name}

    from holding import HoldingStore
    import tempfile
    screens = HeadlessDisplay()
    holding = HoldingStore(args.settings_dir or tempfile.mkdtemp(prefix="sq_headless_"))

    schedule = _safe_scheduler(FakeMain())
    player = FakePlayer()
    playlist = Playlist()
    holder: dict = {}
    room = {"key": "", "name": ""}                   # set by OnQue Room Control (POST /room/set)

    def set_room(key, name):
        room.update(key=key, name=name if key else "")
        holder["fleet"].refilter()
        core.publish_state()
        return {"ok": True, "room": dict(room)}
    core = CommandCore(
        playlist, schedule,
        open_item=player.open, close_current=player.close, slide=player.go,
        live_type=player.live_type, live_slide=lambda: tuple(player.slide),
        folder_provider=lambda: holder["watcher"].list_files(),
        ui_log=lambda ev: print(f"[{ev.get('source')}] {ev.get('message')}", flush=True),
        identity=lambda: dict(ident),
        machines=lambda: holder["fleet"].snapshot(),
        watch_folder=lambda: holder["watcher"].folder,
        room_control=lambda: True,
        room=lambda: dict(room),
        version=__version__,
        holding=holding.info,
        display=screens.display_state,
        folder_ok=lambda: holder["watcher"].folder_ok,
        folder_scanned=lambda: holder["watcher"].scanned,
        imports=lambda: holder["room_files"].imports() if "room_files" in holder else [],
        days=lambda: holder["days"].state() if "days" in holder else None,
        tree=lambda: holder["days"].tree() if "days" in holder else {},
        day_of=lambda p: holder["watcher"].day_of(p),
        view_dir=lambda: holder["watcher"].view_dir,
    )
    player.core = core
    screens.on_change = core.publish_state
    watcher = WatchFolder(core, schedule)
    holder["watcher"] = watcher
    from day_folders import Days
    days = Days(core, watcher)
    holder["days"] = days
    from room_files import RoomFiles
    room_files = RoomFiles(core, watcher, schedule)
    holder["room_files"] = room_files

    server = RemoteServer(core, host=args.host, port=args.port, token=args.token,
                          upload_dir=lambda: watcher.view_dir, fleet=lambda: holder["fleet"],
                          identity=lambda: dict(ident), holding=holding, display=screens,
                          room_files=room_files, days=days,
                          room=lambda: {"enabled": True, "key": room["key"]}, set_room=set_room)
    try:
        server.start()
    except OSError as exc:
        print(f"could not bind {args.host}:{args.port} — {exc}", file=sys.stderr)
        return 1

    fleet = Fleet(
        identity=lambda: dict(ident),
        own_port=lambda: server.bound_port,          # stands in for a PC whose remote is on the LAN
        own_auth=lambda: bool(args.token),
        token_for_others=lambda: args.token,
        local_send=lambda path, body: dispatch(core, path, body, source="remote"),
        on_change=lambda snap: schedule(lambda: core.publish_machines(snap)),
        discovery_port=DISCOVERY_PORT,
        own_room_control=lambda: True,
        own_room=lambda: room["key"],
        version=__version__,
    )
    holder["fleet"] = fleet
    stop = threading.Event()
    if beacon_to is not None:
        fleet.start(find=False, added=[])           # binds nothing: the beacon goes out unicast only
        threading.Thread(target=_beacon_unicast, args=(fleet, beacon_to[0], beacon_to[1], stop),
                         daemon=True, name="beacon-unicast").start()
        beacon = f"unicast to {beacon_to[0]}:{beacon_to[1]}"
    else:
        fleet.start(find=True, added=[])
        beacon = f"broadcast on UDP {DISCOVERY_PORT}"
    watcher.set_folder(folder)

    shown = "127.0.0.1" if args.host in ("127.0.0.1", "0.0.0.0") else args.host
    print(f"SlideQueue {__version__} (headless) \"{ident['name']}\"  id {ident['id']}", flush=True)
    print(f"  URL     http://{shown}:{server.bound_port}/"
          + (f"   (token: {args.token})" if args.token else "   (no token)"), flush=True)
    print(f"  folder  {folder}", flush=True)
    print(f"  beacon  {beacon}", flush=True)
    print("  Ctrl+C to stop", flush=True)
    try:
        while True:
            time.sleep(1.0)
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        fleet.stop()
        server.stop()
        watcher.stop()
        room_files.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
