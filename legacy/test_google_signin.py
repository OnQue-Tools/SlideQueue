"""
test_google_signin.py — signing in to Google works, is kept, and never disturbs a live deck.

    python legacy/test_google_signin.py

Reported (2026-12-16): Google sign-in didn't work, so a Google Slides deck that needs an account couldn't be
opened. Measured before the fix: SlideQueue starts its Chrome at launch with a throwaway profile, and "Sign in
to Google" reused that browser, so the chosen profile folder stayed empty and a sign-in was lost. The sign-in
page also ran inside the Chrome that SlideQueue automates, which Google can refuse.

No real Chrome is started: undetected_chromedriver and subprocess.Popen are fakes that record what was asked.

  1. a profile chosen while the browser is already running: the next deck opens in a browser on that profile
  2. the same profile: the running browser is reused
  3. signing in opens ordinary Chrome on the profile (after the automated one has let go of it); when that
     window is closed, the automated browser starts on the same profile and the account is found
  4. while the sign-in window is open, opening a Slides deck fails with a clear message, no second Chrome
  5. with a Google Slides deck on screen, signing in is refused and the deck stays
  6. the window is closed without signing in: says so
  7. no Chrome on the PC: says so
  8. the everyday Chrome profile is refused
  9. Settings: the button with an empty profile field uses, and saves, SlideQueue's own folder
"""
from __future__ import annotations

import os
import sys
import tempfile
import threading
import types

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except AttributeError:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

results = []
log = []                                     # what happened, in order
emitted = []
COOKIES = []                                 # what the automated browser finds in its profile


def check(name, cond, detail=""):
    results.append((name, bool(cond)))
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f"   ({detail})" if detail and not cond else ""), flush=True)


class Options:
    def __init__(self):
        self.arguments = []

    def add_argument(self, a):
        self.arguments.append(a)


class Driver:
    def __init__(self, options=None, **_k):
        self.profile = next((a.split("=", 1)[1] for a in options.arguments if a.startswith("--user-data-dir=")), None)
        self.url = None
        self.alive = True
        log.append(("automated", self.profile))

    def get(self, url):
        self.url = url

    def quit(self):
        self.alive = False
        log.append(("quit", self.profile))

    def execute_cdp_cmd(self, _cmd, _args):
        return {"cookies": list(COOKIES), "windowId": 1}

    @property
    def current_url(self):
        return self.url


sys.modules["undetected_chromedriver"] = types.SimpleNamespace(
    ChromeOptions=Options, Chrome=Driver, find_chrome_executable=lambda: r"C:\Chrome\chrome.exe")

import player  # noqa: E402

player._emit = lambda event, **k: emitted.append((event, k))
player._focus_slides_window = lambda *a, **k: None
player._pptx_presenter_view = False
SLIDES = "https://docs.google.com/presentation/d/x/edit"


def fresh(profile=None):
    player._shutdown_url()
    player.set_chrome_profile(profile)
    log.clear(); emitted.clear(); COOKIES.clear()


# ── 1, 2: the browser follows the profile ─────────────────────────────────────
fresh()
player.warm_up_slides_browser()
player.set_chrome_profile(r"C:\own")
player._open_url(SLIDES)
check("1. a profile chosen while the browser runs: the next deck opens in a browser on that profile",
      log == [("automated", None), ("quit", None), ("automated", r"C:\own")], str(log))
player._open_url(SLIDES)
check("2. the same profile: the running browser is reused", len(log) == 3, str(log))

try:
    import google_signin
except ImportError as exc:
    google_signin = None
    print("google_signin:", exc)


class Window:
    """Ordinary Chrome: stays open until the test closes it."""
    last = None

    def __init__(self, args, **_k):
        self.args, self.closed = args, threading.Event()
        Window.last = self
        log.append(("ordinary", next(a.split("=", 1)[1] for a in args if a.startswith("--user-data-dir="))))
        opened.set()

    def wait(self):
        self.closed.wait(5)


opened = threading.Event()
own = os.path.join(tempfile.mkdtemp(prefix="sq-signin-"), "ChromeProfile")


def start(profile=own):
    opened.clear()
    answers, done = [], threading.Event()
    google_signin.sign_in(profile, lambda ok, text: (answers.append((ok, text)), done.set()), popen=Window)
    return answers, done


if google_signin is None:
    for n in ("3", "4", "5", "6", "7", "8", "9"):
        check(f"{n}. (google_signin is missing)", False)
else:
    # ── 3, 4 ──────────────────────────────────────────────────────────────────
    fresh()
    player.warm_up_slides_browser()
    answers, done = start()
    opened.wait(5)
    check("3a. ordinary Chrome opens on the profile, after the automated one let go",
          log == [("automated", None), ("quit", None), ("ordinary", own)] and os.path.isdir(own)
          and Window.last.args[0].endswith("chrome.exe") and "https://accounts.google.com" in Window.last.args
          and not any("remote-debugging" in a for a in Window.last.args), str(log))
    n = len(log)
    player._open_url(SLIDES)
    check("4. a Slides deck while the sign-in window is open: fails with a clear message, no second Chrome",
          len(log) == n and emitted and emitted[-1][0] == "open_failed"
          and "sign" in emitted[-1][1].get("error", "").lower(), f"{log} {emitted}")
    COOKIES[:] = [{"name": "SID", "domain": ".google.com"}]
    Window.last.closed.set()
    done.wait(5)
    check("3b. when it's closed, the automated browser starts on the same profile and finds the account",
          log[-1] == ("automated", own) and answers and answers[0][0] is True, f"{log} {answers}")

    # ── 5 ─────────────────────────────────────────────────────────────────────
    fresh(own)
    player._open_url(SLIDES)
    before = list(log)
    answers, done = start()
    done.wait(5)
    check("5a. with a Slides deck on screen, signing in is refused and the deck stays",
          log == before and answers and answers[0][0] is False and "clear the screen" in answers[0][1].lower(),
          f"{log} {answers}")
    player._close_url()
    answers, done = start()
    check("5b. once the screen is cleared it goes ahead", opened.wait(5), str(answers))

    # ── 6 ─────────────────────────────────────────────────────────────────────
    COOKIES[:] = [{"name": "NID", "domain": ".google.com"}]
    Window.last.closed.set()
    done.wait(5)
    check("6. closed without signing in: says so", answers and answers[0][0] is False
          and "not signed in" in answers[0][1].lower(), str(answers))

    # ── 7, 8 ──────────────────────────────────────────────────────────────────
    uc = sys.modules["undetected_chromedriver"]
    fresh(own)
    uc.find_chrome_executable = lambda: None
    answers, done = start()
    done.wait(5)
    check("7. no Chrome on the PC: says so", answers and answers[0][0] is False and "Chrome" in answers[0][1]
          and not any(x[0] == "ordinary" for x in log), str(answers))
    uc.find_chrome_executable = lambda: r"C:\Chrome\chrome.exe"
    answers, done = start(os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\User Data"))
    done.wait(5)
    check("8. the everyday Chrome profile is refused", answers and answers[0][0] is False
          and not any(x[0] == "ordinary" for x in log), str(answers))

    # ── 9: the Settings button ────────────────────────────────────────────────
    from test_layout import close, pump  # noqa: E402
    from test_settings_fit import buttons, make  # noqa: E402
    asked = []
    google_signin.sign_in = lambda profile, done, **_k: asked.append((profile, done))
    old_open, player._open_url = player._open_url, lambda url, view=None: asked.append((url, None))
    u = make()
    before = set(u._root.winfo_children())
    u._open_settings()
    pump(u)
    dlg = (set(u._root.winfo_children()) - before).pop()
    next(b for b in buttons(dlg, []) if b.cget("text") == "Sign in to Google").invoke()
    pump(u)
    for _ in range(20):                      # the old button opened the page from a thread
        if asked:
            break
        threading.Event().wait(0.05)
    want = google_signin.default_profile()
    check("9. Settings, empty profile field: uses and saves SlideQueue's own folder",
          asked and asked[0][0] == want and u._controller.config.get("chrome_profile_path") == want,
          f"{asked} {u._controller.config}")
    player._open_url = old_open
    dlg.destroy()
    close(u)

print()
ok = all(v for _, v in results)
print(f"GOOGLE-SIGNIN {'PASS' if ok else 'FAIL'}: {sum(v for _, v in results)}/{len(results)}", flush=True)
sys.stdout.flush()
os._exit(0 if ok else 1)
