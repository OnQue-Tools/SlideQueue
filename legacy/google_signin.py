"""
google_signin.py — sign in to Google for Slides decks that aren't public.

Google can refuse a sign-in inside a browser that a program drives, which is what SlideQueue shows decks in.
So the operator signs in through an ordinary Chrome window on SlideQueue's own profile folder. When that window is
closed, SlideQueue's browser starts on the same folder and is signed in too, also after a restart.

Chrome can't run two browsers on one profile: SlideQueue's lets go of it before the window opens.

On a Mac (1.16.0) closing a Chrome window does not end Chrome, so "the window was closed" is seen by watching
that Chrome's windows (wait_closed), and that Chrome is then asked to quit as Command-Q would.
"""
from __future__ import annotations

import os
import subprocess
import threading
import time

import sys

if sys.platform == "darwin":
    import player_mac as player
else:
    import player

SIGN_IN_URL = "https://accounts.google.com"


def default_profile(platform: str = sys.platform, app_data=None) -> str:
    """SlideQueue's own Chrome profile folder. On a Mac it is the one player_mac uses, in the app's folder."""
    if platform == "darwin":
        if app_data is None:
            from paths import app_data_dir as app_data
        return os.path.join(app_data(), "ChromeProfile")
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(base, "SlideQueue", "ChromeProfile")


def _everyday_profile(path: str, platform: str = sys.platform, home=None) -> bool:
    if platform == "darwin":
        everyday = (home or os.path.expanduser("~")).rstrip("/") + "/Library/Application Support/Google/Chrome"
        mine = str(path).replace("\\", "/").rstrip("/")
        return mine.lower() == everyday.lower() or mine.lower().startswith(everyday.lower() + "/")
    base = os.environ.get("LOCALAPPDATA")
    if not base:
        return False
    everyday = os.path.normcase(os.path.join(base, "Google", "Chrome", "User Data"))
    mine = os.path.normcase(os.path.abspath(path))
    return mine == everyday or mine.startswith(everyday + os.sep)


# ── a Mac: when is "that window" closed? ───────────────────────────────────────────────────────────────────
class WindowWatch:
    """Tells when the browser windows of one Chrome are closed. A window counts once it was seen on screen;
    it is closed when the system no longer lists it at all (minimised, or on another desktop, it still is)."""

    def __init__(self) -> None:
        self._seen: set = set()

    def closed(self, listed: set, on_screen: set) -> bool:
        self._seen |= set(on_screen)
        return bool(self._seen) and not (self._seen & set(listed))


def browser_windows(pid: int) -> tuple:
    """(every window id of that process, the ones on screen that are a browser window). Mac only. The list
    carries no window titles, so it needs no Screen Recording permission."""
    import Quartz
    listed, on_screen = set(), set()
    for w in Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionAll, Quartz.kCGNullWindowID) or []:
        if int(w.get("kCGWindowOwnerPID", 0)) != int(pid):
            continue
        number = int(w.get("kCGWindowNumber", 0))
        listed.add(number)
        bounds = w.get("kCGWindowBounds") or {}
        if (w.get("kCGWindowIsOnscreen") and int(w.get("kCGWindowLayer", 1)) == 0
                and int(bounds.get("Height", 0)) > 100 and int(bounds.get("Width", 0)) > 100):
            on_screen.add(number)
    return listed, on_screen


def quit_app(pid: int) -> bool:
    """Ask that program to quit as Command-Q would (it writes its profile first). Mac only."""
    try:
        from AppKit import NSRunningApplication
        app = NSRunningApplication.runningApplicationWithProcessIdentifier_(int(pid))
        return bool(app is not None and app.terminate())
    except Exception:                                              # noqa: BLE001
        return False


def wait_closed(proc, windows=browser_windows, quit_app=quit_app, sleep=time.sleep) -> None:
    """Return once the Chrome *proc* has ended: by itself (Command-Q), or because its window was closed and
    it was then asked to quit. Gone for two looks in a row, so a window that is redrawn is not a close. A
    Chrome that does not quit when asked is ended (terminate, then kill)."""
    watch, gone = WindowWatch(), 0
    while proc.poll() is None:
        try:
            listed, on_screen = windows(proc.pid)
        except Exception:                                          # noqa: BLE001  cannot look: wait for the exit
            sleep(0.5)
            continue
        gone = gone + 1 if watch.closed(listed, on_screen) else 0
        if gone >= 2:
            break
        sleep(0.5)
    else:
        return
    for ask, looks in ((lambda: quit_app(proc.pid), 30), (proc.terminate, 10), (proc.kill, 4)):
        try:
            ask()
        except Exception:                                          # noqa: BLE001
            pass
        for _ in range(looks):
            if proc.poll() is not None:
                return
            sleep(0.5)


def sign_in(profile: str, done, popen=subprocess.Popen) -> None:
    """Open the sign-in window; returns at once. done(ok, text) is called from a worker thread: after the
    window was closed, or straight away when it can't be opened."""
    threading.Thread(target=lambda: done(*_sign_in(profile, popen)), daemon=True).start()


def _sign_in(profile: str, popen) -> tuple:
    if _everyday_profile(profile):
        return False, "Choose a folder of its own, not your everyday Chrome profile."
    try:
        import undetected_chromedriver as uc
        chrome = uc.find_chrome_executable()
    except Exception:
        chrome = None
    if not chrome:
        return False, ("Google Chrome isn't installed on this Mac." if sys.platform == "darwin"
                       else "Google Chrome isn't installed on this PC.")
    problem = player.begin_sign_in()
    if problem:
        return False, problem
    try:
        os.makedirs(profile, exist_ok=True)
        # --disable-background-mode: closing the window ends Chrome, so its profile is free again
        proc = popen([chrome, f"--user-data-dir={profile}", "--no-first-run", "--no-default-browser-check",
                      "--disable-background-mode", "--new-window", SIGN_IN_URL])
        if sys.platform == "darwin":
            wait_closed(proc)                  # closing the window does not end Chrome on a Mac
        else:
            proc.wait()
    except OSError as exc:
        return False, f"Couldn't open Chrome: {exc}"
    finally:
        player.end_sign_in()
    player.set_chrome_profile(profile)
    player.warm_up_slides_browser()
    if player.google_signed_in():
        return True, "Signed in to Google."
    return False, "Not signed in to Google yet. Press the button to try again."
