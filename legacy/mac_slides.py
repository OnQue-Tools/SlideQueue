"""
mac_slides.py — Google Slides links on a Mac, through a warm Chrome (undetected-chromedriver), as player.py does on
Windows, with what the owner's Mac taught us (2026-11-21, Chrome 158):

* undetected-chromedriver fetches the Intel chromedriver on Apple Silicon: the mac-arm64 driver for the installed
  Chrome build comes from Chrome for Testing (ensure_driver), and macOS kills it once undetected-chromedriver has
  patched it, so it is re-signed ad hoc (resign).
* WebDriver's fullscreen_window() fails on macOS; DevTools' Browser.setWindowBounds {windowState: "fullscreen"}
  works on any screen. The Chrome profile hides the full-screen toolbar (browser.show_fullscreen_toolbar = false),
  and Page.bringToFront after going full screen takes the keyboard focus out of the address bar, which otherwise
  keeps Chrome's tab bar and address bar down over the slide.
* Google's speaker window goes full screen on the Presenter screen too (a Chrome pop-up shows its address bar).
* Keys go into the show's frame (iframe.punch-present-iframe): sent to the page they move the editor behind it.
  Page Down / Up, not the arrows: Google swaps the arrows when its page is right-to-left (Hebrew), found on the
  owner's Mac on 2026-12-27 (build 9; Windows has used Page Down / Up since 1.9).
* Never Google's editor on the output: "/edit" alone shows the editor. With Presenter view off, or when Google's
  speaker window does not open, the deck is opened as its slideshow ("/present", build 9).
* No fixed pauses: every step waits until it has happened. macOS keeps windows partly on screen, so between shows
  the window is minimized rather than parked off-screen.
"""
from __future__ import annotations

import io
import json
import os
import plistlib
import subprocess
import time
import urllib.request
import zipfile
from typing import Callable, Optional

CHROME_APP = "/Applications/Google Chrome.app"
CFT_JSON_URL = ("https://googlechromelabs.github.io/chrome-for-testing/"
                "latest-patch-versions-per-build-with-downloads.json")
MENU = "div.docs-titlebar-button.goog-flat-menu-button-collapse-left"
PRESENTER_ITEM = "div.punch-qanda-presenter-view-menu-item-content"
SHOW_FRAME = "iframe.punch-present-iframe"
REFULLSCREEN_AFTER_S = 6.0          # a page not at its screen's size by then: ask for full screen once more
FILL_GIVE_UP_S = 20.0
PRESENT_WAIT_S = 10.0               # for Google's Present menu / its presenter-view item, per try
NEW_WINDOW_S = 6.0                  # for the speaker window to appear
STEP_S = 0.05
NOTCH_PX = 60                       # a full-screen page on a MacBook's built-in screen stops below the camera notch
_CSS = "css selector"
_PAGE_SIZE = "return [innerWidth, innerHeight, screen.width, screen.height]"
_VISIBLE = "return document.visibilityState"
VISIBLE_WAIT_S = 3.0                # for a window on its way back from the Dock (half a second on macOS 27.2)


class ChromeMissing(Exception):
    pass


def chrome_version(app: str = CHROME_APP) -> Optional[str]:
    """The installed Chrome's version ("158.0.8127.37"), None when Chrome isn't installed."""
    try:
        with open(os.path.join(app, "Contents", "Info.plist"), "rb") as f:
            return str(plistlib.load(f)["CFBundleShortVersionString"])
    except (OSError, KeyError, plistlib.InvalidFileException):
        return None


def driver_url(cft: dict, version: str) -> str:
    """The mac-arm64 chromedriver download for Chrome *version*'s build (major.minor.build)."""
    build = ".".join(version.split(".")[:3])
    try:
        for d in cft["builds"][build]["downloads"]["chromedriver"]:
            if d["platform"] == "mac-arm64":
                return d["url"]
    except KeyError:
        pass
    raise RuntimeError(f"no Mac chromedriver published for Chrome {version}")


def ensure_driver(support_dir: str, version: str, fetch=urllib.request.urlopen) -> str:
    """A chromedriver for Chrome *version*, downloaded once into <support_dir>/chromedriver/<build>/."""
    build = ".".join(version.split(".")[:3])
    folder = os.path.join(support_dir, "chromedriver", build)
    path = os.path.join(folder, "chromedriver")
    if os.path.isfile(path):
        return path
    os.makedirs(folder, exist_ok=True)
    cft = json.loads(fetch(CFT_JSON_URL, timeout=30).read())
    data = fetch(driver_url(cft, version), timeout=120).read()
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        member = next(n for n in z.namelist() if n.endswith("/chromedriver"))
        with z.open(member) as src, open(path + ".part", "wb") as dst:
            dst.write(src.read())
    os.chmod(path + ".part", 0o755)
    os.replace(path + ".part", path)
    return path


def resign(path: str, run=subprocess.run) -> None:
    """Sign the (patched) chromedriver ad hoc, or macOS kills it at start."""
    run(["codesign", "--force", "--sign", "-", path], capture_output=True, timeout=30)


def chrome_options(profile_dir: str):
    import undetected_chromedriver as uc
    opts = uc.ChromeOptions()
    opts.add_argument("--disable-infobars")
    opts.add_argument(f"--user-data-dir={profile_dir}")
    # A Mac can be set to keep its menu bar in full screen ("Automatically hide and show the menu bar: Never"):
    # Chrome's full screen then has "Chrome File Edit View ..." above the slide on the Output, 30 px of it (the
    # owner's Mac, 2026-12-27). macOS takes a setting from a program's launch arguments, for that process
    # only, as "-key value": nothing is written to the Mac's or to Chrome's settings. The value is "about:blank"
    # and not "NO" because Chrome opens every bare argument as a page ("NO" opened http://no/ in a second
    # tab); macOS reads any text that is not a yes as no (both tried on macOS 27.2, Chrome 159: the menu bar
    # stays off the full screen, and Chrome starts on one blank tab). The two must stay next to each other.
    opts.add_argument("-AppleMenuBarVisibleInFullscreen")
    opts.add_argument("about:blank")
    # The background between talks covers the whole Output, this Chrome's window under it too. macOS then
    # reports the window as not to be seen, Chrome calls its page hidden, and Google's editor draws no Present
    # menu in a hidden page: every Google deck after the first took 24 s and came without Presenter view
    # (2026-12-27; with this switch the page stays "visible" under the background, 4 starts of 4).
    opts.add_argument("--disable-backgrounding-occluded-windows")
    opts.add_experimental_option("prefs", {"browser.show_fullscreen_toolbar": False})
    return opts


def activate_pid(pid: int) -> bool:
    """Bring Chrome (by process id) to the front, so the presenter's clicker reaches the show."""
    try:
        from AppKit import NSRunningApplication
        app = NSRunningApplication.runningApplicationWithProcessIdentifier_(int(pid))
        return bool(app and app.activateWithOptions_(0))
    except Exception:                                          # noqa: BLE001
        return False


PARK_STEP_S = 0.2                   # between two tries to minimize a window that is still on a screen
PARK_GIVE_UP_S = 5.0


def window_on_screen(pid: int, windows=None) -> bool:
    """True while a real window of the Chrome with this process id (not one of its bars or tooltips) is on a
    screen, by the window server's own list. Chrome reports "maximized" whatever the window does. False when
    the list cannot be read (then nothing waits on it)."""
    try:
        if windows is None:
            import Quartz
            windows = Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionOnScreenOnly,
                                                        Quartz.kCGNullWindowID) or []
        for w in windows:
            b = w.get("kCGWindowBounds") or {}
            if (w.get("kCGWindowOwnerPID") == pid and w.get("kCGWindowLayer") == 0
                    and b.get("Width", 0) > 300 and b.get("Height", 0) > 200):
                return True
    except Exception as exc:                                   # noqa: BLE001
        print(f"[slides] window list: {exc}")
    return False


def launch(profile_dir: str, support_dir: str):
    """Start the warm Chrome for Slides links (minimized). Raises ChromeMissing without Chrome."""
    version = chrome_version()
    if not version:
        raise ChromeMissing("Google Chrome is not installed")
    import undetected_chromedriver as uc
    path = ensure_driver(support_dir, version)
    major = int(version.split(".")[0])
    uc.Patcher(executable_path=path, version_main=major).auto()     # patch it now, then sign what was patched
    resign(path)

    def make():
        return uc.Chrome(options=chrome_options(profile_dir), use_subprocess=True, version_main=major,
                         driver_executable_path=path)
    try:
        d = make()
    except Exception:                                          # noqa: BLE001
        resign(path)
        d = make()
    SlidesShow(d).park()
    return d


def normalise_url(url: str) -> str:
    """A Google Slides link as its /edit page (as player.py does); other links unchanged."""
    if "docs.google.com/presentation" in url:
        base = url.split("?")[0].split("#")[0].rstrip("/")
        for suffix in ("/edit", "/view", "/preview", "/present"):
            if base.endswith(suffix):
                base = base[: -len(suffix)]
                break
        return base + "/edit"
    return url


class SlidesShow:
    def __init__(self, driver, clock: Callable[[], float] = time.monotonic, sleep=time.sleep,
                 notice: Callable[[str], None] = print, activate: Callable[[int], bool] = activate_pid,
                 on_screen: Callable[[int], bool] = window_on_screen) -> None:
        self._d = driver
        self._on_screen = on_screen
        self._clock = clock
        self._sleep = sleep
        self._notice = notice
        self._activate = activate
        self._main = driver.current_window_handle
        self.notes_open = False        # Google's speaker window is up for the deck on the screen
        self._parked = False           # park() put the window away and no show has started since

    # ── DevTools window calls ──
    def _win(self) -> int:
        return self._d.execute_cdp_cmd("Browser.getWindowForTarget", {})["windowId"]

    def _bounds(self, win: int, bounds: dict) -> None:
        self._d.execute_cdp_cmd("Browser.setWindowBounds", {"windowId": win, "bounds": bounds})

    def _clickable(self, css: str, timeout: float):
        since = self._clock()
        while True:
            for el in self._d.find_elements(_CSS, css):
                if el.is_displayed() and el.is_enabled():
                    return el
            if self._clock() - since > timeout:
                raise TimeoutError(css)
            self._sleep(STEP_S)

    def _new_window(self, before: set) -> Optional[str]:
        since = self._clock()
        while self._clock() - since <= NEW_WINDOW_S:
            new = set(self._d.window_handles) - before
            if new:
                return new.pop()
            self._sleep(STEP_S)
        return None

    def _presenter_view(self) -> Optional[str]:
        """Choose Presenter view from the menu next to Google's Present button (one retry); the speaker
        window's handle, or None."""
        from selenium.webdriver.common.keys import Keys
        before = set(self._d.window_handles)
        for _attempt in (1, 2):
            self._await_visible()
            try:
                self._clickable(MENU, PRESENT_WAIT_S).click()
                self._clickable(PRESENTER_ITEM, PRESENT_WAIT_S).click()
            except TimeoutError:
                try:
                    self._d.find_element(_CSS, "body").send_keys(Keys.ESCAPE)   # close a half-open menu
                except Exception:                              # noqa: BLE001
                    pass
                continue
            handle = self._new_window(before)
            if handle:
                return handle
        self._notice("Google's presenter view didn't open: showing the slides only")
        return None

    def _await_visible(self) -> bool:
        """Wait while the page says it is hidden: a window coming back from the Dock is, for half a second,
        and Google opens no menu in a hidden page (a click then cost the 10 s of a whole try). Goes on after
        VISIBLE_WAIT_S either way."""
        since = self._clock()
        while True:
            try:
                if self._d.execute_script(_VISIBLE) != "hidden":
                    return True
            except Exception:                                  # noqa: BLE001  — a page that cannot say: go on
                return True
            if self._clock() - since > VISIBLE_WAIT_S:
                return False
            self._sleep(STEP_S)

    def _fill(self, handle: str, win: int) -> bool:
        """Wait until the page in *handle* fills its screen; ask for full screen once more if it stalls."""
        self._d.switch_to.window(handle)
        since, asked_again = self._clock(), False
        while True:
            iw, ih, sw, sh = self._d.execute_script(_PAGE_SIZE)
            if iw >= sw and ih >= sh - NOTCH_PX:
                return True
            waited = self._clock() - since
            if not asked_again and waited > REFULLSCREEN_AFTER_S:
                self._bounds(win, {"windowState": "fullscreen"})
                asked_again = True
            if waited > FILL_GIVE_UP_S:
                print(f"[slides] window not full screen after {FILL_GIVE_UP_S:g} s ({iw}x{ih} of {sw}x{sh})")
                return False
            self._sleep(STEP_S)

    # ── the show ──
    def start(self, url: str, out: tuple, presenter: tuple, presenter_view: bool) -> None:
        """Show *url* full screen on the Output screen *out* (x, y, w, h); for a Slides deck with presenter view,
        Google's speaker window full screen on *presenter*."""
        d = self._d
        self._parked = False
        d.switch_to.window(self._main)
        win = self._win()
        self._bounds(win, {"windowState": "normal"})
        self._bounds(win, {"left": out[0], "top": out[1], "width": out[2], "height": out[3]})
        url = normalise_url(url)
        google = "docs.google.com/presentation" in url
        notes = nwin = None
        self.notes_open = False
        if google and presenter_view:
            d.get(url)                                   # Google's editor: its Present menu has Presenter view
            notes = self._presenter_view()
        if not notes:
            import web_decks
            d.get(web_decks.address(url) if google else url)     # a deck as its slideshow, never the editor
        self.notes_open = bool(notes)
        if notes:
            d.switch_to.window(notes)
            nwin = self._win()
            self._bounds(nwin, {"left": presenter[0], "top": presenter[1], "width": presenter[2],
                                "height": presenter[3]})
            self._bounds(nwin, {"windowState": "fullscreen"})
        d.switch_to.window(self._main)
        self._bounds(win, {"windowState": "fullscreen"})
        d.execute_cdp_cmd("Page.bringToFront", {})        # the address bar gives up the focus → toolbar hides
        self._fill(self._main, win)
        if notes:
            self._fill(notes, nwin)
        d.switch_to.window(self._main)
        try:
            import web_decks
            web_decks.right_is_next(d)                    # Google's arrows in a right-to-left page (web_decks)
        except Exception as exc:                          # noqa: BLE001  — never stops the deck
            print(f"[slides] the arrow keys were left as Google has them: {exc}")
        self._activate(getattr(d, "browser_pid", 0))

    def keys(self, action: str, n: int = 0) -> None:
        """next / prev / goto n — into the show's frame, else the page. A Google show: Page Down / Up (Google
        swaps the arrows in a right-to-left page); any other page: the arrows."""
        from selenium.webdriver.common.keys import Keys
        import web_decks
        d = self._d
        d.switch_to.window(self._main)
        frames = d.find_elements(_CSS, SHOW_FRAME)
        google = bool(frames) or web_decks.is_google(getattr(d, "current_url", "") or "")
        turn = {"next": [Keys.PAGE_DOWN], "prev": [Keys.PAGE_UP]} if google else {"next": [Keys.RIGHT],
                                                                                 "prev": [Keys.LEFT]}
        seq = turn.get(action) or [str(int(n)), Keys.ENTER]
        if frames:
            d.switch_to.frame(frames[0])
        try:
            body = d.find_element(_CSS, "body")
            for k in seq:
                body.send_keys(k)
        finally:
            d.switch_to.default_content()

    # ── Google's notes window: the divider and the text size (1.16.0; web_decks has the page's part) ──
    def read_view(self) -> Optional[dict]:
        """{"zoom", "split"} of Google's speaker window as it is now, None when it is not open."""
        if not self.notes_open:
            return None
        import web_decks
        self._d.switch_to.window(self._main)             # web_decks comes back to the window it starts on
        return web_decks.read_notes_view(self._d)

    def apply_view(self, view: dict) -> bool:
        """Set Google's speaker window to a saved view; True when every part of it was reached."""
        if not self.notes_open:
            return False
        import web_decks
        self._d.switch_to.window(self._main)
        return bool(web_decks.apply_notes_view(self._d, view))

    def park(self) -> None:
        """Between shows: close Google's speaker window, minimize, blank the page. A window this already put
        away is left alone: every Arm clears the deck before it once more, and the minimized window came out
        of the Dock to be minimized again, with the next start a moment behind it."""
        if self._parked:
            return
        self.notes_open = False
        d = self._d
        for h in d.window_handles:
            if h != self._main:
                d.switch_to.window(h)
                d.close()
        d.switch_to.window(self._main)
        win = self._win()
        self._bounds(win, {"windowState": "normal"})
        self._bounds(win, {"windowState": "minimized"})
        d.get("about:blank")
        self._parked = self._put_away(win)

    def _put_away(self, win: int) -> bool:
        """macOS drops a minimize that comes while the window is still leaving full screen (0.6 s on macOS
        27.2): the empty window stayed on the Output, 3 times of 3; a minimize after that takes it away,
        every time (measured 2026-12-27). So: again, until the window server no longer has it on a screen."""
        pid = getattr(self._d, "browser_pid", 0)
        since = self._clock()
        while self._on_screen(pid):
            if self._clock() - since > PARK_GIVE_UP_S:
                print(f"[slides] Chrome's window is still on a screen {PARK_GIVE_UP_S:g} s after the deck was cleared")
                return False
            self._sleep(PARK_STEP_S)
            self._bounds(win, {"windowState": "minimized"})
        return True

    def quit(self) -> None:
        self._d.quit()
