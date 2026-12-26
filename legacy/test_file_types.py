"""
test_file_types.py — which decks SlideQueue takes, on which system (.key is a Mac-only Keynote deck),
and how the watch folder sees them.

    python legacy/test_file_types.py [test names]

No window, no PowerPoint, no network.
"""
from __future__ import annotations

import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

from playlist import Playlist  # noqa: E402
from sq_core import CommandCore  # noqa: E402
from testkit import run_tests  # noqa: E402


def make_core(platform: str, opened: list = None):
    pl = Playlist(platform=platform)
    opened = opened if opened is not None else []
    core = CommandCore(pl, lambda fn: fn(), open_item=opened.append, close_current=lambda: None,
                       slide=lambda a, n: None, platform=platform)
    return core, pl


# ── the deck types ─────────────────────────────────────────────────────────────

def test_item_type_for():
    from file_types import item_type_for
    paths = ("/a/Deck.PPTX", "b.ppt", "c.key", "/d/talk.key/", "e.pdf", "f.docx", '/x/אולם "A" deck.KEY')
    assert [item_type_for(p) for p in paths] == ["pptx", "pptx", "key", "key", "pdf", "unknown", "key"]


def test_playable_exts():
    from file_types import playable_exts
    assert playable_exts("darwin") == (".pptx", ".ppt", ".key", ".pdf")
    assert playable_exts("win32") == (".pptx", ".ppt", ".pdf")


def test_playlist_item_type_for_key():
    pl = Playlist(platform="darwin")
    pl.add("/decks/talk.key")
    assert pl.snapshot()[0]["type"] == "key"


def test_a_key_file_is_a_deck_on_a_mac_and_any_other_file_elsewhere():
    from playlist import file_type
    for path in ("/decks/talk.key", "/decks/Talk.KEY", "/decks/old.key/"):
        assert file_type(path, "darwin") == "key", path
        assert file_type(path, "win32") == "other", path
    for platform in ("darwin", "win32"):
        assert [file_type(p, platform) for p in ("a.pptx", "a.pdf", "a.html", "a.url", "a.mp4")] == \
               ["pptx", "pdf", "html", "link", "other"]


# ── the core: refuse on Windows, take on the Mac ───────────────────────────────

def test_core_refuses_key_on_windows():
    core, pl = make_core("win32")
    assert core.add("/decks/talk.key") == {"ok": False, "error": "Keynote files play on a Mac"}
    assert pl.snapshot() == []


def test_core_takes_key_on_mac():
    core, pl = make_core("darwin")
    res = core.add("/decks/talk.key")
    assert res["ok"], res
    assert pl.snapshot()[0]["type"] == "key"


def test_core_still_takes_pptx_on_windows():
    core, pl = make_core("win32")
    assert core.add("/decks/talk.pptx")["ok"]
    assert pl.snapshot()[0]["type"] == "pptx"


def test_core_arms_a_key_package_folder_on_mac():
    opened = []
    core, _ = make_core("darwin", opened)
    with tempfile.TemporaryDirectory() as d:
        pkg = os.path.join(d, "talk.key")
        os.mkdir(pkg)
        core.add(pkg)
        res = core.arm(0)
    assert res["ok"], res
    assert [it.item_type for it in opened] == ["key"]


def test_core_still_refuses_a_missing_file():
    core, _ = make_core("darwin")
    core.add(os.path.join(tempfile.gettempdir(), "no-such-deck-4711.key"))
    res = core.arm(0)
    assert not res["ok"] and res["error"].startswith("file missing"), res


# ── the watch folder ──────────────────────────────────────────────────────────

class _FolderCore:
    def __init__(self):
        self.added = []

    def add(self, path, source="folder", provenance="folder"):
        self.added.append(os.path.basename(path.rstrip("/")))
        return {"ok": True}

    def is_queued(self, path):
        return os.path.basename(path.rstrip("/")) in self.added

    def notify_folder_changed(self):
        pass

    def folder_flag_missing(self, *a, **k):
        pass

    def folder_flag_updated(self, *a, **k):
        pass


def _make_tree(root: str, files: dict) -> None:
    for rel, data in files.items():
        full = os.path.join(root, *rel.split("/"))
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "wb") as f:
            f.write(data)


def _poll_twice(platform: str, files: dict):
    """The watch folder's listing and what it added after two polls of a folder holding *files*."""
    from watch_folder import WatchFolder
    core = _FolderCore()
    with tempfile.TemporaryDirectory() as d:
        _make_tree(d, files)
        w = WatchFolder(core, lambda fn: fn(), poll_interval=0.5, stable_polls=2, platform=platform)
        w._folder = os.path.abspath(d)                 # point it at the folder without starting the thread
        w._poll_once()
        w._poll_once()
        result = sorted(f["filename"] for f in w.list_files()), core.added
        _settle(w)
        return result


def _settle(w) -> None:
    """Let the fingerprint thread finish and let go of its file, so the temp folder can be removed."""
    import time
    w._fp.stop()
    t = getattr(w._fp, "_thread", None)
    if t is not None:
        t.join(5)
    time.sleep(0.05)


def test_watch_ignores_appledouble_and_ds_store():
    listed, added = _poll_twice("win32", {"deck.pptx": b"x" * 10, "._deck.pptx": b"y", ".DS_Store": b"z"})
    assert listed == ["deck.pptx"], listed
    assert added == ["deck.pptx"], added


def test_watch_offers_key_package_on_mac_only():
    tree = {"talk.key/Index.zip": b"x" * 10}
    assert _poll_twice("darwin", tree) == (["talk.key"], ["talk.key"])
    assert _poll_twice("win32", tree) == ([], [])


def test_watch_offers_single_file_key_on_mac_only():
    assert _poll_twice("darwin", {"talk.key": b"x" * 10}) == (["talk.key"], ["talk.key"])
    # anywhere else it is a file like any other: listed in the folder, never queued
    assert _poll_twice("win32", {"talk.key": b"x" * 10}) == (["talk.key"], [])


def test_watch_lists_key_package_as_key():
    from watch_folder import WatchFolder
    with tempfile.TemporaryDirectory() as d:
        _make_tree(d, {"talk.key/Index.zip": b"x" * 10})
        w = WatchFolder(_FolderCore(), lambda fn: fn(), platform="darwin")
        w._folder = os.path.abspath(d)
        w._poll_once()
        listed = [(f["filename"], f["type"], f["size"]) for f in w.list_files()]
        _settle(w)
        assert listed == [("talk.key", "key", 10)], listed


def test_key_package_signature_follows_inner_files():
    from watch_folder import deck_signature
    with tempfile.TemporaryDirectory() as d:
        _make_tree(d, {"talk.key/Data/a.jpg": b"1234", "talk.key/Index.zip": b"12"})
        pkg = os.path.join(d, "talk.key")
        assert deck_signature(pkg)[0] == 6
        with open(os.path.join(pkg, "Data", "a.jpg"), "ab") as f:
            f.write(b"5678")
        assert deck_signature(pkg)[0] == 10


def test_deck_signature_of_a_missing_path_is_none():
    from watch_folder import deck_signature
    assert deck_signature(os.path.join(tempfile.gettempdir(), "no-such-deck-4711.key")) is None


if __name__ == "__main__":
    sys.exit(run_tests(globals(), sys.argv[1:], "FILE-TYPES"))
