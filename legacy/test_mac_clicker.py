"""
test_mac_clicker.py — on a Mac the clicker moves the slide while another program is in front, and Esc clears a
web deck (1.16.0; on Windows since 1.8.8, test_clicker.py).

    python legacy/test_mac_clicker.py            the rules, on any system
    SQ_GUI=1 python legacy/test_mac_clicker.py   on the build Mac's desktop too: a real key through the real tap

A Mac hears the keys of other programs through a Quartz event tap, which macOS allows a program that has the
Accessibility permission (hotkey.py). The tap's key codes are named as the Windows hook names them, so the
same rules (clicker.Clicker) decide.
"""
from __future__ import annotations

import os
import sys
import threading
import time

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except AttributeError:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))

import clicker        # noqa: E402
import hotkey         # noqa: E402
import player_mac     # noqa: E402
from testkit import mac_gui_only, run_tests  # noqa: E402

DOWN, UP, FLAGS = 10, 11, 12                        # kCGEventKeyDown, kCGEventKeyUp, kCGEventFlagsChanged
SHIFT, CTRL, ALT, CMD = 0x20000, 0x40000, 0x80000, 0x100000
PAGE_DOWN, PAGE_UP, RIGHT, LEFT, ESC, KEY_A, BACKSPACE = 121, 116, 124, 123, 53, 0, 51


def test_the_taps_keys_are_named_as_the_clicker_knows_them():
    ev = hotkey.mac_key_events
    assert ev(DOWN, PAGE_DOWN, 0) == [("page down", True)] and ev(UP, PAGE_DOWN, 0) == [("page down", False)]
    assert ev(DOWN, PAGE_UP, 0) == [("page up", True)]
    assert ev(DOWN, RIGHT, 0) == [("right", True)] and ev(DOWN, LEFT, 0) == [("left", True)]
    assert ev(DOWN, ESC, 0) == [("esc", True)] and ev(DOWN, BACKSPACE, 0) == [("backspace", True)]
    (name, down), = ev(DOWN, KEY_A, 0)                      # a letter: someone is typing
    assert down and len(name) == 1 and name.isalnum(), name
    # a modifier arrives as "flags changed": down when its flag is now set
    assert ev(FLAGS, 56, SHIFT) == [("shift", True)] and ev(FLAGS, 56, 0) == [("shift", False)]
    assert ev(FLAGS, 60, SHIFT) == [("shift", True)]        # the right-hand one
    assert ev(FLAGS, 59, CTRL) == [("ctrl", True)] and ev(FLAGS, 58, ALT) == [("alt", True)]
    assert ev(FLAGS, 55, CMD) == [("cmd", True)] and ev(FLAGS, 54, 0) == [("cmd", False)]
    assert ev(FLAGS, 57, 0x10000) == [] and ev(FLAGS, 63, 0x800000) == []     # caps lock, fn: not ours
    assert ev(99, PAGE_DOWN, 0) == []                       # another kind of event


def _clicker():
    sent = []
    now = [100.0]
    c = clicker.Clicker(lambda action, key: sent.append((action, key)), now=lambda: now[0], mods_held=lambda: True)

    def feed(etype, code, flags=0):
        for name, down in hotkey.mac_key_events(etype, code, flags):
            c.key(name, down)
    return c, sent, now, feed


def test_a_mac_clicker_moves_the_slide_by_the_same_rules():
    _c, sent, now, feed = _clicker()
    for code in (PAGE_DOWN, PAGE_UP, RIGHT, LEFT):
        feed(DOWN, code)
        feed(DOWN, code)                                    # held: macOS repeats the key-down
        feed(UP, code)
    assert sent == [("next", "page down"), ("prev", "page up"), ("next", "right"), ("prev", "left")], sent
    del sent[:]
    feed(DOWN, KEY_A)                                       # typing: the arrows are for the text box, 10 s
    feed(UP, KEY_A)
    feed(DOWN, RIGHT)
    feed(UP, RIGHT)
    feed(DOWN, PAGE_DOWN)                                   # ... a clicker's Page Down still counts
    feed(UP, PAGE_DOWN)
    assert sent == [("next", "page down")], sent
    now[0] += clicker.TYPING_QUIET_S + 1
    feed(DOWN, RIGHT)
    assert sent[-1] == ("next", "right")


def test_keys_with_command_or_another_modifier_are_someone_at_the_keyboard():
    for code, flag in ((55, CMD), (56, SHIFT), (59, CTRL), (58, ALT)):
        _c, sent, _now, feed = _clicker()
        feed(FLAGS, code, flag)
        feed(DOWN, RIGHT, flag)
        feed(UP, RIGHT, flag)
        feed(DOWN, PAGE_DOWN, flag)
        feed(UP, PAGE_DOWN, flag)
        assert sent == [], (code, sent)
        feed(FLAGS, code, 0)
        feed(DOWN, PAGE_DOWN)
        assert sent == [("next", "page down")], (code, sent)


def test_the_tap_hands_esc_the_keys_and_the_hotkey_to_whoever_registered():
    got = []
    keep = (hotkey._callback, hotkey._mac_escape, hotkey._mac_keys)
    try:
        hotkey._callback = lambda: got.append("next deck")
        hotkey._mac_escape = lambda: got.append("esc")
        hotkey._mac_keys = lambda e: got.append((e.name, e.event_type))
        hotkey.mac_event(DOWN, ESC, 0, False)
        hotkey.mac_event(DOWN, ESC, 0, True)                # a held Esc is one Esc
        hotkey.mac_event(UP, ESC, 0, False)
        assert got == ["esc", ("esc", "down"), ("esc", "down"), ("esc", "up")], got
        del got[:]
        hotkey.mac_event(DOWN, 45, CTRL | SHIFT, False)     # Ctrl+Shift+N, as before
        assert got[0] == "next deck", got
        del got[:]
        hotkey._mac_escape = hotkey._mac_keys = None        # nobody registered: nothing breaks
        hotkey.mac_event(DOWN, ESC, 0, False)
        hotkey.mac_event(DOWN, PAGE_DOWN, 0, False)
        assert got == [], got
        hotkey._mac_keys = lambda e: 1 / 0                  # a callback that fails does not take the tap down
        hotkey.mac_event(DOWN, PAGE_DOWN, 0, False)
    finally:
        hotkey._callback, hotkey._mac_escape, hotkey._mac_keys = keep


def test_the_deck_in_front_keeps_the_keys_it_handles():
    """A press never counts twice: when the presentation itself is in front and acts on the key, SlideQueue
    leaves it alone. (front program, who plays .pptx, a web deck's Chrome in front, the PDF window in front)"""
    h = player_mac._handles_key
    ppt, key, chrome, other = "com.microsoft.Powerpoint", "com.apple.Keynote", "com.google.Chrome", "com.apple.finder"
    assert h("pptx", "page down", ppt, "powerpoint", False, False) and h("pptx", "left", ppt, "powerpoint", False, False)
    assert not h("pptx", "page down", key, "powerpoint", False, False)
    assert not h("pptx", "page down", other, "powerpoint", False, False)
    assert h("pptx", "right", key, "keynote", False, False)               # Settings: Keynote plays .pptx
    assert not h("pptx", "right", ppt, "keynote", False, False)
    assert h("key", "page down", key, "powerpoint", False, False) and not h("key", "page down", other, "powerpoint", False, False)
    assert h("url", "right", chrome, "powerpoint", True, False)
    assert not h("url", "right", chrome, "powerpoint", False, False)      # somebody's own Chrome is in front
    assert h("pdf", "right", "", "powerpoint", False, True) and h("pdf", "left", "", "powerpoint", False, True)
    assert not h("pdf", "page down", "", "powerpoint", False, True)       # the PDF window binds the arrows only
    assert not h("pdf", "right", other, "powerpoint", False, False)
    assert not h("", "right", ppt, "powerpoint", False, False)            # nothing on screen


def test_with_nothing_on_screen_no_key_is_the_decks():
    keep = player_mac._current_type
    try:
        player_mac._current_type = ""
        assert player_mac.deck_handles_key("page down") is False
        assert player_mac.web_deck_in_front() is False
    finally:
        player_mac._current_type = keep


def test_command_held_is_asked_of_the_system_on_a_mac():
    """clicker.modifiers_held: after a key release that never arrived, the system is asked. On a Mac that is
    Quartz, not Windows' GetAsyncKeyState."""
    flags = {"now": CMD}
    assert clicker.mac_modifiers_held(lambda: flags["now"]) is True
    flags["now"] = 0x800000 | 0x10000                       # fn and caps lock only
    assert clicker.mac_modifiers_held(lambda: flags["now"]) is False
    assert clicker.mac_modifiers_held(lambda: 1 / 0) is True      # cannot tell: as if held (no stray slide move)


def _app(front):
    """main.SlideQueueApp as on a Mac, with a stand-in for the window and the player."""
    from types import SimpleNamespace
    import main as app_main
    later, disarmed = [], []
    app = app_main.SlideQueueApp.__new__(app_main.SlideQueueApp)
    app._ui = SimpleNamespace(get_root=lambda: SimpleNamespace(after=lambda ms, fn: later.append((ms, fn))))
    app.core = SimpleNamespace(disarm=lambda source: disarmed.append(source))
    keep = (app_main.MAC, app_main.player)
    app_main.MAC = True
    app_main.player = SimpleNamespace(web_deck_in_front=lambda: front[0])

    def restore():
        app_main.MAC, app_main.player = keep
    return app, later, disarmed, restore, app_main


def test_esc_on_a_mac_clears_a_web_deck_that_is_in_front():
    """Esc arrives on the tap's thread: which program is in front is asked on the main thread, then the screen
    is cleared. Any other program's Esc does nothing."""
    front = [True]
    app, later, disarmed, restore, _m = _app(front)
    try:
        app._on_escape()
        assert disarmed == [] and len(later) == 1, "the tap's thread did the work itself"
        later.pop()[1]()
        assert disarmed == ["hotkey"], disarmed
        front[0] = False
        app._on_escape()
        later.pop()[1]()
        assert disarmed == ["hotkey"], "Esc in another program cleared the screen"
    finally:
        restore()


def test_the_permission_given_while_slidequeue_runs_is_picked_up_without_a_restart():
    front = [False]
    app, later, _d, restore, app_main = _app(front)
    tried = []
    state = {"active": False}
    keep = (app_main.hotkey_active, app_main.hotkey_retry)
    app_main.hotkey_active = lambda: state["active"]
    app_main.hotkey_retry = lambda: tried.append(1) or state["active"]
    try:
        app._watch_key_tap()
        assert tried == [1] and len(later) == 1 and later[0][0] >= 2000, (tried, later)   # not yet: look again
        state["active"] = True
        later.pop()[1]()
        assert len(tried) == 1 and later == [], "it went on looking after the keys were heard"
    finally:
        app_main.hotkey_active, app_main.hotkey_retry = keep
        restore()


@mac_gui_only
def test_a_real_page_down_is_heard_while_another_program_is_in_front():
    """On the build Mac: the real tap (SQ Runner holds Accessibility), a real key event posted to the system."""
    import Quartz
    heard, esc = [], []
    done = threading.Event()

    def on_key(e):
        heard.append((e.name, e.event_type))
        if (e.name, e.event_type) == ("page down", "up"):
            done.set()
    hotkey.register_keys(on_key)
    hotkey.register_escape(lambda: esc.append(1))
    try:
        assert hotkey.active(), "the tap could not be made (Accessibility for SQ Runner?)"
        for code in (PAGE_DOWN, ESC, PAGE_DOWN):
            for down in (True, False):
                Quartz.CGEventPost(Quartz.kCGHIDEventTap, Quartz.CGEventCreateKeyboardEvent(None, code, down))
                time.sleep(0.05)
        done.wait(5)
        time.sleep(0.3)
        assert heard.count(("page down", "down")) == 2 and heard.count(("page down", "up")) == 2, heard
        assert esc == [1], esc
    finally:
        hotkey.unregister()


if __name__ == "__main__":
    sys.exit(run_tests(globals(), sys.argv[1:], "MAC-CLICKER"))
