"""
watch_folder.py — Monitor a folder and feed new decks into the queue.

Polling (not QFileSystemWatcher — this is tkinter, and polling is the more
reliable model for network shares anyway). Each supported file must read
SIZE-STABLE across consecutive polls before it is touched, so a deck that is
still being copied over the network is NEVER ingested or launched.

Behaviours
----------
  * A new deck (.pptx/.ppt/.pdf, an .html page, a link file; on a Mac also .key, as a file or a package
    folder) → auto-added to the END of the queue, "from folder" badge. Any other file is listed, never queued.
  * A queued file overwritten on disk → the entry is FLAGGED "updated on disk"
    (an offer). Never auto-swapped; the operator reloads when ready, and the core
    refuses to reload a deck that is LOADING/LIVE.
  * A file deleted from the folder → the queue entry stays; it is flagged
    "file missing" (and arm() re-checks existence authoritatively).

All queue mutations are marshalled onto the main thread via `schedule`; the poll
thread only ever touches its own caches (guarded by a lock).

Day folders (1.10.0)
--------------------
The watch folder is the parent. With a show named (set_show), each folder inside
<watch folder>/<show>/ is one day of it, and one of them (set_day; "" = the watch folder
itself, "Unsorted") is the day on screen: only its decks are queued, and list_files()
lists only its files. Every day's files are still read and fingerprinted (list_tree()),
so OnQue Room Control sees a day this PC is not showing. Without a show nothing changes.
"""
from __future__ import annotations

import contextlib
import os
import sys
import threading
import time
from typing import Callable, Optional

from fingerprints import Fingerprints
from playlist import KEY_EXT, file_type, kept_out, name_order

TEMP_SUFFIXES = (".uploading", ".importing", ".staged")   # SlideQueue's own temp files (hidden, dot-named)
STALE_TEMP_S = 60.0                            # untouched this long: left by a crash or a dropped link


def sweep_stale_temps(folder: str, older_than: float = STALE_TEMP_S) -> None:
    """Remove SlideQueue's own temp files that nothing is writing any more (an upload or a copy-in cut
    off by a crash or a pulled cable). One still being written is newer than *older_than* and stays."""
    now = time.time()
    try:
        entries = list(os.scandir(folder))
    except OSError:
        return
    for e in entries:
        if not e.name.startswith(".") or not e.name.endswith(TEMP_SUFFIXES):
            continue
        try:
            if e.is_file() and now - e.stat().st_mtime > older_than:
                os.remove(e.path)
        except OSError:
            pass


def _by_name(path: str) -> tuple:
    """Folder order by file name, numbers read as numbers ("2 …" before "10 …")."""
    return name_order(os.path.basename(path))


def deck_signature(path: str) -> Optional[tuple]:
    """(size, mtime) of a deck file; for a .key package folder, the total size of its files and the newest
    mtime among them (so a copy still in progress keeps changing). None when it can't be read."""
    try:
        if not os.path.isdir(path):
            st = os.stat(path)
            return (st.st_size, int(st.st_mtime))
        total, newest = 0, int(os.stat(path).st_mtime)
        for root, _dirs, files in os.walk(path):
            for name in files:
                st = os.stat(os.path.join(root, name))
                total += st.st_size
                newest = max(newest, int(st.st_mtime))
        return (total, newest)
    except OSError:
        return None


class WatchFolder:
    def __init__(
        self,
        core,
        schedule: Callable[[Callable[[], None]], None],
        *,
        poll_interval: float = 2.0,
        stable_polls: int = 2,
        platform: str = sys.platform,
    ) -> None:
        self._core = core
        self._platform = platform                      # decides what is a deck here (.key: on a Mac only)
        self._key_folders = platform == "darwin"       # a "….key" package folder is one deck on a Mac
        self._schedule = schedule
        self._poll_interval = max(0.5, float(poll_interval))
        self._stable_needed = max(1, int(stable_polls))

        self._folder: Optional[str] = None
        self._show: str = ""                # the show's folder inside the watch folder ("" = none)
        self._day: str = ""                 # the day on screen: a folder of the show ("" = the watch folder)
        self._days: list = []               # the show's day folders, as last read
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self._wake = threading.Event()      # poll now (a folder was made, a day picked)

        self._lock = threading.Lock()
        self._poll_lock = threading.Lock()  # held for a whole poll; a rename holds it to stay atomic
        self._files_cache: list = []


        self._folder_ok = True              # False while a chosen folder can't be reached (a pulled stick)
        self._scanned = False               # True once the current folder has been read (see `scanned`)
        self._gen = 0                       # bumped on every folder change: a poll of the old one is dropped
        self._listing_sig = None            # what the last published listing held (publish on change only)
        self._mtimes: dict = {}             # path -> st_mtime_ns at the last poll (fingerprint cache key)
        self._fp = Fingerprints(on_done=self._fingerprint_done)
        self._day_names: dict = {}          # path -> its day, from the last poll (poll thread only)
        self._pending: dict = {}            # path -> (sig, stable_count) not yet accepted
        self._ingested: dict = {}
        self._missing: set = set()





    @property
    def folder(self) -> Optional[str]:
        return self._folder

    @property
    def fingerprints(self) -> Fingerprints:
        return self._fp

    @property
    def folder_ok(self) -> bool:
        """False while the chosen folder can't be reached (a pulled USB stick, a lost share): the
        listing is then empty because the folder is gone, not because it has no decks. Measured on
        the poll thread, so a dead network share never blocks the caller."""
        return self._folder_ok

    @property
    def scanned(self) -> bool:
        """True once the current folder has been read. Right after a folder change, and while a pulled
        stick is away, the listing is empty because the folder hasn't been read, not because it has no
        decks: OnQue Room Control copies, deletes and renames nothing from such a listing."""
        return self._scanned

    @property
    def enabled(self) -> bool:
        return bool(self._folder) and self._thread is not None and self._thread.is_alive()

    # -- day folders ---------------------------------------------------
    @property
    def show(self) -> str:
        return self._show

    @property
    def day(self) -> str:
        return self._day

    @property
    def view_dir(self) -> Optional[str]:
        """The folder whose decks are queued: the day on screen, or the watch folder itself."""
        return self.dir_of(self._day)

    def dir_of(self, day: str) -> Optional[str]:
        """The folder of *day* ("" = the watch folder itself); None without a watch folder."""
        folder = self._folder
        if not folder:
            return None
        if not day or not self._show:
            return folder
        return os.path.join(folder, self._show, day)

    def day_of(self, path: str) -> Optional[str]:
        """Which day *path* belongs to: "" for a file loose in the watch folder, the day's name for one in
        a day folder of the show, None for a file anywhere else."""
        folder = self._folder
        if not folder or not path:
            return None
        parent = os.path.normcase(os.path.dirname(os.path.abspath(path)))
        if parent == os.path.normcase(folder):
            return ""
        if self._show:
            show_dir = os.path.normcase(os.path.join(folder, self._show))
            if os.path.normcase(os.path.dirname(parent)) == show_dir:
                return os.path.basename(os.path.dirname(os.path.abspath(path)))
        return None

    def days(self) -> list:
        """The show's day folders, as last read from disk (in name order)."""
        with self._lock:
            return list(self._days)

    def set_show(self, show: str, day: str = "") -> None:
        """Name the show (its folder inside the watch folder) and the day on screen. Tracking starts over,
        as for a new folder: nothing of another show is followed any more."""
        with self._lock:
            self._gen += 1
            self._show = show or ""
            self._day = day or ""
            self._days = []
            self._pending.clear()
            self._ingested.clear()
            self._missing.clear()
            self._files_cache = []
            self._mtimes = {}
            self._scanned = False
            self._listing_sig = None
        self.poke()

    def set_day(self, day: str) -> None:
        """Another day on screen. Nothing is read again: every day is followed all along."""
        with self._lock:
            self._day = day or ""
            self._listing_sig = None

    def poke(self) -> None:
        """Read the folders now instead of at the next poll."""
        self._wake.set()

    def set_folder(self, path: Optional[str]) -> None:
        """Point the watcher at *path* (None/'' disables). Resets tracking."""
        path = os.path.abspath(path) if path else None
        with self._lock:
            self._gen += 1
            self._folder = path
            self._days = []
            self._pending.clear()
            self._ingested.clear()
            self._missing.clear()
            self._files_cache = []
            self._mtimes = {}
            self._scanned = False
            self._listing_sig = None
        self._set_folder_ok(True)
        if path:
            self.start()
            self.poke()

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="watch-folder", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        self._fp.stop()





    @contextlib.contextmanager
    def paused(self):
        """No poll runs inside this block (a rename: the old name gone and the new one there must
        never be seen as one deck removed and another added)."""
        with self._poll_lock:
            yield

    def moved(self, old: str, new: str) -> None:
        """*old* was renamed to *new* on purpose: tracking, listing and fingerprint go with it.
        Call inside paused()."""
        old, new = os.path.abspath(old), os.path.abspath(new)
        with self._lock:
            for d in (self._ingested, self._pending, self._mtimes):
                if old in d:
                    d[new] = d.pop(old)
            if old in self._missing:
                self._missing.discard(old)
            for f in self._files_cache:
                if f.get("path") == old:
                    f["path"], f["filename"] = new, os.path.basename(new)
                    f["type"] = file_type(new, self._platform)
                    f["day"] = self.day_of(new) or ""
            self._files_cache.sort(key=lambda f: _by_name(f["path"]))
        self._fp.move(old, new)

    def forget(self, path: str) -> None:
        """*path* was deleted on purpose (OnQue Room Control): stop tracking it, so it isn't flagged
        missing and a new file of that name is queued as new."""
        path = os.path.abspath(path)
        with self._lock:
            self._ingested.pop(path, None)
            self._pending.pop(path, None)
            self._missing.discard(path)
            self._files_cache = [f for f in self._files_cache if f.get("path") != path]

    def list_files(self) -> list:
        """The files of the day on screen (of the watch folder itself when no show is named)."""
        day = self._day if self._show else ""
        return [f for f in self._all_files() if f.get("day", "") == day]

    def list_tree(self) -> dict:
        """{day: [files]} for every day folder of the show, and "" for the files loose in the watch
        folder. A day with no files is there with an empty list: its folder exists."""
        out: dict = {"": []}
        for d in self.days():
            out[d] = []
        for f in self._all_files():
            out.setdefault(f.get("day", ""), []).append(f)
        return out

    def _all_files(self) -> list:
        with self._lock:
            files = [dict(f) for f in self._files_cache]
            mtimes = dict(self._mtimes)
        for f in files:                     # a fingerprint finished since the last poll shows at once
            mt = mtimes.get(f["path"])
            f["sha256"] = self._fp.get(f["path"], f["size"], mt) if f["ready"] and mt is not None else None
        return files

    def _fingerprint_done(self) -> None:
        try:
            self._schedule(self._core.notify_folder_changed)
        except Exception:                   # noqa: BLE001
            pass





    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                with self._poll_lock:
                    self._poll_once()
            except Exception as exc:
                print(f"[watch] poll error: {exc}")
            self._wake.wait(self._poll_interval)
            self._wake.clear()

    def _poll_once(self) -> None:
        with self._lock:
            folder = self._folder
            show = self._show
            gen = self._gen
        if not folder or not os.path.isdir(folder):
            with self._lock:
                if gen == self._gen:
                    self._files_cache = []
                    self._scanned = False
                    self._listing_sig = None
            self._set_folder_ok(not folder)
            return
        if not self._scanned:                       # a folder read for the first time (or plugged back in)
            sweep_stale_temps(folder)

        seen: dict = {}
        mtimes: dict = {}
        days: list = []
        day_names: dict = {}                         # path -> its day ("" = loose in the watch folder)
        try:
            self._read_dir(folder, "", seen, mtimes, day_names)
        except OSError as exc:
            print(f"[watch] scandir failed: {exc}")
            return
        if show:
            show_dir = os.path.join(folder, show)
            try:
                with os.scandir(show_dir) as it:
                    days = sorted((e.name for e in it if not e.name.startswith(".") and e.is_dir()
                                   and not self._is_key_package(e.name)), key=name_order)
            except OSError:
                days = []                            # no show folder (yet): only the loose files
            for day in days:
                if not self._scanned:
                    sweep_stale_temps(os.path.join(show_dir, day))
                try:
                    self._read_dir(os.path.join(show_dir, day), day, seen, mtimes, day_names)
                except OSError:
                    continue                         # that day's folder went away mid-read
        with self._lock:
            if gen != self._gen:                    # the folder changed while this poll read the old one
                return
            days_changed = days != self._days
            self._days = days
        self._day_names = day_names

        self._detect_missing(seen)
        self._detect_new_and_overwritten(seen)

        # forget pending files that vanished before stabilising
        for path in list(self._pending):
            if path not in seen:
                self._pending.pop(path, None)

        changed = self._rebuild_cache(seen, mtimes, gen)
        # reachable again (a re-plugged stick) or a new folder: published once read, with its decks,
        # never as an empty listing before the read
        ok_changed = self._set_folder_ok(True, publish=False)
        if changed or ok_changed or days_changed:
            self._schedule(self._core.notify_folder_changed)

    def _is_key_package(self, name: str) -> bool:
        """A folder named "….key" on a Mac: one Keynote deck in its older format, not a day folder."""
        return self._key_folders and name.lower().endswith(KEY_EXT)

    def _read_dir(self, folder: str, day: str, seen: dict, mtimes: dict, day_names: dict) -> None:
        """The files of one folder (not below it) into *seen* / *mtimes*, each marked with its *day*.
        On a Mac a "….key" package folder counts as one file (see deck_signature)."""
        with os.scandir(folder) as it:
            for entry in it:
                if kept_out(entry.name):             # any other file is listed; only decks are queued
                    continue
                try:
                    is_file = entry.is_file()
                    package = not is_file and self._is_key_package(entry.name) and entry.is_dir()
                except OSError:
                    continue
                if package:
                    sig = deck_signature(entry.path)
                    if sig is not None:              # no mtimes entry: a folder is never fingerprinted
                        path = os.path.abspath(entry.path)
                        seen[path] = sig
                        day_names[path] = day
                    continue
                if not is_file:
                    continue
                try:
                    st = entry.stat()
                except OSError:
                    continue
                path = os.path.abspath(entry.path)
                seen[path] = (st.st_size, int(st.st_mtime))
                mtimes[path] = st.st_mtime_ns
                day_names[path] = day

    def _stable_tick(self, path: str, sig: tuple) -> bool:
        """Advance the stability counter for *path*; return True once size-stable."""
        prev = self._pending.get(path)
        count = prev[1] + 1 if (prev and prev[0] == sig) else 1
        self._pending[path] = (sig, count)
        return count >= self._stable_needed

    def _ingestable(self, path: str, sig: tuple) -> bool:
        """A file is only a candidate once it is non-empty AND readable.

        A zero-byte reading (Windows reports 0 for a file a copier still holds open)
        or a file locked exclusively by the copy process must never count toward
        'size-stable' — otherwise an incomplete deck could be launched.
        """
        if sig[0] <= 0:
            return False
        if os.path.isdir(path):                    # a .key package: its files' total size is what settles
            return True
        try:
            with open(path, "rb"):
                return True
        except OSError:
            return False

    def _detect_missing(self, seen: dict) -> None:
        for path in list(self._ingested):
            if path not in seen and path not in self._missing:
                self._missing.add(path)
                self._schedule(lambda p=path: self._core.folder_flag_missing(p, True))
            elif path in seen and path in self._missing:
                self._missing.discard(path)
                self._schedule(lambda p=path: self._core.folder_flag_missing(p, False))

    def _detect_new_and_overwritten(self, seen: dict) -> None:
        for path in sorted(seen, key=_by_name):     # a batch arrives in name order
            sig = seen[path]
            if path in self._ingested:
                if sig != self._ingested[path]:
                    # file changed on disk — wait for it to settle, then OFFER reload
                    if not self._ingestable(path, sig):
                        self._pending.pop(path, None)          # still copying / locked
                    elif self._stable_tick(path, sig):
                        self._ingested[path] = sig
                        self._pending.pop(path, None)
                        self._schedule(lambda p=path: self._core.folder_flag_updated(p))
                else:
                    self._pending.pop(path, None)
            else:
                # brand-new file — must be non-empty, readable AND size-stable to add
                if not self._ingestable(path, sig):
                    self._pending.pop(path, None)              # 0-byte / still copying
                elif self._stable_tick(path, sig):
                    self._ingested[path] = sig
                    self._pending.pop(path, None)
                    self._schedule(self._add_and_notify(path))

    def _add_and_notify(self, path: str) -> Callable[[], None]:
        def _do():
            # a poll of the previous folder may still be landing: only this folder's decks, once each
            folder = self.view_dir
            if not folder or os.path.normcase(os.path.dirname(path)) != os.path.normcase(folder):
                return
            if file_type(path, self._platform) == "other":   # a video, a picture: kept in the folder, never queued
                return
            if self._core.is_queued(path):
                return
            self._core.add(path, source="folder", provenance="folder")
        return _do

    def _set_folder_ok(self, ok: bool, publish: bool = True) -> bool:
        if ok == self._folder_ok:
            return False
        self._folder_ok = ok
        if publish:
            self._schedule(self._core.notify_folder_changed)
        return True

    def _rebuild_cache(self, seen: dict, mtimes: Optional[dict] = None, gen: Optional[int] = None) -> bool:
        """The listing from this poll. True when it differs from the one last published (or the folder
        has just been read): the caller publishes it."""
        mtimes = mtimes or {}
        listing = []
        hash_these = []
        for path in sorted(seen, key=_by_name):
            size, mtime = seen[path]
            ready = path in self._ingested
            mt = mtimes.get(path)
            if ready and mt is not None:
                hash_these.append((path, size, mt))
            listing.append({
                "filename": os.path.basename(path),
                "day": self._day_names.get(path, ""),
                "path": path,
                "type": file_type(path, self._platform),
                "size": size,
                "date": mtime,
                "ready": ready,          # False while still copying / not yet stable
                "sha256": self._fp.get(path, size, mt) if ready and mt is not None else None,
            })
        sig = tuple((f["day"], f["filename"], f["size"], f["date"], f["ready"]) for f in listing)
        with self._lock:
            if gen is not None and gen != self._gen:
                return False                        # an old folder's poll: dropped
            self._files_cache = listing
            self._mtimes = mtimes
            changed = not self._scanned or sig != self._listing_sig
            self._scanned = True
            self._listing_sig = sig
        self._fp.want(hash_these)
        return changed
