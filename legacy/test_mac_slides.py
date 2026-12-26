"""
test_mac_slides.py — Google Slides on a Mac: the arm64 chromedriver, the show start (presenter view, both windows
full screen, the address bar out of the way), keys into the show, parking between shows. A fake driver stands in
for Chrome; @mac_gui_only tests drive the real Chrome in the Mac's GUI session:

    python legacy/test_mac_slides.py
    ./mac_dev.sh gui 'SQ_TEST_SLIDES_URL=… $PY legacy/test_mac_slides.py'
"""
from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

from selenium.webdriver.common.keys import Keys  # noqa: E402

from testkit import mac_gui_only, run_tests  # noqa: E402

URL = "https://docs.google.com/presentation/d/abc"
OUT = (-1920, 0, 1920, 1080)
PRES = (0, 0, 1512, 982)


# ── fakes ─────────────────────────────────────────────────────────────────────

class FakeClock:
    def __init__(self, step: float = 0.1):
        self.now, self.step = 0.0, step

    def __call__(self) -> float:
        self.now += self.step
        return self.now


def _noop(*a, **k):
    return None


class _El:
    def __init__(self, driver, name):
        self.d, self.name = driver, name

    def is_displayed(self):
        return True

    def is_enabled(self):
        return True

    def click(self):
        self.d.clicks.append(self.name)
        self.d.log.append(f"click {self.name}")
        if self.name == "MENU":
            self.d.menu_open = self.d.menu_fails <= 0
            self.d.menu_fails -= 1
        elif self.name == "PRESENTER_ITEM":
            self.d.handles.append("notes")

    def send_keys(self, key):
        self.d.keys.append((self.d.where, key))


class _SwitchTo:
    def __init__(self, d):
        self.d = d

    def window(self, h):
        self.d.current = h
        self.d.where = "body"

    def frame(self, el):
        self.d.where = "frame"

    def default_content(self):
        self.d.where = "body"


class FakeDriver:
    """Chrome as the show start sees it: windows "main" (the deck) and "notes" (Google's speaker window, which
    appears when the presenter-view item is clicked), DevTools window calls logged as "<state|bounds> <window>"."""

    def __init__(self, sizes=None, screens=None, menu_fails=0, frame=True, browser_pid=4321):
        self.handles = ["main"]
        self.current = "main"
        self.where = "body"
        self.log, self.clicks, self.keys = [], [], []
        self.sizes = sizes or {"main": [1920, 1080], "notes": [1512, 949]}
        self.screens = screens or {"main": [1920, 1080], "notes": [1512, 982]}
        self.state = {"main": "normal", "notes": "normal"}
        self.menu_fails, self.menu_open = menu_fails, False
        self.frame = frame
        self.browser_pid = browser_pid
        self.switch_to = _SwitchTo(self)
        self.closed = []

    @property
    def window_handles(self):
        return list(self.handles)

    @property
    def current_window_handle(self):
        return self.current

    def execute_cdp_cmd(self, cmd, params):
        win = {"main": 1, "notes": 2}
        if cmd == "Browser.getWindowForTarget":
            return {"windowId": win[self.current]}
        if cmd == "Browser.setWindowBounds":
            name = {1: "main", 2: "notes"}[params["windowId"]]
            b = params["bounds"]
            if "windowState" in b:
                self.state[name] = b["windowState"]
                self.log.append(f"{b['windowState']} {name}")
            else:
                self.log.append(f"bounds {name} {b['left']},{b['top']},{b['width']},{b['height']}")
            return {}
        if cmd == "Browser.getWindowBounds":
            name = {1: "main", 2: "notes"}[params["windowId"]]
            return {"bounds": {"windowState": self.state[name]}}
        if cmd == "Page.bringToFront":
            self.log.append(f"bringToFront {self.current}")
            return {}
        raise AssertionError(cmd)

    def execute_script(self, js):
        w, h = self.sizes.get(self.current, [0, 0])
        sw, sh = self.screens.get(self.current, [0, 0])
        if self.state.get(self.current) != "fullscreen":
            h = min(h, sh - 120)                      # a normal window never fills its screen
        return [w, h, sw, sh]

    def get(self, url):
        self.log.append(f"get {url}")

    def find_elements(self, by, css):
        from mac_slides import MENU, PRESENTER_ITEM, SHOW_FRAME
        if css == MENU:
            return [_El(self, "MENU")]
        if css == PRESENTER_ITEM:
            return [_El(self, "PRESENTER_ITEM")] if self.menu_open else []
        if css == SHOW_FRAME:
            return [_El(self, "FRAME")] if self.frame else []
        if css == "body":
            return [_El(self, "BODY")]
        return []

    def find_element(self, by, css):
        found = self.find_elements(by, css)
        if not found:
            raise LookupError(css)
        return found[0]

    def close(self):
        self.closed.append(self.current)
        self.log.append(f"close {self.current}")
        self.handles.remove(self.current)


def show(d, **kw):
    from mac_slides import SlidesShow
    kw.setdefault("clock", FakeClock())
    kw.setdefault("sleep", _noop)
    kw.setdefault("activate", lambda pid: True)
    return SlidesShow(d, **kw)


# ── the chromedriver ──────────────────────────────────────────────────────────

CFT = {"builds": {"158.0.8127": {"version": "158.0.8127.36", "downloads": {"chromedriver": [
    {"platform": "mac-x64", "url": "https://x/mac-x64.zip"},
    {"platform": "mac-arm64", "url": "https://x/mac-arm64.zip"}]}}}}


def test_driver_url_picks_mac_arm64():
    from mac_slides import driver_url
    assert driver_url(CFT, "158.0.8127.37") == "https://x/mac-arm64.zip"


def test_driver_url_for_an_unknown_build_says_so():
    from mac_slides import driver_url
    try:
        driver_url(CFT, "160.0.1.2")
    except RuntimeError as exc:
        assert "160.0.1.2" in str(exc)
    else:
        raise AssertionError("no error")


def _zip_with(name: str, data: bytes) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(name, data)
    return buf.getvalue()


class _Fetch:
    def __init__(self, table):
        self.table, self.count = table, 0

    def __call__(self, url, timeout=None):
        self.count += 1
        return io.BytesIO(self.table[url])


def test_ensure_driver_downloads_once():
    from mac_slides import CFT_JSON_URL, ensure_driver
    with tempfile.TemporaryDirectory() as sup:
        fetch = _Fetch({CFT_JSON_URL: json.dumps(CFT).encode(),
                        "https://x/mac-arm64.zip": _zip_with("chromedriver-mac-arm64/chromedriver", b"#!bin")})
        p = ensure_driver(sup, "158.0.8127.37", fetch=fetch)
        assert p == os.path.join(sup, "chromedriver", "158.0.8127", "chromedriver")
        with open(p, "rb") as f:
            assert f.read() == b"#!bin"
        assert ensure_driver(sup, "158.0.8127.37", fetch=fetch) == p
        assert fetch.count == 2


def test_resign_signs_ad_hoc():
    from mac_slides import resign
    seen = []
    resign("/s/chromedriver", run=lambda args, **kw: seen.append(args) or type("D", (), {"returncode": 0})())
    assert seen == [["codesign", "--force", "--sign", "-", "/s/chromedriver"]]


def test_chrome_options_hide_the_full_screen_toolbar():
    from mac_slides import chrome_options
    opts = chrome_options("/p/ChromeProfile")
    assert "--user-data-dir=/p/ChromeProfile" in opts.arguments
    assert opts.experimental_options["prefs"] == {"browser.show_fullscreen_toolbar": False}


def test_chrome_version_missing_chrome_is_none():
    from mac_slides import chrome_version
    assert chrome_version(os.path.join(tempfile.gettempdir(), "No Such Chrome.app")) is None


# ── the show start ────────────────────────────────────────────────────────────

def test_start_with_presenter_view_order():
    d = FakeDriver()
    woke = []
    show(d, activate=woke.append).start(URL, OUT, PRES, True)
    assert d.log == ["normal main", "bounds main -1920,0,1920,1080", "get " + URL + "/edit", "click MENU",
                     "click PRESENTER_ITEM", "bounds notes 0,0,1512,982", "fullscreen notes", "fullscreen main",
                     "bringToFront main"], d.log
    assert woke == [4321]
    assert d.current == "main"


def test_start_retries_the_present_menu_once_then_shows_slides_only():
    notes = []
    d = FakeDriver(menu_fails=2)
    show(d, notice=notes.append).start(URL, OUT, PRES, True)
    assert d.clicks.count("MENU") == 2
    assert "fullscreen main" in d.log and d.log[-1] == "bringToFront main"
    assert "fullscreen notes" not in d.log
    assert notes == ["Google's presenter view didn't open: showing the slides only"]


def test_start_menu_works_on_the_second_try():
    notes = []
    d = FakeDriver(menu_fails=1)
    show(d, notice=notes.append).start(URL, OUT, PRES, True)
    assert d.clicks.count("MENU") == 2 and "fullscreen notes" in d.log and notes == []


def test_start_without_presenter_view_fills_the_output_screen():
    d = FakeDriver()
    show(d).start(URL, OUT, PRES, False)
    assert "click MENU" not in d.log
    assert d.log[-2:] == ["fullscreen main", "bringToFront main"]


def test_start_asks_full_screen_again_once_after_6_s():
    d = FakeDriver(sizes={"main": [1920, 900]})       # never reaches the screen's height
    show(d, clock=FakeClock(step=1)).start(URL, OUT, PRES, False)
    assert d.log.count("fullscreen main") == 2


def test_start_a_plain_link_is_not_changed():
    d = FakeDriver()
    show(d).start("https://example.com/agenda", OUT, PRES, True)
    assert "get https://example.com/agenda" in d.log and "click MENU" not in d.log


# ── keys and parking ──────────────────────────────────────────────────────────

def test_keys_go_into_the_show_frame():
    d = FakeDriver(frame=True)
    s = show(d)
    s.keys("next")
    s.keys("prev")
    s.keys("goto", 3)
    assert d.keys == [("frame", Keys.RIGHT), ("frame", Keys.LEFT), ("frame", "3"), ("frame", Keys.ENTER)]


def test_keys_fall_back_to_the_page():
    d = FakeDriver(frame=False)
    show(d).keys("next")
    assert d.keys == [("body", Keys.RIGHT)]


def test_park_closes_the_speaker_window_and_minimizes():
    d = FakeDriver()
    s = show(d)
    s.start(URL, OUT, PRES, True)
    d.log.clear()
    s.park()
    assert d.log == ["close notes", "normal main", "minimized main", "get about:blank"], d.log
    assert d.handles == ["main"]


@mac_gui_only
def test_real_slides_show():
    from mac_slides import SlidesShow, launch
    from monitors import list_monitors
    url = os.environ.get("SQ_TEST_SLIDES_URL")
    assert url, "set SQ_TEST_SLIDES_URL to a Google Slides link"
    mons = list_monitors()
    main = [m for m in mons if m.is_primary][0]
    out = ([m for m in mons if not m.is_primary] or [main])[0]
    sup = os.path.expanduser("~/Library/Application Support/SlideQueue")
    profile = os.environ.get("SQ_TEST_CHROME_PROFILE", os.path.join(sup, "ChromeProfile"))
    d = launch(profile, sup)
    try:
        s = SlidesShow(d, notice=print)
        s.start(url, (out.x, out.y, out.width, out.height), (main.x, main.y, main.width, main.height), True)
        states = []
        for h in d.window_handles:
            d.switch_to.window(h)
            wid = d.execute_cdp_cmd("Browser.getWindowForTarget", {})["windowId"]
            states.append(d.execute_cdp_cmd("Browser.getWindowBounds", {"windowId": wid})["bounds"]["windowState"])
        assert states == ["fullscreen", "fullscreen"], states
        s.keys("next")
        s.keys("goto", 3)
        s.park()
    finally:
        d.quit()


if __name__ == "__main__":
    sys.exit(run_tests(globals(), sys.argv[1:], "MAC-SLIDES"))
