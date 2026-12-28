"""
test_web_deck_view.py — a Google Slides deck keeps its notes window (1.12.0): reading and setting the divider
and the notes text size through the page, and the player's part in Save view and in going on air.

    python legacy/test_web_deck_view.py

No Chrome is started. The notes page is a stand-in with what was measured on Google's real one (Chrome 159,
2026-12-23, see docs/superpowers/specs/2026-12-23-save-view-google-slides-design.md):

  - the text size is scale 1.15^n, one press of plus or minus a step;
  - the divider takes a target inside its limits (the notes side between about 36% and 78% of the window) to
    within a pixel, and lands somewhere unrelated for a target outside them;
  - the notes are on the left in a right-to-left page (Hebrew) and on the right otherwise.

  V1  Reading: the presses from the scale, the notes side's share from the divider, on either side.
  V2  No notes window: reading gives None, setting gives False; the driver stays on the slide show's window.
  V3  Setting reaches the saved size and share from any start, and leaves the driver on the show's window.
  V4  A share the window will not take: the divider ends on a place it was put, never on an unrelated one.
  V5  An error half way leaves the driver on the show's window (slide keys go there).
  V6  The notes page is given time to draw before it is set.
  V7  A notes window that is still taking its size (just maximised) is not set until it holds still.
  V8  Google's notes window puts its divider back in the middle once, a moment after it appears (measured
      2026-12-27, Chrome 159: 0.12 to 0.15 s after its content shows, 4 of 4). A view set before that was
      undone: the owner's saved divider did not come back on his Mac. The view is there when setting returns.
  P1  Save view on a web deck reads the notes window and answers with both values.
  P2  Save view with no notes window answers with the reason and no values.
  P3  Going on air: the saved view is applied after the slide is on the output; a failure does not stop it.
  P4  The view travels with a pasted address and a link file, not with a page on this PC; a PowerPoint save
      still goes to PowerPoint's worker.
  P5  Closing the deck waits for a Save that is reading: the browser is never parked or blanked while the
      driver is on the notes window (found in review: the notes window was parked and the slide stayed up).
  P6  A Save that had to wait while the deck was closed and another opened answers with a reason, and does
      not file the other deck's notes window under this deck's name.
"""
from __future__ import annotations

import os
import sys
import threading
import time
import types

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except AttributeError:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))

import player  # noqa: E402
import web_decks  # noqa: E402

NS = types.SimpleNamespace


class NotesPage:
    """Google's notes page as measured. *left*: the notes are left of the divider (a right-to-left page)."""

    def __init__(self, width=1508, share=0.5, presses=0, left=True, ready_after=0, growing=(), snaps_back=None,
                 snaps_after_drag=None):
        self.width, self.left, self.presses, self.ready_after = width, left, presses, ready_after
        self.growing = list(growing)              # widths the window passes through before it is its full size
        self.snaps_back = snaps_back              # seconds after its content shows: the divider goes to the middle
        self.shown_at = None
        self.snapped = False
        self.snaps_after_drag = snaps_after_drag  # ... or right after this many drags, before the next look
        self.drags = 0
        self.x = self._x_of(share)
        self.put = [self.x]                       # every place the divider was truly put
        self.wild = 0                             # drags that landed somewhere unrelated

    def _x_of(self, share):
        return share * self.width if self.left else (1 - share) * self.width

    def share(self):
        return self.x / self.width if self.left else 1 - self.x / self.width

    def _snap(self):
        if self.snaps_back is None or self.snapped:
            return
        if self.shown_at is None:
            self.shown_at = time.monotonic()
        if time.monotonic() - self.shown_at >= self.snaps_back:
            self.x, self.snapped = self.width / 2, True

    def state(self):
        if self.ready_after > 0:
            self.ready_after -= 1
            return None
        self._snap()
        if self.growing:                          # still being maximised: the same share of a smaller window
            w = self.growing.pop(0)
            return {"scale": 1.15 ** self.presses, "x": self.x * w / self.width, "width": w, "notesLeft": self.left}
        return {"scale": 1.15 ** self.presses, "x": self.x, "width": self.width, "notesLeft": self.left}

    def drag(self, target):
        self._snap()
        share = target / self.width if self.left else 1 - target / self.width
        if 0.359 <= share <= 0.782:
            self.x = target + 0.8
            self.put.append(self.x)
            self.drags += 1
            if self.drags == self.snaps_after_drag:
                self.x, self.snapped = self.width / 2, True
        else:                                     # as seen: 300 asked, 588 got; 60 asked, 658 got
            self.x = self.width / 2 + (self.width / 2 - target) * 0.31
            self.wild += 1


class Driver:
    def __init__(self, page=None, fail_on=None):
        self.page, self.fail_on = page, fail_on
        self.visited = []
        self.window_handles = ["show", "other"] + (["notes"] if page is not None else [])   # "other": any tab
        self.current_window_handle = "show"
        self.switch_to = NS(window=self._switch)

    def _switch(self, handle):
        self.current_window_handle = handle
        self.visited.append(handle)

    def execute_script(self, script, *args):
        if self.fail_on is not None and script is self.fail_on:
            raise RuntimeError("the page is gone")
        on_notes = self.current_window_handle == "notes" and self.page is not None
        if script is web_decks._NOTES_STATE:
            return self.page.state() if on_notes else None
        assert on_notes, "a notes script was run on the slide show's window"
        if script is web_decks._NOTES_PRESS:
            self.page.presses += 1 if args[0] == "plus" else -1
            return True
        if script is web_decks._NOTES_DRAG:
            self.page.drag(args[0])
            return True
        raise AssertionError("unknown script")


def test_v1_reading():
    for left in (True, False):
        for presses, share in ((0, 0.5), (3, 0.62), (-2, 0.4), (6, 0.78), (-20, 0.36)):
            d = Driver(NotesPage(presses=presses, share=share, left=left))
            got = web_decks.read_notes_view(d)
            assert got["zoom"] == presses and abs(got["split"] - share) < 0.0002, (left, presses, share, got)
            assert d.current_window_handle == "show"


def test_v2_no_notes_window():
    d = Driver(None)
    assert web_decks.read_notes_view(d) is None
    assert web_decks.apply_notes_view(d, {"zoom": 2, "split": 0.6}, wait=0.2) is False
    assert d.current_window_handle == "show" and "other" in d.visited, d.visited     # it looked, and came back


def test_v3_setting_reaches_the_saved_view_from_any_start():
    for left in (True, False):
        for start_p, start_s, zoom, share in ((0, 0.5, 3, 0.62), (5, 0.7, -2, 0.4), (-4, 0.4, 0, 0.5), (2, 0.6, 2, 0.6)):
            page = NotesPage(presses=start_p, share=start_s, left=left)
            d = Driver(page)
            assert web_decks.apply_notes_view(d, {"zoom": zoom, "split": share}) is True, (left, zoom, share)
            assert page.presses == zoom and abs(page.share() - share) < 0.0003, (left, page.presses, page.share())
            # (to a fraction of a pixel: the real divider lands 0.8 px past where it is put, and a view that is
            # saved again without a change must not creep)
            assert d.current_window_handle == "show" and page.wild == 0
    page = NotesPage(presses=1, share=0.6)
    assert web_decks.apply_notes_view(Driver(page), {"zoom": 4}) is True and page.presses == 4      # one part only
    assert abs(page.share() - 0.6) < 0.001


def test_v4_a_share_the_window_will_not_take():
    for left in (True, False):
        for share in (0.2, 0.95):
            page = NotesPage(share=0.5, left=left)
            ok = web_decks.apply_notes_view(Driver(page), {"zoom": 1, "split": share})
            assert ok is False and page.presses == 1, (ok, page.presses)
            assert page.x in page.put, f"the divider was left where no drag put it ({page.x}, {page.put})"
            assert 0.359 <= page.share() <= 0.782, page.share()
            assert (page.share() - 0.5) * (share - 0.5) >= 0, "it ended on the wrong side of where it started"


def test_v5_an_error_half_way_leaves_the_driver_on_the_show():
    for script in (web_decks._NOTES_PRESS, web_decks._NOTES_DRAG):
        d = Driver(NotesPage(), fail_on=script)
        try:
            web_decks.apply_notes_view(d, {"zoom": 2, "split": 0.6})
        except RuntimeError:
            pass
        assert d.current_window_handle == "show", script[:40]


def test_v6_the_notes_page_is_given_time_to_draw():
    page = NotesPage(ready_after=3)
    assert web_decks.apply_notes_view(Driver(page), {"zoom": 2, "split": 0.6}, wait=3) is True
    assert page.presses == 2


def test_v7_a_window_still_taking_its_size_is_not_set_until_it_holds_still():
    for left in (True, False):
        page = NotesPage(share=0.5, left=left, growing=[640, 900, 1200, 1400])
        assert web_decks.apply_notes_view(Driver(page), {"zoom": 1, "split": 0.62}) is True
        assert not page.growing, "it was set while the window was still growing"
        assert abs(page.share() - 0.62) < 0.0003 and page.wild == 0, (page.share(), page.wild)


def test_v8_the_view_is_there_after_googles_window_put_its_divider_back():
    for left in (True, False):
        for after in (0.0, 0.03, 0.08, 0.14, 0.3):
            for view in ({"split": 0.7}, {"zoom": 0, "split": 0.3591}, {"zoom": 2, "split": 0.62}):
                if view["split"] < 0.36:
                    view = dict(view, split=0.37)
                page = NotesPage(share=0.5, left=left, snaps_back=after)
                ok = web_decks.apply_notes_view(Driver(page), view)
                assert page.snapped, f"setting returned before the window's own move ({after} s) was seen"
                assert ok is True, (left, after, view)
                assert abs(page.share() - view["split"]) < 0.0015, (left, after, view, page.share())
                assert page.presses == view.get("zoom", 0), (left, after, view, page.presses)
                assert page.wild == 0


def test_v8_also_when_the_window_moves_it_right_after_any_one_drag():
    """Seen on the real page: the move fell right after the last step, the look that followed took the
    middle for the place the divider was put, and the view was reported as set."""
    for left in (True, False):
        for view in ({"split": 0.7}, {"zoom": 1, "split": 0.6044}, {"zoom": -1, "split": 0.4}):
            for n in range(1, 8):
                page = NotesPage(share=0.5, left=left, snaps_after_drag=n)
                ok = web_decks.apply_notes_view(Driver(page), view)
                assert ok is True, (left, view, n)
                assert abs(page.share() - view["split"]) < 0.0015, (left, view, n, page.share())
                assert page.presses == view.get("zoom", 0)


class Stage:
    """The player with a stand-in browser; every changed name is put back."""
    PLAYER = ("_slides_driver", "_slides_up", "_notes_up", "_emit", "_current_type", "_enqueue_pptx", "_slide_gen",
              "_pptx_presenter_view", "_focus_slides_window", "_open_url", "_open_pptx")
    WEB = ("read_notes_view", "apply_notes_view", "place", "follow", "address", "account_needed",
           "fill_with_deck", "present", "open_notes", "is_google", "link_in_file")

    def __enter__(self):
        self.saved = [(m, n, getattr(m, n)) for m, names in ((player, self.PLAYER), (web_decks, self.WEB))
                      for n in names]
        self.events, self.log = [], []
        player._emit = lambda kind, **kw: self.events.append(dict(kw, type=kind))
        return self

    def __exit__(self, *exc):
        for m, n, v in self.saved:
            setattr(m, n, v)

    def saved_events(self, wait=2.0):
        until = time.monotonic() + wait
        while time.monotonic() < until and not any(e["type"] == "view_saved" for e in self.events):
            time.sleep(0.01)
        return [e for e in self.events if e["type"] == "view_saved"]


def test_p1_save_view_on_a_web_deck_answers_with_both_values():
    with Stage() as st:
        player._slides_driver, player._slides_up, player._notes_up, player._current_type = object(), True, True, "url"
        web_decks.read_notes_view = lambda d: {"zoom": 3, "split": 0.61}
        player.save_view("Talk.url")
        assert st.saved_events() == [{"type": "view_saved", "name": "Talk.url", "text": None, "error": "",
                                      "web": {"zoom": 3, "split": 0.61}}], st.events


def test_p2_save_view_with_no_notes_window_answers_with_the_reason():
    for up, notes, read in ((True, False, lambda d: {"zoom": 0, "split": 0.5}), (True, True, lambda d: None),
                            (False, True, lambda d: {"zoom": 0, "split": 0.5})):
        with Stage() as st:
            player._slides_driver, player._slides_up, player._notes_up, player._current_type = object(), up, notes, "url"
            web_decks.read_notes_view = read
            player.save_view("Talk.url")
            (e,) = st.saved_events()
            assert e["web"] is None and "notes window is not open" in e["error"], e
    with Stage() as st:                                   # the page fails: a reason, not a crash of the thread
        player._slides_driver, player._slides_up, player._notes_up, player._current_type = object(), True, True, "url"
        web_decks.read_notes_view = lambda d: 1 / 0
        player.save_view("Talk.url")
        (e,) = st.saved_events()
        assert e["web"] is None and e["error"], e


def _present(st, view, notes_opens=True, apply=None):
    log = st.log
    player._slides_driver = NS(get=lambda u: log.append("get"), current_url="https://docs.google.com/presentation/d/X/present")
    player._pptx_presenter_view = True
    player._focus_slides_window = lambda: log.append("focus")
    web_decks.place = lambda d, rect, state="normal": log.append(("place", state))
    web_decks.follow = web_decks.address = lambda u: u
    web_decks.account_needed = lambda d: None
    web_decks.fill_with_deck = lambda d: False
    web_decks.is_google = lambda u: True
    web_decks.open_notes = lambda d, rect: log.append("notes") or notes_opens
    web_decks.apply_notes_view = apply or (lambda d, v: log.append(("apply", v)) or True)
    old = (player._notes_monitor_x, player._pptx_monitor_x)
    player._notes_monitor_x, player._pptx_monitor_x = 0, 3000         # two screens
    try:
        return player._present_url("https://docs.google.com/presentation/d/X/edit", view)
    finally:
        player._notes_monitor_x, player._pptx_monitor_x = old


def test_p3_going_on_air_applies_the_view_after_the_slide_is_on_the_output():
    view = {"zoom": 2, "split": 0.6}
    with Stage() as st:
        assert _present(st, view) is None
        assert st.log.index(("apply", view)) > st.log.index(("place", "fullscreen")), st.log
        assert player._notes_up is True          # (notes_open() also needs the deck to be up: _show_url sets that)
    with Stage() as st:                                   # nothing saved: the notes window is left alone
        assert _present(st, None) is None and not [e for e in st.log if e[0] == "apply"], st.log
    with Stage() as st:                                   # the notes window did not open: nothing to set
        assert _present(st, view, notes_opens=False) is None
        assert not [e for e in st.log if e[0] == "apply"] and player._notes_up is False, st.log
    with Stage() as st:                                   # setting it fails: the deck is on air all the same
        assert _present(st, view, apply=lambda d, v: 1 / 0) is None
        assert ("place", "fullscreen") in st.log


def test_p4_which_decks_the_view_travels_with():
    view = {"zoom": 2, "split": 0.6}
    with Stage() as st:
        player._open_url = lambda url, view=None: st.log.append((url, view))
        web_decks.link_in_file = lambda p: "https://docs.google.com/presentation/d/L/edit"
        player.open_item(NS(item_type="url", path_or_url="https://docs.google.com/presentation/d/U/edit"), view=view)
        player.open_item(NS(item_type="link", path_or_url=os.path.join(HERE, "Talk.url")), view=view)
        player.open_item(NS(item_type="html", path_or_url=os.path.join(HERE, "page.html")), view=view)
        assert [v for _u, v in st.log] == [view, view, None], st.log
    with Stage() as st:
        player._current_type = "pptx"
        player._enqueue_pptx = lambda fn: st.log.append("pptx worker")
        web_decks.read_notes_view = lambda d: st.log.append("web read")
        player.save_view("A.pptx")
        time.sleep(0.1)
        assert st.log == ["pptx worker"], st.log


def test_p5_closing_waits_for_a_save_that_is_reading():
    for close in ("_close_url", "_shutdown_url"):
        with Stage() as st:
            log = st.log
            player._slides_driver = NS(get=lambda u: log.append("blank"), quit=lambda: log.append("quit"))
            player._slides_up, player._notes_up, player._current_type = True, True, "url"
            web_decks.place = lambda d, rect, state="normal": log.append("park")

            def read(d):
                log.append("read starts")
                time.sleep(0.3)
                log.append("read ends")
                return {"zoom": 0, "split": 0.5}
            web_decks.read_notes_view = read
            player.save_view("Talk.url")
            until = time.monotonic() + 2
            while "read starts" not in log and time.monotonic() < until:
                time.sleep(0.005)
            getattr(player, close)()                       # Disarm, Next or quitting, while the read is running
            assert log.index("read ends") < min(i for i, e in enumerate(log) if e in ("park", "blank", "quit")), (close, log)
            assert st.saved_events()[0]["web"] == {"zoom": 0, "split": 0.5}


def test_p6_a_save_that_waited_across_another_deck_is_not_filed_under_this_one():
    with Stage() as st:
        player._slides_driver, player._slides_up, player._notes_up, player._current_type = object(), True, True, "url"
        web_decks.read_notes_view = lambda d: {"zoom": 5, "split": 0.7}            # the other deck's window
        with player._slides_lock:                          # an open or a slide key holds the browser
            player.save_view("A.url")
            time.sleep(0.1)
            player._slide_gen += 1                         # A went off air and B came on meanwhile
        (e,) = [x for x in st.saved_events() if x["name"] == "A.url"]
        assert e["web"] is None and e["error"], e


def main() -> int:
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    fails = 0
    for fn in tests:
        try:
            fn()
            print(f"ok   {fn.__name__}")
        except Exception as exc:                          # noqa: BLE001
            fails += 1
            print(f"FAIL {fn.__name__}: {type(exc).__name__}: {exc}")
    print(f"\nWEB-DECK-VIEW {'PASS' if not fails else 'FAIL'}: {len(tests) - fails}/{len(tests)}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
