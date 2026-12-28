"""
sq_core.py — Transport-agnostic command core for SlideQueue.

Every operator action — from the local tkinter UI, the web remote, or OSC — flows
through ONE CommandCore instance, so the safety gates, the state machine, the
activity log, and the live-state broadcast are defined in exactly one place.

Model (single output, no VDD — see playlist.DeckState)
------------------------------------------------------
  * The queue is an ordered Playlist. At most ONE item is LIVE at a time.
  * "Arm {index}" opens that item and makes it LIVE (single-stage go-live).
  * IDLE --arm--> LOADING --(player open_done)--> LIVE ; disarm/next --> IDLE.

Threading contract
------------------
  * All command methods (arm/disarm/next/add/remove/reorder/slide/…) MUTATE state
    and MUST run on the UI (main) thread. The local UI calls them directly.
  * Foreign threads (HTTP handlers, OSC) never call them directly — they use
    `core.call(fn)`, which marshals fn onto the main thread via the injected
    `schedule` and blocks for the result.
  * Events are published on the main thread; SSE subscribers receive them through
    their own thread-safe queue, so fan-out never touches Playlist off-thread.
"""
from __future__ import annotations

import os
import sys
import threading
import time
import unicodedata
from typing import Callable, Optional

import web_decks
from file_types import KEY_NEEDS_MAC, is_playable, item_type_for
from machine_id import platform_name
from version import BUILD
from playlist import DeckState, Playlist, PlaylistItem, name_order


def _now_ms() -> int:
    return int(time.time() * 1000)


CANT_SHOW = "SlideQueue can't show this kind of file: {name}"


def _fold_name(name: str) -> str:
    """A file name as compared for arm-by-filename: NFC + case-folded, so a name sent decomposed
    (macOS, NFD) or in another case is the same file as the one on disk."""
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", name or "").casefold())


class CommandCore:
    def __init__(
        self,
        playlist: Playlist,
        schedule: Callable[[Callable[[], None]], None],
        *,
        open_item: Callable[[PlaylistItem], None],
        close_current: Callable[[], None],
        slide: Callable[[str, int], None],
        live_type: Callable[[], Optional[str]] = lambda: None,
        live_slide: Callable[[], tuple] = lambda: (0, 0),
        folder_provider: Callable[[], list] = lambda: [],
        ui_log: Optional[Callable[[dict], None]] = None,
        ui_state: Optional[Callable[[dict], None]] = None,
        identity: Callable[[], dict] = lambda: {"id": "", "name": ""},
        machines: Optional[Callable[[], dict]] = None,
        ui_slide: Optional[Callable[[dict], None]] = None,
        watch_folder: Callable[[], Optional[str]] = lambda: None,
        room_control: Callable[[], bool] = lambda: False,
        version: str = "",
        holding: Callable[[], Optional[dict]] = lambda: None,
        display: Callable[[], Optional[dict]] = lambda: None,
        folder_ok: Callable[[], bool] = lambda: True,
        imports: Callable[[], list] = lambda: [],
        folder_scanned: Callable[[], bool] = lambda: True,
        room: Callable[[], dict] = lambda: {"key": "", "name": ""},
        days: Callable[[], Optional[dict]] = lambda: None,
        tree: Callable[[], dict] = lambda: {},
        day_of: Callable[[str], Optional[str]] = lambda path: None,
        view_dir: Callable[[], Optional[str]] = lambda: None,
        views=None,
        save_view: Optional[Callable[[str], None]] = None,
        notes_open: Callable[[], bool] = lambda: False,
        platform: str = sys.platform,
        pptx_in_keynote: Callable[[], bool] = lambda: False,
        alone: Callable[[], bool] = lambda: False,
    ) -> None:
        self._notes_open = notes_open    # → player.notes_open(): Google's notes window is open for the deck on air
        # Each deck keeps its Presenter View (1.11.0, see deck_views.py). Both are None where there is no
        # PowerPoint to drive: then no deck gets a view and Save view is refused.
        self._views = views              # deck_views.Store: the saved views, by presentation name
        self._save_view = save_view      # → player.save_view(name): count and save the view of the deck on air
        # Day folders (1.10.0, see watch_folder.py). days() is None until a show is named.
        self._days = days                # → {"show", "day", "list", "dirs", "loose"} or None
        self._tree = tree                # → {day: [files]}, every day of the show ("" = loose files)
        self._day_of = day_of            # → the day a file path belongs to ("" loose, None elsewhere)
        self._view_dir = view_dir        # → the folder of the day on screen
        self._folder_scanned = folder_scanned  # False until the watch folder has been read (after a change)
        self._imports = imports          # copies into the room folder from this PC's drives (M2)
        self._folder_ok = folder_ok      # False while the watch folder can't be reached (a pulled stick)
        self._pl = playlist
        self._schedule = schedule
        self._holding = holding          # the background between talks: {name, sha256, size} or None
        self._display = display          # outputs and presenter view (main.py display_state)
        self._open_item = open_item
        self._close_current = close_current
        self._slide = slide
        self._live_type = live_type
        self._live_slide = live_slide
        self._folder_provider = folder_provider
        self._ui_log = ui_log
        self._ui_state = ui_state
        self._identity = identity            # → {"id", "name"} of this SlideQueue
        self._machines = machines            # → fleet snapshot (other SlideQueues), or None
        self._ui_slide = ui_slide            # window: the live slide moved ({"current","count"})
        self._watch_folder = watch_folder    # → the watch folder path, or None (none chosen)
        self._room_control = room_control    # → Room Control mode is on (OnQue Room Control drives this PC)
        self._room = room                    # → {"key", "name"}: the room Room Control put this PC in ("" = none)
        self._version = version or ""        # this SlideQueue's version, reported in /status
        self._platform = platform            # decides which decks play here (.key: Mac only)
        self._pptx_in_keynote = pptx_in_keynote  # Mac: Settings plays PowerPoint files with Keynote
        self._alone = alone                  # → this SlideQueue works alone (1.16.0): see fleet.ALONE_NOT_SENT

        # id of the item that is LIVE or LOADING (None if the output is idle)
        self._active_id: Optional[int] = None

        # event fan-out — subscribers are (usually) SSE client queues
        self._subscribers: list = []
        self._sub_lock = threading.Lock()

    # ==================================================================
    # Thread marshalling — transports call this to reach the main thread
    # ==================================================================

    def call(self, fn: Callable[[], object], timeout: float = 8.0) -> dict:
        """Run *fn* on the main thread and return its result dict.

        Wraps any exception / timeout into a uniform error result so a transport
        can serialise it straight to JSON.
        """
        box: dict = {}
        done = threading.Event()
        gate = threading.Lock()
        flags = {"started": False, "dropped": False}

        def _run():
            with gate:                                     # now or never: a late command is dropped
                if flags["dropped"]:
                    return
                flags["started"] = True
            try:
                box["value"] = fn()
            except Exception as exc:                       # noqa: BLE001
                box["error"] = f"{type(exc).__name__}: {exc}"
            finally:
                done.set()

        self._schedule(_run)
        if not done.wait(timeout):
            with gate:
                if not flags["started"]:
                    flags["dropped"] = True                # the UI thread will skip it
                    return {"ok": False, "error": "timeout waiting for UI thread"}
            done.wait(timeout)                             # already running: report what it did
            if not done.is_set():
                return {"ok": False, "error": "timeout waiting for UI thread"}
        if "error" in box:
            return {"ok": False, "error": box["error"]}
        val = box.get("value")
        return val if isinstance(val, dict) else {"ok": True, "value": val}

    # ==================================================================
    # Event subscription + publishing
    # ==================================================================

    def subscribe(self) -> "queue_like":
        """Register a listener; returns a queue.Queue of events. Thread-safe.

        Priming is scheduled onto the main thread so the snapshot (which reads the
        Playlist) is never built on the caller's HTTP thread.
        """
        import queue as _q
        q: _q.Queue = _q.Queue(maxsize=256)
        with self._sub_lock:
            self._subscribers.append(q)
        self._schedule(lambda: self._prime(q))
        return q

    def _prime(self, q) -> None:
        try:
            q.put_nowait({"type": "state", **self._status_dict()})
            if self._machines is not None:
                q.put_nowait({"type": "machines", **self._machines()})
        except Exception:
            pass

    def publish_machines(self, snapshot: dict) -> None:
        """The other SlideQueues changed (found, lost, slide moved) — tell every remote."""
        self._publish({"type": "machines", **snapshot})

    def unsubscribe(self, q) -> None:
        with self._sub_lock:
            if q in self._subscribers:
                self._subscribers.remove(q)

    def subscriber_count(self) -> int:
        with self._sub_lock:
            return len(self._subscribers)

    def _publish(self, event: dict) -> None:
        """Fan *event* out to every subscriber. Safe to call from the main thread."""
        with self._sub_lock:
            subs = list(self._subscribers)
        for q in subs:
            try:
                q.put_nowait(event)
            except Exception:
                # A full/broken queue means a dead client; drop it.
                self.unsubscribe(q)

    def _publish_state(self) -> None:
        snap = self._status_dict()
        self._publish({"type": "state", **snap})
        if self._ui_state is not None:
            try:
                self._ui_state(snap)      # always called on the main thread
            except Exception:
                pass

    def log(self, source: str, message: str, level: str = "info") -> None:
        """Record an operator-visible action. `source` is local/remote/osc/folder."""
        event = {"type": "log", "source": source, "message": message,
                 "level": level, "ts": _now_ms()}
        if self._ui_log is not None:
            try:
                self._ui_log(event)
            except Exception:
                pass
        self._publish(event)

    # ==================================================================
    # State helpers
    # ==================================================================

    def _active_index(self) -> int:
        if self._active_id is None:
            return -1
        return self._pl.index_of_id(self._active_id)

    def _active_item(self) -> Optional[PlaylistItem]:
        if self._active_id is None:
            return None
        idx = self._pl.index_of_id(self._active_id)
        return self._pl.get(idx) if idx >= 0 else None

    def _item_of_path(self, path) -> Optional[PlaylistItem]:
        """The queued deck with this file path or address, if exactly one names it."""
        if not path:
            return None
        def same(a: str) -> str:
            return a if a.startswith(("http://", "https://")) else os.path.normcase(os.path.normpath(a))
        want = same(str(path))
        hits = [it for it in self._pl.items if same(str(it.path_or_url)) == want]
        return hits[0] if len(hits) == 1 else None

    def _is_busy(self) -> bool:
        it = self._active_item()
        return it is not None and it.state == DeckState.LOADING

    def _set_state(self, item: Optional[PlaylistItem], state: str) -> None:
        if item is not None:
            item.state = state

    def _idle_active(self) -> None:
        """Return the current live/loading item (if any) to IDLE."""
        it = self._active_item()
        if it is not None:
            it.state = DeckState.IDLE
        self._active_id = None

    def _folder_listing(self) -> list:
        """Watcher's raw file list annotated with `already_queued` from the live queue.

        Only ever called on the main thread, so reading the Playlist here is safe.
        """
        queued = set()
        for it in self._pl.items:
            if not it.is_url:
                queued.add(os.path.normcase(os.path.abspath(it.path_or_url)))
        out = []
        for f in self._folder_provider():
            g = dict(f)
            p = g.get("path", "")
            g["already_queued"] = bool(p) and os.path.normcase(os.path.abspath(p)) in queued
            out.append(g)
        return out

    def _days_info(self) -> Optional[dict]:
        try:
            return self._days()
        except Exception:                                   # noqa: BLE001
            return None

    def _queue_snapshot(self, days: Optional[dict]) -> list:
        """The queue; with day folders each deck also says which day it is from ("" = loose in the watch
        folder, None = a file from elsewhere or a link), so the deck on air keeps its day when another
        day is on screen."""
        self._refresh_views()
        out = self._pl.snapshot()
        if days is not None:
            for q in out:
                q["day"] = None if q["is_url"] else self._day_of(q["path_or_url"])
        return out

    def _status_dict(self) -> dict:
        cur, count = self._live_slide()
        active_idx = self._active_index()
        active_item = self._active_item()
        days = self._days_info()
        return {
            "queue": self._queue_snapshot(days),
            "days": days,
            **({"tree": self._tree()} if days is not None else {}),
            "active_index": active_idx,
            "active_id": self._active_id,
            "live_type": (self._live_type() or None) if active_item else None,
            "live_state": active_item.state if active_item else DeckState.IDLE,
            "busy": self._is_busy(),
            "slide": {"current": cur, "count": count},
            "folder": self._folder_listing(),
            "machine": dict(self._identity()),
            "watch_folder": self._watch_folder() or None,
            "folder_ok": bool(self._folder_ok()),
            "folder_scanned": bool(self._folder_scanned()),
            "imports": self._imports_info(),
            "room_control": bool(self._room_control()),
            "alone": bool(self._alone()),
            "room": dict(self._room() or {"key": "", "name": ""}),
            "version": self._version,
            "build": BUILD,                      # which build of that version (version.py says why)
            "holding": self._holding_info(),
            "display": self._display_info(),
            "can_save_view": not self._save_view_refusal(),
            "platform": platform_name(self._platform),
            "ts": _now_ms(),
        }

    # ── each deck keeps its Presenter View (1.11.0) ──────────────────────────────────────────────────
    def _presenter_view_on(self) -> bool:
        """Display Setup's Presenter View tick. Unknown (no display provider) counts as on: the player, which
        holds the setting, has the last word."""
        return bool((self._display_info() or {}).get("presenter_view", True))

    def _file_names(self) -> list:
        return [it.display_name for it in self._pl.items if not it.is_url]

    @staticmethod
    def _view_name(item: Optional[PlaylistItem]) -> Optional[str]:
        """What the item's saved view is filed under, None when it can have none. A file by its name (a
        PowerPoint deck; a link file: 1.12.0, Google Slides; a PDF: 1.13.0; a Keynote deck: 1.16.0); a
        pasted address by the Google deck's id."""
        if item is None:
            return None
        if item.is_url:
            deck = web_decks.deck_id(item.path_or_url)
            return f"google-slides-{deck}" if deck else None
        return item.display_name if item.item_type in ("pptx", "link", "pdf", "key") else None

    def live_view_name(self) -> Optional[str]:
        """The name the deck on air (or loading) files its view under, None with none. Main thread."""
        return self._view_name(self._active_item())

    def view_names_here(self) -> set:
        """Every name a saved view can belong to on this machine now: the queue, the watch folder and, with
        day folders, every day of the show. Main thread."""
        present = set(self._file_names())
        present.update(self._view_name(it) or "" for it in self._pl.items if it.is_url)
        present.update(f.get("filename", "") for f in self._folder_provider())
        if self._days_info() is not None:
            for listing in self._tree().values():
                present.update(f.get("filename", "") for f in listing)
        present.discard("")
        return present

    def _mark_views(self) -> None:
        for it in self._pl.items:
            name = self._view_name(it)
            it.view_saved = name is not None and self._views.get(name) is not None

    def _refresh_views(self) -> None:
        """Before every snapshot: mark the decks that have a saved view, and apply the three-day rule. With a
        watch folder the rule only runs while the folder is read and reachable, so a pulled stick or a slow
        first scan never starts the countdown for every presentation at once. With no watch folder chosen
        there is only the queue to go by, and the rule runs on that."""
        views = self._views
        if views is None:
            return
        self._mark_views()
        try:
            if not len(views):
                return                                    # nothing saved: nothing to count down
            if self._watch_folder() and not (self._folder_ok() and self._folder_scanned()):
                return                                    # a watch folder not read yet, or out of reach
            if views.sweep(self.view_names_here()):
                self._mark_views()
        except Exception as exc:                            # noqa: BLE001
            print(f"[core] saved views not swept: {exc}")

    def view_for(self, item: PlaylistItem) -> Optional[dict]:
        """The Presenter View *item* goes on air with, {"split", "notes", "text"}, or None to leave Presenter
        View alone. None unless it is a PowerPoint file, Presenter View is on, and at least one deck in the
        queue has a saved view: a queue with none behaves exactly as before 1.11.0. Then a saved deck gets its
        view and every other deck PowerPoint's default, so no speaker inherits the previous one's. Main thread."""
        views = self._views
        if views is None or item is None or not self._presenter_view_on():
            return None
        if item.is_url or item.item_type == "link":
            # 1.12.0, Google Slides: {"zoom", "split"} when this deck has a saved view, else None (Google
            # starts every show at its default, so a deck with nothing saved needs nothing).
            name = self._view_name(item)
            return views.web_view(name) if name else None
        if item.item_type == "pdf":
            # 1.13.0, a PDF: SlideQueue's own presenter screen, {"split", "notes", "text"} when saved, else
            # None (the screen then opens at its defaults).
            return views.pdf_view(item.display_name)
        if item.item_type == "key" or (item.item_type == "pptx" and self._platform == "darwin"
                                       and self._pptx_in_keynote()):
            # 1.16.0, Keynote: {"sets", "active"}, Keynote's presenter display layout, when this deck has
            # one saved, else None. The layout is Keynote's for every deck together: the player writes a
            # saved one before the show and gives Keynote its own back when the deck comes off air, so a
            # deck with nothing saved needs nothing.
            return views.key_view(item.display_name) if self._platform == "darwin" else None
        if item.item_type != "pptx":
            return None
        if self._platform == "darwin":
            # 1.16.0, PowerPoint for Mac: {"split", "notes", "zoom"} for a deck saved on a Mac. Once one deck
            # in the queue has one, every other gets {} (PowerPoint keeps the last show's view for the next:
            # the player puts back the one it found). A view saved on a PC is a pair of registry values and
            # a text level: not used here, as a Mac's is not used on a PC.
            if not views.any_mac(self._file_names()):
                return None
            return views.mac_view(item.display_name) or {}
        if not views.any_saved(self._file_names()):
            return None
        return views.view_for(item.display_name)

    def _save_view_refusal(self) -> str:
        """Why the view of the deck on air cannot be saved now ("" = it can)."""
        item = self._active_item()
        if (self._views is None or self._save_view is None or item is None or item.state != DeckState.LIVE
                or self._view_name(item) is None):
            return "no deck with a presenter screen is on air"
        if not self._presenter_view_on():
            return "Presenter View is off"
        if item.item_type == "pdf":
            # SlideQueue's own presenter screen: it fills the presenter screen only when there is one
            return "" if self._notes_open() else ("The presenter screen is not open for this deck "
                                                  "(it needs a second screen)")
        if item.item_type == "key":              # Keynote's presenter display: the player says if there is none
            return ""
        if item.item_type != "pptx" and not self._notes_open():      # a web deck: only Google's has the window
            return "The speaker notes window is not open for this deck"
        return ""

    def save_view(self, source: str = "local") -> dict:
        """Save the Presenter View of the PowerPoint deck on air under its name. The count runs on the player's
        worker; the result arrives as a "view_saved" player event (see _apply_player_event). Main thread."""
        why = self._save_view_refusal()
        if why:
            return {"ok": False, "error": why}
        item = self._active_item()
        self.log(source, f"saving view: {item.name}…")
        self._save_view(self._view_name(item))
        return {"ok": True, "name": item.display_name}

    def _display_info(self) -> Optional[dict]:
        try:
            return self._display()
        except Exception:                                   # noqa: BLE001
            return None

    def _holding_info(self) -> Optional[dict]:
        try:
            return self._holding()
        except Exception:                                   # noqa: BLE001
            return None

    # Read-only snapshots (transports wrap these in core.call)
    def status(self) -> dict:
        return {"ok": True, **self._status_dict()}

    def queue(self) -> dict:
        return {"ok": True, "queue": self._queue_snapshot(self._days_info()),
                "active_index": self._active_index(), "active_id": self._active_id}

    def folder(self) -> dict:
        return {"ok": True, "folder": self._folder_listing(), "folder_ok": bool(self._folder_ok()),
                "folder_scanned": bool(self._folder_scanned()), "imports": self._imports_info()}

    def _imports_info(self) -> list:
        try:
            return list(self._imports() or [])
        except Exception:                                   # noqa: BLE001
            return []

    def is_queued(self, path: str) -> bool:
        return self._pl.find_by_path(path) is not None

    def order_queue(self, filenames, source: str = "remote") -> dict:
        """OnQue Room Control: the queue in rundown order. Decks named in *filenames* first, in that
        order (NFC + case-folded), the rest after in name order. The deck on screen stays live and
        current, so this PC's own Next goes on from it in the new order. Main thread."""
        if not isinstance(filenames, list):
            return {"ok": False, "error": "filenames must be a list"}
        items = self._pl.items
        rank = {}
        for i, name in enumerate(filenames):
            if isinstance(name, str):
                rank.setdefault(_fold_name(name), i)
        first = [it for it in items if not it.is_url and _fold_name(it.display_name) in rank]
        first.sort(key=lambda it: rank[_fold_name(it.display_name)])
        rest = [it for it in items if it not in first]
        rest.sort(key=lambda it: name_order(it.display_name))
        new = first + rest
        if [it.id for it in new] == [it.id for it in items]:
            return {"ok": True, "changed": False}
        self._pl.set_order(new)
        self.log(source, "queue put in rundown order")
        self._publish_state()
        return {"ok": True, "changed": True}

    def rename_path(self, old: str, new: str, source: str = "remote") -> dict:
        """A room file was renamed: its queued deck keeps its place under the new name. Main thread."""
        target = os.path.normcase(os.path.abspath(old))
        for item in self._pl.items:
            if not item.is_url and os.path.normcase(os.path.abspath(item.path_or_url)) == target:
                item.path_or_url = new
                item.display_name = os.path.basename(new)
        if self._views is not None:                      # 1.11.0: the saved Presenter View goes with the name
            self._views.rename(os.path.basename(old), os.path.basename(new))
        self.log(source, f"renamed {os.path.basename(old)} → {os.path.basename(new)}")
        self._publish_state()
        return {"ok": True}

    def is_on_screen(self, path: str) -> bool:
        """Is *path* the deck LIVE or LOADING now? Main thread."""
        item = self._active_item()
        if item is None or item.is_url:
            return False
        return os.path.normcase(os.path.abspath(item.path_or_url)) == os.path.normcase(os.path.abspath(path))

    def on_air(self) -> bool:
        """Is a deck LIVE or LOADING now? Main thread."""
        return self._active_item() is not None

    def remove_path(self, path: str, source: str = "remote", publish: bool = True) -> dict:
        """A room file was deleted: its queued decks (never the one on screen) leave the queue."""
        target = os.path.normcase(os.path.abspath(path))
        removed = 0
        for item in list(self._pl.items):
            if item.is_url or item.state in (DeckState.LIVE, DeckState.LOADING):
                continue
            if os.path.normcase(os.path.abspath(item.path_or_url)) == target:
                self._pl.remove(self._pl.index_of_id(item.id))
                removed += 1
        if removed:
            self.log(source, f"deleted {os.path.basename(path)}")
        if publish:
            self._publish_state()
        return {"ok": True, "removed": removed}

    def set_view(self, folder: str, source: str = "local", label: str = "") -> dict:
        """Another day on screen (day folders): the queue becomes that day's decks. The deck on air stays
        live and stays listed; nothing else about it changes. Main thread."""
        res = self.replace_folder_queue(folder, source=source, note=f"day on screen: {label}" if label else None)
        self.queue_view(publish=True)
        return res

    def queue_view(self, publish: bool = False) -> int:
        """Queue the decks of the day on screen that are not queued yet (the watcher has read them all
        along, so it won't announce them as new). Main thread."""
        added = 0
        for f in self._folder_provider():
            if not f.get("ready") or f.get("type") == "other" or not f.get("path"):
                continue
            if self._pl.find_by_path(f["path"]) is None:
                self._pl.add(f["path"], source="folder")
                added += 1
        if publish:
            self._publish_state()
        return added

    def _drop_strays(self, keep: Optional[PlaylistItem] = None) -> None:
        """Day folders: a deck of another day stays in the queue only while it is on air. Main thread."""
        if self._days_info() is None:
            return
        view = self._view_dir()
        if not view:
            return
        view = os.path.normcase(os.path.abspath(view))
        for item in list(self._pl.items):
            if item is keep or item.is_url or item.source != "folder":
                continue
            if item.state in (DeckState.LIVE, DeckState.LOADING):
                continue
            if os.path.normcase(os.path.dirname(os.path.abspath(item.path_or_url))) != view:
                self._pl.remove(self._pl.index_of_id(item.id))

    def move_path(self, old: str, new: str, source: str = "remote") -> dict:
        """A room file was moved to another day's folder: its queued deck follows it when that day is the
        one on screen, and leaves the queue otherwise. Main thread."""
        target = os.path.normcase(os.path.abspath(old))
        view = self._view_dir()
        in_view = bool(view) and os.path.normcase(os.path.dirname(os.path.abspath(new))) == os.path.normcase(os.path.abspath(view))
        found = False
        for item in list(self._pl.items):
            if item.is_url or os.path.normcase(os.path.abspath(item.path_or_url)) != target:
                continue
            found = True
            if in_view or item.state in (DeckState.LIVE, DeckState.LOADING):
                item.path_or_url = new
                item.display_name = os.path.basename(new)
                item.file_missing = False
            else:
                self._pl.remove(self._pl.index_of_id(item.id))
        from playlist import file_type
        if not found and in_view and file_type(new, self._platform) != "other":
            self._pl.add(new, source="folder")
        self.log(source, f"moved {os.path.basename(old)} to {os.path.basename(os.path.dirname(new))}")
        self._publish_state()
        return {"ok": True}

    def replace_folder_queue(self, folder: str, source: str = "remote", note: Optional[str] = None) -> dict:
        """The PC moved to another room folder (OnQue Room Control: one folder per day): decks queued
        from a folder that aren't in *folder* leave the queue, so the PC's own Next can't reach
        yesterday's decks. The deck on screen (LIVE or LOADING) stays, and the watcher queues the new
        folder's decks after it. Decks added by hand and links stay. Main thread."""
        target = os.path.normcase(os.path.abspath(folder))
        removed = 0
        for item in list(self._pl.items):
            if item.is_url or item.source != "folder":
                continue
            if item.state in (DeckState.LIVE, DeckState.LOADING):
                continue
            if os.path.normcase(os.path.dirname(os.path.abspath(item.path_or_url))) == target:
                continue
            self._pl.remove(self._pl.index_of_id(item.id))
            removed += 1
        self.log(source, note or (f"room folder: {folder}" + (f" ({removed} decks from the old folder left the queue)"
                                                              if removed else "")))
        self._publish_state()
        return {"ok": True, "removed": removed}

    # ==================================================================
    # Commands — main thread only (transports go through .call)
    # ==================================================================

    def arm(self, index: int, source: str = "local") -> dict:
        """Open the item at *index* and make it LIVE. Single-stage go-live."""
        if self._is_busy():
            return {"ok": False, "error": "busy: another deck is still loading"}
        item = self._pl.get(index)
        if item is None:
            return {"ok": False, "error": f"no item at index {index}"}
        if item.item_type == "other":
            return {"ok": False, "error": CANT_SHOW.format(name=item.display_name)}
        # A folder item whose file vanished must never be launched.
        on_disk = os.path.exists if item.item_type == "key" else os.path.isfile   # a .key may be a folder
        if not item.is_url and not on_disk(item.path_or_url):
            item.file_missing = True
            self._publish_state()
            return {"ok": False, "error": f"file missing: {item.display_name}"}
        item.file_missing = False

        # Close whatever is live, then go live with the new item.
        self._idle_active()
        self._close_current()
        self._drop_strays(keep=item)                   # another day's deck that was on air leaves the queue
        index = self._pl.index_of_id(item.id)
        self._pl.set_current(index)
        item.updated_on_disk = False        # arming reloads from disk, clears the offer
        item.open_error = ""                # a new try: the last failure no longer stands
        self._set_state(item, DeckState.LOADING)
        self._active_id = item.id
        self.log(source, f"armed deck {index + 1} — {item.name}")
        self._publish_state()
        # open_item may be sync (pdf/url) or async (pptx worker); LIVE is set when
        # player emits open_done (see on_player_event).
        self._open_item(item)
        return {"ok": True, "index": index, "id": item.id, "state": item.state}

    def arm_file(self, filename: str, source: str = "local", day: Optional[str] = None) -> dict:
        """Make the deck with this file name LIVE (OnQue Room Control addresses decks by name, since
        queue indexes differ from PC to PC).

        Names match NFC + case-folded. The watch folder the PC is on now decides which file a name
        means (with one folder per day, yesterday's deck of the same name may still be queued); a
        file there that is not queued is added first. Only a name not in the folder is looked up in
        the queue (a deck added by hand). The deck already LIVE or LOADING is left alone, so a
        repeated command never reloads it.

        *day* (day folders): the deck of that name in that day's folder ("" = loose in the watch folder),
        whatever day is on screen here. Arm works from any day."""
        want = _fold_name(filename)
        if not want:
            return {"ok": False, "error": "filename required"}
        if day is not None:
            listing = self._tree().get(day) if self._days_info() is not None else None
            if listing is None:
                return {"ok": False, "error": f"no such file: {filename} (no folder for {day or 'loose files'})"}
        else:
            listing = self._folder_provider()
        for f in listing:
            if f.get("path") and _fold_name(f.get("filename", "")) == want:
                if f.get("type") == "other":
                    return {"ok": False, "error": CANT_SHOW.format(name=f.get("filename"))}
                if not f.get("ready"):
                    return {"ok": False, "error": f"not ready: {filename} is still being copied"}
                key = os.path.normcase(os.path.abspath(f["path"]))
                for i, it in enumerate(self._pl.items):
                    if not it.is_url and os.path.normcase(os.path.abspath(it.path_or_url)) == key:
                        if it.state in (DeckState.LIVE, DeckState.LOADING):
                            return {"ok": True, "already": True, "index": i}
                        return self.arm(i, source=source)
                if self._is_busy():
                    return {"ok": False, "error": "busy: another deck is still loading"}
                res = self.add(f["path"], source=source, provenance="folder")
                return self.arm(res["index"], source=source) if res.get("ok") else res
        if day is not None:
            return {"ok": False, "error": f"no such file: {filename}"}
        index = -1
        for i, it in enumerate(self._pl.items):
            if it.is_url or _fold_name(it.display_name) != want:
                continue
            if it.state in (DeckState.LIVE, DeckState.LOADING):
                return {"ok": True, "already": True, "index": i}
            if index < 0:
                index = i
        if index < 0:
            return {"ok": False, "error": f"no such file: {filename}"}
        return self.arm(index, source=source)

    def disarm(self, source: str = "local") -> dict:
        item = self._active_item()
        self._close_current()
        self._idle_active()
        self._drop_strays()
        self.log(source, "disarmed — output cleared" if item else "disarm (nothing live)")
        self._publish_state()
        return {"ok": True}

    def start(self, source: str = "local") -> dict:
        if len(self._pl) == 0:
            return {"ok": False, "error": "playlist is empty"}
        return self.arm(0, source=source)

    def next(self, source: str = "local") -> dict:
        """Advance to the next queue item and go live."""
        if self._is_busy():
            return {"ok": False, "error": "busy: another deck is still loading"}
        cur = self._pl.current_index
        nxt = cur + 1
        if nxt >= len(self._pl):
            self.log(source, "next: end of playlist")
            return {"ok": False, "error": "end of playlist"}
        return self.arm(nxt, source=source)

    def slide_next(self, source: str = "local") -> dict:
        return self._do_slide("next", 0, source)

    def slide_prev(self, source: str = "local") -> dict:
        return self._do_slide("prev", 0, source)

    def slide_goto(self, n: int, source: str = "local") -> dict:
        return self._do_slide("goto", int(n), source)

    def _do_slide(self, action: str, n: int, source: str) -> dict:
        item = self._active_item()
        if item is None or item.state != DeckState.LIVE:
            return {"ok": False, "error": "no live deck to drive"}
        if self._is_busy():
            return {"ok": False, "error": "busy: deck is loading"}
        label = action if action != "goto" else f"goto {n}"
        self.log(source, f"slide {label}")
        self._slide(action, n)
        return {"ok": True, "action": action, "n": n}

    # ── queue editing ────────────────────────────────────────────────
    def add(self, path_or_url: str, source: str = "local",
            provenance: str = "manual") -> dict:
        if not path_or_url:
            return {"ok": False, "error": "empty path"}
        is_url = path_or_url.startswith(("http://", "https://"))
        if not is_url and item_type_for(path_or_url) == "key" and not is_playable("key", self._platform):
            self.log(source, f"refused {os.path.basename(path_or_url.rstrip('/'))}: {KEY_NEEDS_MAC}", level="error")
            return {"ok": False, "error": KEY_NEEDS_MAC}
        item = self._pl.add(path_or_url, source=provenance)    # numbered decks line up by number
        self.log(source, f"added {item.name}")
        self._publish_state()
        return {"ok": True, "id": item.id, "index": self._pl.index_of_id(item.id)}

    def add_folder_file(self, filename: str, source: str = "local") -> dict:
        """Add a file the watch folder is offering, addressed by its basename."""
        for f in self._folder_provider():
            if f.get("filename") == filename:
                if f.get("type") == "other":
                    return {"ok": False, "error": CANT_SHOW.format(name=filename)}
                return self.add(f["path"], source=source, provenance="folder")
        return {"ok": False, "error": f"no such file in watch folder: {filename}"}

    def remove(self, index: int, source: str = "local") -> dict:
        item = self._pl.get(index)
        if item is None:
            return {"ok": False, "error": f"no item at index {index}"}
        if item.state in (DeckState.LIVE, DeckState.LOADING):
            return {"ok": False, "error": "cannot remove the live deck — disarm it first"}
        self._pl.remove(index)
        self.log(source, f"removed {item.name}")
        self._publish_state()
        return {"ok": True}

    def reorder(self, frm: int, to: int, source: str = "local") -> dict:
        n = len(self._pl)
        if not (0 <= frm < n and 0 <= to < n):
            return {"ok": False, "error": "index out of range"}
        item = self._pl.get(frm)
        if item is not None and item.state in (DeckState.LIVE, DeckState.LOADING):
            return {"ok": False, "error": "cannot reorder the live deck"}
        self._pl.move(frm, to)
        self.log(source, f"reordered {frm + 1} → {to + 1}")
        self._publish_state()
        return {"ok": True}

    def reload_item(self, index: int, source: str = "local") -> dict:
        """Accept a watch-folder 'updated on disk' offer: re-arm if live, else clear flag.

        Never touches a deck that is LOADING/LIVE unless the operator explicitly
        chose to reload it (in which case we re-arm from disk)."""
        item = self._pl.get(index)
        if item is None:
            return {"ok": False, "error": f"no item at index {index}"}
        if not item.updated_on_disk:
            return {"ok": False, "error": "nothing to reload"}
        if item.state == DeckState.LOADING:
            return {"ok": False, "error": "busy: deck is loading"}
        if item.state == DeckState.LIVE:
            # operator asked to reload the live deck → re-arm from disk
            return self.arm(index, source=source)
        item.updated_on_disk = False
        self.log(source, f"reloaded {item.name}")
        self._publish_state()
        return {"ok": True}

    # ==================================================================
    # Inbound player events (open completion, slide moves) — any thread
    # ==================================================================

    def on_player_event(self, event: dict) -> None:
        """Marshal player events onto the main thread, then apply them."""
        self._schedule(lambda: self._apply_player_event(event))

    def _apply_player_event(self, event: dict) -> None:
        kind = event.get("type")
        if kind == "open_done":
            item = self._active_item()
            if item is not None and item.state == DeckState.LOADING:
                item.state = DeckState.LIVE
                self._publish_state()
        elif kind == "show_ended":
            # 1.16.0: Esc in PowerPoint, Keynote or the PDF window, or a click past the last slide, ends the
            # show in that program. SlideQueue was not told, kept the deck LIVE and with it kept the
            # background between talks hidden: the Output stayed on the desktop. The deck is cleared as
            # Disarm clears it. Only the deck on air: the word can come late, about a deck closed a moment ago.
            item = self._active_item()
            path = str(event.get("path") or "")
            def same(a: str) -> str:
                return a if a.startswith(("http://", "https://")) else os.path.normcase(os.path.normpath(a))
            if (item is None or item.state != DeckState.LIVE or not path
                    or same(str(item.path_or_url)) != same(path)):
                return
            self._close_current()
            self._idle_active()
            self._drop_strays()
            self.log("system", f"{item.name}: the show ended (Esc, or past the last slide): output cleared")
            self._publish_state()
        elif kind == "open_failed":
            item = self._active_item()
            error = str(event.get("error") or "unknown error")
            if item is not None:
                item.state = DeckState.IDLE
            # 1.14.0: the row keeps a "failed" mark until the next Arm. It goes on the deck the event names:
            # a failure can arrive late, after that deck was disarmed and another one armed.
            failed = self._item_of_path(event.get("path")) or item
            if failed is not None:
                failed.open_error = error
            self._active_id = None
            self.log("system", f"open failed: {error}", level="error")
            self._publish_state()
        elif kind == "view_saved":                       # 1.11.0: the player's answer to save_view
            name, text, error = str(event.get("name") or ""), event.get("text"), str(event.get("error") or "")
            web, pdf, mac, key = event.get("web"), event.get("pdf"), event.get("mac"), event.get("key")
            for it in self._pl.items:                    # a pasted address is filed under the deck's id
                if it.is_url and self._view_name(it) == name:
                    name_shown = it.name
                    break
            else:
                name_shown = name
            if error:
                self.log("system", f"view not saved: {name_shown}: {error}", level="error")
            elif isinstance(web, dict):                  # 1.12.0, Google Slides: both values, read at the press
                if self._views is not None:
                    self._views.put_web(name, int(web["zoom"]), float(web["split"]))
                self.log("system", f"view saved: {name_shown}")
            elif isinstance(pdf, dict):                  # 1.13.0, a PDF: its presenter screen at the press
                if self._views is not None:
                    self._views.put_pdf(name, float(pdf["split"]), pdf.get("notes"), pdf.get("text"))
                self.log("system", f"view saved: {name_shown}")
            elif isinstance(key, dict):                  # 1.16.0, Keynote: its presenter display layout
                if self._views is not None:
                    self._views.put_key(name, key)
                self.log("system", f"view saved: {name_shown}")
            elif isinstance(mac, dict):                  # 1.16.0, PowerPoint for Mac: read at the press
                if self._views is not None:
                    self._views.put_mac(name, float(mac["split"]), float(mac["notes"]), mac.get("zoom"))
                self.log("system", f"view saved: {name_shown}")
            elif text is None:
                self.log("system", f"view saved: {name} (panes only, kept when the deck comes off air)")
            else:
                if self._views is not None:
                    self._views.put_text(name, int(text))
                self.log("system", f"view saved: {name} (panes kept when the deck comes off air)")
            self._publish_state()
        elif kind == "slide":
            slide = {"current": int(event.get("current", 0)), "count": int(event.get("count", 0))}
            self._publish({"type": "slide", "slide": slide})
            if self._ui_slide is not None:
                try:
                    self._ui_slide(slide)
                except Exception:
                    pass
        elif kind == "notice":                     # the player has something the operator should know
            self.log("player", str(event.get("message", "")), level="warn")

    # ==================================================================
    # Watch-folder callbacks (already marshalled onto the main thread)
    # ==================================================================

    def folder_flag_updated(self, path: str) -> None:
        """A queued file was overwritten on disk → offer reload (never auto-swap)."""
        it = self._pl.find_by_path(path)
        if it is not None and not it.updated_on_disk:
            it.updated_on_disk = True
            self.log("folder", f"updated on disk: {it.name} (click to reload)")
            self._publish_state()

    def folder_flag_missing(self, path: str, missing: bool = True) -> None:
        it = self._pl.find_by_path(path)
        if it is not None and it.file_missing != missing:
            it.file_missing = missing
            self._publish_state()

    def publish_state(self) -> None:
        """Something outside the queue changed (e.g. this PC's identity): refresh remotes. Main thread."""
        self._publish_state()

    def notify_folder_changed(self) -> None:
        """The folder listing changed (new/removed file) — refresh remotes."""
        self._publish_state()


# a tiny structural type name for readability in annotations
queue_like = object
