"""
day_folders.py — one folder per show day inside the watch folder, and the day on screen (1.10.0).

    <watch folder>/                     the parent: chosen once, it no longer switches between days
        loose decks                     "Unsorted": an older setup keeps working until they are moved
        <show>/                         made when OnQue Room Control names the show (POST /days/set)
            2026-12-21/                 one folder per show day, named by its date so they sort in order
            2026-12-22/

The day on screen is one of the show's folders (or Unsorted). Picking another one changes only the queue
on screen: the deck on air stays live and stays listed with its day (see CommandCore.set_view). The
watcher reads every day's folder all along (watch_folder.py), so Room Control can fill and check a day
this PC is not showing. A new show gets its own folder; the old show's folder is left as it is until
someone cleans it (room_files.RoomFiles.clean).

Threads: state() and pick() run on the main thread (the window, or core.call from a request);
set_show() and usage() run on a request thread and reach the queue through core.call.
"""
from __future__ import annotations

import datetime
import os
import shutil
from typing import Callable, Optional

import drives
from playlist import file_type, name_order
from room_files import fold

MARKER = ".onque-show"               # in every show folder this PC made: what Clean may list and remove
MAX_DAYS = 120
ON_AIR = "a deck is on air: this PC keeps its day"


def default_day(days: list, today: str) -> str:
    """Today's folder when the show has one, else the next day's, else the first."""
    days = sorted(days)
    if not days:
        return ""
    if today in days:
        return today
    return next((d for d in days if d > today), days[0])


def folder_name(name) -> Optional[str]:
    """*name* as a folder this PC will make: a plain name that is not hidden."""
    name = drives.plain_name(name)
    if name is None or name.startswith(".") or name.endswith((" ", ".")):
        return None
    return name


def count_files(folder: str) -> tuple:
    """(files, bytes) of what Room Control would list in *folder* (not below it)."""
    files = size = 0
    try:
        with os.scandir(folder) as it:
            for entry in it:
                try:
                    if entry.is_file() and not drives.kept_out(entry.name):
                        files += 1
                        size += entry.stat().st_size
                except OSError:
                    continue
    except OSError:
        pass
    return files, size


class Days:
    def __init__(self, core, watcher, *, saved: Optional[dict] = None,
                 save: Callable[[dict], None] = lambda d: None,
                 today: Optional[Callable[[], str]] = None) -> None:
        self._core = core
        self._watcher = watcher
        self._save = save                                   # persists {"show", "day"}
        self._today = today or (lambda: datetime.date.today().isoformat())
        saved = saved if isinstance(saved, dict) else {}
        show = folder_name(saved.get("show"))
        if show:                                            # before the watch folder is set: read once
            day = saved.get("day")
            watcher.set_show(show, day if isinstance(day, str) and (day == "" or folder_name(day)) else "")

    # ------------------------------------------------------------------
    # main thread
    # ------------------------------------------------------------------
    def state(self) -> Optional[dict]:
        """For the published state: None until a show is named and a watch folder chosen."""
        w = self._watcher
        root = w.folder
        if not w.show or not root:
            return None
        days = w.days()
        loose = sum(1 for f in w.list_tree().get("", []) if f.get("type") != "other")
        return {"show": w.show, "day": w.day, "list": days,
                "dirs": {"": root, **{d: w.dir_of(d) for d in days}}, "loose": loose}

    def tree(self) -> dict:
        return self._watcher.list_tree()

    def pick(self, day, source: str = "local", remote: bool = False) -> dict:
        """Another day on screen ("" = Unsorted). *remote*: asked from outside (Room Control's day
        switch): never while a deck is on air. The operator at this PC can always pick."""
        w = self._watcher
        if not w.show or not w.folder:
            return {"ok": False, "error": "this PC has no day folders", "_status": 404}
        if not isinstance(day, str) or (day != "" and day not in w.days()):
            return {"ok": False, "error": f"no folder for {day}", "_status": 404}
        if day == w.day:
            return {"ok": True, "day": day, "changed": False}
        if remote and self._core.on_air():
            return {"ok": False, "error": ON_AIR, "_status": 409}
        w.set_day(day)
        self._save({"show": w.show, "day": day})
        self._core.set_view(w.view_dir, source=source, label=day or "Unsorted")
        return {"ok": True, "day": day, "changed": True}

    # ------------------------------------------------------------------
    # request threads
    # ------------------------------------------------------------------
    def set_show(self, body: dict) -> tuple:
        """POST /days/set {"show", "days": [...]}: make <watch folder>/<show>/ and a folder per day.
        The same show again: the folders already there are reused and a new day is added. Another
        show: its own folder, and the day on screen moves to it (the old show's folder is untouched)."""
        w = self._watcher
        root = w.folder
        if not root or not os.path.isdir(root):
            return 400, {"ok": False, "error": "no room folder on this PC: choose one first"}
        show = folder_name(body.get("show"))
        days = body.get("days")
        if show is None or not isinstance(days, list) or len(days) > MAX_DAYS:
            return 400, {"ok": False, "error": "show must be a folder name and days a list of folder names"}
        days = [folder_name(d) for d in days]
        if any(d is None for d in days):
            return 400, {"ok": False, "error": "show must be a folder name and days a list of folder names"}
        same = bool(w.show) and fold(show) == fold(w.show)
        show_dir = os.path.join(root, w.show if same else show)
        try:
            os.makedirs(show_dir, exist_ok=True)
            marker = os.path.join(show_dir, MARKER)
            if not os.path.exists(marker):
                with open(marker, "w", encoding="utf-8") as f:
                    f.write("OnQue SlideQueue: one folder per show day. Made for OnQue Room Control.\n")
            for d in days:
                os.makedirs(os.path.join(show_dir, d), exist_ok=True)
        except OSError as exc:
            return 500, {"ok": False, "error": exc.strerror or str(exc)}
        if same:
            w.poke()                                        # a new day shows at once
            return 200, {"ok": True, "show": w.show, "day": w.day, "changed": False}
        first = not w.show
        loose = first and self._has_loose_decks(root)
        day = "" if loose else default_day(days, self._today())
        res = self._core.call(lambda: self._enter(show, day))
        if not res.get("ok"):
            return 500, res
        return 200, res

    def _enter(self, show: str, day: str) -> dict:
        """Main thread: the show (and the day on screen) changes; the queue follows."""
        w = self._watcher
        w.set_show(show, day)
        self._save({"show": show, "day": day})
        self._core.set_view(w.view_dir, source="remote", label=f"{show} / {day or 'Unsorted'}")
        return {"ok": True, "show": show, "day": day, "changed": True}

    @staticmethod
    def _has_loose_decks(root: str) -> bool:
        try:
            with os.scandir(root) as it:
                return any(e.is_file() and not drives.kept_out(e.name) and file_type(e.name) != "other" for e in it)
        except OSError:
            return False

    def usage(self) -> tuple:
        """GET /days/usage: what every show folder in the watch folder holds, day by day, the loose files,
        and the free space on that drive. Old shows are listed too: they stay until they are cleaned."""
        w = self._watcher
        root = w.folder
        if not root or not os.path.isdir(root):
            return 400, {"ok": False, "error": "no room folder on this PC"}
        shows = []
        try:
            entries = sorted((e for e in os.scandir(root) if e.is_dir() and not e.name.startswith(".")),
                             key=lambda e: name_order(e.name))
        except OSError as exc:
            return 500, {"ok": False, "error": exc.strerror or str(exc)}
        for entry in entries:
            if not os.path.exists(os.path.join(entry.path, MARKER)):
                continue                                    # not a show folder of ours: never listed
            days = []
            try:
                names = sorted((d.name for d in os.scandir(entry.path) if d.is_dir() and not d.name.startswith(".")),
                               key=name_order)
            except OSError:
                names = []
            for name in names:
                files, size = count_files(os.path.join(entry.path, name))
                days.append({"day": name, "dir": os.path.join(entry.path, name), "files": files, "bytes": size})
            shows.append({"show": entry.name, "dir": entry.path, "current": bool(w.show) and fold(entry.name) == fold(w.show),
                          "days": days, "files": sum(d["files"] for d in days), "bytes": sum(d["bytes"] for d in days)})
        files, size = count_files(root)
        try:
            disk = shutil.disk_usage(root)
            free, total = disk.free, disk.total
        except OSError:
            free = total = 0
        return 200, {"ok": True, "root": root, "show": w.show, "shows": shows,
                     "loose": {"files": files, "bytes": size}, "free": free, "total": total}
