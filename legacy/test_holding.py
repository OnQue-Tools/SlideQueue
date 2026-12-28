"""
test_holding.py — the background between talks (OnQue Room Control, SlideQueue 1.7).

    python legacy/test_holding.py              (all tests)
    python legacy/test_holding.py test_screen_shows_between_talks ...   (some)

  H1  The image is kept in SlideQueue's settings folder: PNG or JPEG (checked by its content), up to
      20 MB, any name (Hebrew too). A bad or oversize one is refused and the old one kept.
  H2  The background window sits on the output monitor, stretched to its size, whenever no deck is LIVE
      (it stays while a deck is still opening), and hides once one is. No image, no window.
  H3  /holding/upload and /holding/clear need the Room Control token (not the older access kept for
      Companion); the state carries {name, sha256, size}.
"""
from __future__ import annotations

import hashlib
import http.client
import io
import json
import os
import shutil
import sys
import tempfile
import time
import tkinter as tk
from urllib.parse import quote

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except AttributeError:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

from PIL import Image                           # noqa: E402

import holding                                  # noqa: E402
from holding import HoldingError, HoldingScreen, HoldingStore, MAX_BYTES   # noqa: E402
from playlist import Playlist                   # noqa: E402
from remote_server import RemoteServer          # noqa: E402
from sq_core import CommandCore                 # noqa: E402
from test_machines import FakeMain, wait        # noqa: E402

NAME = "רקע האירוע.png"


def image_bytes(fmt="PNG", size=(160, 90), color=(20, 40, 200)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, fmt)
    return buf.getvalue()


def new_store() -> HoldingStore:
    return HoldingStore(tempfile.mkdtemp(prefix="sq_hold_"))


# ======================================================================
# H1: the stored image
# ======================================================================

def test_store_keeps_a_png_under_its_own_name():
    store = new_store()
    data = image_bytes()
    info = store.put(data, NAME)
    assert info == {"name": NAME, "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}, info
    assert store.info() == info
    assert store.path().endswith("background.png"), store.path()
    with open(store.path(), "rb") as f:
        assert f.read() == data
    again = HoldingStore(store.dir)                    # a restart finds it
    assert again.info() == info


def test_store_a_jpeg_replaces_the_png():
    store = new_store()
    store.put(image_bytes(), NAME)
    store.put(image_bytes("JPEG"), "logo.jpg")
    assert store.path().endswith("background.jpg"), store.path()
    assert not os.path.exists(os.path.join(store.dir, "background.png"))
    assert store.info()["name"] == "logo.jpg"


def test_store_refuses_what_is_not_an_image_and_keeps_the_old():
    store = new_store()
    before = store.put(image_bytes(), NAME)
    for bad in (b"not an image at all", b"\x89PNG\r\n\x1a\n" + b"\0" * 64):
        try:
            store.put(bad, "fake.png")
        except HoldingError as exc:
            assert "PNG or JPEG" in str(exc), exc
        else:
            raise AssertionError("a fake image was kept")
    assert store.info() == before


def test_store_refuses_an_oversize_image():
    store = new_store()
    try:
        store.put(b"\x89PNG\r\n\x1a\n" + b"\0" * MAX_BYTES, "huge.png")
    except HoldingError as exc:
        assert "20 MB" in str(exc), exc
    else:
        raise AssertionError("an oversize image was kept")
    assert store.info() is None


def test_store_clear():
    store = new_store()
    store.put(image_bytes(), NAME)
    store.clear()
    assert store.info() is None and store.path() is None
    assert [f for f in os.listdir(store.dir) if f.startswith("background")] == []


# ======================================================================
# H2: the background window
# ======================================================================

# ── what the Background page of Settings says (1.14.2) ─────────────────────────────────────────────────

def test_page_says_none_when_no_image_is_set():
    assert holding.page_status(None, True) == ("none", "")
    assert holding.page_status(None, False) == ("none", "")


def test_page_names_the_image_when_it_can_show():
    assert holding.page_status({"name": "sponsors.png"}, True) == ("set", "sponsors.png")


def test_page_says_not_shown_while_the_output_is_the_main_screen():
    """The field report of 1.14.1: an image was chosen, nothing appeared, and the page only named the file."""
    assert holding.page_status({"name": "sponsors.png"}, False) == ("blocked", "sponsors.png")
    assert holding.page_status({"name": ""}, False) == ("blocked", "")


def test_the_not_shown_line_is_translated():
    import i18n
    line = holding.BLOCKED_LINE
    assert "main screen" in line and "Output screen" in line
    assert i18n.HE.get(line), "no Hebrew for the not-shown line"


def _screen(rect, **kw):
    root = tk.Tk()
    root.withdraw()
    store = new_store()
    screen = HoldingScreen(root, lambda: tuple(rect) if rect else None, store, **kw)
    return root, store, screen


def _settle(root):
    for _ in range(5):
        root.update()
        time.sleep(0.02)


def test_no_image_no_window():
    root, store, screen = _screen([100, 50, 400, 300])
    try:
        screen.update("IDLE")
        _settle(root)
        assert not screen.visible
    finally:
        root.destroy()


def test_screen_shows_between_talks_stretched_on_the_output_monitor():
    root, store, screen = _screen([100, 50, 400, 300])
    try:
        store.put(image_bytes(size=(160, 90)), NAME)      # 16:9 on a 4:3 monitor
        screen.update("IDLE")
        _settle(root)
        assert screen.visible
        assert screen.geometry() == (400, 300, 100, 50), screen.geometry()
        assert screen.image_size == (400, 300), screen.image_size       # stretched, no bars, no crop
        screen.update("LOADING")                                         # a deck still opening
        _settle(root)
        assert screen.visible, "the desktop showed while a deck was opening"
        screen.update("LIVE")
        _settle(root)
        assert not screen.visible
        screen.update("IDLE")                                            # Clear screen
        _settle(root)
        assert screen.visible
    finally:
        root.destroy()


def test_screen_is_lifted_above_the_macs_menu_bar_each_time_it_shows():
    # A Mac shows its menu bar on every screen; a plain window sits under it ("Chrome File Edit ..." stayed
    # above the background after a Google deck was cleared, the owner, 2026-12-27). The window is lifted by
    # its title, each time it comes back, and never while it is hidden.
    lifted = []
    root, store, screen = _screen([100, 50, 400, 300], lift=lambda title: lifted.append(title) or True)
    try:
        screen.update("IDLE")                             # no image: no window, nothing to lift
        _settle(root)
        assert lifted == [], lifted
        store.put(image_bytes(), NAME)
        screen.update("IDLE")
        _settle(root)
        assert lifted == [holding.TITLE], lifted
        assert screen._win.title() == holding.TITLE
        screen.update("LOADING")                          # still showing: not lifted again
        _settle(root)
        assert lifted == [holding.TITLE], lifted
        screen.update("LIVE")
        _settle(root)
        assert lifted == [holding.TITLE], lifted
        screen.update("IDLE")                             # back after the deck
        _settle(root)
        assert lifted == [holding.TITLE, holding.TITLE], lifted
    finally:
        root.destroy()


def test_a_lift_that_fails_never_takes_the_background_away():
    def broken(_title):
        raise RuntimeError("no window server")
    root, store, screen = _screen([100, 50, 400, 300], lift=broken)
    try:
        store.put(image_bytes(), NAME)
        screen.update("IDLE")
        _settle(root)
        assert screen.visible
    finally:
        root.destroy()


def test_screen_follows_the_monitor_and_a_new_image():
    rect = [100, 50, 400, 300]
    root, store, screen = _screen(rect)
    try:
        store.put(image_bytes(color=(200, 0, 0)), NAME)
        screen.update("IDLE")
        _settle(root)
        first = screen.image_sha
        rect[:] = [1920, 0, 1280, 720]                   # the output moved to another screen
        store.put(image_bytes(color=(0, 200, 0)), "new.png")
        screen.update("IDLE")
        _settle(root)
        assert screen.geometry() == (1280, 720, 1920, 0), screen.geometry()
        assert screen.image_size == (1280, 720)
        assert screen.image_sha != first
        store.clear()
        screen.update("IDLE")
        _settle(root)
        assert not screen.visible
    finally:
        root.destroy()


def test_no_output_monitor_no_window():
    root, store, screen = _screen(None)
    try:
        store.put(image_bytes(), NAME)
        screen.update("IDLE")
        _settle(root)
        assert not screen.visible, "the background landed on some other screen"
    finally:
        root.destroy()


# ======================================================================
# H3: /holding/upload, /holding/clear
# ======================================================================

class Side:
    """One SlideQueue: real core + HTTP server, a fake player, a temp settings folder."""

    def __init__(self, token="RCTOKEN", extra_tokens=(), open_loopback=False):
        self.main = FakeMain()
        self.store = new_store()
        self.core = CommandCore(
            Playlist(), self.main.schedule,
            open_item=lambda item: None, close_current=lambda: None, slide=lambda a, n: None,
            identity=lambda: {"id": "h-test", "name": "Room A Main"},
            holding=self.store.info,
            version="1.7.0-test",
        )
        self.server = RemoteServer(self.core, port=0, token=token, extra_tokens=extra_tokens,
                                   open_loopback=open_loopback, holding=self.store)
        self.server.start()
        self.port = self.server.bound_port

    def status(self):
        return self.core.call(self.core.status)

    def close(self):
        self.server.stop()
        shutil.rmtree(self.store.dir, ignore_errors=True)


def post(port, path, data=b"", token=""):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    h = {"Content-Type": "application/octet-stream", "Content-Length": str(len(data))}
    if token:
        h["X-SlideQueue-Token"] = token
    c.request("POST", path, body=data, headers=h)
    r = c.getresponse()
    raw = r.read()
    c.close()
    return r.status, (json.loads(raw.decode("utf-8")) if raw else {})


def test_upload_needs_the_room_control_token_and_shows_in_the_state():
    side = Side(extra_tokens=("OLDTOKEN",), open_loopback=True)
    try:
        data = image_bytes()
        path = "/holding/upload?name=" + quote(NAME)
        assert post(side.port, path, data)[0] == 401                     # Companion's token-less access
        assert post(side.port, path, data, token="OLDTOKEN")[0] == 401   # nor its older token
        assert post(side.port, path, data, token="WRONG")[0] == 401
        st, res = post(side.port, path, data, token="RCTOKEN")
        assert st == 200, (st, res)
        expect = {"name": NAME, "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}
        assert res == {"ok": True, "holding": expect}, res
        wait(lambda: side.status().get("holding") == expect, "the state names the background")
        st, res = post(side.port, "/holding/clear", b"", token="RCTOKEN")
        assert st == 200 and res == {"ok": True, "holding": None}, (st, res)
        wait(lambda: side.status().get("holding") is None, "the state has no background")
    finally:
        side.close()


def test_upload_refuses_a_bad_or_oversize_image_and_keeps_the_old():
    side = Side()
    try:
        good = image_bytes()
        post(side.port, "/holding/upload?name=" + quote(NAME), good, token="RCTOKEN")
        st, res = post(side.port, "/holding/upload?name=x.png", b"not an image", token="RCTOKEN")
        assert st == 400 and "PNG or JPEG" in res["error"], (st, res)
        c = http.client.HTTPConnection("127.0.0.1", side.port, timeout=10)
        c.putrequest("POST", "/holding/upload?name=huge.png")
        c.putheader("X-SlideQueue-Token", "RCTOKEN")
        c.putheader("Content-Length", str(MAX_BYTES + 1))
        c.endheaders()                                     # refused on the length alone, nothing sent
        r = c.getresponse()
        assert r.status == 413, r.status
        c.close()
        assert side.store.info()["sha256"] == hashlib.sha256(good).hexdigest()
    finally:
        side.close()


def test_upload_without_a_room_control_token_is_forbidden():
    side = Side(token="")
    try:
        st, res = post(side.port, "/holding/upload?name=a.png", image_bytes())
        assert st == 403 and "Room Control" in res["error"], (st, res)
    finally:
        side.close()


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
    print(f"\nHOLDING {'PASS' if not failed else 'FAIL'}: {passed}/{passed + failed}", flush=True)
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
