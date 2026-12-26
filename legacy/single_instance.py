"""
single_instance.py — one SlideQueue per PC.

A second start (double-clicking the icon while SlideQueue already runs in the tray) must not open a
second copy: two copies fight over PowerPoint, the output screen and the network ports. The first copy
holds a named Windows mutex; a second one finds it, signals a named event that asks the first copy to
show its window, and exits.

    inst = acquire("OnQue.SlideQueue")      # None: another copy runs
    inst.listen(on_show)                    # on_show() runs on a background thread
    request_show("OnQue.SlideQueue")        # from the second copy
    inst.close()

On macOS the first copy holds an flock on "<name>.lock" in SlideQueue's folder and listens on a Unix socket;
a second copy sends "show" to that socket. Elsewhere these are no-ops (acquire always succeeds).
"""
from __future__ import annotations

import hashlib
import os
import socket
import sys
import threading
from typing import Callable, Optional

_WIN = sys.platform == "win32"
_MAC = sys.platform == "darwin"
ERROR_ALREADY_EXISTS = 183
ERROR_ACCESS_DENIED = 5
ASFW_ANY = 0xFFFFFFFF
EVENT_MODIFY_STATE = 0x0002
WAIT_OBJECT_0 = 0

if _WIN:
    import ctypes
    from ctypes import wintypes

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _k32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
    _k32.CreateMutexW.restype = wintypes.HANDLE
    _k32.CreateEventW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
    _k32.CreateEventW.restype = wintypes.HANDLE
    _k32.OpenEventW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
    _k32.OpenEventW.restype = wintypes.HANDLE
    _k32.SetEvent.argtypes = [wintypes.HANDLE]
    _k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    _k32.WaitForSingleObject.restype = wintypes.DWORD
    _k32.CloseHandle.argtypes = [wintypes.HANDLE]
    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _user32.AllowSetForegroundWindow.argtypes = [wintypes.DWORD]

    def _last_error() -> int:
        return ctypes.get_last_error()


def _names(name: str) -> tuple:
    return f"Local\\{name}.lock", f"Local\\{name}.show"


def _mac_names(name: str) -> tuple:
    """(lock file, socket path) on a Mac. Socket paths are capped at 104 bytes, so the socket sits in /tmp
    under a short hash of the name (per user)."""
    from paths import app_data_dir
    folder = app_data_dir()
    os.makedirs(folder, exist_ok=True)
    tag = hashlib.sha1(name.encode("utf-8")).hexdigest()[:16]
    return os.path.join(folder, f"{name}.lock"), f"/tmp/sq-{os.getuid()}-{tag}.sock"


class Instance:
    def __init__(self, mutex=None, event=None, lock_fd=None, sock_path=None) -> None:
        self._mutex = mutex
        self._event = event
        self._lock_fd = lock_fd              # Mac: the flock'ed lock file
        self._sock_path = sock_path          # Mac: where a second copy says "show"
        self._server = None
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def listen(self, on_show: Callable[[], None]) -> None:
        """Call on_show() whenever another copy asks this one to show itself."""
        if _MAC and self._sock_path:
            self._listen_mac(on_show)
            return
        if not _WIN or not self._event:
            return

        def _run():
            while not self._stop.is_set():
                if _k32.WaitForSingleObject(self._event, 500) == WAIT_OBJECT_0 and not self._stop.is_set():
                    try:
                        on_show()
                    except Exception:                      # noqa: BLE001
                        pass

        self._thread = threading.Thread(target=_run, name="single-instance", daemon=True)
        self._thread.start()

    def _listen_mac(self, on_show: Callable[[], None]) -> None:
        try:
            os.unlink(self._sock_path)       # we hold the lock, so any socket file left there is stale
        except FileNotFoundError:
            pass
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv.bind(self._sock_path)
        os.chmod(self._sock_path, 0o600)
        srv.listen(4)
        srv.settimeout(0.5)
        self._server = srv

        def _run():
            while not self._stop.is_set():
                try:
                    conn, _ = srv.accept()
                except socket.timeout:
                    continue
                except OSError:
                    break
                with conn:
                    try:
                        conn.settimeout(1.0)
                        wants_show = conn.recv(16).startswith(b"show")
                    except OSError:
                        wants_show = False
                if wants_show and not self._stop.is_set():
                    try:
                        on_show()
                    except Exception:                      # noqa: BLE001
                        pass

        self._thread = threading.Thread(target=_run, name="single-instance", daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(2.0)
        if _WIN:
            for h in (self._event, self._mutex):
                if h:
                    _k32.CloseHandle(h)
        self._event = self._mutex = None
        if self._server is not None:
            self._server.close()
            self._server = None
            try:
                os.unlink(self._sock_path)
            except OSError:
                pass
        if self._lock_fd is not None:
            os.close(self._lock_fd)              # releases the flock
            self._lock_fd = None


def acquire(name: str) -> Optional[Instance]:
    """The lock for *name*, or None when another copy already holds it."""
    if _MAC:
        return _acquire_mac(name)
    if not _WIN:
        return Instance()
    lock, show = _names(name)
    mutex = _k32.CreateMutexW(None, False, lock)
    if not mutex:
        # a first copy started as administrator: we may not open its mutex, but it is running
        if _last_error() == ERROR_ACCESS_DENIED:
            return None
        return Instance()                                  # can't tell: never block the app from starting
    if _last_error() == ERROR_ALREADY_EXISTS:
        _k32.CloseHandle(mutex)
        return None
    event = _k32.CreateEventW(None, False, False, show)   # auto-reset: one show per request
    return Instance(mutex, event)


def _acquire_mac(name: str) -> Optional[Instance]:
    import fcntl
    try:
        lock_path, sock_path = _mac_names(name)
        fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
    except OSError:
        return Instance()                                  # can't tell: never block the app from starting
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(fd)
        return None                                        # another copy holds it
    except OSError:
        os.close(fd)
        return Instance()
    return Instance(lock_fd=fd, sock_path=sock_path)


def request_show(name: str) -> bool:
    """Ask the running copy to show its window. True when the request was delivered."""
    if _MAC:
        _, sock_path = _mac_names(name)
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                s.settimeout(2.0)
                s.connect(sock_path)
                s.sendall(b"show")
            return True
        except OSError:
            return False
    if not _WIN:
        return False
    _, show = _names(name)
    event = _k32.OpenEventW(EVENT_MODIFY_STATE, False, show)
    if not event:
        return False
    try:
        # Windows only lets the process the user just started bring a window forward; pass that on
        _user32.AllowSetForegroundWindow(ASFW_ANY)
        return bool(_k32.SetEvent(event))
    finally:
        _k32.CloseHandle(event)
