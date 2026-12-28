"""
test_mac_signin.py — "Sign in to Google" in Settings works on a Mac (1.16.0; on Windows since 1.4, see
test_google_signin.py).

    python legacy/test_mac_signin.py             the rules, on any system
    SQ_GUI=1 python legacy/test_mac_signin.py    on the build Mac's desktop too: a real Chrome on a scratch profile

The flow is the Windows one: SlideQueue's own Chrome lets go of the profile, an ordinary Chrome window opens on
it, the operator signs in and closes the window, SlideQueue's Chrome starts on the same profile. One thing is
different on a Mac: closing a Chrome window does not end Chrome. So SlideQueue watches that Chrome's windows
(measured on the build Mac, Chrome 158, 2026-12-26: the browser window is the only one of its process on
screen; helper windows stay for ever) and, once the window that was seen is gone, asks that Chrome to quit as
Command-Q would, so the sign-in is written to the profile.
"""
from __future__ import annotations

import os
import subprocess
import sys
import threading
import time

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except AttributeError:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

import google_signin   # noqa: E402
import player_mac      # noqa: E402
from testkit import mac_gui_only, run_tests   # noqa: E402


def test_a_window_counts_as_closed_only_after_it_was_seen_and_is_gone():
    w = google_signin.WindowWatch()
    helpers = {1, 2, 3}
    assert not w.closed(helpers, set())                    # Chrome is starting: no window yet
    assert not w.closed(helpers | {9}, {9})                # the sign-in window is up
    assert not w.closed(helpers | {9}, set())              # minimised, or on another desktop: still there
    assert not w.closed(helpers | {9, 12}, {12})           # Google opened a second window
    assert not w.closed(helpers | {12}, {12})              # the first was closed, the second is open
    assert w.closed(helpers, set())                        # both gone: closed


class Proc:
    def __init__(self, pid=4242, quits_on=("quit",)):
        self.pid, self.code, self.quits_on, self.asked = pid, None, quits_on, []

    def poll(self):
        return self.code

    def terminate(self):
        self.asked.append("terminate")
        if "terminate" in self.quits_on:
            self.code = 0

    def kill(self):
        self.asked.append("kill")
        self.code = -9


def _wait(proc, frames):
    """Run wait_closed over made-up window lists, one per look. → the looks it took."""
    looks = []

    def windows(pid):
        assert pid == proc.pid
        looks.append(1)
        return frames[min(len(looks) - 1, len(frames) - 1)]

    def quit_app(pid):
        proc.asked.append("quit")
        if "quit" in proc.quits_on:
            proc.code = 0
        return True
    google_signin.wait_closed(proc, windows=windows, quit_app=quit_app, sleep=lambda s: None)
    return len(looks)


def test_closing_the_window_quits_that_chrome_the_gentle_way():
    proc = Proc()
    _wait(proc, [({1}, set()), ({1, 9}, {9}), ({1, 9}, {9}), ({1}, set()), ({1}, set())])
    assert proc.asked == ["quit"], proc.asked               # asked to quit as Command-Q would; nothing harsher


def test_a_window_that_flickers_away_for_one_look_is_not_a_close():
    proc = Proc()
    looks = _wait(proc, [({1, 9}, {9}), ({1}, set()), ({1, 9}, {9}), ({1, 9}, {9}), ({1}, set()), ({1}, set())])
    assert proc.asked == ["quit"] and looks >= 6, (proc.asked, looks)


def test_quitting_chrome_oneself_ends_the_wait_without_more():
    proc = Proc()
    frames = [({1, 9}, {9})] * 3

    def windows(pid):
        frames.pop()
        if not frames:
            proc.code = 0                                   # the operator pressed Command-Q
        return {1, 9}, {9}
    google_signin.wait_closed(proc, windows=windows, quit_app=lambda pid: proc.asked.append("quit"),
                              sleep=lambda s: None)
    assert proc.asked == []


def test_a_chrome_that_ignores_the_quit_is_ended_anyway():
    for quits_on, expected in ((("terminate",), ["quit", "terminate"]), ((), ["quit", "terminate", "kill"])):
        proc = Proc(quits_on=quits_on)
        _wait(proc, [({1, 9}, {9}), ({1}, set())])
        assert proc.asked == expected, (quits_on, proc.asked)


def test_the_everyday_chrome_profile_of_a_mac_is_refused():
    home = "/Users/op"
    every = google_signin._everyday_profile
    assert every("/Users/op/Library/Application Support/Google/Chrome", platform="darwin", home=home)
    assert every("/Users/op/Library/Application Support/Google/Chrome/Default", platform="darwin", home=home)
    assert not every("/Users/op/Library/Application Support/SlideQueue/ChromeProfile", platform="darwin", home=home)
    assert not every("/Users/op/Library/Application Support/Google/ChromeOther", platform="darwin", home=home)


class Show:
    """A stand-in for mac_slides.SlidesShow."""

    def __init__(self, cookies=()):
        self.quits = 0
        self._d = self
        self.cookies = list(cookies)

    def quit(self):
        self.quits += 1

    def execute_cdp_cmd(self, cmd, args):
        assert cmd == "Network.getAllCookies"
        return {"cookies": self.cookies}


def _player():
    p = player_mac
    keep = (p._slides, p._current_type, p._signing_in)
    p._signing_in = False

    def restore():
        p._slides, p._current_type, p._signing_in = keep
    return p, restore


def test_signing_in_takes_the_profile_from_slidequeues_chrome_and_gives_it_back():
    p, restore = _player()
    try:
        show = p._slides = Show()
        p._current_type = ""
        assert p.begin_sign_in() is None
        assert show.quits == 1 and p._slides is None, "SlideQueue's Chrome still holds the profile"
        assert p.begin_sign_in() == "The sign-in window is already open."
        p.end_sign_in()
        assert p.begin_sign_in() is None
        p.end_sign_in()
    finally:
        restore()


def test_with_a_web_deck_on_screen_signing_in_is_refused_and_the_deck_stays():
    p, restore = _player()
    try:
        show = p._slides = Show()
        p._current_type = "url"
        assert p.begin_sign_in() == "Clear the screen first: a Google Slides deck is on it."
        assert show.quits == 0 and p._slides is show and not p._signing_in
    finally:
        restore()


def test_while_the_sign_in_window_is_open_no_second_chrome_is_started():
    p, restore = _player()
    events = []
    keep = (p._event_cb, p._make_slides, p._chrome_version)
    try:
        p._event_cb = events.append
        p._make_slides = lambda: (_ for _ in ()).throw(AssertionError("a second Chrome was started"))
        p._chrome_version = lambda: "158"
        p._slides, p._current_type = None, ""
        assert p.begin_sign_in() is None
        p.warm_up_slides_browser()                          # the warm-up waits for the sign-in to end
        p._open_url("https://docs.google.com/presentation/d/abc/edit")
        failed = [e for e in events if e.get("type") == "open_failed"]
        assert len(failed) == 1 and "sign-in window is open" in failed[0]["error"], events
    finally:
        p._event_cb, p._make_slides, p._chrome_version = keep
        restore()


def test_the_account_is_found_in_the_profile_afterwards():
    p, restore = _player()
    try:
        p._slides = Show([{"name": "SID", "domain": ".google.com"}])
        assert p.google_signed_in() is True
        p._slides = Show([{"name": "NID", "domain": ".google.com"}, {"name": "SID", "domain": ".example.com"}])
        assert p.google_signed_in() is False
        p._slides = None
        assert p.google_signed_in() is False
    finally:
        restore()


@mac_gui_only
def test_a_real_chrome_window_is_opened_noticed_closed_and_quit():
    """On the build Mac: an ordinary Chrome of this test's own on a scratch profile. Nobody signs in."""
    import shutil
    import tempfile
    from types import SimpleNamespace
    profile = tempfile.mkdtemp(prefix="sq-signin-test-")
    calls, procs = [], []
    keep = google_signin.player
    google_signin.player = SimpleNamespace(
        begin_sign_in=lambda: calls.append("begin"), end_sign_in=lambda: calls.append("end"),
        set_chrome_profile=lambda path: calls.append("profile"), warm_up_slides_browser=lambda: calls.append("warm"),
        google_signed_in=lambda: False)

    def popen(args, **kw):
        procs.append(subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **kw))
        return procs[-1]
    answer = []
    try:
        t = threading.Thread(target=lambda: answer.append(google_signin._sign_in(profile, popen)), daemon=True)
        t.start()
        end = time.time() + 30
        while time.time() < end and not (procs and google_signin.browser_windows(procs[0].pid)[1]):
            time.sleep(0.3)
        assert procs and google_signin.browser_windows(procs[0].pid)[1], "no Chrome window came up"
        time.sleep(2)
        assert t.is_alive(), f"it did not wait for the window to be closed: {answer}"
        pid = procs[0].pid
        from AppKit import NSRunningApplication
        NSRunningApplication.runningApplicationWithProcessIdentifier_(pid).activateWithOptions_(2)
        time.sleep(1)
        subprocess.run(["osascript", "-e", 'tell application "System Events" to tell (first process whose unix id '
                        f'is {pid}) to keystroke "w" using command down'], capture_output=True, timeout=20)
        t.join(30)
        assert not t.is_alive(), "closing the window was not noticed"
        assert procs[0].poll() is not None, "that Chrome is still running"
        assert answer == [(False, "Not signed in to Google yet. Press the button to try again.")], answer
        assert calls == ["begin", "end", "profile", "warm"], calls
        assert not os.path.lexists(os.path.join(profile, "SingletonLock")), "Chrome did not quit cleanly"
    finally:
        google_signin.player = keep
        for pr in procs:
            if pr.poll() is None:
                pr.kill()
        shutil.rmtree(profile, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(run_tests(globals(), sys.argv[1:], "MAC-SIGNIN"))
