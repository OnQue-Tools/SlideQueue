"""
deck_views.py — the rules of a deck's Presenter View (SlideQueue 1.11.0). Pure: no PowerPoint, no registry, no
mouse; pv_input.py holds every Windows call and player.py ties the two together.

A view is what a speaker set up at rehearsal: PowerPoint's two pane sizes and the notes text size.

  * The pane sizes are the two text fractions PowerPoint keeps in the registry ("split", "notes").
  * The notes text size moves on a fixed ladder of LEVELS sizes with a hard smallest and largest (measured on
    PowerPoint 16, 2026-12-22): a notch past either end does nothing, and PowerPoint tells nobody which size it
    is on. So a size is a level 0..8, reached from an unknown size by going to one end and counting back
    (notches_to), and read by counting the notches to the top (count_level).
  * A view belongs to the presentation's NAME and lives while a presentation of that name is in SlideQueue; a
    removed one is kept KEEP_S longer in case it was removed by mistake (Store.sweep).
"""
from __future__ import annotations

import json
import ntpath
import threading
import time
import unicodedata
from typing import Callable, Iterable, Optional

LEVELS = 9                      # sizes on PowerPoint's notes text ladder
DEFAULT_TEXT = 5                # the size after PowerPoint starts: 5 notches above the smallest
DEFAULT_SPLIT = "0.333333"      # PodiumViewSlideAndSplitArea as PowerPoint ships it
DEFAULT_NOTES = "0.666667"      # PodiumViewPreviewAndNotesArea as PowerPoint ships it
KEEP_S = 3 * 24 * 3600          # how long the view of a removed presentation is kept

# Google Slides (1.12.0). Its notes window has one divider and a text size that grows 15% a press; Google keeps
# neither. A web view is "web_zoom" (presses from Google's default, a whole number) and "web_split" (the notes
# side's share of the window width). Measured on Chrome 159, 2026-12-23: 20 presses down and 6 up, no end seen.
WEB_ZOOM_MIN, WEB_ZOOM_MAX = -20, 12
PPTX_PARTS = ("split", "notes", "text")
# 1.13.0, a PDF's presenter screen (SlideQueue's own): "pdf_split" (the current slide's share of the width),
# "pdf_notes" (the next slide's share of the right column) and "pdf_text" (the notes text size, in points).
PDF_PARTS = ("split", "notes", "text")
PDF_TEXT_MIN, PDF_TEXT_MAX = 8, 96
# 1.16.0, PowerPoint on a Mac. Its Presenter View stores nothing and shows everything through Accessibility
# (PowerPoint 16.118, 2026-12-26): "mac_split" and "mac_notes" are each divider's share of the way it can go
# (0 and 1 are its two ends, so a view fits a screen of another size), "mac_zoom" the notes zoom in per cent as
# PowerPoint names it (100, 133, …). All three are read at the press of Save and set when the show comes up.
MAC_PARTS = ("split", "notes", "zoom")
MAC_ZOOM_MIN, MAC_ZOOM_MAX = 10, 1000
OTHER_PARTS = (("web_zoom", "web_split") + tuple("pdf_" + k for k in PDF_PARTS)
               + tuple("mac_" + k for k in MAC_PARTS) + ("key_view",))

# 1.16.0: a saved view goes to the other machines (the backup). What one computer can use of another's save:
# PowerPoint's Presenter View is measured differently on Windows and on a Mac and Keynote exists on a Mac only,
# so those stay on their own system; a PDF's presenter screen is SlideQueue's own and Google's notes window is
# the same in both, so those go everywhere.
GROUPS = {"pptx": PPTX_PARTS, "web": ("web_zoom", "web_split"), "pdf": tuple("pdf_" + k for k in PDF_PARTS),
          "mac": tuple("mac_" + k for k in MAC_PARTS), "key": ("key_view",)}
USABLE = {"windows": ("pptx", "web", "pdf"), "mac": ("mac", "key", "web", "pdf")}
NAME_MAX = 255                  # a file name is never longer
KEY_VIEW_MAX = 200_000          # characters of a Keynote layout as JSON (one measured: a few thousand)
NOT_READ = "its values could not be read"
OTHER_SYSTEM = "a PowerPoint or Keynote view does not pass between Windows and a Mac"
NEWER_HERE = "a newer save of this deck is kept there"

NO_NOTES = "Show a slide with notes, then save again"
COVERED = "Presenter View is covered by another window. Uncover it, then save again"
MOVING = "Something is moving in Presenter View (a video or an animation). Show another slide, then save again"
UNSEEN = "The notes could not be read off the screen. Show a slide with more notes, then save again"
SIDE = "PowerPoint did not say which side the notes are on. Save again"


def deck_key(path_or_name: str) -> str:
    """What a view is filed under: the file name, NFC and case-folded (as sq_core matches names)."""
    name = ntpath.basename(str(path_or_name or "").replace("/", "\\"))
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", name).casefold())


def default_view() -> dict:
    return {"split": DEFAULT_SPLIT, "notes": DEFAULT_NOTES, "text": DEFAULT_TEXT}


def notches_to(level: int) -> list:
    """The notches (+1 larger, -1 smaller) that reach *level* from an unknown size: LEVELS towards the nearer
    end (one more than can ever be needed), then back."""
    level = max(0, min(LEVELS - 1, int(level)))
    if level >= LEVELS // 2:
        return [1] * LEVELS + [-1] * (LEVELS - 1 - level)
    return [-1] * LEVELS + [1] * level


def count_level(notch: Callable[[int], bool], changed: Callable[[], bool]) -> tuple:
    """Read the notes text level by counting the notches up to the largest size, then go back down.

    notch(d) sends one notch (False: it could not be sent). changed() says whether the picture of the notes
    changed since the last notch: True, False, or None when it cannot tell because the picture will not hold
    still (a video). Returns (level, "") or (None, reason). Counting goes up because speakers enlarge the text:
    the top is usually near, and the notes never shrink to unreadable while it counts.

    A count that is given up takes back the notches it had counted, so the notes are left as they were (when
    the last notch's effect is not known they may be one size off, never more)."""
    n = 0

    def back(k: int) -> None:
        for _ in range(k):
            notch(-1)

    for _ in range(LEVELS - 1):
        if not notch(1):
            back(n)
            return None, COVERED
        seen = changed()
        if seen is None:
            back(n)
            return None, MOVING
        if not seen:
            break
        n += 1
    if n == 0:                                   # already the largest size, or the notes cannot be seen
        if not notch(-1):
            return None, COVERED
        seen = changed()
        if seen is None:
            notch(1)                             # the notch up changed nothing: the top; so this one down did
            return None, MOVING
        if not seen:
            # Nothing seen either way. Not undone: with notes that cannot be seen there is no telling whether
            # this notch down did anything (it did only from the largest size).
            return None, UNSEEN
        notch(1)
        changed()
        return LEVELS - 1, ""
    back(n)
    changed()                                    # leave the comparison picture current
    return LEVELS - 1 - n, ""


def _fraction(value) -> bool:
    if not isinstance(value, str):
        return False
    try:
        return 0.0 < float(value) < 1.0
    except ValueError:
        return False


def _valid_parts(entry: dict) -> dict:
    """What of a stored entry can be used: every part checked, the rest left out."""
    out = {}
    if _fraction(entry.get("split")):
        out["split"] = entry["split"]
    if _fraction(entry.get("notes")):
        out["notes"] = entry["notes"]
    text = entry.get("text")
    if isinstance(text, int) and not isinstance(text, bool) and 0 <= text < LEVELS:
        out["text"] = text
    zoom = entry.get("web_zoom")
    if isinstance(zoom, int) and not isinstance(zoom, bool) and WEB_ZOOM_MIN <= zoom <= WEB_ZOOM_MAX:
        out["web_zoom"] = zoom
    share = entry.get("web_split")
    if isinstance(share, float) and 0.0 < share < 1.0:
        out["web_split"] = share
    for part in ("pdf_split", "pdf_notes"):
        share = entry.get(part)
        if isinstance(share, float) and 0.0 < share < 1.0:
            out[part] = share
    size = entry.get("pdf_text")
    if isinstance(size, int) and not isinstance(size, bool) and PDF_TEXT_MIN <= size <= PDF_TEXT_MAX:
        out["pdf_text"] = size
    for part in ("mac_split", "mac_notes"):
        share = entry.get(part)
        if isinstance(share, float) and 0.0 <= share <= 1.0:
            out[part] = share
    zoom = entry.get("mac_zoom")
    if isinstance(zoom, int) and not isinstance(zoom, bool) and MAC_ZOOM_MIN <= zoom <= MAC_ZOOM_MAX:
        out["mac_zoom"] = zoom
    key = entry.get("key_view")
    if (isinstance(key, dict) and set(key) == {"sets", "active"}
            and (key["sets"] is None or isinstance(key["sets"], list))
            and (key["active"] is None or isinstance(key["active"], str))):
        out["key_view"] = key
    gone = entry.get("gone_since")
    if isinstance(gone, (int, float)) and not isinstance(gone, bool):
        out["gone_since"] = gone
    return out


def _shared_parts(entry) -> dict:
    """The parts of an entry another machine can be given: the view itself, not its countdown."""
    if not isinstance(entry, dict):
        return {}
    parts = _valid_parts(entry)
    parts.pop("gone_since", None)
    return parts


def _number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


class Store:
    """The saved views, kept in config["presenter_views"]: {key: {"split"?, "notes"?, "text"?, "gone_since"?}}.
    Since 1.16.0 an entry also has "at": when it was saved (this computer's clock), to tell the newer of two.

    *data* is edited in place and *save* is called after every change. Any thread may call any method."""

    def __init__(self, data, save: Callable[[], None], now: Callable[[], float] = time.time,
                 on_put: Optional[Callable[[str], None]] = None) -> None:
        self._data = data if isinstance(data, dict) else {}
        self._save = save
        self._now = now
        self._on_put = on_put            # 1.16.0: told the key of every view saved HERE (never one taken)
        self._lock = threading.Lock()

    def _put(self, name: str, change: Callable[[dict], None], news_only: bool = False) -> None:
        """One save made on this computer: change the entry, date it, keep it, tell on_put (outside the lock).
        *news_only*: values that are the same as before are kept without a new date and told to nobody."""
        key = deck_key(name)
        with self._lock:
            entry = self._entry(key)
            before = _shared_parts(entry) if news_only else None
            change(entry)
            news = not news_only or _shared_parts(entry) != before
            if news:
                entry["at"] = self._now()
            self._save()
        if news and self._on_put is not None:
            try:
                self._on_put(key)
            except Exception as exc:                        # noqa: BLE001  the save itself is done
                print(f"[views] a saved view was not passed on: {exc}")

    def shared(self, name: str) -> Optional[dict]:
        """The saved view of *name* as another machine is given it: {"name", "at", "parts"}; None: no view."""
        key = deck_key(name)
        with self._lock:
            entry = self._data.get(key)
            parts = _shared_parts(entry)
            if not parts:
                return None
            at = entry.get("at")
            return {"name": key, "at": float(at) if _number(at) else None, "parts": parts}

    def shared_all(self) -> list:
        with self._lock:
            keys = list(self._data)
        return [e for e in (self.shared(k) for k in keys) if e is not None]

    def take(self, entry, *, fresh: bool, system: str, sender_now=None) -> tuple:
        """A view saved on another machine. Returns (kept, why not). Nothing is told to on_put: a view that
        was taken is never passed on again.

        *fresh*: it comes from a press of Save there, just now: it replaces what is kept here. Not fresh (the
        other machine came online and sends what it has): the newer save wins, and this one stays on a tie or
        when the other has no date. *system*: "windows" or "mac", this computer (USABLE). *sender_now*: the
        other machine's clock as it sent; the date is taken as "that long ago", so two clocks that disagree
        do not decide which save is newer."""
        if not isinstance(entry, dict):
            return False, NOT_READ
        name, parts = entry.get("name"), entry.get("parts")
        if not isinstance(name, str) or not isinstance(parts, dict):
            return False, NOT_READ
        key = deck_key(name)
        if not key or len(key) > NAME_MAX:
            return False, NOT_READ
        good = _shared_parts(parts)
        if "key_view" in good:
            try:
                if len(json.dumps(good["key_view"])) > KEY_VIEW_MAX:
                    del good["key_view"]
            except (TypeError, ValueError):
                del good["key_view"]
        if not good:
            return False, NOT_READ
        groups = [g for g in USABLE.get(system, ()) if any(k in good for k in GROUPS[g])]
        if not groups:
            return False, OTHER_SYSTEM
        now = self._now()
        at = entry.get("at")
        if _number(at):
            if _number(sender_now):
                at = now - max(0.0, float(sender_now) - float(at))
            at = min(float(at), now)
        else:
            at = None
        with self._lock:
            own = self._data.get(key)
            if not fresh and _shared_parts(own):
                own_at = own.get("at")
                if at is None or (_number(own_at) and at <= own_at):
                    return False, NEWER_HERE
            own = self._entry(key)
            for group in groups:
                for part in GROUPS[group]:
                    own.pop(part, None)
                    if part in good:
                        own[part] = good[part]
            own["at"] = now if at is None else at
            self._save()
        return True, ""

    def _valid(self, key: str) -> Optional[dict]:
        entry = self._data.get(key)
        return _valid_parts(entry) if isinstance(entry, dict) else None

    def __len__(self) -> int:
        with self._lock:
            return len(self._data)

    def get(self, name: str) -> Optional[dict]:
        """The saved parts of the view of *name* (plus "gone_since" while it is counting down), or None."""
        with self._lock:
            return self._valid(deck_key(name))

    def view_for(self, name: str) -> dict:
        """The view a deck of that name is shown with: its saved parts over PowerPoint's defaults."""
        view = default_view()
        saved = self.get(name) or {}
        view.update({k: saved[k] for k in PPTX_PARTS if k in saved})
        return view

    def web_view(self, name: str) -> Optional[dict]:
        """The saved view of a web deck of that name, {"zoom"?, "split"?}, or None when neither is saved."""
        saved = self.get(name) or {}
        view = {k: saved["web_" + k] for k in ("zoom", "split") if "web_" + k in saved}
        return view or None

    def pdf_view(self, name: str) -> Optional[dict]:
        """The saved presenter screen of a PDF of that name, {"split"?, "notes"?, "text"?}, or None."""
        saved = self.get(name) or {}
        view = {k: saved["pdf_" + k] for k in PDF_PARTS if "pdf_" + k in saved}
        return view or None

    def mac_view(self, name: str) -> Optional[dict]:
        """The saved Presenter View of a deck of that name in PowerPoint on a Mac, {"split"?, "notes"?,
        "zoom"?}, or None when none of them is saved."""
        saved = self.get(name) or {}
        view = {k: saved["mac_" + k] for k in MAC_PARTS if "mac_" + k in saved}
        return view or None

    def any_mac(self, names: Iterable[str]) -> bool:
        """Whether one of those names has a view saved in PowerPoint on a Mac."""
        return any(self.mac_view(n) is not None for n in names)

    def any_saved(self, names: Iterable[str]) -> bool:
        """Whether one of those names has a saved view that is not a web deck's or a PDF's alone: what
        switches PowerPoint's default view on for the rest of the queue."""
        with self._lock:
            for n in names:
                entry = self._valid(deck_key(n))
                if entry is not None and not (any(k in entry for k in OTHER_PARTS)
                                              and not any(k in entry for k in PPTX_PARTS)):
                    return True
            return False

    def _entry(self, key: str) -> dict:
        entry = self._data.get(key)
        if not isinstance(entry, dict):
            entry = self._data[key] = {}
        return entry

    def put_text(self, name: str, level: int) -> None:
        def change(entry: dict) -> None:
            entry["text"] = max(0, min(LEVELS - 1, int(level)))
        self._put(name, change)

    def put_web(self, name: str, zoom: int, split: float) -> None:
        """A web deck's view, as read off Google's notes window at the press of Save."""
        def change(entry: dict) -> None:
            entry["web_zoom"] = max(WEB_ZOOM_MIN, min(WEB_ZOOM_MAX, int(zoom)))
            entry["web_split"] = round(float(split), 4)
        self._put(name, change)

    def put_pdf(self, name: str, split: float, notes: Optional[float], text: Optional[int]) -> None:
        """A PDF's presenter screen, as it was at the press of Save. *notes* and *text* are None for a PDF
        without comments (it has no notes pane); what was saved for them before is dropped."""
        def change(entry: dict) -> None:
            entry["pdf_split"] = round(float(split), 4)
            for part, value in (("pdf_notes", notes), ("pdf_text", text)):
                if value is None:
                    entry.pop(part, None)
                elif part == "pdf_text":
                    entry[part] = max(PDF_TEXT_MIN, min(PDF_TEXT_MAX, int(value)))
                else:
                    entry[part] = round(float(value), 4)
        self._put(name, change)

    def put_mac(self, name: str, split: float, notes: float, zoom: Optional[int]) -> None:
        """A deck's Presenter View in PowerPoint on a Mac, as read at the press of Save. *zoom* is None when
        PowerPoint's notes buttons did not say their size; one saved before is then dropped."""
        def change(entry: dict) -> None:
            entry["mac_split"] = round(max(0.0, min(1.0, float(split))), 4)
            entry["mac_notes"] = round(max(0.0, min(1.0, float(notes))), 4)
            if zoom is None:
                entry.pop("mac_zoom", None)
            else:
                entry["mac_zoom"] = max(MAC_ZOOM_MIN, min(MAC_ZOOM_MAX, int(zoom)))
        self._put(name, change)

    def key_view(self, name: str) -> Optional[dict]:
        """The saved layout of Keynote's presenter display for a deck of that name (1.16.0), {"sets",
        "active"} as keynote_screens.read_view gave it, or None."""
        return (self.get(name) or {}).get("key_view")

    def put_key(self, name: str, view: dict) -> None:
        """Keynote's presenter display layout, as read at the press of Save."""
        def change(entry: dict) -> None:
            entry["key_view"] = {"sets": view.get("sets"), "active": view.get("active")}
        self._put(name, change)

    def put_panes(self, name: str, split: str, notes: str) -> None:
        """Windows PowerPoint's pane sizes, as they arrive when the deck comes off air. The same sizes as
        before are no news: they are kept without a new date and passed on to nobody."""
        def change(entry: dict) -> None:
            entry["split"], entry["notes"] = str(split), str(notes)
        self._put(name, change, news_only=True)

    def rename(self, old_name: str, new_name: str) -> None:
        """A presentation was renamed: its view goes with it."""
        old, new = deck_key(old_name), deck_key(new_name)
        with self._lock:
            if old == new or not isinstance(self._data.get(old), dict):
                return
            entry = self._data.pop(old)
            entry.pop("gone_since", None)
            self._data[new] = entry
            self._save()

    def sweep(self, present: Iterable[str]) -> bool:
        """The three-day rule. *present*: the names of the presentations in SlideQueue now. A view whose
        presentation is gone is stamped the first time that is seen, loses the stamp when the name is back, and
        is deleted once it has been gone KEEP_S. True when something changed (and was saved)."""
        here = {deck_key(n) for n in present}
        now = self._now()
        changed = False
        with self._lock:
            for key in list(self._data):
                entry = self._data[key]
                if not isinstance(entry, dict):
                    continue
                gone = entry.get("gone_since")
                if key in here:
                    if gone is not None:
                        del entry["gone_since"]
                        changed = True
                elif not isinstance(gone, (int, float)) or isinstance(gone, bool):
                    entry["gone_since"] = now
                    changed = True
                elif now - gone >= KEEP_S:
                    del self._data[key]
                    changed = True
            if changed:
                self._save()
        return changed
