"""
test_player_mac.py — the Mac player behind player.py's interface: which app plays a deck, Keynote's screen map,
missing apps and refused permissions, disarm during an open, clicker moves, an ended show, an unplugged screen,
PowerPoint's own screen choice. Fake decks stand in for Keynote/PowerPoint, so this runs anywhere:

    python legacy/test_player_mac.py
"""
from __future__ import annotations

import os
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

import player_mac  # noqa: E402
from mac_decks import KEYNOTE_ID, POWERPOINT_ID, OpenCancelled, Position, ShowWindow  # noqa: E402
from mac_script import NeedsAccessibilityError, NotAllowedError  # noqa: E402
from monitors import MonitorInfo  # noqa: E402
from playlist import PlaylistItem  # noqa: E402
from testkit import run_tests  # noqa: E402

SMALL = MonitorInfo(index=1, label="Monitor 1  1920×1080  GT-191", is_primary=False, width=1920, height=1080,
                    x=-1920, y=0, device_num=3, screen_id=3, name="GT-191")
LAPTOP = MonitorInfo(index=2, label="Monitor 2 (primary)  1512×982", is_primary=True, width=1512, height=982,
                     x=0, y=0, device_num=1, screen_id=1, name="Built-in Retina Display")


FOUND = {"split": 0.4917, "notes": 0.2838, "zoom": 100}      # PowerPoint's own view on the build Mac
SAVED = {"split": 0.7, "notes": 0.5, "zoom": 200}


class FakeDeck:
    def __init__(self, bundle_id):
        self.bundle_id = bundle_id
        self.app_name = "Keynote" if bundle_id == KEYNOTE_ID else "PowerPoint"
        self.pos = Position(1, 10, True)
        self.raise_on_open = None
        self.slow = False
        self.closed = False
        self.calls = []
        self.moves = []
        self.wins = []
        self.view = dict(FOUND)                    # PowerPoint's Presenter View; None = not on the screen
        self.apply_ok = True
        self.raise_on_view = None

    def open(self, path, cancelled):
        self.calls.append(("open", path))
        if self.raise_on_open:
            raise self.raise_on_open
        if self.slow:
            end = time.monotonic() + 3
            while time.monotonic() < end:
                if cancelled():
                    raise OpenCancelled()
                time.sleep(0.01)

    def start(self, cancelled):
        return self.pos

    def next(self):
        self.calls.append(("next",))

    def prev(self):
        self.calls.append(("prev",))

    def goto(self, n):
        self.calls.append(("goto", n))

    def position(self):
        return self.pos

    def close(self):
        self.closed = True

    def windows(self):
        return list(self.wins)

    def move_window(self, role, x, y):
        self.moves.append((role, x, y))

    def read_view(self):
        self.calls.append(("read_view",))
        if self.raise_on_view:
            raise self.raise_on_view
        return dict(self.view) if self.view is not None else None

    def apply_view(self, view):
        self.calls.append(("apply_view", dict(view)))
        if self.raise_on_view:
            raise self.raise_on_view
        if self.view is None:
            return False
        if self.apply_ok:
            self.view.update(view)
        return self.apply_ok


state = {}


def reset(installed=(KEYNOTE_ID, POWERPOINT_ID), deck_setup=None):
    """Fresh player state with fakes; returns the event list."""
    player_mac.close_current()
    player_mac._drain(3)
    events, made, maps, decks = [], [], [], []

    def make(bundle_id):
        d = FakeDeck(bundle_id)
        if deck_setup:
            deck_setup(d)
        made.append(bundle_id)
        decks.append(d)
        return d

    player_mac._installed = lambda b: b in installed
    player_mac._make_deck = make
    player_mac._write_keynote_map = lambda out_id, ids: maps.append((out_id, list(ids)))
    player_mac.set_event_callback(events.append)
    player_mac.set_pptx_app("powerpoint")
    player_mac.VIEW_WAIT_S = 0.05
    player_mac._found_view = None
    set_screens(SMALL, LAPTOP, True)
    state.update(events=events, made=made, maps=maps, decks=decks)
    return events


def set_screens(out, presenter, presenter_view, monitors=(SMALL, LAPTOP)):
    player_mac.set_pptx_options(out.index, out.x, out.y, out.width, out.height, presenter_view, list(monitors),
                                out.device_num, presenter_monitor_x=presenter.x, presenter_monitor_y=presenter.y,
                                presenter_monitor_w=presenter.width, presenter_monitor_h=presenter.height)


def open_and_drain(path, view=None):
    player_mac.open_item(PlaylistItem(path, platform="darwin"), view=view)
    assert player_mac._drain(5), "worker never went idle"


def last_deck():
    return state["decks"][-1]


# ── which app plays a deck ────────────────────────────────────────────────────

def test_pptx_plays_in_powerpoint_by_default():
    events = reset()
    open_and_drain("/d/a.pptx")
    assert state["made"] == [POWERPOINT_ID]
    assert events[-2:] == [{"type": "open_done", "item_type": "pptx", "path": "/d/a.pptx"},
                           {"type": "slide", "current": 1, "count": 10}], events
    assert player_mac.current_type() == "pptx" and player_mac.get_live_slide() == (1, 10)


def test_pptx_plays_in_keynote_when_set():
    reset()
    player_mac.set_pptx_app("keynote")
    open_and_drain("/d/a.pptx")
    assert state["made"] == [KEYNOTE_ID] and player_mac.current_type() == "pptx"


def test_key_always_plays_in_keynote():
    reset()
    player_mac.set_pptx_app("powerpoint")
    open_and_drain("/d/t.key")
    assert state["made"] == [KEYNOTE_ID] and player_mac.current_type() == "key"


def test_unknown_app_setting_means_powerpoint():
    reset()
    player_mac.set_pptx_app("impress")
    open_and_drain("/d/a.pptx")
    assert state["made"] == [POWERPOINT_ID]


def test_the_previous_deck_is_closed_first():
    reset()
    open_and_drain("/d/a.key")
    first = last_deck()
    open_and_drain("/d/b.key")
    assert first.closed and not last_deck().closed


# ── Keynote's screens ─────────────────────────────────────────────────────────

def test_keynote_map_follows_the_screen_settings():
    reset()
    set_screens(SMALL, LAPTOP, True)
    open_and_drain("/d/t.key")
    assert state["maps"] == [(3, [1])]
    set_screens(SMALL, SMALL, True)
    open_and_drain("/d/t.key")
    assert state["maps"][-1] == (3, [])
    set_screens(SMALL, LAPTOP, False)
    open_and_drain("/d/t.key")
    assert state["maps"][-1] == (3, [])


def test_powerpoint_gets_no_keynote_map():
    reset()
    open_and_drain("/d/a.pptx")
    assert state["maps"] == []


def test_keynote_without_full_disk_access_still_plays_and_says_why():
    from keynote_screens import NeedsFullDiskAccess
    events = reset()
    msg = ("SlideQueue needs Full Disk Access to choose Keynote's screens: "
           "System Settings → Privacy & Security → Full Disk Access")

    def refuse(out_id, ids):
        raise NeedsFullDiskAccess(msg)
    player_mac._write_keynote_map = refuse
    open_and_drain("/d/t.key")
    assert {"type": "notice", "message": msg} in events, events
    assert events[-2]["type"] == "open_done" and events[-1]["type"] == "slide", events


def test_unplugged_output_screen_falls_back_with_a_notice():
    events = reset()
    other = MonitorInfo(index=2, label="Monitor 2", is_primary=False, width=1280, height=720, x=5000, y=0,
                        screen_id=9)
    set_screens(other, LAPTOP, True, monitors=(LAPTOP,))          # the chosen Output screen is gone
    open_and_drain("/d/t.key")
    assert state["maps"] == [(1, [])]
    assert {"type": "notice", "message": "Output screen not found: using Monitor 2"} in events, events


# ── failures the operator must see ────────────────────────────────────────────

def test_missing_app_fails_with_its_name():
    events = reset(installed=(KEYNOTE_ID,))
    open_and_drain("/d/a.pptx")
    assert events[-1] == {"type": "open_failed", "item_type": "pptx", "path": "/d/a.pptx",
                          "error": "PowerPoint is not installed"}
    assert state["made"] == []


def test_refused_automation_fails_with_the_fix():
    events = reset(deck_setup=lambda d: setattr(d, "raise_on_open", NotAllowedError("not authorized", -1743)))
    open_and_drain("/d/t.key")
    assert events[-1] == {"type": "open_failed", "item_type": "key", "path": "/d/t.key", "error":
                          "SlideQueue is not allowed to control Keynote: "
                          "System Settings → Privacy & Security → Automation"}, events


def test_disarm_during_open_emits_nothing():
    events = reset(deck_setup=lambda d: setattr(d, "slow", True))
    player_mac.open_item(PlaylistItem("/d/t.key", platform="darwin"))
    deadline = time.monotonic() + 2
    while not state["decks"] and time.monotonic() < deadline:
        time.sleep(0.01)
    player_mac.close_current()
    assert player_mac._drain(5)
    assert [e["type"] for e in events] == [], events
    assert last_deck().closed


# ── slides moving ─────────────────────────────────────────────────────────────

def test_next_prev_goto_reach_the_deck_and_report():
    events = reset()
    open_and_drain("/d/t.key")
    last_deck().pos = Position(5, 10, True)
    player_mac.slide_next()
    player_mac.slide_prev()
    player_mac.slide_goto(5)
    assert player_mac._drain(3)
    assert last_deck().calls[1:] == [("next",), ("prev",), ("goto", 5)]
    assert events[-1] == {"type": "slide", "current": 5, "count": 10}


def test_idle_poll_reports_clicker_moves():
    events = reset()
    open_and_drain("/d/t.key")
    last_deck().pos = Position(4, 10, True)
    time.sleep(0.8)
    assert {"type": "slide", "current": 4, "count": 10} in events, events


def test_ended_show_reports_last_slide_and_next_is_harmless():
    events = reset()
    open_and_drain("/d/t.key")
    last_deck().pos = Position(10, 10, False)
    time.sleep(0.8)
    player_mac.slide_next()
    assert player_mac._drain(3)
    assert events[-1] == {"type": "slide", "current": 10, "count": 10}


def test_nothing_live_ignores_slide_commands():
    events = reset()
    player_mac.slide_next()
    assert player_mac._drain(3) and events == []


# ── PowerPoint's screen choice ────────────────────────────────────────────────

def test_powerpoint_notice_when_it_chose_the_screens():
    def setup(d):
        d.wins = [ShowWindow("slides", 0, 0, 1512, 982), ShowWindow("presenter", -1920, 0, 1920, 1080)]
    events = reset(deck_setup=setup)
    set_screens(SMALL, LAPTOP, True)
    open_and_drain("/d/a.pptx")
    notices = [e["message"] for e in events if e["type"] == "notice"]
    assert notices == ["PowerPoint chose the screens: slides on Monitor 2"], events
    assert last_deck().moves == []


def test_powerpoint_windows_moved_between_same_size_screens():
    a = MonitorInfo(index=1, label="Monitor 1", is_primary=True, width=1920, height=1080, x=0, y=0, screen_id=1)
    b = MonitorInfo(index=2, label="Monitor 2", is_primary=False, width=1920, height=1080, x=1920, y=0,
                    screen_id=2)

    def setup(d):
        d.wins = [ShowWindow("slides", 0, 0, 1920, 1080), ShowWindow("presenter", 1920, 0, 1920, 1080)]
    events = reset(deck_setup=setup)
    set_screens(b, a, True, monitors=(a, b))
    open_and_drain("/d/a.pptx")
    assert last_deck().moves == [("slides", 1920, 0), ("presenter", 0, 0)]


def test_keynote_slides_on_the_wrong_screen_are_reported():
    def setup(d):                                    # Keynote's windows carry the deck's name; tell them by screen
        d.wins = [ShowWindow("t.key", 0, 0, 1512, 982), ShowWindow("", 0, 0, 1512, 982)]
    events = reset(deck_setup=setup)
    set_screens(SMALL, SMALL, False)
    open_and_drain("/d/t.key")
    notices = [e["message"] for e in events if e["type"] == "notice"]
    assert notices == ["Slides are on Monitor 2, not Monitor 1"], events


def test_keynote_slides_on_the_right_screen_say_nothing():
    def setup(d):
        d.wins = [ShowWindow("t.key", -1920, 0, 1920, 1080), ShowWindow("", 0, 0, 1512, 982),
                  ShowWindow("t.key", 0, 32, 1512, 950)]
    events = reset(deck_setup=setup)
    open_and_drain("/d/t.key")
    assert [e for e in events if e["type"] == "notice"] == [], events


# ── a deck's saved Presenter View in PowerPoint (1.17.0) ──────────────────────

def view_calls(deck):
    return [c for c in deck.calls if c[0] in ("read_view", "apply_view")]


def saved_events(events):
    return [e for e in events if e["type"] == "view_saved"]


def notices(events):
    return [e["message"] for e in events if e["type"] == "notice"]


def test_a_saved_view_is_applied_when_the_show_comes_up():
    events = reset()
    open_and_drain("/d/a.pptx", view=SAVED)
    assert ("apply_view", SAVED) in last_deck().calls and last_deck().view == SAVED, last_deck().calls
    assert any(e["type"] == "open_done" for e in events) and notices(events) == [], events


def test_a_deck_with_nothing_saved_gets_the_view_powerpoint_had():
    # PowerPoint keeps the last show's view for the next one: the next speaker must not inherit it
    events = reset()
    open_and_drain("/d/a.pptx", view=SAVED)
    kept = dict(last_deck().view)
    reset_view = {}
    state["decks"].clear()
    player_mac._make_deck = lambda b: (state["decks"].append(_deck_with(b, kept)) or state["decks"][-1])
    open_and_drain("/d/b.pptx", view=reset_view)
    assert ("apply_view", FOUND) in last_deck().calls and last_deck().view == FOUND, last_deck().calls
    assert notices(events) == [], events


def _deck_with(bundle_id, view):
    d = FakeDeck(bundle_id)
    d.view = dict(view)
    return d


def test_a_queue_with_nothing_saved_is_only_read_once():
    # no view from the core: PowerPoint is left alone. Its view is read at the first show, so that a deck
    # saved later in this run has something to give the others back
    reset()
    open_and_drain("/d/a.pptx")
    assert view_calls(last_deck()) == [("read_view",)], last_deck().calls
    open_and_drain("/d/b.pptx")
    assert view_calls(last_deck()) == [], last_deck().calls
    last_deck().view = dict(SAVED)                           # the operator drags, and saves it for b
    open_and_drain("/d/c.pptx", view={})
    assert view_calls(last_deck())[-1] == ("apply_view", FOUND), last_deck().calls


def test_a_show_without_presenter_view_gets_no_view_and_stays_live():
    def no_pv(d):
        d.view = None
    events = reset(deck_setup=no_pv)
    open_and_drain("/d/a.pptx", view=SAVED)
    assert not any(c[0] == "apply_view" for c in last_deck().calls)
    assert any(e["type"] == "open_done" for e in events)
    assert notices(events) == ["The saved view was not applied: PowerPoint's Presenter View is not on the screen"]
    del events[:]
    open_and_drain("/d/b.pptx", view={})                     # nothing saved for this one: nothing to say
    assert notices(events) == []


def test_a_view_powerpoint_does_not_take_is_said_and_the_show_stays_live():
    def stubborn(d):
        d.apply_ok = False
    events = reset(deck_setup=stubborn)
    open_and_drain("/d/a.pptx", view=SAVED)
    assert any(e["type"] == "open_done" for e in events)
    assert notices(events) == ["The saved view does not fit this screen: PowerPoint took only part of it"], events

    def refused(d):
        d.raise_on_view = NeedsAccessibilityError("not allowed assistive access", -25211)
    events = reset(deck_setup=refused)
    open_and_drain("/d/a.pptx", view=SAVED)
    assert any(e["type"] == "open_done" for e in events) and player_mac.current_type() == "pptx"
    assert notices(events) == ["The saved view was not applied: SlideQueue needs Accessibility: "
                               "System Settings → Privacy & Security → Accessibility"], events


def test_keynote_is_never_asked_for_a_view():
    reset()
    player_mac.set_pptx_app("keynote")
    open_and_drain("/d/a.pptx", view=SAVED)
    assert view_calls(last_deck()) == []
    open_and_drain("/d/k.key")
    assert view_calls(last_deck()) == []


def test_presenter_view_off_reads_nothing():
    reset()
    set_screens(SMALL, LAPTOP, False)
    open_and_drain("/d/a.pptx")
    assert view_calls(last_deck()) == []


def test_save_view_reads_powerpoints_presenter_view():
    events = reset()
    open_and_drain("/d/a.pptx")
    last_deck().view = dict(SAVED)                           # the operator dragged the dividers
    player_mac.save_view("a.pptx")
    assert player_mac._drain(5)
    assert saved_events(events) == [{"type": "view_saved", "name": "a.pptx", "text": None, "error": "",
                                     "mac": SAVED}], saved_events(events)


def test_save_view_without_presenter_view_says_so():
    events = reset()
    open_and_drain("/d/a.pptx")
    last_deck().view = None
    player_mac.save_view("a.pptx")
    assert player_mac._drain(5)
    got = saved_events(events)
    assert len(got) == 1 and got[0]["error"] == "PowerPoint's Presenter View is not on the screen" \
        and got[0].get("mac") is None, got
    last_deck().raise_on_view = NeedsAccessibilityError("not allowed assistive access", -25211)
    player_mac.save_view("a.pptx")
    assert player_mac._drain(5)
    assert saved_events(events)[-1]["error"].startswith("SlideQueue needs Accessibility"), saved_events(events)


def test_save_view_in_keynote_and_for_a_web_deck_says_where_it_works():
    events = reset()
    player_mac.set_pptx_app("keynote")
    open_and_drain("/d/a.pptx")
    player_mac.save_view("a.pptx")
    assert player_mac._drain(5)
    assert [e["error"] for e in saved_events(events)] == [player_mac.SAVE_VIEW_NOT_HERE], saved_events(events)
    assert view_calls(last_deck()) == []


# ── the core logs player notices ──────────────────────────────────────────────

def test_core_logs_player_notices():
    from playlist import Playlist
    from sq_core import CommandCore
    logged = []
    core = CommandCore(Playlist(), lambda fn: fn(), open_item=lambda it: None, close_current=lambda: None,
                       slide=lambda a, n: None, ui_log=lambda ev: logged.append(ev))
    core.on_player_event({"type": "notice", "message": "Slides are on Monitor 1, not Monitor 2"})
    assert [(e["source"], e["message"], e["level"]) for e in logged] == \
        [("player", "Slides are on Monitor 1, not Monitor 2", "warn")], logged


if __name__ == "__main__":
    code = run_tests(globals(), sys.argv[1:], "PLAYER-MAC")
    player_mac.shutdown()
    sys.exit(code)
