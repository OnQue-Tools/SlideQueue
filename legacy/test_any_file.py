"""
test_any_file.py — HTML decks, link files, and any other file in the room folder (1.9.0).

    python legacy/test_any_file.py              (all tests)
    python legacy/test_any_file.py test_an_html_file_is_a_deck ...   (some)

  A1  An .html / .htm file is a deck: queued from the room folder like a PowerPoint, shown in
      SlideQueue's browser from the file itself.
  A2  A link file (.url, what Windows makes when a link is dragged out of a browser) is a deck: it is
      a file like any other (named, copied, deleted, cued by name) and shows the web address in it.
  A3  Any other file (a video, a picture, a spreadsheet) can be kept in the room folder: uploaded,
      copied in, listed (type "other", with its fingerprint), downloaded, renamed, deleted. It is
      never queued and can't be put on screen.
  A4  SlideQueue's own temp files, Office's lock files, Windows' own files and half-finished downloads
      stay out of the listing and can't be sent.
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import time
from urllib.parse import quote

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except AttributeError:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

import drives                                   # noqa: E402
import web_decks                                # noqa: E402
from playlist import PlaylistItem, file_type    # noqa: E402
from test_machines import wait                  # noqa: E402
from test_room_files import (Side, get, import_done, listing, make_day, post, queue_names,  # noqa: E402
                             request, sha, upload, write)

HTML = "11-00_מצגת.html"
LINK = "12-00_Keynote.url"
VIDEO = "פתיח.mp4"
SLIDES = "https://docs.google.com/presentation/d/abc123/edit"


def link_file(url: str) -> bytes:
    return ("[InternetShortcut]\r\nURL=" + url + "\r\nIconIndex=0\r\n").encode("utf-8")


# ======================================================================
# A1, A2: HTML files and link files are decks
# ======================================================================

def test_file_types():
    assert file_type("a.PPTX") == "pptx" and file_type("a.ppt") == "pptx" and file_type("a.pdf") == "pdf"
    assert file_type("C:\\x\\a.html") == "html" and file_type("a.HTM") == "html"
    assert file_type("a.url") == "link"
    assert file_type("a.mp4") == "other" and file_type("a") == "other" and file_type("a.xlsx") == "other"
    assert PlaylistItem("C:\\x\\a.html").item_type == "html" and not PlaylistItem("C:\\x\\a.html").is_url
    assert PlaylistItem("C:\\x\\a.url").item_type == "link" and not PlaylistItem("C:\\x\\a.url").is_url
    assert PlaylistItem("https://x.example/a.html").item_type == "url"
    assert PlaylistItem("C:\\x\\a.mp4").item_type == "other"


def test_an_html_file_is_a_deck():
    day = make_day("01_Opening.pptx")
    write(day, HTML, b"<!doctype html><title>x</title>")
    side = Side(folder=day)
    try:
        wait(lambda: queue_names(side) == ["01_Opening.pptx", HTML], "the html file is queued")
        assert [it["type"] for it in side.status()["queue"]] == ["pptx", "html"]
        assert listing(side)[HTML]["type"] == "html"
        st, res = post(side.port, "/deck/arm", {"filename": HTML})
        assert st == 200 and res["ok"], (st, res)
    finally:
        side.close()
        shutil.rmtree(day, ignore_errors=True)


def test_a_link_file_is_a_deck():
    day = make_day("01_Opening.pptx")
    write(day, LINK, link_file(SLIDES))
    side = Side(folder=day)
    try:
        wait(lambda: queue_names(side) == ["01_Opening.pptx", LINK], "the link file is queued")
        assert side.status()["queue"][1]["type"] == "link" and side.status()["queue"][1]["is_url"] is False
        assert listing(side)[LINK]["type"] == "link"
        st, res = post(side.port, "/deck/arm", {"filename": LINK})
        assert st == 200 and res["ok"], (st, res)
    finally:
        side.close()
        shutil.rmtree(day, ignore_errors=True)


def test_the_address_in_a_link_file():
    d = tempfile.mkdtemp(prefix="sq_link_")
    try:
        write(d, "a.url", link_file(SLIDES))
        assert web_decks.link_in_file(os.path.join(d, "a.url")) == SLIDES
        write(d, "b.url", "\ufeff[InternetShortcut]\nurl = https://www.canva.com/design/X/view \n".encode("utf-8"))
        assert web_decks.link_in_file(os.path.join(d, "b.url")) == "https://www.canva.com/design/X/view"
        write(d, "c.url", ("[InternetShortcut]\r\nURL=" + SLIDES + "\r\n").encode("utf-16"))
        assert web_decks.link_in_file(os.path.join(d, "c.url")) == SLIDES
        write(d, "bare.url", (SLIDES + "\n").encode("utf-8"))               # only the address, typed by hand
        assert web_decks.link_in_file(os.path.join(d, "bare.url")) == SLIDES
        for name, data in (("file.url", b"[InternetShortcut]\r\nURL=file:///C:/Windows/x.html\r\n"),
                           ("js.url", b"[InternetShortcut]\r\nURL=javascript:alert(1)\r\n"),
                           ("empty.url", b""), ("none.url", b"[InternetShortcut]\r\nIconIndex=0\r\n")):
            write(d, name, data)
            assert web_decks.link_in_file(os.path.join(d, name)) is None, name
        assert web_decks.link_in_file(os.path.join(d, "missing.url")) is None
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_the_player_shows_html_and_link_files_in_the_browser():
    if sys.platform == "darwin":
        import player_mac as player                          # a Mac's player takes the same files
    else:
        import player
    d = tempfile.mkdtemp(prefix="sq_play_")
    opened, emitted = [], []
    keep = (player._open_url, player._emit, player._current_type)
    player._open_url = lambda url, *a, **k: opened.append(url)
    player._emit = lambda event, **k: emitted.append((event, k))

    def shown(n):                                              # a Mac opens a web deck on a thread of its own
        end = time.time() + 5
        while len(opened) < n and time.time() < end:
            time.sleep(0.02)
    try:
        write(d, HTML, b"<!doctype html>")
        write(d, LINK, link_file(SLIDES))
        write(d, "bad.url", b"nothing here")
        player.open_item(PlaylistItem(os.path.join(d, HTML)))
        shown(1)
        assert len(opened) == 1 and opened[0].startswith("file:///") and opened[0].endswith(".html"), opened
        assert "%D7%9E" in opened[0], opened                       # the Hebrew name, as a web address
        assert player.current_type() == "url"                  # turned and closed like any web deck
        player.open_item(PlaylistItem(os.path.join(d, LINK)))
        shown(2)
        assert opened[1] == SLIDES and player.current_type() == "url", opened
        player.open_item(PlaylistItem(os.path.join(d, "bad.url")))
        assert len(opened) == 2, opened
        assert emitted and emitted[-1][0] == "open_failed" and "web address" in emitted[-1][1]["error"], emitted
    finally:
        player._open_url, player._emit, player._current_type = keep
        shutil.rmtree(d, ignore_errors=True)


# ======================================================================
# A3: any other file is kept in the room folder, never queued
# ======================================================================

def test_other_files_are_listed_but_never_queued():
    day = make_day("01_Opening.pptx")
    data = os.urandom(5000)
    write(day, VIDEO, data)
    write(day, "sheet.xlsx", b"x" * 10)
    side = Side(folder=day)
    try:
        wait(lambda: listing(side).get(VIDEO, {}).get("sha256") == sha(data), "the video is listed, with its fingerprint")
        f = listing(side)[VIDEO]
        assert f["type"] == "other" and f["ready"] is True and f["size"] == len(data) and f["already_queued"] is False, f
        assert listing(side)["sheet.xlsx"]["type"] == "other"
        time.sleep(1.2)
        assert queue_names(side) == ["01_Opening.pptx"], queue_names(side)
        st, res = post(side.port, "/deck/arm", {"filename": VIDEO})
        assert not res["ok"] and "can't show" in res["error"], (st, res)
        st, res = post(side.port, "/queue/add", {"filename": VIDEO})
        assert not res["ok"] and "can't show" in res["error"], (st, res)
        assert queue_names(side) == ["01_Opening.pptx"], queue_names(side)
        assert side.status()["live_state"] != "live"
    finally:
        side.close()
        shutil.rmtree(day, ignore_errors=True)


def test_any_file_is_uploaded_copied_in_downloaded_renamed_and_deleted():
    day, usb = make_day("01_Opening.pptx"), tempfile.mkdtemp(prefix="sq_usb_")
    video, sheet = os.urandom(300_000), os.urandom(4000)
    write(usb, "sheet.xlsx", sheet)
    side = Side(folder=day)
    try:
        wait(lambda: queue_names(side) == ["01_Opening.pptx"], "day queued")
        st, res = upload(side.port, VIDEO, video)
        assert st == 200 and res["ok"] and res["filename"] == VIDEO, (st, res)
        st, res = post(side.port, "/folder/import", {"path": os.path.join(usb, "sheet.xlsx")})
        assert st == 200 and res["ok"], (st, res)
        e = wait(lambda: import_done(side, res["id"]), "the copy finishes")
        assert e["state"] == "done", e
        wait(lambda: listing(side).get(VIDEO, {}).get("sha256") == sha(video)
             and listing(side).get("sheet.xlsx", {}).get("sha256") == sha(sheet), "both listed")
        st, body = get(side.port, "/folder/file?name=" + quote(VIDEO))
        assert st == 200 and body == video, st
        st, res = post(side.port, "/folder/rename", {"from": VIDEO, "to": "opening.mp4"})
        assert st == 200 and res["ok"], (st, res)
        st, res = post(side.port, "/folder/rename", {"from": "opening.mp4", "to": "opening.pptx"})
        assert st == 400, (st, res)                                # a rename never makes a deck of it
        st, res = post(side.port, "/folder/delete", {"filename": "sheet.xlsx"})
        assert st == 200 and res["ok"], (st, res)
        wait(lambda: sorted(listing(side)) == ["01_Opening.pptx", "opening.mp4"], "the listing follows")
        assert sorted(os.listdir(day)) == ["01_Opening.pptx", "opening.mp4"], os.listdir(day)
        assert queue_names(side) == ["01_Opening.pptx"], queue_names(side)
    finally:
        side.close()
        shutil.rmtree(day, ignore_errors=True)
        shutil.rmtree(usb, ignore_errors=True)


def test_browse_shows_other_files_apart_from_decks():
    usb = tempfile.mkdtemp(prefix="sq_usb_")
    for name in ("a.pptx", "b.html", "c.url", "film.mp4", "notes.txt", "~$a.pptx", "desktop.ini"):
        write(usb, name, b"x" * 7)
    try:
        out = drives.browse(usb)
        assert [d["filename"] for d in out["decks"]] == ["a.pptx", "b.html", "c.url"], out
        assert out["files"] == [{"filename": "film.mp4", "size": 7}, {"filename": "notes.txt", "size": 7}], out
    finally:
        shutil.rmtree(usb, ignore_errors=True)


# ======================================================================
# A4: what stays out
# ======================================================================

def test_temp_lock_and_system_files_stay_out():
    day = make_day("01_Opening.pptx")
    for name in ("~$01_Opening.pptx", ".film.mp4.ab12cd34.uploading", ".x.importing", "desktop.ini", "Thumbs.db",
                 "film.mp4.crdownload", "film.mp4.part", ".DS_Store"):
        write(day, name, b"x" * 20)
    write(day, VIDEO, b"v" * 20)
    side = Side(folder=day)
    try:
        wait(lambda: VIDEO in listing(side), "the folder is read")
        time.sleep(1.2)
        assert sorted(listing(side)) == sorted(["01_Opening.pptx", VIDEO]), sorted(listing(side))
        for name in ("~$lock.pptx", ".hidden.mp4", "desktop.ini", "x.mp4.crdownload", "x.uploading"):
            st, res = upload(side.port, name, b"data")
            assert st == 400, (name, st, res)
            st, res = post(side.port, "/folder/delete", {"filename": name})
            assert st == 404, (name, st, res)
        st, res = post(side.port, "/folder/delete", {"filename": "desktop.ini"})
        assert st == 404 and os.path.exists(os.path.join(day, "desktop.ini")), (st, res)
        st, res = request(side.port, "GET", "/folder/file?name=" + quote("Thumbs.db"))
        assert st == 404, st
    finally:
        side.close()
        shutil.rmtree(day, ignore_errors=True)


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
    print(f"\nANY-FILE {'PASS' if not failed else 'FAIL'}: {passed}/{passed + failed}", flush=True)
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
