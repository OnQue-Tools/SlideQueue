"""
test_room_files.py — the room's deck files, managed from OnQue Room Control (M2).

    python legacy/test_room_files.py              (all tests)
    python legacy/test_room_files.py test_browse_lists_folders_and_decks ...   (some)

  F1  Drives (local, USB, network, CD) with label and free space; browse a folder (folders and decks
      only, nothing hidden); create a folder. Every file endpoint needs the Room Control token itself:
      403 with no token configured, 401 otherwise (Companion's older access doesn't open them).
  F2  Choosing the room folder replaces the queue: decks queued from the old folder go (the deck on
      screen stays, first), the new folder's are queued, and the PC's own Next goes on from there.
      A folder that can't be reached (a pulled USB stick) is reported, not shown as empty, and the
      queue is left alone; when it comes back nothing is queued twice.
  F3  Download and delete work inside the room folder only (names match NFC + case-folded). The deck
      on screen can't be replaced by an upload or deleted ("in use: clear the screen first"). An
      upload cut off halfway leaves nothing behind.
  F4  Every room file's SHA-256, computed in the background (None until it is, and for a file still
      being copied); an overwritten file gets a new one; the state is published when one is done.
  F5  POST /queue/order {filenames}: those decks first, in that order (NFC + case-folded), the rest
      after in name order. The deck on screen stays live and the PC's own Next goes on from it.
  F6  POST /folder/import {path, overwrite}: a deck from anywhere on this PC (a speaker's USB stick)
      copied into the room folder in the background, with progress in the state. An existing name
      asks first ("exists"); the deck on screen is never replaced; a pulled stick fails cleanly and
      leaves nothing behind.
  F7  POST /folder/rename {from, to}: a room file renamed in place. Its queued deck keeps its place
      under the new name, the watcher doesn't see it as removed and added, and its fingerprint goes
      with it. The deck on screen, or one Windows has open, is "in use"; a taken name is "exists".
"""
from __future__ import annotations

import ctypes
import hashlib
import http.client
import json
import os
import shutil
import sys
import tempfile
import threading
import socket
import time
import unicodedata
from urllib.parse import quote

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except AttributeError:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

import drives                                   # noqa: E402
from playlist import DeckState, Playlist        # noqa: E402
from remote_server import RemoteServer          # noqa: E402
from room_files import RoomFiles                # noqa: E402
from sq_core import CommandCore                 # noqa: E402
from test_machines import FakeMain, wait        # noqa: E402
from watch_folder import WatchFolder            # noqa: E402

TOKEN = "RCTOKEN"
DECK_A = "הרצאה ראשונה.pptx"
DECK_B = "02_Keynote.pdf"


def make_tree() -> str:
    root = tempfile.mkdtemp(prefix="sq_files_")
    os.makedirs(os.path.join(root, "יום 1"))
    os.makedirs(os.path.join(root, "Day 2"))
    os.makedirs(os.path.join(root, ".cache"))
    for name, data in ((DECK_A, b"A" * 1000), (DECK_B, b"B" * 2000), ("notes.txt", b"x"),
                       ("~$" + DECK_A, b"lock"), (".x.pptx.uploading", b"half")):
        with open(os.path.join(root, name), "wb") as f:
            f.write(data)
    hidden = os.path.join(root, "secret.pptx")
    with open(hidden, "wb") as f:
        f.write(b"h")
    if os.name == "nt":
        ctypes.windll.kernel32.SetFileAttributesW(hidden, 0x2)   # FILE_ATTRIBUTE_HIDDEN
    elif sys.platform == "darwin":
        os.chflags(hidden, 0x8000)                               # UF_HIDDEN: hidden in Finder
    else:
        os.remove(hidden)
    return root


class Side:
    """One SlideQueue: real core, HTTP server, watch folder and room files; a pretend player."""

    def __init__(self, token=TOKEN, extra_tokens=(), open_loopback=False, folder=None, opener=open,
                 rename=os.replace, days=None, today=None):
        self.main = FakeMain()
        self.pl = Playlist()
        self.saved = []
        self.days_saved = []
        self.core = CommandCore(
            self.pl, self.main.schedule,
            open_item=self._open, close_current=lambda: None, slide=lambda a, n: None,
            live_type=lambda: "pptx", live_slide=lambda: (1, 10),
            folder_provider=lambda: self.watcher.list_files(),
            watch_folder=lambda: self.watcher.folder,
            folder_ok=lambda: self.watcher.folder_ok,
            folder_scanned=lambda: self.watcher.scanned,
            imports=lambda: self.files.imports(),
            identity=lambda: {"id": "f-test", "name": "Room A Main"},
            version="m2-test",
            days=lambda: self.days.state(), tree=lambda: self.days.tree(),
            day_of=lambda p: self.watcher.day_of(p), view_dir=lambda: self.watcher.view_dir,
        )
        self.watcher = WatchFolder(self.core, self.main.schedule, poll_interval=0.5, stable_polls=1)
        from day_folders import Days
        self.days = Days(self.core, self.watcher, saved=days, save=self.days_saved.append, today=today)
        self.files = RoomFiles(self.core, self.watcher, self.main.schedule,
                               save_folder=self.saved.append, opener=opener, rename=rename)
        self.server = RemoteServer(self.core, port=0, token=token, extra_tokens=extra_tokens,
                                   open_loopback=open_loopback,
                                   upload_dir=lambda: self.watcher.view_dir, room_files=self.files,
                                   days=self.days)
        self.server.start()
        self.port = self.server.bound_port
        if folder:
            self.watcher.set_folder(folder)

    def _open(self, item):
        self.core.on_player_event({"type": "open_done"})

    def status(self):
        return self.core.call(self.core.status)

    def close(self):
        self.watcher.stop()
        self.files.stop()
        self.server.stop()


def request(port, method, path, body=None, token=TOKEN, raw=None, headers=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
    h = dict(headers or {})
    data = raw
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        h["Content-Type"] = "application/json"
    if data is not None:
        h["Content-Length"] = str(len(data))
    if token:
        h["X-SlideQueue-Token"] = token
    c.request(method, path, body=data, headers=h)
    r = c.getresponse()
    payload = r.read()
    c.close()
    ctype = r.getheader("Content-Type") or ""
    if "json" in ctype:
        return r.status, json.loads(payload.decode("utf-8"))
    return r.status, payload


def get(port, path, token=TOKEN):
    return request(port, "GET", path, token=token)


def post(port, path, body=None, token=TOKEN):
    return request(port, "POST", path, body=body if body is not None else {}, token=token)


# ======================================================================
# F1: drives, browse, new folder
# ======================================================================

def test_browse_lists_folders_and_decks():
    root = make_tree()
    side = Side()
    try:
        st, res = get(side.port, "/browse?path=" + quote(root))
        assert st == 200, (st, res)
        assert res["error"] is None, res
        assert os.path.normcase(res["path"]) == os.path.normcase(os.path.abspath(root)), res
        assert os.path.normcase(res["parent"]) == os.path.normcase(os.path.dirname(os.path.abspath(root)))
        assert res["folders"] == ["Day 2", "יום 1"], res["folders"]          # no hidden .cache
        assert res["decks"] == [{"filename": DECK_B, "size": 2000},
                                {"filename": DECK_A, "size": 1000}], res["decks"]
    finally:
        side.close()
        shutil.rmtree(root, ignore_errors=True)


def test_browse_a_folder_that_cant_be_read_gives_an_error():
    root = make_tree()
    side = Side()
    try:
        st, res = get(side.port, "/browse?path=" + quote(os.path.join(root, "gone")))
        assert st == 200, (st, res)
        assert res["error"], res
        assert res["folders"] == [] and res["decks"] == [], res
    finally:
        side.close()
        shutil.rmtree(root, ignore_errors=True)


def test_create_a_folder():
    root = make_tree()
    side = Side()
    try:
        st, res = post(side.port, "/folder/create", {"parent": root, "name": "יום 2"})
        assert st == 200 and res["ok"], (st, res)
        assert os.path.isdir(os.path.join(root, "יום 2"))
        assert os.path.normcase(res["path"]) == os.path.normcase(os.path.join(os.path.abspath(root), "יום 2"))
        st, res = post(side.port, "/folder/create", {"parent": root, "name": "יום 2"})
        assert st == 409 and res["error"] == "exists", (st, res)
        for bad in ("a/b", "..", "x\\y", "", "   "):
            st, res = post(side.port, "/folder/create", {"parent": root, "name": bad})
            assert st == 400, (bad, st, res)
    finally:
        side.close()
        shutil.rmtree(root, ignore_errors=True)


def test_file_endpoints_need_the_room_control_token():
    root = make_tree()
    calls = (("GET", "/drives", None), ("GET", "/browse?path=" + quote(root), None),
             ("POST", "/folder/create", {"parent": root, "name": "x"}))
    side = Side(token="")
    try:
        for method, path, body in calls:
            st, res = request(side.port, method, path, body=body, token="")
            assert st == 403 and res["error"] == "set a Room Control token first", (path, st, res)
    finally:
        side.close()
    side = Side(extra_tokens=("OLDTOKEN",), open_loopback=True)
    try:
        for method, path, body in calls:
            for tok in ("", "OLDTOKEN", "WRONG"):
                st, res = request(side.port, method, path, body=body, token=tok)
                assert st == 401, (path, tok, st, res)
        assert not os.path.exists(os.path.join(root, "x"))
        st, res = get(side.port, "/drives")
        assert st == 200 and isinstance(res["drives"], list), (st, res)
    finally:
        side.close()
        shutil.rmtree(root, ignore_errors=True)


class FakeKernel:
    """The four Windows drive calls, as list_drives uses them."""

    def __init__(self, drives_):
        self.d = drives_                              # letter -> (type, label or None, free, total)

    def logical_drives(self):
        return sum(1 << (ord(k) - ord("A")) for k in self.d)

    def drive_type(self, root):
        return self.d[root[0]][0]

    def volume_label(self, root):
        return self.d[root[0]][1]

    def free_space(self, root):
        return self.d[root[0]][2], self.d[root[0]][3]


def test_list_drives_maps_the_kinds():
    k = FakeKernel({"C": (3, "Windows", 50, 500), "D": (5, None, 0, 0), "E": (2, "SPEAKER", 7, 16),
                    "F": (4, "share", 1, 2), "G": (2, None, 0, 0), "R": (6, "", 3, 4), "Z": (1, "", 0, 0)})
    got = drives.list_drives(kernel=k)
    assert got == [
        {"root": "C:\\", "label": "Windows", "kind": "fixed", "free": 50, "total": 500},
        {"root": "E:\\", "label": "SPEAKER", "kind": "removable", "free": 7, "total": 16},
        {"root": "F:\\", "label": "share", "kind": "network", "free": 1, "total": 2},
        {"root": "R:\\", "label": "", "kind": "fixed", "free": 3, "total": 4},
    ], got                                              # D and G have no media; Z has no root


class FakeVolumes:
    """What drives.py asks of a Mac: the names in /Volumes, where each really is, how it is mounted, its space."""

    def __init__(self, vols):
        self.vols = vols                                # {name: (real path, how it is mounted, free, total)}

    def names(self):
        return list(self.vols)

    def real(self, path):
        return self.vols[os.path.basename(path.rstrip("/"))][0]

    def mounts(self):
        return {v[0]: v[1] for v in self.vols.values()}

    def space(self, path):
        for real, _fs, free, total in self.vols.values():
            if real.rstrip("/") == path.rstrip("/") or (real == "/" and path == "/"):
                if total is None:
                    raise OSError("not ready")
                return free, total
        raise OSError("no such volume")


def test_a_macs_drives_are_its_volumes():
    """1.16.0: OnQue Room Control's "import from a drive" on a Mac. A stick or a share is under /Volumes; the
    startup disk is listed there under its name and is the folder "/"."""
    v = FakeVolumes({"SPEAKER": ("/Volumes/SPEAKER", "msdos, local, nodev, nosuid, noowners", 7, 16),
                     "Macintosh HD": ("/", "apfs, sealed, local, read-only, journaled", 50, 500),
                     "show": ("/Volumes/show", "smbfs, nodev, nosuid, mounted by me", 1, 2),
                     "Media": ("/Volumes/Media", "apfs, local, nodev, nosuid, journaled", 3, 4),
                     "DVD": ("/Volumes/DVD", "cd9660, local, nodev, nosuid, read-only", 0, 9),
                     "Stick2": ("/Volumes/Stick2", "exfat, local, nodev, nosuid, noowners", 5, 6),
                     "Recovery": ("/Volumes/Recovery", "apfs, local, journaled, nobrowse", 1, 2),
                     ".timemachine": ("/Volumes/.timemachine", "apfs, local", 1, 1),
                     "Gone": ("/Volumes/Gone", "msdos, local", 0, None)})
    got = drives.list_drives(platform="darwin", volumes=v)
    assert got == [
        {"root": "/", "label": "Macintosh HD", "kind": "fixed", "free": 50, "total": 500},
        {"root": "/Volumes/DVD/", "label": "DVD", "kind": "cdrom", "free": 0, "total": 9},
        {"root": "/Volumes/Media/", "label": "Media", "kind": "fixed", "free": 3, "total": 4},
        {"root": "/Volumes/show/", "label": "show", "kind": "network", "free": 1, "total": 2},
        {"root": "/Volumes/SPEAKER/", "label": "SPEAKER", "kind": "removable", "free": 7, "total": 16},
        {"root": "/Volumes/Stick2/", "label": "Stick2", "kind": "removable", "free": 5, "total": 6},
    ], got                  # left out: the hidden one, the one that is not ready, and what Finder does not show
    # a Mac whose /Volumes cannot be read still offers its startup disk
    class Broken(FakeVolumes):
        def names(self):
            raise OSError("no /Volumes")
    assert drives.list_drives(platform="darwin", volumes=Broken({})) == [
        {"root": "/", "label": "", "kind": "fixed", "free": 0, "total": 0}]


def test_a_macs_hidden_files_are_not_listed():
    class Entry:
        def __init__(self, name, flags=0):
            self.name, self._flags = name, flags

        def stat(self, follow_symlinks=True):
            return type("S", (), {"st_flags": self._flags})()
    assert drives.hidden(Entry("Library", 0x8000))          # UF_HIDDEN: what Finder does not show
    assert drives.hidden(Entry(".DS_Store"))
    assert not drives.hidden(Entry("Talk.pptx")) and not drives.hidden(Entry("Decks", 0x0040))


def test_list_drives_on_this_mac():
    if sys.platform != "darwin":
        return                                              # the real volumes of a real Mac
    got = drives.list_drives()
    assert got and got[0]["root"] == "/" and got[0]["kind"] == "fixed" and got[0]["total"] > 0, got
    assert got[0]["label"], got                             # the startup disk's own name
    assert "Recovery" not in [d["label"] for d in got], got  # macOS's own volumes are not offered
    for d in got:
        assert d["kind"] in ("fixed", "removable", "network", "cdrom") and os.path.isdir(d["root"]), d
    seen = drives.browse("/")
    assert seen["error"] is None and "Users" in seen["folders"] and "Volumes" not in seen["folders"], seen


def test_list_drives_on_this_pc():
    got = drives.list_drives()
    if os.name == "nt":
        assert any(d["root"].upper().startswith("C:") for d in got), got
        for d in got:
            assert d["kind"] in ("fixed", "removable", "network", "cdrom"), d


# ======================================================================
# F2: the room folder
# ======================================================================

def make_day(*names, size=500) -> str:
    d = tempfile.mkdtemp(prefix="sq_day_")
    for i, n in enumerate(names):
        with open(os.path.join(d, n), "wb") as f:
            f.write(bytes([65 + i]) * size)
    return d


def queue_names(side) -> list:
    return [it["display_name"] for it in side.status()["queue"]]


def live_name(side):
    s = side.status()
    i = s["active_index"]
    return s["queue"][i]["display_name"] if i >= 0 and s["live_state"] == DeckState.LIVE else None


DAY1 = ("01_פתיחה.pptx", "02_Keynote.pdf", "03_Panel.pptx")
DAY2 = ("01_בוקר.pptx", "02_Closing.pdf")


def test_choosing_a_new_folder_replaces_the_queue():
    day1, day2 = make_day(*DAY1), make_day(*DAY2)
    side = Side(folder=day1)
    try:
        wait(lambda: queue_names(side) == list(DAY1), "day 1 queued")
        st, res = post(side.port, "/deck/arm", {"filename": "02_Keynote.pdf"})
        assert res["ok"], res
        wait(lambda: live_name(side) == "02_Keynote.pdf", "the keynote is live")
        st, res = post(side.port, "/folder/set", {"path": day2})
        assert st == 200 and res["ok"], (st, res)
        assert os.path.normcase(res["watch_folder"]) == os.path.normcase(os.path.abspath(day2)), res
        assert side.saved == [os.path.abspath(day2)], side.saved
        wait(lambda: queue_names(side) == ["02_Keynote.pdf", "01_בוקר.pptx", "02_Closing.pdf"],
             "day 2 queued after the deck on screen")
        assert live_name(side) == "02_Keynote.pdf"
        assert side.status()["active_index"] == 0
        st, res = post(side.port, "/queue/next", {})
        assert res["ok"], res
        wait(lambda: live_name(side) == "01_בוקר.pptx", "the PC's own Next goes to day 2's first deck")
    finally:
        side.close()
        shutil.rmtree(day1, ignore_errors=True)
        shutil.rmtree(day2, ignore_errors=True)


def test_choosing_the_same_folder_again_queues_nothing_twice():
    day1 = make_day(*DAY1)
    side = Side(folder=day1)
    try:
        wait(lambda: queue_names(side) == list(DAY1), "day 1 queued")
        post(side.port, "/deck/arm", {"filename": "01_פתיחה.pptx"})
        wait(lambda: live_name(side) == "01_פתיחה.pptx", "the opening is live")
        st, res = post(side.port, "/folder/set", {"path": day1})
        assert st == 200 and res["ok"], (st, res)
        time.sleep(2.0)                                       # a few polls
        assert queue_names(side) == list(DAY1), queue_names(side)
        assert live_name(side) == "01_פתיחה.pptx"
    finally:
        side.close()
        shutil.rmtree(day1, ignore_errors=True)


def test_switching_the_folder_on_the_pc_itself_also_replaces_the_queue():
    day1, day2 = make_day(*DAY1), make_day(*DAY2)
    side = Side(folder=day1)
    try:
        wait(lambda: queue_names(side) == list(DAY1), "day 1 queued")
        side.core.call(lambda: side.files.switch_folder(day2, on_main=True) and {"ok": True})
        wait(lambda: queue_names(side) == list(DAY2), "only day 2 queued")
    finally:
        side.close()
        shutil.rmtree(day1, ignore_errors=True)
        shutil.rmtree(day2, ignore_errors=True)


def test_choosing_a_folder_that_cant_be_reached_changes_nothing():
    day1 = make_day(*DAY1)
    side = Side(folder=day1)
    try:
        wait(lambda: queue_names(side) == list(DAY1), "day 1 queued")
        for bad in (os.path.join(day1, "nope"), "", 12):
            st, res = post(side.port, "/folder/set", {"path": bad})
            assert st == 404 and res["error"] == "that folder can't be reached", (bad, st, res)
        assert side.saved == []
        assert os.path.normcase(side.watcher.folder) == os.path.normcase(os.path.abspath(day1))
        assert queue_names(side) == list(DAY1)
    finally:
        side.close()
        shutil.rmtree(day1, ignore_errors=True)


def test_a_room_folder_that_vanishes_is_reported_and_the_queue_kept():
    day1 = make_day(*DAY1)
    side = Side(folder=day1)
    gone = day1 + "_gone"
    try:
        wait(lambda: queue_names(side) == list(DAY1), "day 1 queued")
        assert side.status()["folder_ok"] is True
        os.rename(day1, gone)                                  # the USB stick is pulled
        wait(lambda: side.status()["folder_ok"] is False, "folder_ok goes false")
        s = side.status()
        assert [it["display_name"] for it in s["queue"]] == list(DAY1)
        assert not any(it["file_missing"] for it in s["queue"]), s["queue"]
        st, res = get(side.port, "/folder")
        assert st == 200 and res["folder_ok"] is False and res["folder"] == [], (st, res)
        os.rename(gone, day1)                                  # and plugged back in
        wait(lambda: side.status()["folder_ok"] is True, "folder_ok comes back")
        time.sleep(1.5)
        assert queue_names(side) == list(DAY1), queue_names(side)
        assert len(side.status()["folder"]) == 3
    finally:
        side.close()
        for d in (day1, gone):
            shutil.rmtree(d, ignore_errors=True)


# ======================================================================
# F3: download, delete, the deck on screen
# ======================================================================

CAFE = unicodedata.normalize("NFC", "Café_הרצאה.pptx")


def write(folder, name, data):
    with open(os.path.join(folder, name), "wb") as f:
        f.write(data)


def upload(port, name, data, token=TOKEN):
    return request(port, "POST", "/folder/upload?name=" + quote(name), raw=data, token=token,
                   headers={"Content-Type": "application/octet-stream"})


def test_download_a_room_file_byte_identical():
    day = make_day(*DAY1)
    data = os.urandom(300_000)
    write(day, CAFE, data)
    side = Side(folder=day)
    try:
        st, body = get(side.port, "/folder/file?name=" + quote(CAFE))
        assert st == 200 and body == data, (st, len(body))
        nfd = unicodedata.normalize("NFD", CAFE)
        assert nfd != CAFE
        st, body = get(side.port, "/folder/file?name=" + quote(nfd.upper()))   # Mac NFD, other case
        assert st == 200 and body == data, (st, len(body))
    finally:
        side.close()
        shutil.rmtree(day, ignore_errors=True)


def test_download_refuses_anything_outside_the_room_folder():
    day = make_day(*DAY1)
    outside = make_day("secret.pptx")
    os.makedirs(os.path.join(day, "sub"))
    write(os.path.join(day, "sub"), "inner.pptx", b"i")
    side = Side(folder=day)
    try:
        for name in ("../" + os.path.basename(outside) + "/secret.pptx", os.path.join(outside, "secret.pptx"),
                     "sub/inner.pptx", "sub\\inner.pptx", "..", "", "nothere.pptx"):
            st, res = get(side.port, "/folder/file?name=" + quote(name))
            assert st == 404, (name, st, res)
        st, res = get(side.port, "/folder/file?name=" + quote(DAY1[0]), token="")
        assert st == 401, (st, res)
    finally:
        side.close()
        shutil.rmtree(day, ignore_errors=True)
        shutil.rmtree(outside, ignore_errors=True)


def test_delete_removes_the_file_and_its_queued_deck():
    day = make_day(*DAY1)
    side = Side(folder=day)
    try:
        wait(lambda: queue_names(side) == list(DAY1), "day 1 queued")
        st, res = post(side.port, "/folder/delete", {"filename": unicodedata.normalize("NFD", DAY1[0])})
        assert st == 200 and res["ok"], (st, res)
        assert not os.path.exists(os.path.join(day, DAY1[0]))
        wait(lambda: queue_names(side) == list(DAY1[1:]), "its deck left the queue")
        time.sleep(1.2)
        assert not any(it["file_missing"] for it in side.status()["queue"])
        st, res = post(side.port, "/folder/delete", {"filename": DAY1[0]})
        assert st == 404, (st, res)
        st, res = upload(side.port, DAY1[0], b"again")                  # the same name comes back
        assert st == 200 and res["ok"], (st, res)
        wait(lambda: DAY1[0] in queue_names(side), "a re-upload is queued again")
    finally:
        side.close()
        shutil.rmtree(day, ignore_errors=True)


def test_the_deck_on_screen_cant_be_replaced_or_deleted():
    day = make_day(*DAY1)
    side = Side(folder=day)
    try:
        wait(lambda: queue_names(side) == list(DAY1), "day 1 queued")
        post(side.port, "/deck/arm", {"filename": DAY1[1]})
        wait(lambda: live_name(side) == DAY1[1], "the keynote is live")
        before = open(os.path.join(day, DAY1[1]), "rb").read()
        st, res = upload(side.port, DAY1[1].upper(), b"new version")
        assert st == 409 and res["error"] == "in use: clear the screen first", (st, res)
        st, res = post(side.port, "/folder/delete", {"filename": DAY1[1]})
        assert st == 409 and res["error"] == "in use: clear the screen first", (st, res)
        assert open(os.path.join(day, DAY1[1]), "rb").read() == before
        assert sorted(os.listdir(day)) == sorted(DAY1)
        st, res = upload(side.port, DAY1[2], b"new panel")              # another deck: fine
        assert st == 200 and res["ok"], (st, res)
        post(side.port, "/deck/disarm", {})
        wait(lambda: live_name(side) is None, "the screen is cleared")
        st, res = post(side.port, "/folder/delete", {"filename": DAY1[1]})
        assert st == 200 and res["ok"], (st, res)
    finally:
        side.close()
        shutil.rmtree(day, ignore_errors=True)


def test_a_phone_or_mac_name_with_characters_windows_refuses_is_stored_under_a_safe_name():
    """A Hebrew abbreviation's quote mark (ד"ר, מנכ"ל) or a "?" is fine in a phone's or a Mac's file name, but
    Windows refuses it: the upload used to fail with "write failed: [Errno 22]". It is stored with ״ (the
    Hebrew gershayim) for the quote mark and _ for the others, and the reply says the name it got."""
    day = make_day(*DAY1)
    side = Side(folder=day)
    try:
        wait(lambda: queue_names(side) == list(DAY1), "day 1 queued")
        st, res = upload(side.port, 'ד"ר כהן - מה חדש?.pptx', b"deck")
        assert st == 200 and res.get("ok"), (st, res)
        assert res["filename"] == "ד״ר כהן - מה חדש_.pptx", res
        with open(os.path.join(day, res["filename"]), "rb") as f:
            assert f.read() == b"deck"
        st, res = upload(side.port, 'a<b>c:d*e|f.pdf', b"pdf")
        assert st == 200 and res.get("filename") == "a_b_c_d_e_f.pdf", (st, res)
    finally:
        side.close()
        shutil.rmtree(day, ignore_errors=True)


def test_an_upload_cut_off_halfway_leaves_nothing():
    day = make_day(*DAY1)
    side = Side(folder=day)
    try:
        wait(lambda: queue_names(side) == list(DAY1), "day 1 queued")
        name = "חצי.pptx"
        sock = socket.create_connection(("127.0.0.1", side.port), timeout=5)
        head = (f"POST /folder/upload?name={quote(name)} HTTP/1.1\r\nHost: x\r\n"
                f"X-SlideQueue-Token: {TOKEN}\r\nContent-Type: application/octet-stream\r\n"
                f"Content-Length: 1000000\r\n\r\n").encode("ascii")
        sock.sendall(head + b"x" * 100_000)
        time.sleep(0.3)
        sock.close()                                                    # the network drops
        time.sleep(1.5)
        assert sorted(os.listdir(day)) == sorted(DAY1), os.listdir(day)
        assert queue_names(side) == list(DAY1)
    finally:
        side.close()
        shutil.rmtree(day, ignore_errors=True)


# ======================================================================
# F4: fingerprints
# ======================================================================

def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def listing(side) -> dict:
    return {f["filename"]: f for f in side.status()["folder"]}


def test_equal_files_get_the_same_fingerprint():
    day = tempfile.mkdtemp(prefix="sq_day_")
    same, other = os.urandom(700_000), os.urandom(5_000)
    write(day, "01_ראשי.pptx", same)
    write(day, "02_copy.pptx", same)
    write(day, "03_other.pdf", other)
    side = Side(folder=day)
    try:
        wait(lambda: all(f.get("sha256") for f in listing(side).values()) and len(listing(side)) == 3,
             "every file fingerprinted")
        got = listing(side)
        assert got["01_ראשי.pptx"]["sha256"] == got["02_copy.pptx"]["sha256"] == sha(same), got
        assert got["03_other.pdf"]["sha256"] == sha(other), got
        st, res = get(side.port, "/folder")
        assert {f["filename"]: f["sha256"] for f in res["folder"]}["03_other.pdf"] == sha(other), res
    finally:
        side.close()
        shutil.rmtree(day, ignore_errors=True)


def test_an_overwritten_file_gets_a_new_fingerprint():
    day = tempfile.mkdtemp(prefix="sq_day_")
    first, second = b"1" * 50_000, b"2" * 50_000                     # same size
    write(day, "deck.pptx", first)
    side = Side(folder=day)
    try:
        wait(lambda: listing(side).get("deck.pptx", {}).get("sha256") == sha(first), "first fingerprint")
        write(day, "deck.pptx", second)
        wait(lambda: listing(side).get("deck.pptx", {}).get("sha256") == sha(second), "new fingerprint")
    finally:
        side.close()
        shutil.rmtree(day, ignore_errors=True)


def test_a_file_still_being_copied_has_no_fingerprint():
    day = tempfile.mkdtemp(prefix="sq_day_")
    write(day, "copying.pptx", b"")                                   # Windows shows 0 bytes mid-copy
    write(day, "done.pdf", b"d" * 1000)
    side = Side(folder=day)
    try:
        wait(lambda: listing(side).get("done.pdf", {}).get("sha256"), "the finished file is fingerprinted")
        time.sleep(1.0)
        f = listing(side)["copying.pptx"]
        assert f["ready"] is False and f["sha256"] is None, f
    finally:
        side.close()
        shutil.rmtree(day, ignore_errors=True)


def test_a_finished_fingerprint_is_published():
    day = tempfile.mkdtemp(prefix="sq_day_")
    side = Side(folder=day)
    q = side.core.subscribe()
    try:
        data = os.urandom(200_000)
        write(day, "new.pptx", data)
        end = time.time() + 8
        seen = False
        while time.time() < end and not seen:
            try:
                ev = q.get(timeout=0.5)
            except Exception:                                         # noqa: BLE001
                continue
            if ev.get("type") == "state":
                seen = any(f.get("sha256") == sha(data) for f in ev.get("folder", []))
        assert seen, "a state event carries the new fingerprint"
    finally:
        side.core.unsubscribe(q)
        side.close()
        shutil.rmtree(day, ignore_errors=True)


# ======================================================================
# F5: queue order
# ======================================================================

FIVE = ("a.pptx", "b.pptx", "c.pdf", "d.pptx", "זה.pptx")


def test_queue_order_puts_the_rundown_order_first():
    day = make_day(*FIVE)
    side = Side(folder=day)
    try:
        wait(lambda: queue_names(side) == list(FIVE), "five queued")
        order = ["d.pptx", unicodedata.normalize("NFD", "B.PPTX"), "unknown.pptx", "a.pptx"]
        st, res = post(side.port, "/queue/order", {"filenames": order})
        assert st == 200 and res["ok"] and res["changed"] is True, (st, res)
        assert queue_names(side) == ["d.pptx", "b.pptx", "a.pptx", "c.pdf", "זה.pptx"], queue_names(side)
        st, res = post(side.port, "/queue/order", {"filenames": "nope"})
        assert st == 200 and not res["ok"], (st, res)
    finally:
        side.close()
        shutil.rmtree(day, ignore_errors=True)


def test_queue_order_keeps_the_live_deck_and_next_follows_the_new_order():
    day = make_day(*FIVE)
    side = Side(folder=day)
    try:
        wait(lambda: queue_names(side) == list(FIVE), "five queued")
        post(side.port, "/deck/arm", {"filename": "c.pdf"})
        wait(lambda: live_name(side) == "c.pdf", "the third deck is live")
        st, res = post(side.port, "/queue/order", {"filenames": ["זה.pptx", "c.pdf", "a.pptx", "b.pptx", "d.pptx"]})
        assert res["ok"], res
        s = side.status()
        assert [it["display_name"] for it in s["queue"]] == ["זה.pptx", "c.pdf", "a.pptx", "b.pptx", "d.pptx"]
        assert s["active_index"] == 1 and live_name(side) == "c.pdf", s["active_index"]
        st, res = post(side.port, "/queue/next", {})
        assert res["ok"], res
        wait(lambda: live_name(side) == "a.pptx", "Next goes to the deck after it in the new order")
    finally:
        side.close()
        shutil.rmtree(day, ignore_errors=True)


def test_repeating_the_same_order_changes_nothing():
    day = make_day(*FIVE)
    side = Side(folder=day)
    try:
        wait(lambda: queue_names(side) == list(FIVE), "five queued")
        order = {"filenames": ["b.pptx", "a.pptx"]}
        assert post(side.port, "/queue/order", order)[1]["changed"] is True
        before = side.status()["queue"]
        st, res = post(side.port, "/queue/order", order)
        assert res["ok"] and res["changed"] is False, res
        assert side.status()["queue"] == before
    finally:
        side.close()
        shutil.rmtree(day, ignore_errors=True)


# ======================================================================
# F6: copy in from this PC's drives
# ======================================================================

SPEAKER = "הרצאה מהדיסק.pptx"


def imports(side) -> list:
    return side.status().get("imports") or []


def import_done(side, iid):
    for e in imports(side):
        if e["id"] == iid and e["state"] in ("done", "failed"):
            return e
    return None


def test_copy_in_a_deck_from_a_usb_stick():
    day, usb = make_day(*DAY1), tempfile.mkdtemp(prefix="sq_usb_")
    data = os.urandom(900_000)
    write(usb, SPEAKER, data)
    side = Side(folder=day)
    try:
        wait(lambda: queue_names(side) == list(DAY1), "day 1 queued")
        st, res = post(side.port, "/folder/import", {"path": os.path.join(usb, SPEAKER)})
        assert st == 200 and res["ok"] and res["filename"] == SPEAKER and res["id"], (st, res)
        e = wait(lambda: import_done(side, res["id"]), "the copy finishes")
        assert e["state"] == "done" and e["bytes"] == e["size"] == len(data) and e["error"] is None, e
        assert open(os.path.join(day, SPEAKER), "rb").read() == data
        wait(lambda: SPEAKER in queue_names(side), "the copied deck is queued")
        time.sleep(1.2)
        assert queue_names(side).count(SPEAKER) == 1
        st, res2 = get(side.port, "/folder")
        assert any(i["id"] == res["id"] for i in res2["imports"]), res2
        assert sorted(os.listdir(day)) == sorted(list(DAY1) + [SPEAKER]), os.listdir(day)   # no temp file
    finally:
        side.close()
        shutil.rmtree(day, ignore_errors=True)
        shutil.rmtree(usb, ignore_errors=True)


def test_copy_in_refuses_what_it_cant_copy():
    day, usb = make_day(*DAY1), tempfile.mkdtemp(prefix="sq_usb_")
    write(usb, "~$notes.pptx", b"x")                                      # PowerPoint's lock file (1.9.0: any real file is taken)
    side = Side(folder=day)
    try:
        st, res = post(side.port, "/folder/import", {"path": os.path.join(usb, "~$notes.pptx")})
        assert st == 400, (st, res)
        st, res = post(side.port, "/folder/import", {"path": os.path.join(day, DAY1[0])})
        assert st == 400, (st, res)                                       # already in the room folder
        st, res = post(side.port, "/folder/import", {"path": os.path.join(usb, "gone.pptx")})
        assert st == 404, (st, res)
    finally:
        side.close()
    side = Side(token="", folder=day)
    try:
        st, res = request(side.port, "POST", "/folder/import", body={"path": os.path.join(usb, "x.pptx")}, token="")
        assert st == 403, (st, res)
    finally:
        side.close()
        shutil.rmtree(day, ignore_errors=True)
        shutil.rmtree(usb, ignore_errors=True)


def test_copy_in_onto_an_existing_name_asks_first():
    day, usb = make_day(*DAY1), tempfile.mkdtemp(prefix="sq_usb_")
    write(usb, DAY1[2].upper(), b"the speaker's newer panel")
    side = Side(folder=day)
    try:
        src = os.path.join(usb, DAY1[2].upper())
        st, res = post(side.port, "/folder/import", {"path": src})
        assert st == 409 and res["error"] == "exists", (st, res)
        st, res = post(side.port, "/folder/import", {"path": src, "overwrite": True})
        assert st == 200 and res["ok"] and res["filename"] == DAY1[2], (st, res)   # its own name kept
        e = wait(lambda: import_done(side, res["id"]), "the copy finishes")
        assert e["state"] == "done", e
        assert open(os.path.join(day, DAY1[2]), "rb").read() == b"the speaker's newer panel"
        assert sorted(os.listdir(day)) == sorted(DAY1)
    finally:
        side.close()
        shutil.rmtree(day, ignore_errors=True)
        shutil.rmtree(usb, ignore_errors=True)


def test_copy_in_waits_out_a_file_that_is_being_read_for_a_moment():
    """1.16.0: SlideQueue reads a deck that has just arrived to take its fingerprint, and Windows refuses to
    replace a file while it is open. A copy-in over that name landed in that moment now and then and failed
    with "in use: clear the screen first". It now waits the moment out."""
    day, usb = make_day(*DAY1), tempfile.mkdtemp(prefix="sq_usb_")
    write(usb, DAY1[2], b"the speaker's newer panel")
    side = Side(folder=day)
    held = open(os.path.join(day, DAY1[2]), "rb")                # as the fingerprint does
    try:
        wait(lambda: queue_names(side) == list(DAY1), "day 1 queued")
        threading.Timer(1.0, held.close).start()
        st, res = post(side.port, "/folder/import", {"path": os.path.join(usb, DAY1[2]), "overwrite": True})
        assert st == 200 and res["ok"], (st, res)
        e = wait(lambda: import_done(side, res["id"]), "the copy finishes")
        assert e["state"] == "done", e
        assert open(os.path.join(day, DAY1[2]), "rb").read() == b"the speaker's newer panel"
    finally:
        held.close()
        side.close()
        shutil.rmtree(day, ignore_errors=True)
        shutil.rmtree(usb, ignore_errors=True)


def test_copy_in_onto_a_file_that_stays_open_is_in_use():
    if os.name != "nt":
        return                                                   # only Windows refuses to replace an open file
    day, usb = make_day(*DAY1), tempfile.mkdtemp(prefix="sq_usb_")
    write(usb, DAY1[2], b"the speaker's newer panel")
    side = Side(folder=day)
    held = open(os.path.join(day, DAY1[2]), "rb")                # PowerPoint has it open by hand
    try:
        wait(lambda: queue_names(side) == list(DAY1), "day 1 queued")
        st, res = post(side.port, "/folder/import", {"path": os.path.join(usb, DAY1[2]), "overwrite": True})
        assert st == 200 and res["ok"], (st, res)
        e = wait(lambda: import_done(side, res["id"]), "the copy gives up", timeout=15)
        assert e["state"] == "failed" and e["error"] == "in use: clear the screen first", e
        held.close()
        assert sorted(os.listdir(day)) == sorted(DAY1), os.listdir(day)       # nothing left behind
    finally:
        held.close()
        side.close()
        shutil.rmtree(day, ignore_errors=True)
        shutil.rmtree(usb, ignore_errors=True)


def test_copy_in_of_the_deck_on_screen_is_kept_aside_for_the_other_pc():
    day, usb = make_day(*DAY1), tempfile.mkdtemp(prefix="sq_usb_")
    write(usb, DAY1[1], b"new keynote")
    side = Side(folder=day)
    try:
        wait(lambda: queue_names(side) == list(DAY1), "day 1 queued")
        post(side.port, "/deck/arm", {"filename": DAY1[1]})
        wait(lambda: live_name(side) == DAY1[1], "the keynote is live")
        st, res = post(side.port, "/folder/import", {"path": os.path.join(usb, DAY1[1])})
        assert st == 409 and res["error"] == "exists", (st, res)          # asks first, like any name already there
        st, res = post(side.port, "/folder/import", {"path": os.path.join(usb, DAY1[1]), "overwrite": True})
        assert st == 200 and res["ok"], (st, res)
        e = wait(lambda: next((i for i in imports(side) if i["id"] == res["id"]
                               and i["state"] not in ("queued", "running")), None), "the copy ends")
        assert e["state"] == "staged" and e["error"] == "in use: clear the screen first", e
        assert open(os.path.join(day, DAY1[1]), "rb").read() != b"new keynote"   # the deck on screen: untouched
        assert live_name(side) == DAY1[1]
        st, data = get(side.port, "/folder/file?staged=" + quote(res["id"]))   # for Room Control to pass on
        assert st == 200 and data == b"new keynote", (st, data)
        assert sorted(f["filename"] for f in side.status()["folder"]) == sorted(DAY1)   # never listed or queued
        assert queue_names(side) == list(DAY1)
        st, r2 = post(side.port, "/folder/unstage", {"id": res["id"]})
        assert st == 200 and r2["ok"], (st, r2)
        assert sorted(os.listdir(day)) == sorted(DAY1), os.listdir(day)
        st, data = get(side.port, "/folder/file?staged=" + quote(res["id"]))
        assert st == 404, (st, data)
    finally:
        side.close()
        shutil.rmtree(day, ignore_errors=True)
        shutil.rmtree(usb, ignore_errors=True)


class PulledStick:
    """A file on a stick that is pulled out after the first 200 KB."""

    def __init__(self, path):
        self.f = open(path, "rb")
        self.n = 0

    def read(self, size=-1):
        if self.n >= 200_000:
            raise OSError(5, "Access is denied")
        chunk = self.f.read(size)
        self.n += len(chunk)
        return chunk

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.f.close()


def test_a_stick_pulled_mid_copy_fails_cleanly():
    day, usb = make_day(*DAY1), tempfile.mkdtemp(prefix="sq_usb_")
    write(usb, SPEAKER, os.urandom(1_000_000))

    def opener(path, mode="r", *a, **kw):
        if os.path.normcase(os.path.dirname(os.path.abspath(path))) == os.path.normcase(os.path.abspath(usb)):
            return PulledStick(path)
        return open(path, mode, *a, **kw)

    side = Side(folder=day, opener=opener)
    try:
        wait(lambda: queue_names(side) == list(DAY1), "day 1 queued")
        st, res = post(side.port, "/folder/import", {"path": os.path.join(usb, SPEAKER)})
        assert res["ok"], res
        e = wait(lambda: import_done(side, res["id"]), "the copy ends")
        assert e["state"] == "failed" and e["error"] == "the source can't be read (USB removed?)", e
        time.sleep(1.0)
        assert sorted(os.listdir(day)) == sorted(DAY1), os.listdir(day)    # no file, no temp file
        assert queue_names(side) == list(DAY1)
    finally:
        side.close()
        shutil.rmtree(day, ignore_errors=True)
        shutil.rmtree(usb, ignore_errors=True)


# ======================================================================
# F7: rename
# ======================================================================

FOUR = ("01_Open.pptx", "02_Mizrahi_final_v2.pptx", "03_Panel.pdf", "04_Close.pptx")
NEW = "11-00_מזרחי סופי.pptx"


def test_rename_keeps_the_deck_in_its_place_and_its_fingerprint():
    day = make_day(*FOUR)
    side = Side(folder=day)
    try:
        wait(lambda: queue_names(side) == list(FOUR), "four queued")
        wait(lambda: all(f.get("sha256") for f in listing(side).values()), "all fingerprinted")
        old_sha = listing(side)[FOUR[1]]["sha256"]
        events = side.core.subscribe()
        st, res = post(side.port, "/folder/rename", {"from": unicodedata.normalize("NFD", FOUR[1]).lower(), "to": NEW})
        assert st == 200 and res == {"ok": True, "from": FOUR[1], "to": NEW}, (st, res)
        assert sorted(os.listdir(day)) == sorted([FOUR[0], NEW, FOUR[2], FOUR[3]])
        s = side.status()
        assert [it["display_name"] for it in s["queue"]] == [FOUR[0], NEW, FOUR[2], FOUR[3]], s["queue"]
        got = {f["filename"]: f for f in s["folder"]}
        assert got[NEW]["sha256"] == old_sha and got[NEW]["ready"], got   # no "Checking…" again
        time.sleep(1.5)                                                   # a few polls
        s = side.status()
        assert [it["display_name"] for it in s["queue"]] == [FOUR[0], NEW, FOUR[2], FOUR[3]], s["queue"]
        assert not any(it["file_missing"] for it in s["queue"]), s["queue"]
        logs = []
        while True:
            try:
                ev = events.get_nowait()
            except Exception:                                             # noqa: BLE001
                break
            if ev.get("type") == "log":
                logs.append(ev["message"])
        assert not any("added" in m or "missing" in m for m in logs), logs
        side.core.unsubscribe(events)
    finally:
        side.close()
        shutil.rmtree(day, ignore_errors=True)


def test_rename_leaves_the_deck_on_screen_alone():
    day = make_day(*FOUR)
    side = Side(folder=day)
    try:
        wait(lambda: queue_names(side) == list(FOUR), "four queued")
        post(side.port, "/deck/arm", {"filename": FOUR[2]})
        wait(lambda: live_name(side) == FOUR[2], "the panel is live")
        st, res = post(side.port, "/folder/rename", {"from": FOUR[0], "to": "09-00_Open.pptx"})
        assert st == 200 and res["ok"], (st, res)
        s = side.status()
        assert s["active_index"] == 2 and live_name(side) == FOUR[2], s
        st, res = post(side.port, "/folder/rename", {"from": FOUR[2], "to": "11-00_Panel.pdf"})
        assert st == 409 and res["error"] == "in use: clear the screen first", (st, res)
        assert os.path.exists(os.path.join(day, FOUR[2]))
    finally:
        side.close()
        shutil.rmtree(day, ignore_errors=True)


def test_rename_refused_by_windows_is_in_use():
    day = make_day(*FOUR)

    def refuse(a, b):
        raise PermissionError(32, "The process cannot access the file because it is being used")

    side = Side(folder=day, rename=refuse)
    try:
        wait(lambda: queue_names(side) == list(FOUR), "four queued")
        st, res = post(side.port, "/folder/rename", {"from": FOUR[1], "to": NEW})
        assert st == 409 and res["error"] == "in use: clear the screen first", (st, res)
        assert queue_names(side) == list(FOUR)
    finally:
        side.close()
        shutil.rmtree(day, ignore_errors=True)


def test_rename_refuses_a_taken_name_a_path_or_another_type():
    day = make_day(*FOUR)
    side = Side(folder=day)
    try:
        wait(lambda: queue_names(side) == list(FOUR), "four queued")
        st, res = post(side.port, "/folder/rename", {"from": FOUR[1], "to": FOUR[3].upper()})
        assert st == 409 and res["error"] == "exists", (st, res)
        for to in ("../x.pptx", "sub\\x.pptx", "x.pdf", "x", ""):
            st, res = post(side.port, "/folder/rename", {"from": FOUR[1], "to": to})
            assert st == 400, (to, st, res)
        st, res = post(side.port, "/folder/rename", {"from": "nothere.pptx", "to": "y.pptx"})
        assert st == 404, (st, res)
        assert sorted(os.listdir(day)) == sorted(FOUR)
    finally:
        side.close()
        shutil.rmtree(day, ignore_errors=True)



# ======================================================================
# Review fixes: a folder is reported only once read; sync copies never replace
# ======================================================================

def collect_states(q, secs: float) -> list:
    out = []
    end = time.time() + secs
    while time.time() < end:
        try:
            ev = q.get(timeout=0.2)
        except Exception:                                         # noqa: BLE001
            continue
        if ev.get("type") == "state":
            out.append(ev)
    return out


def test_a_new_folder_is_reported_only_once_it_has_been_read():
    day1, day2 = make_day(*DAY1), make_day(*DAY2)
    side = Side(folder=day1)
    try:
        wait(lambda: queue_names(side) == list(DAY1), "day 1 queued")
        q = side.core.subscribe()
        try:
            st, res = post(side.port, "/folder/set", {"path": day2})
            assert res["ok"], res
            events = collect_states(q, 3.0)
        finally:
            side.core.unsubscribe(q)
        target = os.path.normcase(os.path.abspath(day2))
        on_day2 = [e for e in events if e.get("watch_folder") and os.path.normcase(e["watch_folder"]) == target]
        assert on_day2, "states for day 2 were published"
        for e in on_day2:
            names = sorted(f["filename"] for f in e["folder"])
            # an empty or partial listing is only ever published as "not read yet"
            assert e.get("folder_scanned") is False or names == sorted(DAY2), (e.get("folder_scanned"), names)
        last = on_day2[-1]
        assert last["folder_scanned"] is True and sorted(f["filename"] for f in last["folder"]) == sorted(DAY2), last
    finally:
        side.close()
        shutil.rmtree(day1, ignore_errors=True)
        shutil.rmtree(day2, ignore_errors=True)


def test_a_stick_plugged_back_in_reports_its_decks():
    day1 = make_day(*DAY1)
    side = Side(folder=day1)
    gone = day1 + "_gone"
    try:
        wait(lambda: queue_names(side) == list(DAY1), "day 1 queued")
        os.rename(day1, gone)                                  # the stick is pulled
        wait(lambda: side.status()["folder_ok"] is False, "folder_ok goes false")
        assert side.status()["folder_scanned"] is False
        q = side.core.subscribe()
        try:
            os.rename(gone, day1)                              # and plugged back in
            events = collect_states(q, 3.0)
        finally:
            side.core.unsubscribe(q)
        assert events, "the state was published"
        for e in events:
            if e["folder_ok"] and e.get("folder_scanned") is not False:
                assert sorted(f["filename"] for f in e["folder"]) == sorted(DAY1), e["folder"]
        last = events[-1]
        assert last["folder_ok"] is True and last["folder_scanned"] is True, last
        assert sorted(f["filename"] for f in last["folder"]) == sorted(DAY1), last["folder"]
    finally:
        side.close()
        for d in (day1, gone):
            shutil.rmtree(d, ignore_errors=True)


def test_an_upload_that_must_not_replace_leaves_an_existing_deck_alone():
    day = make_day(*DAY1)
    side = Side(folder=day)
    try:
        wait(lambda: queue_names(side) == list(DAY1), "day 1 queued")
        st, res = request(side.port, "POST", "/folder/upload?ifAbsent=1&name=" + quote("02_keynote.PDF"),
                          raw=b"new" * 100, headers={"Content-Type": "application/octet-stream"})
        assert st == 409 and res["error"] == "exists", (st, res)
        with open(os.path.join(day, "02_Keynote.pdf"), "rb") as f:
            assert f.read() == b"B" * 500
        st, res = request(side.port, "POST", "/folder/upload?ifAbsent=1&name=" + quote("04_חדש.pptx"),
                          raw=b"N" * 300, headers={"Content-Type": "application/octet-stream"})
        assert st == 200 and res["ok"], (st, res)
        st, res = upload(side.port, "02_Keynote.pdf", b"R" * 400)     # without ifAbsent: replaced, as before
        assert st == 200 and res["ok"], (st, res)
        with open(os.path.join(day, "02_Keynote.pdf"), "rb") as f:
            assert f.read() == b"R" * 400
    finally:
        side.close()
        shutil.rmtree(day, ignore_errors=True)



def test_a_stalled_upload_never_blocks_the_next_one_and_is_cleaned_up():
    import remote_server
    day = make_day(*DAY1)
    side = Side(folder=day)
    old = remote_server.UPLOAD_IDLE_S
    remote_server.UPLOAD_IDLE_S = 1.5
    name = "תקוע.pptx"
    sock = None
    try:
        wait(lambda: queue_names(side) == list(DAY1), "day 1 queued")
        sock = socket.create_connection(("127.0.0.1", side.port), timeout=5)
        head = (f"POST /folder/upload?name={quote(name)} HTTP/1.1\r\nHost: x\r\n"
                f"X-SlideQueue-Token: {TOKEN}\r\nContent-Type: application/octet-stream\r\n"
                f"Content-Length: 10000000\r\n\r\n").encode("ascii")
        sock.sendall(head + b"x" * 1_000_000)                   # then nothing: the link is half-open
        time.sleep(0.5)
        st, res = upload(side.port, name, b"N" * 5000)          # Room Control's retry
        assert st == 200 and res["ok"], (st, res)
        with open(os.path.join(day, name), "rb") as f:
            assert f.read() == b"N" * 5000
        wait(lambda: sorted(os.listdir(day)) == sorted(DAY1 + (name,)),
             "the stalled upload gives up and leaves no temp file", timeout=6)
    finally:
        remote_server.UPLOAD_IDLE_S = old
        if sock is not None:
            sock.close()
        side.close()
        shutil.rmtree(day, ignore_errors=True)


def test_temp_files_left_behind_are_cleared_when_the_folder_is_read():
    day = make_day(*DAY1)
    stale = (".old.pptx.uploading", ".x.pdf.importing", ".a.pptx.1f2e3d4c.uploading")
    for n in stale:
        write(day, n, b"half")
        t = time.time() - 120
        os.utime(os.path.join(day, n), (t, t))
    write(day, ".fresh.pptx.uploading", b"now")              # written just now: may still be arriving
    side = Side(folder=day)
    try:
        wait(lambda: queue_names(side) == list(DAY1), "day 1 queued")
        wait(lambda: sorted(os.listdir(day)) == sorted(DAY1 + (".fresh.pptx.uploading",)),
             "old temp files are gone, a fresh one stays", timeout=4)
    finally:
        side.close()
        shutil.rmtree(day, ignore_errors=True)



def test_copy_in_ids_differ_after_a_restart():
    day, usb = make_day(*DAY1), tempfile.mkdtemp(prefix="sq_usb_")
    write(usb, SPEAKER, os.urandom(2000))
    ids = []
    try:
        for run in range(2):                                     # SlideQueue started twice
            side = Side(folder=day)
            try:
                wait(lambda: SPEAKER in queue_names(side) or queue_names(side) == list(DAY1), "queued")
                st, res = post(side.port, "/folder/import", {"path": os.path.join(usb, SPEAKER), "overwrite": True})
                assert st == 200 and res["ok"], (st, res)
                ids.append(res["id"])
                wait(lambda: import_done(side, res["id"]), "the copy finishes")
            finally:
                side.close()
        assert ids[0] != ids[1], ids                          # a restarted PC's copy is never taken for an old one
    finally:
        shutil.rmtree(day, ignore_errors=True)
        shutil.rmtree(usb, ignore_errors=True)


# ----------------------------------------------------------------------
# 1.8.9: another day's folder is filled ahead of time, without switching to it
# ----------------------------------------------------------------------
TOMORROW = "09-10_מחר בבוקר.pptx"


def upload_to(port, folder, name, data, token=TOKEN, extra=""):
    return request(port, "POST", "/folder/upload-to?dir=" + quote(folder) + "&name=" + quote(name) + extra,
                   raw=data, token=token, headers={"Content-Type": "application/octet-stream"})


def test_a_deck_goes_into_another_days_folder_and_todays_queue_stays():
    day, other = make_day(*DAY1), make_day()
    side = Side(folder=day)
    try:
        wait(lambda: queue_names(side) == list(DAY1), "day 1 queued")
        st, res = upload_to(side.port, other, TOMORROW, b"T" * 700)
        assert st == 200 and res["ok"] and res["filename"] == TOMORROW, (st, res)
        assert os.path.samefile(res["dir"], other), res
        with open(os.path.join(other, TOMORROW), "rb") as f:
            assert f.read() == b"T" * 700
        assert sorted(os.listdir(other)) == [TOMORROW], os.listdir(other)     # no half-written file left
        assert sorted(os.listdir(day)) == sorted(DAY1), os.listdir(day)       # nothing landed in today's folder
        time.sleep(1.0)                                                       # the watcher has had its turn
        assert queue_names(side) == list(DAY1), queue_names(side)
        assert side.status().get("watch_folder") in (None, day) or os.path.samefile(side.status()["watch_folder"], day)
        # a second deck, and a new version of the first under another case: replaced, not duplicated
        st, res = upload_to(side.port, other, TOMORROW.upper().replace(".PPTX", ".pptx"), b"V" * 300)
        assert st == 200 and res["filename"] == TOMORROW, (st, res)
        with open(os.path.join(other, TOMORROW), "rb") as f:
            assert f.read() == b"V" * 300
        st, res = upload_to(side.port, other, TOMORROW, b"X" * 100, extra="&ifAbsent=1")
        assert st == 409 and res["error"] == "exists", (st, res)
        st, listing = get(side.port, "/browse?path=" + quote(other))
        assert [d["filename"] for d in listing["decks"]] == [TOMORROW] and listing["decks"][0]["size"] == 300, listing
    finally:
        side.close()
        for d in (day, other):
            shutil.rmtree(d, ignore_errors=True)


def test_upload_to_refuses_what_it_should():
    day, other = make_day(*DAY1), make_day()
    side = Side(folder=day, extra_tokens=("OLDTOKEN",))
    gone = os.path.join(other, "not here")
    try:
        wait(lambda: queue_names(side) == list(DAY1), "day 1 queued")
        st, res = upload_to(side.port, gone, TOMORROW, b"T" * 50)
        assert st == 404 and "can't be reached" in res["error"], (st, res)
        st, res = upload_to(side.port, "Day 2", TOMORROW, b"T" * 50)          # not a full path
        assert st == 400, (st, res)
        st, res = upload_to(side.port, "", TOMORROW, b"T" * 50)
        assert st == 400, (st, res)
        st, res = upload_to(side.port, other, "desktop.ini", b"T" * 50)       # 1.9.0: any real file is taken, not Windows' own
        assert st == 400, (st, res)
        st, res = upload_to(side.port, other, "..\\" + TOMORROW, b"T" * 50)     # a path in the name: only its last part
        assert st == 200 and res["filename"] == TOMORROW, (st, res)
        os.remove(os.path.join(other, TOMORROW))
        st, res = upload_to(side.port, other, TOMORROW, b"T" * 50, token="OLDTOKEN")   # Companion's older access
        assert st == 401, (st, res)
        st, res = upload_to(side.port, other, TOMORROW, b"T" * 50, token="")
        assert st == 401, (st, res)
        assert os.listdir(other) == [], os.listdir(other)
        assert sorted(os.listdir(day)) == sorted(DAY1), os.listdir(day)
    finally:
        side.close()
        for d in (day, other):
            shutil.rmtree(d, ignore_errors=True)


def test_upload_to_todays_own_folder_is_an_ordinary_upload():
    day = make_day(*DAY1)
    side = Side(folder=day)
    try:
        wait(lambda: queue_names(side) == list(DAY1), "day 1 queued")
        st, res = upload_to(side.port, day, "04_New.pdf", b"N" * 600)
        assert st == 200 and res["ok"], (st, res)
        wait(lambda: "04_New.pdf" in queue_names(side), "the new deck is queued")
    finally:
        side.close()
        shutil.rmtree(day, ignore_errors=True)


def test_a_deck_is_removed_from_another_days_folder_only():
    day, other = make_day(*DAY1), make_day("02_Keynote.pdf", TOMORROW)
    side = Side(folder=day, extra_tokens=("OLDTOKEN",))
    try:
        wait(lambda: queue_names(side) == list(DAY1), "day 1 queued")
        st, res = request(side.port, "POST", "/folder/delete-in", {"dir": other, "filename": "02_keynote.PDF"})
        assert st == 200 and res["ok"] and res["filename"] == "02_Keynote.pdf", (st, res)
        assert os.listdir(other) == [TOMORROW], os.listdir(other)
        assert sorted(os.listdir(day)) == sorted(DAY1), os.listdir(day)       # today's deck of that name stays
        assert queue_names(side) == list(DAY1), queue_names(side)
        st, res = request(side.port, "POST", "/folder/delete-in", {"dir": other, "filename": "02_Keynote.pdf"})
        assert st == 404, (st, res)
        st, res = request(side.port, "POST", "/folder/delete-in", {"dir": other, "filename": "..\\" + TOMORROW})
        assert st == 404, (st, res)
        st, res = request(side.port, "POST", "/folder/delete-in", {"dir": "Day 2", "filename": TOMORROW})
        assert st == 400, (st, res)
        st, res = request(side.port, "POST", "/folder/delete-in", {"dir": other, "filename": TOMORROW}, token="OLDTOKEN")
        assert st == 401, (st, res)
        assert os.listdir(other) == [TOMORROW], os.listdir(other)
    finally:
        side.close()
        for d in (day, other):
            shutil.rmtree(d, ignore_errors=True)


# ======================================================================

def main(argv) -> int:
    tests = [(n, f) for n, f in globals().items() if n.startswith("test_") and callable(f)]
    if argv:
        tests = [(n, f) for n, f in tests if n in argv]
    passed = failed = 0
    for name, fn in tests:
        t0 = time.time()
        try:
            fn()
        except Exception as exc:                                   # noqa: BLE001
            failed += 1
            print(f"FAIL {name}: {type(exc).__name__}: {exc}", flush=True)
        else:
            passed += 1
            print(f"ok   {name}  ({time.time() - t0:.1f} s)", flush=True)
    print(f"\nROOM-FILES {'PASS' if not failed else 'FAIL'}: {passed}/{passed + failed}", flush=True)
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
