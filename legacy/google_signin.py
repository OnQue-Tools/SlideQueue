"""
google_signin.py — sign in to Google for Slides decks that aren't public.

Google can refuse a sign-in inside a browser that a program drives, which is what SlideQueue shows decks in.
So the operator signs in through an ordinary Chrome window on SlideQueue's own profile folder. When that window is
closed, SlideQueue's browser starts on the same folder and is signed in too, also after a restart.

Chrome can't run two browsers on one profile: SlideQueue's lets go of it before the window opens.
"""
from __future__ import annotations

import os
import subprocess
import threading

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


def _everyday_profile(path: str) -> bool:
    base = os.environ.get("LOCALAPPDATA")
    if not base:
        return False
    everyday = os.path.normcase(os.path.join(base, "Google", "Chrome", "User Data"))
    mine = os.path.normcase(os.path.abspath(path))
    return mine == everyday or mine.startswith(everyday + os.sep)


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
        return False, "Google Chrome isn't installed on this PC."
    problem = player.begin_sign_in()
    if problem:
        return False, problem
    try:
        os.makedirs(profile, exist_ok=True)
        # --disable-background-mode: closing the window ends Chrome, so its profile is free again
        popen([chrome, f"--user-data-dir={profile}", "--no-first-run", "--no-default-browser-check",
               "--disable-background-mode", "--new-window", SIGN_IN_URL]).wait()
    except OSError as exc:
        return False, f"Couldn't open Chrome: {exc}"
    finally:
        player.end_sign_in()
    player.set_chrome_profile(profile)
    player.warm_up_slides_browser()
    if player.google_signed_in():
        return True, "Signed in to Google."
    return False, "Not signed in to Google yet. Press the button to try again."
