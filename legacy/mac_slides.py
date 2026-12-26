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
                 notice: Callable[[str], None] = print, activate: Callable[[int], bool] = activate_pid) -> None:
        self._d = driver
        self._clock = clock
        self._sleep = sleep
        self._notice = notice
        self._activate = activate
        self._main = driver.current_window_handle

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
        d.switch_to.window(self._main)
        win = self._win()
        self._bounds(win, {"windowState": "normal"})
        self._bounds(win, {"left": out[0], "top": out[1], "width": out[2], "height": out[3]})
        url = normalise_url(url)
        d.get(url)
        notes = nwin = None
        if presenter_view and "docs.google.com/presentation" in url:
            notes = self._presenter_view()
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
        self._activate(getattr(d, "browser_pid", 0))

    def keys(self, action: str, n: int = 0) -> None:
        """next / prev / goto n — into the show's frame, else the page."""
        from selenium.webdriver.common.keys import Keys
        seq = {"next": [Keys.RIGHT], "prev": [Keys.LEFT]}.get(action) or [str(int(n)), Keys.ENTER]
        d = self._d
        d.switch_to.window(self._main)
        frames = d.find_elements(_CSS, SHOW_FRAME)
        if frames:
            d.switch_to.frame(frames[0])
        try:
            body = d.find_element(_CSS, "body")
            for k in seq:
                body.send_keys(k)
        finally:
            d.switch_to.default_content()

    def park(self) -> None:
        """Between shows: close Google's speaker window, minimize, blank the page."""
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

    def quit(self) -> None:
        self._d.quit()
