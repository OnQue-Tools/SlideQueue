"""
holding.py — the background between talks (OnQue Room Control; SlideQueue 1.7).

A picture shown full-screen on the output monitor whenever no deck is live, instead of the desktop: at
start, after Clear (disarm), and while a deck is still opening; it goes once a deck is LIVE. It is kept
in SlideQueue's settings folder, so it survives restarts and works without Room Control.

  HoldingStore   the image on disk: PNG or JPEG (checked by its content), up to 20 MB, any name.
  HoldingScreen  the borderless window on the output monitor, stretched to its size.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
from typing import Callable, Optional

MAX_BYTES = 20 * 1024 * 1024
# What the Background page says when an image is set but cannot show (English; the page translates it).
BLOCKED_LINE = "Not shown now: the output is the main screen. Choose another Output screen in the main window."
_KINDS = {"png": b"\x89PNG\r\n\x1a\n", "jpg": b"\xff\xd8\xff"}
_META = "background.json"
TITLE = "SlideQueue — Background"         # the window's name: macOS finds it by this (never seen, no frame)


class HoldingError(Exception):
    """An image that can't be the background (the message says why)."""


def _kind_of(data: bytes) -> Optional[str]:
    for kind, magic in _KINDS.items():
        if data.startswith(magic):
            return kind
    return None


class HoldingStore:
    """The background image in a folder: background.png|jpg plus background.json {name, sha256, size}."""

    def __init__(self, directory: str):
        self.dir = directory
        os.makedirs(directory, exist_ok=True)

    def _file(self, kind: str) -> str:
        return os.path.join(self.dir, f"background.{kind}")

    def info(self) -> Optional[dict]:
        try:
            with open(os.path.join(self.dir, _META), "r", encoding="utf-8") as f:
                meta = json.load(f)
            path = self._file(meta["kind"])
            if os.path.getsize(path) != meta["size"]:
                return None
            return {"name": meta["name"], "sha256": meta["sha256"], "size": meta["size"]}
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def path(self) -> Optional[str]:
        if self.info() is None:
            return None
        with open(os.path.join(self.dir, _META), "r", encoding="utf-8") as f:
            return self._file(json.load(f)["kind"])

    def put(self, data: bytes, name: str) -> dict:
        if len(data) > MAX_BYTES:
            raise HoldingError("The image is larger than 20 MB")
        kind = _kind_of(data)
        if kind is None:
            raise HoldingError("Not a PNG or JPEG image")
        try:
            from PIL import Image
            with Image.open(io.BytesIO(data)) as im:
                im.load()                                   # decodes it: a damaged file fails here
        except Exception:                                   # noqa: BLE001
            raise HoldingError("Not a PNG or JPEG image (it can't be read)") from None
        name = os.path.basename(name or "") or f"background.{kind}"
        info = {"name": name, "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}
        target = self._file(kind)
        tmp = target + ".tmp"
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, target)                             # never half a picture
        for other in _KINDS:
            if other != kind and os.path.exists(self._file(other)):
                os.remove(self._file(other))
        meta_tmp = os.path.join(self.dir, _META + ".tmp")
        with open(meta_tmp, "w", encoding="utf-8") as f:
            json.dump({**info, "kind": kind}, f, ensure_ascii=False)
        os.replace(meta_tmp, os.path.join(self.dir, _META))
        return info

    def clear(self) -> None:
        for fname in [_META] + [f"background.{k}" for k in _KINDS]:
            try:
                os.remove(os.path.join(self.dir, fname))
            except FileNotFoundError:
                pass


def page_status(info: Optional[dict], can_show: bool) -> tuple:
    """What the Background page of Settings says: ("none", ""), ("set", name) or ("blocked", name).
    "blocked" is an image that is set while the output is the main screen, where it is never shown."""
    if info is None:
        return ("none", "")
    return ("set" if can_show else "blocked", info.get("name") or "")


def _lift(title: str) -> bool:
    """A Mac shows its menu bar on every screen and a plain window sits under it: the name of the program in
    front ("Chrome File Edit ...") stayed above the background. Just above the bar, in this Space only; a
    deck still opens above it (the PDF slides are far higher, Chrome's full screen is a Space of its own).
    Nothing to do on Windows."""
    import mac_window
    return mac_window.raise_above_menu_bar(title, mac_window.ABOVE_MENU_BAR, every_space=False)


class HoldingScreen:
    """The background window. `rect()` gives the output monitor as (x, y, width, height), or None when
    there is no separate output screen (then it never shows, so it can't cover the operator's screen).
    update() is called with the live state on every state change (main thread). `lift(title)` puts the
    window above the Mac's menu bar, each time it shows."""

    def __init__(self, root, rect: Callable[[], Optional[tuple]], store: HoldingStore,
                 lift: Callable[[str], bool] = _lift):
        self._root = root
        self._rect = rect
        self._store = store
        self._lift = lift
        self._win = None
        self._label = None
        self._photo = None
        self.image_sha: Optional[str] = None
        self.image_size: Optional[tuple] = None

    @property
    def visible(self) -> bool:
        return bool(self._win is not None and self._win.winfo_exists() and self._win.state() != "withdrawn")

    def geometry(self) -> Optional[tuple]:
        """(width, height, x, y) of the window, as Tk has it."""
        if self._win is None:
            return None
        m = re.match(r"(\d+)x(\d+)\+?(-?\d+)\+?(-?\d+)", self._win.geometry())
        return tuple(int(v) for v in m.groups()) if m else None

    def update(self, live_state: Optional[str]) -> None:
        try:
            self._update(live_state)
        except Exception:                                   # noqa: BLE001  — never break the show
            self._hide()

    def _update(self, live_state: Optional[str]) -> None:
        info = self._store.info()
        rect = self._rect()
        if info is None or not rect or live_state == "LIVE":
            self._hide()
            return
        x, y, w, h = (int(v) for v in rect)
        if w <= 0 or h <= 0:
            self._hide()
            return
        import tkinter as tk
        if self._win is None or not self._win.winfo_exists():
            self._win = tk.Toplevel(self._root)
            self._win.withdraw()
            self._win.title(TITLE)
            self._win.overrideredirect(True)              # no frame, no taskbar button
            self._win.configure(bg="black")
            self._label = tk.Label(self._win, bd=0, highlightthickness=0, bg="black")
            self._label.pack(fill="both", expand=True)
            self.image_sha = self.image_size = None
        if (info["sha256"], (w, h)) != (self.image_sha, self.image_size):
            from PIL import Image, ImageTk
            with Image.open(self._store.path()) as im:
                frame = im.convert("RGB").resize((w, h), Image.LANCZOS)      # stretched to the screen
            self._photo = ImageTk.PhotoImage(frame, master=self._win)
            self._label.configure(image=self._photo)
            self.image_sha, self.image_size = info["sha256"], (w, h)
        self._win.geometry(f"{w}x{h}+{x}+{y}")
        if self._win.state() == "withdrawn":
            self._win.deiconify()                           # not topmost: a deck opens above it
            try:
                self._win.update_idletasks()
                self._lift(TITLE)
            except Exception as exc:                        # noqa: BLE001  — the background stays either way
                print(f"[holding] not lifted: {exc}")

    def _hide(self) -> None:
        if self._win is not None and self._win.winfo_exists() and self._win.state() != "withdrawn":
            self._win.withdraw()
