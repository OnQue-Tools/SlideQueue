"""
test_clicker.py — the clicker moves the slide when another program is in front (1.8.8).

    python legacy/test_clicker.py

Reported at the hotel event (2026-12-20): on a PC running SlideQueue and CallTime together, a click on CallTime
leaves CallTime in front and the clicker stops moving the presentation until someone clicks on it again.
No real key is pressed here: the handlers get made-up key names.
"""
from __future__ import annotations

import os
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except AttributeError:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))

import clicker  # noqa: E402
import player  # noqa: E402

FAILS: list[str] = []


def check(cond: bool, msg: str) -> None:
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


def make():
    sent, clock = [], Clock()
    c = clicker.Clicker(lambda action, key: sent.append((action, key)), now=clock, mods_held=lambda: True)
    return c, sent, clock


def tap(c, name):
    c.key(name, True)
    c.key(name, False)


def test_page_keys_and_arrows_move_the_slide():
    c, sent, _ = make()
    for name in ("page down", "page up", "right", "left"):
        tap(c, name)
    check(sent == [("next", "page down"), ("prev", "page up"), ("next", "right"), ("prev", "left")],
          f"Page Down/Right = next, Page Up/Left = previous ({sent})")


def test_other_keys_do_nothing():
    c, sent, _ = make()
    for name in ("down", "up", "space", "enter", "esc", "f5", ".", "b", "tab"):
        tap(c, name)
    check(sent == [], f"other keys send nothing ({sent})")


def test_arrows_are_ignored_for_ten_seconds_after_typing():
    c, sent, clock = make()
    tap(c, "a")
    clock.t += 3
    tap(c, "left")
    tap(c, "right")
    check(sent == [], f"arrows 3 s after a letter are for the text box ({sent})")
    tap(c, "page down")
    check(sent == [("next", "page down")], f"Page Down counts even right after typing ({sent})")
    clock.t += 8
    tap(c, "right")
    check(sent[-1] == ("next", "right"), f"11 s after the letter the arrows count again ({sent})")
    tap(c, "5")
    tap(c, "ש")
    clock.t += 9.5
    tap(c, "right")
    check(len(sent) == 2, f"a digit or a Hebrew letter starts the quiet time too ({sent})")
    for name in (".", "space"):                       # a clicker's black-screen button sends "."
        clock.t += 20
        tap(c, name)
        tap(c, "right")
    check(len(sent) == 4, f"punctuation and space don't start it ({sent})")
    for name in ("backspace", "delete", "enter", "tab", "up", "down", "home", "end"):   # found in review
        clock.t += 20
        tap(c, name)
        tap(c, "left")
    check(len(sent) == 4, f"editing keys start the quiet time: the arrows that follow are for the text ({sent})")


def test_a_held_key_counts_once():
    c, sent, _ = make()
    for _ in range(6):
        c.key("page down", True)                     # Windows repeats the key-down while it is held
    c.key("page down", False)
    c.key("page down", True)
    check(sent == [("next", "page down")] * 2, f"held = once, pressed again = once more ({sent})")


def test_keys_with_ctrl_alt_shift_or_windows_are_ignored():
    c, sent, _ = make()
    for mod in ("ctrl", "right ctrl", "alt", "alt gr", "shift", "left shift", "left windows"):
        c.key(mod, True)
        tap(c, "right")
        tap(c, "page down")
        c.key(mod, False)
    check(sent == [], f"Ctrl+Right, Win+Left, Shift+Page Down … are someone at the keyboard ({sent})")
    tap(c, "right")
    check(sent == [("next", "right")], "after the modifier is released the arrows count")


def test_a_modifier_windows_never_released_does_not_switch_the_clicker_off():
    # Found in review: after Win+L (or Ctrl+Alt+Del, or AltGr on a Hebrew layout with Caps Lock) the key-up never
    # arrives, the modifier stayed "held" for good and the clicker was dead until someone tapped that key again.
    sent, held = [], [False]
    c = clicker.Clicker(lambda a, k: sent.append(a), now=Clock(), mods_held=lambda: held[0])
    c.key("left windows", True)                      # Win+L: the release goes to the lock screen
    tap(c, "page down")
    check(sent == ["next"], f"Windows says no modifier is down: the clicker works ({sent})")
    c.key("ctrl", True)
    held[0] = True
    tap(c, "right")
    check(sent == ["next"], "a modifier really held still means someone at the keyboard")
    check(isinstance(clicker.modifiers_held(), bool), "the real check asks Windows and answers yes or no")


def test_the_deck_in_front_keeps_the_keys_it_handles():
    h = player._handles_key
    check(h("pptx", "page down", "POWERPNT.EXE", False, False), "PowerPoint in front handles Page Down itself")
    check(h("pptx", "right", "powerpnt.exe", False, False), "PowerPoint in front handles Right itself")
    check(not h("pptx", "right", "CallTime.exe", False, False), "CallTime in front: SlideQueue moves the slide")
    check(not h("pptx", "right", "SlideQueue.exe", False, False), "SlideQueue's own window in front: it moves it")
    check(h("url", "page down", "chrome.exe", False, True), "the web deck's Chrome in front handles the key")
    check(not h("url", "page down", "chrome.exe", False, False), "another Chrome in front doesn't")
    check(h("pdf", "right", "SlideQueue.exe", True, False), "the PDF window in front handles Right itself")
    check(not h("pdf", "page down", "SlideQueue.exe", True, False),
          "the PDF window has no Page Down: SlideQueue moves the page (a Page Down clicker never worked on PDFs)")
    check(not h("pdf", "right", "CallTime.exe", False, False), "PDF behind CallTime: SlideQueue moves the page")
    check(not h("", "right", "POWERPNT.EXE", False, False), "no deck on screen: nothing handles it")


def test_the_window_in_front_is_named_for_real():
    # The first version took the program's name with a module player.py doesn't import; the error was swallowed
    # and PowerPoint in front was never recognised (every press would have counted twice).
    import ctypes
    exe, hwnd = player._foreground()
    front = ctypes.windll.user32.GetForegroundWindow()
    check(bool(hwnd) == bool(front), f"the window in front is found (hwnd {hwnd}, Windows says {front})")
    check(not front or exe.lower().endswith(".exe"), f"and its program is named ({exe!r})")
    real_type, real_fg = player._current_type, player._foreground
    try:
        player._current_type = "pptx"
        player._foreground = lambda: ("POWERPNT.EXE", 123)
        check(player.deck_handles_key("page down") is True, "deck_handles_key: PowerPoint in front keeps the key")
        player._foreground = lambda: ("CallTime.exe", 123)
        check(player.deck_handles_key("page down") is False, "deck_handles_key: CallTime in front doesn't")
    finally:
        player._current_type, player._foreground = real_type, real_fg


def test_the_pdf_window_in_front_is_recognised():
    import tkinter as tk
    root = tk.Tk()
    try:
        win = tk.Toplevel(root)
        root.update()
        import ctypes
        top = int(ctypes.windll.user32.GetAncestor(win.winfo_id(), 2))
        viewer = type("V", (), {"_window": win, "_presenter_win": None})()
        real = player._current_type, player._foreground, player._pdf_viewer
        try:
            player._current_type, player._pdf_viewer = "pdf", viewer
            player._foreground = lambda: ("SlideQueue.exe", top)
            check(player.deck_handles_key("right") is True, "the PDF window in front keeps Right")
            check(player.deck_handles_key("page down") is False, "but not Page Down, which it doesn't know")
            player._foreground = lambda: ("SlideQueue.exe", int(ctypes.windll.user32.GetAncestor(root.winfo_id(), 2)))
            check(player.deck_handles_key("right") is False, "SlideQueue's main window in front: not the PDF window")
        finally:
            player._current_type, player._foreground, player._pdf_viewer = real
    finally:
        root.destroy()


def test_settings_has_the_clicker_tick_box_on_by_default():
    import customtkinter as ctk
    import ui
    from playlist import Playlist
    from test_layout import close, pump
    from test_settings_fit import SettingsController
    c = SettingsController()
    u = ui.PlaylistUI(Playlist(), c)
    pump(u, 5)
    try:
        before = set(u._root.winfo_children())
        u._open_settings()
        pump(u)
        dlg = (set(u._root.winfo_children()) - before).pop()

        def boxes(w, out):
            for ch in w.winfo_children():
                if isinstance(ch, ctk.CTkCheckBox):
                    out.append(ch)
                boxes(ch, out)
            return out
        box = [b for b in boxes(dlg, []) if b.cget("text") == "Clicker works when another program is in front"]
        check(len(box) == 1 and box[0].get() == 1, "Settings has the clicker tick box, ticked")
        if box:
            box[0].toggle()
            pump(u)
            check(c.config.get("clicker") == {"enabled": False}, f"unticking saves clicker.enabled = false ({c.config.get('clicker')})")
        dlg.destroy()
    finally:
        close(u)


class Core:
    def __init__(self, live=True):
        self.live, self.calls = live, []

    def status(self):
        return {"live_state": "LIVE" if self.live else "IDLE"}

    def slide_next(self, source="local"):
        self.calls.append(("next", source))

    def slide_prev(self, source="local"):
        self.calls.append(("prev", source))


def test_the_app_acts_only_when_on_live_and_not_handled():
    import main as app_main
    app = app_main.SlideQueueApp.__new__(app_main.SlideQueueApp)
    app._config = {}
    app.core = Core()
    handled = [False]
    real = player.deck_handles_key
    player.deck_handles_key = lambda key: handled[0]
    try:
        app._on_clicker("next", "page down")
        check(app.core.calls == [("next", "clicker")], f"on by default: Next goes to the core as 'clicker' ({app.core.calls})")
        app._on_clicker("prev", "left")
        check(app.core.calls[-1] == ("prev", "clicker"), "Previous too")
        handled[0] = True
        app._on_clicker("next", "right")
        check(len(app.core.calls) == 2, "the presentation in front handles the key: SlideQueue stays out")
        handled[0] = False
        app.core.live = False
        app._on_clicker("next", "right")
        check(len(app.core.calls) == 2, "no deck on screen: nothing")
        app.core.live = True
        app._config = {"clicker": {"enabled": False}}
        app._on_clicker("next", "right")
        check(len(app.core.calls) == 2, "switched off in Settings: nothing")
        app._config = {}
        import time
        app._on_clicker("next", "page down", at=time.monotonic() - 5)
        check(len(app.core.calls) == 2, "a press that waited 5 s behind a loading deck is dropped (found in review)")

        class W:
            def __init__(self, cls): self.cls = cls
            def winfo_class(self): return self.cls
        focus = [W("Entry")]
        app._ui = type("U", (), {"get_root": lambda self: type("R", (), {"focus_get": lambda self: focus[0]})()})()
        app._on_clicker("next", "right")
        check(len(app.core.calls) == 2, "the cursor is in one of SlideQueue's text boxes: the arrows are for the text")
        app._on_clicker("next", "page down")
        check(len(app.core.calls) == 3, "Page Down still counts there")
        focus[0] = W("Canvas")
        app._on_clicker("prev", "left")
        check(len(app.core.calls) == 4, "focus on a button or the list: the arrows count")
    finally:
        player.deck_handles_key = real


def test_the_hook_hands_the_key_to_the_main_thread():
    import main as app_main
    src = open(os.path.join(HERE, "main.py"), encoding="utf-8").read()
    check("register_keys(Clicker(clicker_key).on_event)" in src
          and "root.after(0, lambda: self._on_clicker(action, key, at))" in src,
          "main.py registers the key hook and goes through root.after (the hook thread never touches Tk)")
    c = clicker.Clicker(lambda a, k: None)

    class Ev:
        def __init__(self, name, kind):
            self.name, self.event_type = name, kind
    got = []
    c._act = lambda a, k: got.append(a)
    c.on_event(Ev("Page Down", "down"))
    c.on_event(Ev("Page Down", "up"))
    c.on_event(Ev(None, "down"))                      # some keys have no name
    check(got == ["next"], f"a keyboard event is read by name, any case; a nameless key is skipped ({got})")


class FleetStub:
    """The other SlideQueues, as main.py uses them: which are listed, and what was sent to which."""

    def __init__(self, listed, fail=()):
        self.listed, self.fail, self.sent = listed, set(fail), []

    def snapshot(self):
        return {"self": {}, "machines": [{"mid": m, "name": m.upper(), "online": True} for m in self.listed]}

    def send_async(self, targets, path, body, done):
        self.sent.append((list(targets), path))
        done({m: ({"ok": False, "error": "not reachable"} if m in self.fail else {"ok": True}) for m in targets})


def test_one_clicker_drives_the_ticked_machines_too():
    # 1.9.2: one presenter remote for several SlideQueues (a room's Main and Backup). With "also to the ticked
    # machines" on, a clicker press that moves this PC's slide goes to the ticked SlideQueues as well.
    import time
    import main as app_main
    app = app_main.SlideQueueApp.__new__(app_main.SlideQueueApp)
    app._config = {"machines": {"together": True, "ticked": ["backup", "gone", "stage2"]}}
    app.core = Core()
    app._fleet = fleet = FleetStub(["backup", "stage2", "unticked"])
    app._schedule = lambda fn: fn()
    shown = []
    app._ui = type("U", (), {"_machines_result": lambda self, res: shown.append(res),
                             "get_root": lambda self: type("R", (), {"focus_get": lambda self: None})()})()
    handled = [False]
    real = player.deck_handles_key
    player.deck_handles_key = lambda key: handled[0]
    try:
        app._on_clicker("next", "page down")
        check(app.core.calls == [("next", "clicker")] and fleet.sent == [(["backup", "stage2"], "/slide/next")],
              f"Next moves this PC and goes to the ticked machines that are listed ({app.core.calls}, {fleet.sent})")
        app._on_clicker("prev", "left")
        check(fleet.sent[-1] == (["backup", "stage2"], "/slide/prev"), f"Previous too ({fleet.sent[-1]})")
        check(len(shown) == 2 and shown[-1] == {"backup": {"ok": True}, "stage2": {"ok": True}},
              f"what the machines answered goes to the window, as for the footer buttons ({shown})")

        handled[0] = True                                # the presentation is in front and takes the key itself
        app._on_clicker("next", "right")
        check(len(app.core.calls) == 2 and len(fleet.sent) == 3 and fleet.sent[-1][1] == "/slide/next",
              f"PowerPoint in front moved this PC's slide itself: the others still follow ({app.core.calls}, {fleet.sent})")
        app._config["clicker"] = {"enabled": False}
        app._on_clicker("next", "right")
        check(len(fleet.sent) == 4, "even with SlideQueue's own clicker setting off: this PC moved, so they follow")
        handled[0] = False                               # another program in front, and the setting is off
        app._on_clicker("next", "right")
        check(len(app.core.calls) == 2 and len(fleet.sent) == 4,
              "setting off and another program in front: this PC does not move, so nothing is sent either")
        app._config.pop("clicker")

        app.core.live = False
        app._on_clicker("next", "page down")
        check(len(fleet.sent) == 4, "no deck on screen here: a Page Down in some program never reaches the others")
        app.core.live = True
        app._on_clicker("next", "page down", at=time.monotonic() - 5)
        check(len(fleet.sent) == 4, "a press that waited 5 s is dropped for them too")

        class W:
            def winfo_class(self): return "Entry"
        app._ui = type("U", (), {"_machines_result": lambda self, res: shown.append(res),
                                 "get_root": lambda self: type("R", (), {"focus_get": lambda self: W()})()})()
        app._on_clicker("next", "right")
        check(len(fleet.sent) == 4, "an arrow typed in one of SlideQueue's text boxes is not sent")

        app._config["machines"]["together"] = False
        app._on_clicker("next", "page down")
        check(len(fleet.sent) == 4 and app.core.calls[-1] == ("next", "clicker"),
              "the tick off: this PC only, as before")
        app._config["machines"] = {"together": True, "ticked": []}
        app._on_clicker("next", "page down")
        check(len(fleet.sent) == 4, "nothing ticked: nothing sent")
    finally:
        player.deck_handles_key = real


def test_the_tick_says_it_covers_the_clicker():
    import i18n
    src = open(os.path.join(HERE, "ui.py"), encoding="utf-8").read()
    for key in ("Buttons and clicker also go to 1 ticked machine", "Buttons and clicker also go to {n} ticked machines",
                "Buttons and clicker also go to the ticked machines"):
        check(f't("{key}"' in src and key in i18n.HE, f"the tick reads: {key}")
    check("Footer buttons also go to" not in src, "and no longer says it is about the footer buttons only")


def main() -> int:
    names = sys.argv[1:] or [n for n in globals() if n.startswith("test_")]
    for n in names:
        print(f"\n== {n}")
        globals()[n]()
    print(f"\n{len(FAILS)} failed" if FAILS else "\nall passed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
