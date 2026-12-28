"""
playlist.py — Ordered playlist data model.

Tracks a list of PlaylistItems and the currently active index.
All index operations are bounds-checked; callers should not need
to guard against out-of-range accesses.
"""
from __future__ import annotations

import itertools
import os
import re
import sys
from typing import Optional


_CHUNKS = re.compile(r"(\d+)")


def name_order(name: str) -> tuple:
    """Sort key that reads the numbers in a file name as numbers: "2 Keynote" < "10 Closing"."""
    parts = _CHUNKS.split(name.strip().casefold())
    return tuple(int(p) if i % 2 else p for i, p in enumerate(parts))


def deck_number_order(name: str) -> Optional[tuple]:
    """name_order() of a file name that starts with a number ("1 Intro", "02_Talk",
    "10. Closing"), or None for a name that doesn't."""
    name = name.strip()
    return name_order(name) if name[:1].isdigit() else None


# What SlideQueue can put on screen, by file name. "html": a page shown in SlideQueue's browser from the
# file itself. "link": a .url file (what Windows makes when a link is dragged out of a browser): the web
# address in it is shown. A link is then a file like any other: named, copied, deleted, cued by name.
DECK_TYPES = {".pptx": "pptx", ".ppt": "pptx", ".pdf": "pdf", ".html": "html", ".htm": "html", ".url": "link"}
DECK_EXTS = tuple(DECK_TYPES)
KEY_EXT = ".key"                                 # Keynote: a deck on a Mac only

_KEPT_OUT_NAMES = ("desktop.ini", "thumbs.db")
_KEPT_OUT_ENDS = (".uploading", ".importing", ".staged", ".crdownload", ".part", ".partial", ".download", ".tmp")


def file_type(path: str, platform: str = sys.platform) -> str:
    """"pptx", "pdf", "html" or "link" for a deck; "other" for any other file (a video, a picture): it
    can be kept in the room folder, but is never queued or shown. A Keynote deck (a .key file, or in
    Keynote's older format a folder named "….key") is "key" on a Mac and "other" anywhere else."""
    ext = os.path.splitext(path.rstrip("/\\"))[1].lower()
    if ext == KEY_EXT:
        return "key" if platform == "darwin" else "other"
    return DECK_TYPES.get(ext, "other")


def kept_out(name: str) -> bool:
    """File names that are never listed, sent or deleted through the room folder: SlideQueue's own temp
    files, Office's "~$" lock files, dot-files, Windows' own files and half-finished downloads."""
    low = (name or "").lower()
    return (not low or low.startswith((".", "~$")) or low in _KEPT_OUT_NAMES
            or low.endswith(_KEPT_OUT_ENDS))








class DeckState:
    IDLE = "IDLE"
    LOADING = "LOADING"
    LIVE = "LIVE"



_id_counter = itertools.count(1)






class PlaylistItem:
    """Represents a single entry in the queue (PPTX path, PDF path, or URL)."""

    def __init__(self, path_or_url: str, source: str = "manual", platform: str = sys.platform) -> None:
        self.id: int = next(_id_counter)   # stable identity for remote addressing
        self.path_or_url = path_or_url
        self.label: str = ""
        self.is_url = path_or_url.startswith(("http://", "https://"))

        if self.is_url:
            self.display_name = path_or_url
            self.item_type = "url"
        else:
            self.display_name = os.path.basename(path_or_url.rstrip("/\\"))   # a "….key/" package folder too
            self.item_type = file_type(path_or_url, platform)


        self.source = source
        self.state = DeckState.IDLE
        self.updated_on_disk: bool = False  # watch folder saw the file change; offer reload
        self.file_missing: bool = False     # watch folder saw the file disappear
        self.view_saved: bool = False       # 1.11.0: a Presenter View is saved for this name (set by the core)
        self.open_error: str = ""           # 1.14.0: why its last open failed; "" once it is armed again

        # watch folder for "folder"-sourced items (and manual files it recognises).
        self.disk_sig = None

    @property
    def name(self) -> str:
        """The label the operator sees (user override falls back to the file/URL name)."""
        return self.label or self.display_name

    def to_dict(self, index: int = -1) -> dict:
        """JSON-serialisable snapshot for the remote transports."""
        return {
            "id": self.id,
            "index": index,
            "name": self.name,
            "display_name": self.display_name,
            "label": self.label,
            "type": self.item_type,
            "path_or_url": self.path_or_url,
            "is_url": self.is_url,
            "source": self.source,
            "state": self.state,
            "updated_on_disk": self.updated_on_disk,
            "file_missing": self.file_missing,
            "view_saved": self.view_saved,
            "open_error": self.open_error,
        }

    def __repr__(self) -> str:
        return f"PlaylistItem({self.item_type!r}, {self.display_name!r})"






class Playlist:
    """Ordered list of PlaylistItems with a tracked current index."""

    def __init__(self, platform: str = sys.platform) -> None:
        self._platform = platform                   # decides what is a deck here (.key: on a Mac only)
        self._items: list[PlaylistItem] = []
        self._current_index: int = -1





    @property
    def items(self) -> list[PlaylistItem]:
        """Return a shallow copy of the item list."""
        return list(self._items)

    @property
    def current_index(self) -> int:
        return self._current_index

    def __len__(self) -> int:
        return len(self._items)

    def count(self, item_type: str) -> int:
        """How many decks of that type ("pptx", "pdf", ...) the queue holds."""
        return sum(1 for item in self._items if item.item_type == item_type)





    def add(self, path_or_url: str, source: str = "manual") -> PlaylistItem:
        """Add a new item and return it.

        A file whose name starts with a number takes its place by that number among the
        numbered decks, so "1 …", "2 …", "10 …" queue in that order whatever order they
        arrive in (uploads finish in any order; Windows lists "10" before "2"). It never goes
        in front of the current deck, so Next still reaches it. Anything else goes to the end.
        """
        item = PlaylistItem(path_or_url, source=source, platform=self._platform)
        self._items.insert(self._slot_for(item), item)
        return item

    @staticmethod
    def _number_order(item: PlaylistItem) -> Optional[tuple]:
        return None if item.is_url else deck_number_order(item.display_name)

    def _slot_for(self, item: PlaylistItem) -> int:
        """Where add() puts *item*: before the first higher-numbered deck after the current
        one; with none, right after the last lower-numbered deck; else at the end."""
        end = len(self._items)
        key = self._number_order(item)
        if key is None:
            return end
        first = self._current_index + 1        # never at or before the current deck
        for i in range(first, end):
            k = self._number_order(self._items[i])
            if k is not None and k > key:
                return i
        last_lower = -1
        for i, it in enumerate(self._items):
            k = self._number_order(it)
            if k is not None and k <= key:
                last_lower = i
        return end if last_lower < 0 else max(last_lower + 1, first)

    def remove(self, index: int) -> None:
        """Remove the item at *index*, adjusting current_index accordingly."""
        if not (0 <= index < len(self._items)):
            return
        self._items.pop(index)

        if self._current_index < 0:
            return

        if index < self._current_index:

            self._current_index -= 1
        elif index == self._current_index:

            self._current_index = min(self._current_index, len(self._items) - 1)


    def move(self, from_index: int, to_index: int) -> None:
        """Move the item at *from_index* to *to_index*, shifting neighbours."""
        n = len(self._items)
        if not (0 <= from_index < n and 0 <= to_index < n):
            return
        if from_index == to_index:
            return

        item = self._items.pop(from_index)
        self._items.insert(to_index, item)

        if self._current_index < 0:
            return

        ci = self._current_index
        if ci == from_index:

            self._current_index = to_index
        elif from_index < ci <= to_index:

            self._current_index -= 1
        elif to_index <= ci < from_index:

            self._current_index += 1





    def set_order(self, items: list) -> None:
        """Replace the order with *items* (the same items, rearranged); the current item stays
        current wherever it lands."""
        cur = self.current()
        self._items = list(items)
        self._current_index = self._items.index(cur) if cur in self._items else -1

    def current(self) -> Optional[PlaylistItem]:
        """Return the currently active item, or None."""
        if 0 <= self._current_index < len(self._items):
            return self._items[self._current_index]
        return None

    def set_current(self, index: int) -> None:
        """Set the active index directly (used to start from first item)."""
        if 0 <= index < len(self._items):
            self._current_index = index

    def advance(self) -> Optional[PlaylistItem]:
        """Move to the next item and return it, or return None at end."""
        next_index = self._current_index + 1
        if next_index < len(self._items):
            self._current_index = next_index
            return self._items[self._current_index]
        return None


    # Lookup helpers (used by the remote transports for stable addressing)


    def index_of_id(self, item_id: int) -> int:
        """Return the current index of the item with *item_id*, or -1."""
        for i, it in enumerate(self._items):
            if it.id == item_id:
                return i
        return -1

    def get(self, index: int) -> Optional[PlaylistItem]:
        """Bounds-checked accessor for the item at *index* (None if out of range)."""
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def find_by_path(self, path: str) -> Optional[PlaylistItem]:
        """Return the first item whose file path matches *path* (case-insensitive)."""
        target = os.path.normcase(os.path.abspath(path))
        for it in self._items:
            if it.is_url:
                continue
            if os.path.normcase(os.path.abspath(it.path_or_url)) == target:
                return it
        return None

    def snapshot(self) -> list[dict]:
        """Ordered JSON-serialisable view of the queue for the remote."""
        return [it.to_dict(i) for i, it in enumerate(self._items)]
