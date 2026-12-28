"""
room_files.py — the room's deck files, managed from OnQue Room Control (M2).

The HTTP side lives in remote_server.py (_handle_room_files); this module does the work. Every file
endpoint needs the Room Control token itself (see remote_server: Companion's older access doesn't
open them). Browsing covers this PC's drives; download, delete and rename only the room folder.

Day folders (1.10.0, see day_folders.py): "the room folder" is the folder of the day on screen. Rename,
download and copy-in also take a "dir" (a day's folder by its full path), so Room Control reaches a day
this PC is not showing; move takes a deck from one day's folder to another; clean deletes a day's files.
"""
from __future__ import annotations

import itertools
import uuid
import os
import threading
import time
import unicodedata
from typing import Optional

import drives

IN_USE = "in use: clear the screen first"
MAX_DECK = 20 * 1024 * 1024 * 1024               # any file (1.9.0: a video too), not only a deck
KEEP_FINISHED_S = 600                 # a finished copy-in stays listed this long
CHUNK = 1 << 20
REPLACE_WAIT_S = 4.0                             # a file open for a moment (its fingerprint being taken)
SOURCE_GONE = "the source can't be read (USB removed?)"


def fold(name: str) -> str:
    """A file name as compared everywhere in Room Control: NFC + case-folded (a Mac's NFD name, or
    another case, is the same file)."""
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", name or "").casefold())


def find_in_folder(folder: Optional[str], name) -> Optional[str]:
    """The file in *folder* (not below it) whose name folds to *name*'s, as it is spelled on disk;
    None for anything else: a path, '..', another folder, a missing file, a temp or system file."""
    name = drives.plain_name(name)
    if not folder or name is None or drives.kept_out(name):
        return None
    want = fold(name)
    try:
        with os.scandir(folder) as it:
            for entry in it:
                if fold(entry.name) == want and entry.is_file():
                    return os.path.join(folder, entry.name)
    except OSError:
        return None
    return None


class RoomFiles:
    def __init__(self, core, watcher, schedule, *, save_folder=None, opener=open,
                 rename=os.replace) -> None:
        self._rename = rename                                    # tests inject Windows refusing
        self._core = core
        self._watcher = watcher
        self._schedule = schedule
        self._save_folder = save_folder or (lambda path: None)   # persists the watch folder
        self._open = opener                                      # tests inject a failing reader
        self._lock = threading.Lock()
        self._imports: list = []                                 # copy-ins, newest last
        self._ids = itertools.count(1)
        self._run_tag = uuid.uuid4().hex[:8]      # in every copy's id: a restarted PC's ids never repeat an old one
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    # ------------------------------------------------------------------
    # F1: drives, browse, new folder
    # ------------------------------------------------------------------
    def drives(self) -> tuple:
        return 200, {"ok": True, "drives": drives.list_drives()}

    def browse(self, path: str) -> tuple:
        return 200, {"ok": True, **drives.browse(path)}

    def create_folder(self, body: dict) -> tuple:
        return drives.create_folder(body.get("parent"), body.get("name"))

    # ------------------------------------------------------------------
    # F2: the room folder
    # ------------------------------------------------------------------
    def set_folder(self, body: dict) -> tuple:
        path = body.get("path")
        if not isinstance(path, str) or not path.strip() or not os.path.isdir(path):
            return 404, {"ok": False, "error": "that folder can't be reached"}
        path = self.switch_folder(path)
        return 200, {"ok": True, "watch_folder": path}

    def switch_folder(self, path: str, on_main: bool = False) -> str:
        """Point this PC at *path*: saved, watched, and the queue follows (see
        CommandCore.replace_folder_queue). *on_main*: called on the main thread (SlideQueue's own
        Settings); otherwise from a request thread."""
        path = os.path.abspath(path)
        self._save_folder(path)
        self._watcher.set_folder(path)
        if on_main:
            self._core.replace_folder_queue(path, source="local")
        else:
            self._core.call(lambda: self._core.replace_folder_queue(path))
        return path

    # ------------------------------------------------------------------
    # F3: download, delete, the deck on screen
    # ------------------------------------------------------------------
    def resolve(self, name, folder: Optional[str] = None) -> Optional[str]:
        """A file in the room folder (the day on screen), or in *folder*, by name (NFC + case-folded), or
        None."""
        return find_in_folder(folder or self._watcher.view_dir, name)

    @staticmethod
    def named_dir(folder) -> Optional[str]:
        """A folder given by its full path ("dir"), or None when it is not one that can be reached."""
        if not isinstance(folder, str) or not folder.strip() or not os.path.isabs(folder):
            return None
        return os.path.abspath(folder) if os.path.isdir(folder) else None

    def inside(self, folder) -> Optional[str]:
        """*folder* if it is the watch folder itself or a day folder of a show inside it
        (<watch folder>/<show>/<day>, the show folder made by this PC), else None. Move and clean act
        only there: never on a folder somewhere else on this PC."""
        root = self._watcher.folder
        if not root or not isinstance(folder, str) or not folder.strip() or not os.path.isabs(folder):
            return None
        folder = os.path.abspath(folder)
        root_n = os.path.normcase(os.path.abspath(root))
        if os.path.normcase(folder) == root_n:
            return folder
        show_dir = os.path.dirname(folder)
        if os.path.normcase(os.path.dirname(show_dir)) != root_n:
            return None
        from day_folders import MARKER
        return folder if os.path.exists(os.path.join(show_dir, MARKER)) else None

    def on_screen(self, path: str) -> bool:
        """Is *path* the deck LIVE or LOADING on this PC? (A main thread that doesn't answer counts
        as yes: refusing is the safe side.)"""
        res = self._core.call(lambda: {"ok": True, "on": self._core.is_on_screen(path)})
        return bool(res.get("on", True)) if res.get("ok") else True

    def delete(self, body: dict) -> tuple:
        path = self.resolve(body.get("filename"))
        if path is None:
            return 404, {"ok": False, "error": "no such file in the room folder"}
        return self._remove(path)

    def delete_in(self, body: dict) -> tuple:
        """A file in another folder (1.8.9: a day's folder filled ahead of time), named by its full path
        in "dir". Never below it."""
        folder = body.get("dir")
        if not isinstance(folder, str) or not folder.strip() or not os.path.isabs(folder):
            return 400, {"ok": False, "error": "dir must be a full folder path"}
        if not os.path.isdir(folder):
            return 404, {"ok": False, "error": "that folder can't be reached"}
        path = find_in_folder(os.path.abspath(folder), body.get("filename"))
        if path is None:
            return 404, {"ok": False, "error": "no such file in that folder"}
        return self._remove(path)

    def _remove(self, path: str) -> tuple:
        if self.on_screen(path):
            return 409, {"ok": False, "error": IN_USE}
        try:
            os.remove(path)
        except PermissionError:
            return 409, {"ok": False, "error": IN_USE}           # Windows: the file is open
        except OSError as exc:
            return 500, {"ok": False, "error": exc.strerror or str(exc)}
        self._watcher.forget(path)                               # a later file of that name is new
        self._core.call(lambda: self._core.remove_path(path))
        return 200, {"ok": True, "filename": os.path.basename(path)}

    # ------------------------------------------------------------------
    # F7: rename
    # ------------------------------------------------------------------
    def rename(self, body: dict) -> tuple:
        to = drives.plain_name(body.get("to"))
        frm = body.get("from")
        if to is None or drives.plain_name(frm) is None:
            return 400, {"ok": False, "error": "plain file names only"}
        if os.path.splitext(to)[1].lower() != os.path.splitext(frm)[1].lower():
            return 400, {"ok": False, "error": "the new name must keep the file's type"}
        where = None
        if "dir" in body:                                        # a day's folder, not the one on screen
            where = self.named_dir(body.get("dir"))
            if where is None:
                return 404, {"ok": False, "error": "that folder can't be reached"}
        path = self.resolve(frm, where)
        if path is None:
            return 404, {"ok": False, "error": "no such file in the room folder"}
        folder = os.path.dirname(path)
        to = unicodedata.normalize("NFC", to)
        taken = find_in_folder(folder, to)
        if taken is not None and os.path.normcase(taken) != os.path.normcase(path):
            return 409, {"ok": False, "error": "exists"}
        if self.on_screen(path):
            return 409, {"ok": False, "error": IN_USE}
        new = os.path.join(folder, to)
        with self._watcher.paused():                             # no poll sees half of it
            try:
                self._rename(path, new)
            except PermissionError:
                return 409, {"ok": False, "error": IN_USE}       # Windows: the file is open
            except OSError as exc:
                return 500, {"ok": False, "error": exc.strerror or str(exc)}
            self._watcher.moved(path, new)
            self._core.call(lambda: self._core.rename_path(path, new))
        return 200, {"ok": True, "from": os.path.basename(path), "to": to}

    # ------------------------------------------------------------------
    # 1.10.0: move a deck to another day's folder; clean a day
    # ------------------------------------------------------------------
    def move(self, body: dict) -> tuple:
        """POST /folder/move {"filename", "from": dir, "to": dir, "as"?}: a file from one day's folder to
        another's (or out of the loose files into a day), optionally under a new name of the same type.
        Both folders are the watch folder or a day folder inside it. Never the deck on screen; a name
        taken in the other folder is "exists"."""
        src_dir, dst_dir = self.inside(body.get("from")), self.inside(body.get("to"))
        if src_dir is None or dst_dir is None:
            return 400, {"ok": False, "error": "from and to must be the room folder or a day folder inside it"}
        if not os.path.isdir(src_dir) or not os.path.isdir(dst_dir):
            return 404, {"ok": False, "error": "that folder can't be reached"}
        path = find_in_folder(src_dir, body.get("filename"))
        if path is None:
            return 404, {"ok": False, "error": "no such file in that folder"}
        name = os.path.basename(path)
        if body.get("as") is not None:
            to = drives.plain_name(body.get("as"))
            if to is None or drives.kept_out(to):
                return 400, {"ok": False, "error": "plain file names only"}
            if os.path.splitext(to)[1].lower() != os.path.splitext(name)[1].lower():
                return 400, {"ok": False, "error": "the new name must keep the file's type"}
            name = unicodedata.normalize("NFC", to)
        new = os.path.join(dst_dir, name)
        if os.path.normcase(new) == os.path.normcase(path) and os.path.basename(path) == name:
            return 200, {"ok": True, "filename": name, "dir": dst_dir, "moved": False}
        taken = find_in_folder(dst_dir, name)
        if taken is not None and os.path.normcase(taken) != os.path.normcase(path):
            return 409, {"ok": False, "error": "exists", "filename": os.path.basename(taken)}
        if self.on_screen(path):
            return 409, {"ok": False, "error": IN_USE}
        with self._watcher.paused():                             # no poll sees half of it
            try:
                self._rename(path, new)
            except PermissionError:
                return 409, {"ok": False, "error": IN_USE}       # Windows: the file is open
            except OSError as exc:
                return 500, {"ok": False, "error": exc.strerror or str(exc)}
            self._watcher.moved(path, new)
            self._core.call(lambda: self._core.move_path(path, new))
        return 200, {"ok": True, "filename": name, "dir": dst_dir, "moved": True}

    def clean(self, body: dict) -> tuple:
        """POST /folder/clean {"dir", "filenames"?, "remove_folder"?}: delete a day's files from disk (all
        of them, or the ones named) to free space. The deck on screen, and a file Windows has open, are
        kept and named with the reason. "remove_folder": an emptied day folder of a show that is not this
        PC's show is removed, and that show's folder with its last day. → {"deleted": [names], "freed":
        bytes, "kept": [{"filename", "error"}], "removed_folder"}."""
        folder = self.inside(body.get("dir"))
        if folder is None:
            return 400, {"ok": False, "error": "dir must be the room folder or a day folder inside it"}
        if not os.path.isdir(folder):
            return 404, {"ok": False, "error": "that folder can't be reached"}
        names = body.get("filenames")
        kept: list = []
        targets: list = []
        if names is None:
            try:
                with os.scandir(folder) as it:
                    targets = [e.path for e in it if e.is_file() and not drives.kept_out(e.name)]
            except OSError as exc:
                return 500, {"ok": False, "error": exc.strerror or str(exc)}
            from playlist import name_order
            targets.sort(key=lambda p: name_order(os.path.basename(p)))
        elif isinstance(names, list) and all(isinstance(n, str) for n in names):
            for n in names:
                path = find_in_folder(folder, n)
                if path is None:
                    kept.append({"filename": n, "error": "no such file"})
                elif path not in targets:
                    targets.append(path)
        else:
            return 400, {"ok": False, "error": "filenames must be a list of file names"}
        deleted: list = []
        gone: list = []
        freed = 0
        for path in targets:
            name = os.path.basename(path)
            if self.on_screen(path):
                kept.append({"filename": name, "error": IN_USE})
                continue
            try:
                size = os.path.getsize(path)
                os.remove(path)
            except PermissionError:
                kept.append({"filename": name, "error": IN_USE})         # Windows: the file is open
                continue
            except OSError as exc:
                kept.append({"filename": name, "error": exc.strerror or str(exc)})
                continue
            self._watcher.forget(path)
            deleted.append(name)
            gone.append(path)
            freed += size
        if gone:
            def leave_queue():
                for p in gone:
                    self._core.remove_path(p, publish=False)
                self._core.publish_state()
                return {"ok": True}
            self._core.call(leave_queue)
        removed = bool(body.get("remove_folder")) and not kept and self._remove_old_day(folder)
        return 200, {"ok": True, "deleted": deleted, "freed": freed, "kept": kept, "removed_folder": removed}

    def _remove_old_day(self, folder: str) -> bool:
        """Remove an emptied day folder of a show that is not this PC's show, and the show folder after
        its last day. The watch folder itself and this show's folders always stay."""
        from day_folders import MARKER
        root = self._watcher.folder
        show_dir = os.path.dirname(folder)
        if not root or os.path.normcase(folder) == os.path.normcase(os.path.abspath(root)):
            return False
        if self._watcher.show and fold(os.path.basename(show_dir)) == fold(self._watcher.show):
            return False
        try:
            for entry in list(os.scandir(folder)):               # only our own leftovers may go with it
                if entry.is_file() and entry.name.startswith(".") and entry.name.endswith((".uploading", ".importing", ".staged")):
                    os.remove(entry.path)
            os.rmdir(folder)
        except OSError:
            return False
        try:
            if [e.name for e in os.scandir(show_dir)] == [MARKER]:
                os.remove(os.path.join(show_dir, MARKER))
                os.rmdir(show_dir)
        except OSError:
            pass
        return True

    # ------------------------------------------------------------------
    # F6: copy in from this PC's drives
    # ------------------------------------------------------------------
    def imports(self) -> list:
        """[{id, filename, bytes, size, state: queued|running|done|failed|staged, error}], for the state.
        staged: a new version of the deck on screen, kept aside (hidden) for OnQue Room Control to pass on
        to the room's other PC; this PC keeps showing its own until the operator chooses."""
        now = time.time()
        with self._lock:
            keep = []
            for e in self._imports:
                if e["state"] in ("queued", "running") or now - e["_ended"] < KEEP_FINISHED_S:
                    keep.append(e)
                elif e.get("_staged"):
                    _remove_quietly(e["_staged"])
            self._imports = keep
            return [{k: v for k, v in e.items() if not k.startswith("_")} for e in self._imports]

    def start_import(self, body: dict) -> tuple:
        folder = self._watcher.view_dir
        if "dir" in body:                                        # into a day's folder, not the one on screen
            folder = self.named_dir(body.get("dir"))
            if folder is None:
                return 404, {"ok": False, "error": "that folder can't be reached"}
        if not folder or not os.path.isdir(folder):
            return 400, {"ok": False, "error": "no room folder to copy into"}
        src = body.get("path")
        if not isinstance(src, str) or not src.strip():
            return 400, {"ok": False, "error": "path required"}
        src = os.path.abspath(src)
        name = os.path.basename(src)
        if drives.kept_out(name):
            return 400, {"ok": False, "error": "that file can't be copied in"}
        if os.path.normcase(os.path.dirname(src)) == os.path.normcase(os.path.abspath(folder)):
            return 400, {"ok": False, "error": "that deck is already in the room folder"}
        try:
            size = os.path.getsize(src)
        except OSError:
            return 404, {"ok": False, "error": "that file can't be reached"}
        if size > MAX_DECK:
            return 400, {"ok": False, "error": "the file is larger than 20 GB"}
        existing = find_in_folder(folder, name)
        if existing is not None:
            # the deck on screen too: asked first like any name already there; the copy is then kept aside
            if not body.get("overwrite"):
                return 409, {"ok": False, "error": "exists", "filename": os.path.basename(existing)}
            name = os.path.basename(existing)
        else:
            name = unicodedata.normalize("NFC", name)
        entry = {"id": f"imp-{self._run_tag}-{next(self._ids)}", "filename": name, "bytes": 0, "size": size,
                 "state": "queued", "error": None,
                 "_src": src, "_dst": os.path.join(folder, name), "_ended": 0.0}
        with self._lock:
            self._imports.append(entry)
        self._publish()
        self._start()
        self._wake.set()
        return 200, {"ok": True, "id": entry["id"], "filename": name}

    def _start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="copy-in", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        while not self._stop.is_set():                           # one copy at a time, in order
            with self._lock:
                job = next((e for e in self._imports if e["state"] == "queued"), None)
                if job is not None:
                    job["state"] = "running"
            if job is None:
                self._wake.wait(1.0)
                self._wake.clear()
                continue
            self._publish()
            self._copy(job)
            self._publish()

    def _copy(self, job: dict) -> None:
        dst = job["_dst"]
        tmp = os.path.join(os.path.dirname(dst), "." + os.path.basename(dst) + ".importing")
        last = 0.0
        try:
            try:
                src = self._open(job["_src"], "rb")
            except OSError:
                raise _SourceGone()
            with src, open(tmp, "wb") as out:
                while not self._stop.is_set():
                    try:
                        chunk = src.read(CHUNK)
                    except OSError:
                        raise _SourceGone()
                    if not chunk:
                        break
                    out.write(chunk)
                    with self._lock:
                        job["bytes"] += len(chunk)
                    if time.time() - last > 0.5:
                        last = time.time()
                        self._publish()
            if self._stop.is_set():
                raise _Failed("stopped")
            if self.on_screen(dst):
                # the deck on screen is never replaced: the new version is kept aside, hidden, for the other PC
                staged = os.path.join(os.path.dirname(dst), "." + os.path.basename(dst) + "." + job["id"] + ".staged")
                os.replace(tmp, staged)
                with self._lock:
                    job["_staged"] = staged
                self._finish(job, "staged", IN_USE)
                return
            self._put_in_place(tmp, dst)                         # appears whole, at once
            self._finish(job, "done", None)
        except _SourceGone:
            self._finish(job, "failed", SOURCE_GONE)
        except _Failed as exc:
            self._finish(job, "failed", str(exc))
        except PermissionError:
            self._finish(job, "failed", IN_USE)
        except OSError as exc:
            self._finish(job, "failed", f"write failed: {exc.strerror or exc}")
        finally:
            try:
                if os.path.exists(tmp):
                    os.remove(tmp)
            except OSError:
                pass

    def _put_in_place(self, tmp: str, dst: str) -> None:
        """os.replace, waiting out a file that is open for a moment: Windows refuses to replace a file while
        SlideQueue itself reads it for its fingerprint (1.16.0). One that stays open is still "in use"."""
        end = time.time() + REPLACE_WAIT_S
        while True:
            try:
                os.replace(tmp, dst)
                return
            except PermissionError:
                if time.time() >= end or self._stop.is_set():
                    raise
                time.sleep(0.2)

    def staged_path(self, iid) -> Optional[str]:
        """The file a copy-in kept aside (see imports), or None."""
        with self._lock:
            e = next((x for x in self._imports if x["id"] == iid and x.get("_staged")), None)
            path = e["_staged"] if e else None
        return path if path and os.path.isfile(path) else None

    def unstage(self, body: dict) -> tuple:
        """Room Control has passed a kept-aside copy on: remove it."""
        iid = body.get("id")
        with self._lock:
            e = next((x for x in self._imports if x["id"] == iid and x.get("_staged")), None)
            path = e.pop("_staged") if e else None
        if path is None:
            return 404, {"ok": False, "error": "nothing kept aside under that id"}
        _remove_quietly(path)
        return 200, {"ok": True}

    def _finish(self, job: dict, state: str, error) -> None:
        with self._lock:
            job["state"], job["error"], job["_ended"] = state, error, time.time()

    def _publish(self) -> None:
        try:
            self._schedule(self._core.publish_state)
        except Exception:                                        # noqa: BLE001
            pass


def _remove_quietly(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass


class _SourceGone(Exception):
    pass


class _Failed(Exception):
    pass
