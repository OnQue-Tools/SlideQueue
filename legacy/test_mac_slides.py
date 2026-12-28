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
        if self.name == "MENU":                        # Google draws no menu in a page that is hidden
            self.d.menu_open = self.d.menu_fails <= 0 and self.d.hidden_reads <= 0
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

    def __init__(self, sizes=None, screens=None, menu_fails=0, frame=True, browser_pid=4321, hidden_reads=0):
        self.hidden_reads = hidden_reads               # the page says "hidden" this many times it is asked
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
        self.arrows = []                               # (window, "body" or "frame") the arrow script went into
        self.later = []                                # windows it was set for, for the pages they load next
        self._url = "about:blank"

    @property
    def current_url(self):                             # Google's notes window is a slideshow page of the same deck
        return self._url.rsplit("/", 1)[0] + "/present?slide=id.p1" if self.current == "notes" else self._url

    @current_url.setter
    def current_url(self, url):
        self._url = url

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
        if cmd == "Page.addScriptToEvaluateOnNewDocument":
            import web_decks
            assert params["source"] == web_decks._ARROWS_LATER
            self.later.append(self.current)
            return {"identifier": "1"}
        if cmd == "Page.bringToFront":
            self.log.append(f"bringToFront {self.current}")
            return {}
        raise AssertionError(cmd)

    def execute_script(self, js):
        import web_decks
        if js == web_decks._SHOW_FRAME:                # the show inside Google's editor, once it was started
            started = "click PRESENTER_ITEM" in self.log and self.current == "main" and self.where == "body"
            return _El(self, "FRAME") if started and self.frame else None
        if js == web_decks._ARROWS:
            self.arrows.append((self.current, self.where))
            return "on"
        import mac_slides
        if js == getattr(mac_slides, "_VISIBLE", "return document.visibilityState"):
            self.hidden_reads -= 1
            return "hidden" if self.hidden_reads >= 0 else "visible"
        w, h = self.sizes.get(self.current, [0, 0])
        sw, sh = self.screens.get(self.current, [0, 0])
        if self.state.get(self.current) != "fullscreen":
            h = min(h, sh - 120)                      # a normal window never fills its screen
        return [w, h, sw, sh]

    def get(self, url):
        self.log.append(f"get {url}")
        self.current_url = url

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
    kw.setdefault("on_screen", lambda pid: False)         # macOS took the window off the screen at once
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


def test_chrome_options_keep_the_macs_menu_bar_off_the_show():
    """A Mac can be set to keep its menu bar in full screen (the owner's is): Chrome's full screen then has
    "Chrome File Edit View ..." above the slide on the Output (seen 2026-12-27). The setting is given to
    SlideQueue's Chrome as a launch argument, for that process only: the key, then at once its value."""
    from mac_slides import chrome_options
    args = chrome_options("/tmp/profile").arguments
    at = args.index("-AppleMenuBarVisibleInFullscreen")
    assert args[at + 1] == "about:blank", args


def test_chrome_options_keep_a_covered_window_awake():
    """The background between talks covers the whole Output, SlideQueue's Chrome window under it included.
    macOS then tells Chrome the window cannot be seen, Chrome calls its page hidden, and Google's editor draws
    no Present menu in a hidden page: after the first deck every Google deck took 24 s to come up and came
    without Presenter view (the owner's Mac, 2026-12-27; measured: page "hidden" for the whole wait, and
    "visible" with this switch)."""
    from mac_slides import chrome_options
    assert "--disable-backgrounding-occluded-windows" in chrome_options("/tmp/profile").arguments


def test_chrome_version_missing_chrome_is_none():
    from mac_slides import chrome_version
    assert chrome_version(os.path.join(tempfile.gettempdir(), "No Such Chrome.app")) is None


# ── the show start ────────────────────────────────────────────────────────────

def test_the_present_menu_waits_for_a_page_that_is_still_hidden():
    """Chrome's window takes about half a second to come back from the Dock and its page is hidden until
    then. Google's editor, loaded from the cache, was ready sooner: the Present menu was clicked in a hidden
    page, opened nothing, and the start lost 10 s on the first try (measured 2026-12-27)."""
    d = FakeDriver(hidden_reads=3)
    s = show(d)
    s.start(URL, OUT, PRES, True)
    assert d.clicks == ["MENU", "PRESENTER_ITEM"], d.clicks
    assert s.notes_open


def test_the_present_menu_is_tried_anyway_when_the_page_stays_hidden():
    said = []
    d = FakeDriver(hidden_reads=10 ** 6)
    s = show(d, notice=said.append)
    s.start(URL, OUT, PRES, True)                         # no error: the slides alone
    assert "MENU" in d.clicks and not s.notes_open
    assert said and "presenter view" in said[0].lower(), said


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
    # never Google's editor on the output (build 9): the deck is opened as a slideshow instead
    assert d.log.index("get " + URL + "/present") > d.log.index("get " + URL + "/edit")
    assert d.log.index("get " + URL + "/present") < d.log.index("fullscreen main")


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
    # Presenter view off: Google's slideshow, not its editor (which is what "/edit" alone shows; build 9)
    assert "get " + URL + "/present" in d.log and "get " + URL + "/edit" not in d.log, d.log


def test_start_makes_right_the_next_key_in_the_show_and_in_the_notes_window():
    # In a right-to-left page (Hebrew) Google takes the Right arrow as back. With presenter view the show runs
    # in a frame of Google's editor: the script goes into each window's page and into that frame (in the
    # editor's own page it does nothing, test_google_arrows.py), and it is set for the page each window loads
    # next: Google's notes window is still empty at this moment. All before Chrome is brought to the front.
    d = FakeDriver()
    woke = []
    s = show(d, activate=lambda pid: woke.append(list(d.arrows)) or True)
    s.start(URL, OUT, PRES, True)
    assert d.arrows == [("main", "body"), ("main", "frame"), ("notes", "body")], d.arrows
    assert d.later == ["main", "notes"], d.later
    assert woke == [d.arrows], woke
    assert d.current == "main" and d.where == "body"
    s.park()
    s.start(URL, OUT, PRES, True)                      # the next deck in the same window: not set for it twice
    assert d.later.count("main") == 1, d.later


def test_start_without_presenter_view_makes_right_the_next_key_in_the_slideshow_page():
    d = FakeDriver()
    show(d).start(URL, OUT, PRES, False)
    assert d.arrows == [("main", "body")], d.arrows


def test_start_a_plain_link_keeps_its_own_keys():
    d = FakeDriver()
    show(d).start("https://example.com/talk", OUT, PRES, True)
    assert d.arrows == [], d.arrows


def test_start_goes_on_when_the_arrow_script_is_refused():
    import web_decks
    d = FakeDriver()
    real = web_decks.right_is_next
    web_decks.right_is_next = lambda driver: (_ for _ in ()).throw(RuntimeError("refused"))
    try:
        woke = []
        show(d, activate=lambda pid: woke.append(pid) or True).start(URL, OUT, PRES, False)
        assert woke == [4321] and "fullscreen main" in d.log
    finally:
        web_decks.right_is_next = real


def test_start_asks_full_screen_again_once_after_6_s():
    d = FakeDriver(sizes={"main": [1920, 900]})       # never reaches the screen's height
    show(d, clock=FakeClock(step=1)).start(URL, OUT, PRES, False)
    assert d.log.count("fullscreen main") == 2


def test_start_a_plain_link_is_not_changed():
    d = FakeDriver()
    show(d).start("https://example.com/agenda", OUT, PRES, True)
    assert "get https://example.com/agenda" in d.log and "click MENU" not in d.log


# ── keys and parking ──────────────────────────────────────────────────────────

# ── Google's notes window: a deck's saved view (1.16.0) ───────────────────────
# Reading and setting it is web_decks' (page script only, measured on Windows, test_web_decks.py); here: that
# the Mac's show knows whether the window is there and hands the driver over standing on the slides window.

def _notes_calls(monkey):
    import web_decks
    calls = []
    old = web_decks.read_notes_view, web_decks.apply_notes_view
    web_decks.read_notes_view = lambda d: calls.append(("read", d.current)) or {"zoom": 2, "split": 0.4}
    web_decks.apply_notes_view = lambda d, view: calls.append(("apply", d.current, dict(view))) or monkey
    return calls, lambda: (setattr(web_decks, "read_notes_view", old[0]), setattr(web_decks, "apply_notes_view", old[1]))


def test_the_show_knows_whether_googles_notes_window_is_open():
    d = FakeDriver()
    s = show(d)
    assert s.notes_open is False
    s.start(URL, OUT, PRES, True)
    assert s.notes_open is True
    s.park()
    assert s.notes_open is False
    s.start(URL, OUT, PRES, False)                       # presenter view off: slides only
    assert s.notes_open is False
    s2 = show(FakeDriver(menu_fails=2), notice=_noop)   # Google's presenter view did not open
    s2.start(URL, OUT, PRES, True)
    assert s2.notes_open is False


def test_the_notes_view_is_read_and_set_from_the_slides_window():
    calls, undo = _notes_calls(True)
    try:
        d = FakeDriver()
        s = show(d)
        s.start(URL, OUT, PRES, True)
        d.current = "notes"                              # wherever the driver was left
        assert s.read_view() == {"zoom": 2, "split": 0.4}
        d.current = "notes"
        assert s.apply_view({"zoom": 3, "split": 0.5}) is True
        assert calls == [("read", "main"), ("apply", "main", {"zoom": 3, "split": 0.5})], calls
        assert d.current == "main"                       # slide keys go to the slides window
    finally:
        undo()


def test_without_a_notes_window_there_is_no_view():
    calls, undo = _notes_calls(True)
    try:
        s = show(FakeDriver())
        s.start(URL, OUT, PRES, False)
        assert s.read_view() is None and s.apply_view({"zoom": 3}) is False and calls == []
    finally:
        undo()


def test_keys_go_into_the_show_frame():
    d = FakeDriver(frame=True)
    s = show(d)
    s.keys("next")
    s.keys("prev")
    s.keys("goto", 3)
    # Page Down / Up, as on Windows: Google swaps the arrow keys when its page is right-to-left (Hebrew), so
    # with arrows Next went back on the owner's Mac (2026-12-27). Page Down is forward in every language.
    assert d.keys == [("frame", Keys.PAGE_DOWN), ("frame", Keys.PAGE_UP), ("frame", "3"), ("frame", Keys.ENTER)]


def test_keys_fall_back_to_the_page():
    d = FakeDriver(frame=False)
    s = show(d)
    s.start("https://example.com/agenda", OUT, PRES, False)
    s.keys("next")
    s.keys("prev")
    assert d.keys == [("body", Keys.RIGHT), ("body", Keys.LEFT)]          # any other page: the arrows


def test_keys_for_googles_slideshow_page_are_page_down_and_up():
    d = FakeDriver(frame=False)                    # Presenter view off: the page itself is the show
    s = show(d)
    s.start(URL, OUT, PRES, False)
    s.keys("next")
    s.keys("prev")
    assert d.keys == [("body", Keys.PAGE_DOWN), ("body", Keys.PAGE_UP)]


def test_park_closes_the_speaker_window_and_minimizes():
    d = FakeDriver()
    s = show(d)
    s.start(URL, OUT, PRES, True)
    d.log.clear()
    s.park()
    assert d.log == ["close notes", "normal main", "minimized main", "get about:blank"], d.log
    assert d.handles == ["main"]


def test_park_minimizes_again_until_macos_has_taken_the_window_off_the_screen():
    # macOS drops a minimize that comes while the window is still leaving full screen (0.6 s on macOS 27.2):
    # Chrome's empty window stayed on the Output after a Google deck was cleared, 3 times of 3 (the owner,
    # 2026-12-27). Chrome reports the same state whatever the window does, so the window server is asked.
    d = FakeDriver()
    asked, naps = [], []
    still = iter([True, True, True, False])

    def on_screen(pid):
        asked.append(pid)
        return next(still)
    s = show(d, on_screen=on_screen, sleep=naps.append)
    s.start(URL, OUT, PRES, True)
    d.log.clear()
    del naps[:]
    s.park()
    assert d.log == ["close notes", "normal main", "minimized main", "get about:blank",
                     "minimized main", "minimized main", "minimized main"], d.log
    assert asked == [4321] * 4, asked
    assert len(naps) == 3 and all(0 < n <= 0.5 for n in naps), naps      # a pause before each new try


def test_a_window_already_put_away_is_left_alone():
    """Every Arm clears the deck before it once more. Chrome's window, already minimized, came back out of the
    Dock to be minimized again, and the start a moment later met a window still on its way (1.2 s of every
    start, 2026-12-27)."""
    d = FakeDriver()
    s = show(d)
    s.start(URL, OUT, PRES, True)
    s.park()
    del d.log[:]
    s.park()
    assert d.log == [], d.log


def test_a_window_is_put_away_again_after_the_next_show():
    d = FakeDriver()
    s = show(d)
    s.start(URL, OUT, PRES, False)
    s.park()
    s.start(URL, OUT, PRES, False)
    del d.log[:]
    s.park()
    assert d.log == ["normal main", "minimized main", "get about:blank"], d.log


def test_a_window_that_stayed_on_a_screen_is_put_away_again():
    d = FakeDriver()
    s = show(d, on_screen=lambda pid: True)               # macOS never takes it away: park gives up
    s.start(URL, OUT, PRES, False)
    s.park()
    del d.log[:]
    s.park()
    assert d.log[:2] == ["normal main", "minimized main"], d.log


def test_park_gives_up_on_a_window_that_never_goes_and_does_not_fail():
    d = FakeDriver()
    s = show(d, on_screen=lambda pid: True)
    s.start(URL, OUT, PRES, False)
    d.log.clear()
    s.park()                                             # ends, by the clock
    again = d.log.count("minimized main")
    assert 3 <= again <= 60, again
    assert d.log[-1] == "minimized main" and "get about:blank" in d.log, d.log


def test_a_window_on_a_screen_is_a_real_window_of_this_chrome():
    from mac_slides import window_on_screen

    def win(pid, layer, w, h):
        return {"kCGWindowOwnerPID": pid, "kCGWindowLayer": layer, "kCGWindowBounds": {"X": -800, "Y": 30, "Width": w, "Height": h}}
    assert window_on_screen(7, [win(7, 0, 800, 570)]) is True
    assert window_on_screen(7, [win(8, 0, 800, 570)]) is False          # another program's (his own Chrome)
    assert window_on_screen(7, [win(7, 0, 800, 41), win(7, 999, 368, 50)]) is False   # a bar, a tooltip
    assert window_on_screen(7, []) is False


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
        from mac_slides import window_on_screen
        assert window_on_screen(d.browser_pid) is False, "Chrome's window stayed on a screen after the park"
    finally:
        d.quit()


if __name__ == "__main__":
    sys.exit(run_tests(globals(), sys.argv[1:], "MAC-SLIDES"))
