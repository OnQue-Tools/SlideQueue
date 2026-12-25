"""
fingerprints.py — the SHA-256 of each room file, computed in the background (OnQue Room Control, M2).

The manager calls a deck "the same on Main and Backup" only when the fingerprints match. Hashing a
large video deck takes a while, so it runs on its own thread, one file at a time in the order asked
(name order), in 1 MB chunks, and the answer is cached by (path, size, modified time): a file is
hashed again only when it changes. A file that changes while it is being hashed is hashed again.
"""
from __future__ import annotations

import hashlib
import os
import threading
import time
from typing import Callable, Optional

CHUNK = 1 << 20


class Fingerprints:
    def __init__(self, on_done: Callable[[], None] = lambda: None, opener=open) -> None:
        self._on_done = on_done            # a fingerprint finished: publish the state
        self._open = opener
        self._lock = threading.Lock()
        self._cache: dict = {}             # path -> (size, mtime_ns, sha256)
        self._todo: list = []              # [(path, size, mtime_ns)], in the order asked
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def get(self, path: str, size: int, mtime_ns: int) -> Optional[str]:
        with self._lock:
            hit = self._cache.get(path)
        return hit[2] if hit and hit[0] == size and hit[1] == mtime_ns else None

    def want(self, files: list) -> None:
        """*files*: [(path, size, mtime_ns)] the folder holds now (ready ones), in name order. Those
        without a current fingerprint are queued; fingerprints of files no longer there are dropped."""
        keep = {p for p, _, _ in files}
        with self._lock:
            for p in [p for p in self._cache if p not in keep]:
                del self._cache[p]
            todo = []
            for p, size, mt in files:
                hit = self._cache.get(p)
                if not (hit and hit[0] == size and hit[1] == mt):
                    todo.append((p, size, mt))
            self._todo = todo
        if todo:
            self._start()
            self._wake.set()

    def move(self, old: str, new: str) -> None:
        """A rename: the fingerprint goes with the file (a renamed large deck isn't hashed again)."""
        with self._lock:
            hit = self._cache.pop(old, None)
            if hit is not None:
                self._cache[new] = hit
            self._todo = [(new if p == old else p, s, m) for p, s, m in self._todo]

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    # ------------------------------------------------------------------
    def _start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="fingerprints", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        while not self._stop.is_set():
            with self._lock:
                job = self._todo.pop(0) if self._todo else None
            if job is None:
                self._wake.wait(1.0)
                self._wake.clear()
                continue
            path, size, mt = job
            if self.get(path, size, mt):
                continue
            digest = self._hash(path)
            try:
                st = os.stat(path)
            except OSError:
                continue
            if digest is None or st.st_size != size or st.st_mtime_ns != mt:
                continue                    # it changed meanwhile: the next listing asks again
            with self._lock:
                self._cache[path] = (size, mt, digest)
            try:
                self._on_done()
            except Exception:               # noqa: BLE001
                pass

    def _hash(self, path: str) -> Optional[str]:
        h = hashlib.sha256()
        try:
            with self._open(path, "rb") as f:
                while not self._stop.is_set():
                    chunk = f.read(CHUNK)
                    if not chunk:
                        return h.hexdigest()
                    h.update(chunk)
                    time.sleep(0)           # let PowerPoint and the UI have the CPU
        except OSError:
            return None
        return None
