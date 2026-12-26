"""
file_types.py — the decks SlideQueue plays, in one place.

    item_type_for("/decks/1 Welcome.pptx")  → "pptx"
    playable_exts()                         → what this system plays (".key" only on a Mac)

A Keynote deck (.key) can be a single file or, in Keynote's older format, a folder named "….key"; both count
as one deck. Windows can't play it: it is refused with KEY_NEEDS_MAC.
"""
from __future__ import annotations

import os
import sys

PPTX_EXTS = (".pptx", ".ppt")
KEY_EXT = ".key"
PDF_EXT = ".pdf"
ALL_EXTS = PPTX_EXTS + (KEY_EXT, PDF_EXT)
KEY_NEEDS_MAC = "Keynote files play on a Mac"


def item_type_for(path: str) -> str:
    """"pptx", "key", "pdf" or "unknown" from the file name (a "….key/" package folder counts as "key")."""
    ext = os.path.splitext(path.rstrip("/\\"))[1].lower()
    if ext in PPTX_EXTS:
        return "pptx"
    if ext == KEY_EXT:
        return "key"
    if ext == PDF_EXT:
        return "pdf"
    return "unknown"


def playable_exts(platform: str = sys.platform) -> tuple:
    """The extensions this system plays."""
    return ALL_EXTS if platform == "darwin" else PPTX_EXTS + (PDF_EXT,)


def is_playable(item_type: str, platform: str = sys.platform) -> bool:
    """Whether a queue item of this type can play here (URLs and PDFs always can)."""
    if item_type == "key":
        return platform == "darwin"
    return item_type != "unknown"
