"""
osc_server.py — a thin OSC-over-UDP transport over the same CommandCore.

Just enough OSC to drive SlideQueue from Companion / QLab: a tiny message parser
(no dependency), UDP receive loop, and a fixed address map. OSC is a second
transport, NOT a second command path — every message is turned into a core.call
so the safety gates and logging are identical to the web remote and local UI.

Addresses (deck numbers are 1-BASED, matching the numbers shown in the UI):
  /slidequeue/arm     <n>     arm & go live with deck n
  /slidequeue/disarm          clear the output
  /slidequeue/start           start from deck 1
  /slidequeue/queue/next      advance to the next queue item
  /slidequeue/next            next slide of the live deck
  /slidequeue/prev            previous slide
  /slidequeue/goto    <n>     jump to slide n

Only OSC messages are handled (not bundles), which covers Companion/QLab senders.
"""
from __future__ import annotations

import socket
import struct
import threading
from typing import Optional






def _pad4(n: int) -> int:
    return (n + 3) & ~3


def _read_string(data: bytes, off: int):
    end = data.index(b"\x00", off)
    s = data[off:end].decode("ascii", "replace")
    return s, _pad4(end + 1)


def parse_message(data: bytes):
    """Return (address, [args]) for an OSC message, or None if unparseable/bundle."""
    if not data or data[:1] == b"#":
        return None
    try:
        address, off = _read_string(data, 0)
        args = []
        if off < len(data) and data[off:off + 1] == b",":
            tags, off = _read_string(data, off)
            for tag in tags[1:]:
                if tag == "i":
                    args.append(struct.unpack_from(">i", data, off)[0]); off += 4
                elif tag == "f":
                    args.append(struct.unpack_from(">f", data, off)[0]); off += 4
                elif tag == "s":
                    s, off = _read_string(data, off); args.append(s)
                elif tag in ("T", "F", "N", "I"):
                    args.append({"T": True, "F": False}.get(tag, None))
                else:
                    break
        return address, args
    except Exception:
        return None


def build_message(address: str, *args) -> bytes:
    """Encode a simple OSC message (ints/floats/strings). Used by tests/senders."""
    def _s(x):
        b = x.encode("ascii") + b"\x00"
        return b + b"\x00" * (_pad4(len(b)) - len(b))
    out = _s(address)
    tags = ","
    payload = b""
    for a in args:
        if isinstance(a, bool):
            tags += "T" if a else "F"
        elif isinstance(a, int):
            tags += "i"; payload += struct.pack(">i", a)
        elif isinstance(a, float):
            tags += "f"; payload += struct.pack(">f", a)
        else:
            tags += "s"; payload += _s(str(a))
    return out + _s(tags) + payload






class OSCServer:
    def __init__(self, core, host: str = "127.0.0.1", port: int = 8000) -> None:
        self._core = core
        self._host = host
        self._port = int(port)
        self._sock: Optional[socket.socket] = None
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()

    @property
    def running(self) -> bool:
        return self._sock is not None

    @property
    def bound_port(self) -> int:
        return self._sock.getsockname()[1] if self._sock else self._port

    def start(self) -> None:
        if self._sock is not None:
            return
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind((self._host, self._port))
        s.settimeout(0.5)
        self._sock = s
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="osc-udp", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._sock is not None:
            try:
                self._sock.close()
            except Exception:
                pass
            self._sock = None

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                data, _addr = self._sock.recvfrom(4096)
            except socket.timeout:
                continue
            except OSError:
                return
            msg = parse_message(data)
            if msg is None: continue
            try:
                self._dispatch(*msg)
            except Exception as exc:
                print(f"[osc] dispatch error: {exc}")

    def _dispatch(self, address: str, args: list) -> None:
        core = self._core
        S = "osc"
        addr = address.rstrip("/")

        def _n(default=None):
            for a in args:
                if isinstance(a, (int, float)):
                    return int(a)
            return default

        if addr == "/slidequeue/arm":
            n = _n()
            if n is not None:
                core.call(lambda: core.arm(n - 1, source=S))
        elif addr == "/slidequeue/disarm":
            core.call(lambda: core.disarm(source=S))
        elif addr == "/slidequeue/start":
            core.call(lambda: core.start(source=S))
        elif addr == "/slidequeue/queue/next":
            core.call(lambda: core.next(source=S))
        elif addr == "/slidequeue/next":
            core.call(lambda: core.slide_next(source=S))
        elif addr == "/slidequeue/prev":
            core.call(lambda: core.slide_prev(source=S))
        elif addr == "/slidequeue/goto":
            n = _n()
            if n is not None:
                core.call(lambda: core.slide_goto(n, source=S))
