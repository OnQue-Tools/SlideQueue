"""
test_deck_views.py — the rules of a deck's Presenter View (1.11.0): the name it is filed under, the notes text
ladder, the count Save makes, and the store with its three-day rule.

    python legacy/test_deck_views.py

Nothing here touches PowerPoint, the registry, the mouse or the screen: the ladder is a stand-in with the
behaviour measured on PowerPoint 16 on 2026-12-22 (9 sizes, a notch past either end does nothing).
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

import deck_views  # noqa: E402


class Ladder:
    """PowerPoint's notes text size: 9 levels; *text* False = nothing in the notes to see change."""

    def __init__(self, level, text=True, covered=False):
        self.level, self.text, self.covered, self._last = level, text, covered, None
        self.sent = 0

    def notch(self, d):
        if self.covered:
            return False
        self.sent += 1
        before = self.level
        self.level = max(0, min(8, self.level + d))
        self._last = self.text and self.level != before
        return True

    def changed(self):
        return bool(self._last)


def test_key_is_the_folded_file_name():
    assert deck_views.deck_key(r"C:\Show\Day 1\Keynote.PPTX") == deck_views.deck_key("keynote.pptx")
    assert deck_views.deck_key("Cafe\u0301.pptx") == deck_views.deck_key("Caf\u00e9.pptx")
    assert deck_views.deck_key("C:/Show/שלום.pptx") == deck_views.deck_key("שלום.pptx")


def test_notches_reach_every_level_from_every_start():
    for start in range(9):
        for level in range(9):
            lad = Ladder(start)
            for d in deck_views.notches_to(level):
                lad.notch(d)
            assert lad.level == level, (start, level, lad.level)
    assert deck_views.notches_to(7) == [1] * 9 + [-1], deck_views.notches_to(7)
    assert deck_views.notches_to(99) == deck_views.notches_to(8) and deck_views.notches_to(-3) == deck_views.notches_to(0)


def test_count_finds_every_level_and_leaves_it_there():
    for start in range(9):
        lad = Ladder(start)
        assert deck_views.count_level(lad.notch, lad.changed) == (start, ""), start
        assert lad.level == start, (start, lad.level)


def test_count_that_sees_no_change_fails_with_its_own_reason():
    lad = Ladder(5, text=False)
    level, reason = deck_views.count_level(lad.notch, lad.changed)
    assert level is None and reason == deck_views.UNSEEN and reason != deck_views.NO_NOTES, reason
    assert lad.level == 5


def test_count_stops_and_goes_back_when_something_else_is_moving():
    """changed() answers None when the picture will not hold still (a video started): the count cannot be
    trusted, so nothing is reported and the notches already counted are taken back."""
    for start in (3, 6):
        lad = Ladder(start)
        looks = []

        def changed():
            looks.append(1)
            return None if len(looks) == 3 else lad.changed()
        level, reason = deck_views.count_level(lad.notch, changed)
        assert level is None and reason == deck_views.MOVING, (level, reason)
        assert lad.level in (start, start + 1), (start, lad.level)   # the two counted are back; the third is unknown


def test_count_goes_back_when_a_notch_cannot_be_sent_half_way():
    lad = Ladder(4)
    sent = []

    def notch(d):
        sent.append(d)
        if len(sent) == 3:                       # the third notch up is refused (the window got covered)
            return False
        return lad.notch(d)
    level, reason = deck_views.count_level(notch, lad.changed)
    assert level is None and reason == deck_views.COVERED
    assert lad.level == 4, lad.level             # two up were counted, two down took them back


def test_count_when_covered_sends_nothing_more():
    lad = Ladder(5, covered=True)
    level, reason = deck_views.count_level(lad.notch, lad.changed)
    assert level is None and reason and lad.sent == 0 and lad.level == 5


def test_store_view_for_fills_missing_parts_with_the_defaults():
    s = deck_views.Store({}, lambda: None)
    s.put_text("A.pptx", 7)
    assert s.view_for("a.PPTX") == {"split": "0.333333", "notes": "0.666667", "text": 7}
    assert s.view_for("never-saved.pptx") == deck_views.default_view()
    s.put_panes(r"C:\x\A.pptx", "0.624413", "0.441524")
    assert s.view_for("A.pptx") == {"split": "0.624413", "notes": "0.441524", "text": 7}


def test_store_ignores_malformed_entries():
    data = {"a.pptx": "nonsense", "b.pptx": {"text": 99, "split": "abc", "notes": "0.5"}, "c.pptx": {"text": 3},
            "d.pptx": {"text": True, "split": "1.5", "notes": 0.4}}
    s = deck_views.Store(data, lambda: None)
    assert s.get("a.pptx") is None
    assert s.view_for("b.pptx") == {"split": "0.333333", "notes": "0.5", "text": 5}
    assert s.view_for("c.pptx")["text"] == 3
    assert s.view_for("d.pptx") == deck_views.default_view()
    assert deck_views.Store("not a dict", lambda: None).get("a.pptx") is None


def test_store_saves_after_every_change_and_any_saved_goes_by_name():
    saves = []
    s = deck_views.Store({}, lambda: saves.append(1))
    s.put_text("A.pptx", 6)
    s.put_panes("A.pptx", "0.5", "0.4")
    assert len(saves) == 2
    assert s.any_saved([r"D:\Day 2\a.PPTX", "b.pptx"]) and not s.any_saved(["b.pptx"]) and not s.any_saved([])


def test_sweep_three_day_rule():
    clock = [1000.0]
    saves = []
    s = deck_views.Store({}, lambda: saves.append(1), now=lambda: clock[0])
    s.put_panes("A.pptx", "0.6", "0.4")
    assert s.sweep(["a.pptx"]) is False                          # present: nothing to do
    assert s.sweep([]) is True and s.get("A.pptx") is not None   # gone: stamped, kept
    assert s.sweep([]) is False                                  # still gone: the stamp is not moved
    clock[0] += deck_views.KEEP_S - 1
    assert s.sweep(["A.pptx"]) is True and "gone_since" not in s.get("A.pptx")   # back in time: countdown dropped
    s.sweep([])
    clock[0] += deck_views.KEEP_S + 1
    assert s.sweep([]) is True and s.get("A.pptx") is None       # gone three days: deleted
    assert deck_views.KEEP_S == 3 * 24 * 3600


def test_rename_moves_the_view():
    s = deck_views.Store({}, lambda: None)
    s.put_text("Old.pptx", 6)
    s.rename("Old.pptx", "New.pptx")
    assert s.get("Old.pptx") is None and s.get("new.pptx")["text"] == 6
    s.rename("nothing.pptx", "other.pptx")                       # nothing saved under that name: nothing happens
    assert s.get("other.pptx") is None


def store(data):
    saves = []
    return deck_views.Store(data, lambda: saves.append(1)), saves


def test_w1_a_web_view_is_kept_and_given_back():
    """1.12.0, Google Slides: the notes text size as presses from the default, the divider as the notes side's
    share of the window."""
    s, saves = store({})
    assert s.web_view("Talk.url") is None
    s.put_web("Talk.url", 3, 0.6123)
    assert s.web_view("talk.URL") == {"zoom": 3, "split": 0.6123} and len(saves) == 1
    s.put_web("Talk.url", 99, 0.5)                               # more presses than Google was ever seen to take
    assert s.web_view("Talk.url")["zoom"] == deck_views.WEB_ZOOM_MAX
    s.put_web("Talk.url", -99, 0.5)
    assert s.web_view("Talk.url")["zoom"] == deck_views.WEB_ZOOM_MIN


def test_w2_a_web_view_and_a_powerpoint_view_do_not_mix():
    s, _ = store({})
    s.put_web("Talk.url", -2, 0.4)
    assert s.view_for("Talk.url") == deck_views.default_view()   # PowerPoint's parts: none saved here
    assert not s.any_saved(["Talk.url"]), "a Google save switched PowerPoint's default view on for the queue"
    s.put_text("Talk.pptx", 7)
    assert s.web_view("Talk.pptx") is None and s.any_saved(["Talk.pptx", "Talk.url"])
    assert s.get("Talk.url") is not None                         # it is a saved view all the same (the mark)


def test_w3_bad_web_values_in_the_settings_file_are_not_used():
    data = {"a.url": {"web_zoom": True, "web_split": "0.5"}, "b.url": {"web_zoom": 2.5, "web_split": 1.0},
            "c.url": {"web_zoom": 2, "web_split": 0.0}, "d.url": {"web_zoom": "3", "web_split": 0.7}}
    s, _ = store(data)
    assert s.web_view("a.url") is None and s.web_view("b.url") is None
    assert s.web_view("c.url") == {"zoom": 2} and s.web_view("d.url") == {"split": 0.7}


def test_w4_a_pdfs_view_is_kept_and_does_not_mix_with_the_others():
    """1.13.0: the PDF presenter screen's two dividers and its notes text size."""
    s, saves = store({})
    assert s.pdf_view("Deck.pdf") is None
    s.put_pdf("Deck.pdf", 0.5, 0.3, 28)
    assert s.pdf_view("deck.PDF") == {"split": 0.5, "notes": 0.3, "text": 28} and len(saves) == 1
    assert not s.any_saved(["Deck.pdf"]), "a PDF save switched PowerPoint's default view on for the queue"
    assert s.web_view("Deck.pdf") is None and s.view_for("Deck.pdf") == deck_views.default_view()
    s.put_pdf("NoNotes.pdf", 0.7, None, None)                    # a PDF without comments: one divider only
    assert s.pdf_view("NoNotes.pdf") == {"split": 0.7}
    bad, _ = store({"a.pdf": {"pdf_split": "0.5", "pdf_notes": 2.0, "pdf_text": True},
                    "b.pdf": {"pdf_split": 0.4, "pdf_notes": 0.0, "pdf_text": 500}})
    assert bad.pdf_view("a.pdf") is None and bad.pdf_view("b.pdf") == {"split": 0.4}


def test_m1_a_mac_powerpoint_view_is_kept_and_given_back():
    """1.16.0, PowerPoint on a Mac: each divider as its share of the way it can go, the notes zoom in per cent
    (all three are read off Presenter View at the press of Save)."""
    s, saves = store({})
    assert s.mac_view("Talk.pptx") is None
    s.put_mac("Talk.pptx", 0.49167, 0.28378, 133)
    assert s.mac_view("talk.PPTX") == {"split": 0.4917, "notes": 0.2838, "zoom": 133} and len(saves) == 1
    s.put_mac("Talk.pptx", 1.4, -0.2, 5000)                      # a divider at its end; a zoom never seen
    assert s.mac_view("Talk.pptx") == {"split": 1.0, "notes": 0.0, "zoom": deck_views.MAC_ZOOM_MAX}


def test_m2_a_mac_view_and_a_windows_view_do_not_mix():
    s, _ = store({})
    s.put_mac("Talk.pptx", 0.5, 0.3, 100)
    assert s.view_for("Talk.pptx") == deck_views.default_view()  # Windows PowerPoint's parts: none saved here
    assert not s.any_saved(["Talk.pptx"]), "a Mac save switched Windows PowerPoint's default view on"
    assert s.any_mac(["Other.pptx", "Talk.pptx"]) and not s.any_mac(["Other.pptx"])
    assert s.web_view("Talk.pptx") is None and s.pdf_view("Talk.pptx") is None
    assert s.get("Talk.pptx") is not None                        # it is a saved view all the same (the mark)
    s.put_text("Win.pptx", 7)
    assert not s.any_mac(["Win.pptx"]) and s.mac_view("Win.pptx") is None


def test_k1_a_keynote_layout_is_kept_and_given_back():
    # 1.16.0: Keynote's presenter display, kept whole as Keynote wrote it
    layout = {"sets": [{"ConfigurationSetUUID": "5BB0", "ConfigurationSetConfigurationData": [
        {"PresenterNotesTextScaleFactor": 2.0, "VisibleElementIdentifiers": ["a", "b"]}]}], "active": "5BB0"}
    data = {}
    store = deck_views.Store(data, lambda: None)
    assert store.key_view("Talk.key") is None
    store.put_key("Talk.key", layout)
    assert store.key_view("talk.KEY") == layout
    assert deck_views.Store(data, lambda: None).key_view("Talk.key") == layout        # from the settings file
    assert not store.any_saved(["Talk.key"]), "a Keynote layout switched PowerPoint's default view on"
    assert store.mac_view("Talk.key") is None and store.pdf_view("Talk.key") is None
    store.put_key("Talk.key", {"sets": None, "active": None})         # Keynote's own default, saved as such
    assert store.key_view("Talk.key") == {"sets": None, "active": None}


def test_k2_a_broken_keynote_layout_in_the_settings_file_is_not_used():
    for bad in ("text", 5, [], {"sets": "x", "active": "5BB0"}, {"sets": [], "active": 7}, {"active": "5BB0"}):
        store = deck_views.Store({"talk.key": {"key_view": bad}}, lambda: None)
        assert store.key_view("Talk.key") is None, bad

def test_m4_a_mac_view_without_the_notes_size_keeps_the_dividers():
    # a PowerPoint whose two notes buttons do not say their size: the dividers are still worth keeping, and
    # a size saved before is not given back as if it were this press's
    store = deck_views.Store({}, lambda: None)
    store.put_mac("A.pptx", 0.5, 0.3, 200)
    store.put_mac("A.pptx", 0.6, 0.4, None)
    assert store.mac_view("A.pptx") == {"split": 0.6, "notes": 0.4}, store.mac_view("A.pptx")

def test_m3_bad_mac_values_in_the_settings_file_are_not_used():
    data = {"a.pptx": {"mac_split": "0.5", "mac_notes": 2.0, "mac_zoom": True},
            "b.pptx": {"mac_split": 0.4, "mac_notes": -0.1, "mac_zoom": 100.0},
            "c.pptx": {"mac_split": 0.0, "mac_notes": 1.0, "mac_zoom": 150}}
    s, _ = store(data)
    assert s.mac_view("a.pptx") is None and s.mac_view("b.pptx") == {"split": 0.4}
    assert s.mac_view("c.pptx") == {"split": 0.0, "notes": 1.0, "zoom": 150}     # a divider may sit at an end
    assert not s.any_mac(["a.pptx"])

# ── 1.16.0: a saved view goes to the other machines (the backup) ─────────────────────────────────────────────
class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


def shared_store(data=None, t=1000.0):
    clock, told, saves = Clock(t), [], []
    s = deck_views.Store({} if data is None else data, lambda: saves.append(1), now=clock, on_put=told.append)
    return s, clock, told, saves


def test_s1_a_save_is_dated_and_told_and_given_out_without_the_countdown():
    s, clock, told, _ = shared_store()
    s.put_pdf("Talk.PDF", 0.6, 0.4, 20)
    assert told == ["talk.pdf"]
    assert s.shared("Talk.pdf") == {"name": "talk.pdf", "at": 1000.0,
                                    "parts": {"pdf_split": 0.6, "pdf_notes": 0.4, "pdf_text": 20}}
    s.sweep([])                                              # the name is not in SlideQueue: the countdown starts
    assert "gone_since" in s.get("talk.pdf") and "gone_since" not in s.shared("talk.pdf")["parts"]
    assert s.shared("other.pdf") is None and [e["name"] for e in s.shared_all()] == ["talk.pdf"]
    assert s.pdf_view("talk.pdf") == {"split": 0.6, "notes": 0.4, "text": 20}     # the date is no part of a view


def test_s2_pane_sizes_that_did_not_change_are_not_told_again():
    """Windows PowerPoint: the pane sizes arrive when the deck comes off air, every time. Only a change is news."""
    s, clock, told, _ = shared_store()
    s.put_text("a.pptx", 6)
    s.put_panes("a.pptx", "0.4", "0.6")
    assert told == ["a.pptx", "a.pptx"]
    clock.t = 2000.0
    s.put_panes("a.pptx", "0.4", "0.6")
    assert told == ["a.pptx", "a.pptx"] and s.shared("a.pptx")["at"] == 1000.0
    s.put_panes("a.pptx", "0.5", "0.6")
    assert len(told) == 3 and s.shared("a.pptx")["at"] == 2000.0


def test_s3_a_view_from_another_machine_is_kept_and_told_to_nobody():
    s, clock, told, saves = shared_store()
    s.put_pdf("talk.pdf", 0.6, 0.4, 20)
    told.clear()
    saves.clear()
    got = s.take({"name": "Talk.pdf", "at": 990.0, "parts": {"pdf_split": 0.7}}, fresh=True, system="windows",
                 sender_now=1000.0)
    assert got == (True, "") and told == [] and len(saves) == 1
    assert s.pdf_view("talk.pdf") == {"split": 0.7}          # a PDF without comments: its notes parts go
    assert s.shared("talk.pdf")["at"] == 990.0


def test_s4_powerpoint_views_do_not_cross_between_windows_and_a_mac_but_pdf_and_google_ones_do():
    mac_ppt = {"name": "a.pptx", "at": 5.0, "parts": {"mac_split": 0.5, "mac_notes": 0.5, "mac_zoom": 133}}
    win_ppt = {"name": "a.pptx", "at": 5.0, "parts": {"split": "0.4", "notes": "0.6", "text": 6}}
    web = {"name": "t.url", "at": 5.0, "parts": {"web_zoom": 2, "web_split": 0.5}}
    for system, own, other in (("windows", win_ppt, mac_ppt), ("mac", mac_ppt, win_ppt)):
        s, _, _, saves = shared_store()
        assert s.take(other, fresh=True, system=system, sender_now=5.0) == (False, deck_views.OTHER_SYSTEM)
        assert s.get("a.pptx") is None and saves == []
        assert s.take(own, fresh=True, system=system, sender_now=5.0) == (True, "")
        assert s.take(web, fresh=True, system=system, sender_now=5.0) == (True, "")
        assert s.web_view("t.url") == {"zoom": 2, "split": 0.5}
    s, _, _, _ = shared_store()
    mixed = {"name": "a.pptx", "at": 5.0, "parts": dict(mac_ppt["parts"], **win_ppt["parts"])}
    assert s.take(mixed, fresh=True, system="windows", sender_now=5.0) == (True, "")
    assert s.get("a.pptx") == win_ppt["parts"]               # only what this computer can use


def test_s5_values_that_cannot_be_read_are_not_kept():
    s, _, _, saves = shared_store()
    for entry in ({"name": "a.pdf", "parts": {"pdf_split": "wide"}}, {"name": "a.pdf", "parts": {}},
                  {"name": "a.pdf", "parts": [1]}, {"name": "", "parts": {"pdf_split": 0.5}},
                  {"name": 7, "parts": {"pdf_split": 0.5}}, {"parts": {"pdf_split": 0.5}}, "a.pdf", None,
                  {"name": "x" * 400 + ".pdf", "parts": {"pdf_split": 0.5}},
                  {"name": "a.pdf", "parts": {"gone_since": 5.0}},
                  {"name": "a.key", "parts": {"key_view": {"sets": ["x" * 300000], "active": None}}}):
        assert s.take(entry, fresh=True, system="mac", sender_now=5.0) == (False, deck_views.NOT_READ), entry
    assert len(s) == 0 and saves == []
    # one bad value among good ones: the good ones are kept, as from the settings file
    assert s.take({"name": "a.pdf", "parts": {"pdf_split": 0.5, "pdf_text": 9999}}, fresh=True, system="mac",
                  sender_now=5.0) == (True, "")
    assert s.pdf_view("a.pdf") == {"split": 0.5}


def test_s6_when_both_machines_saved_the_newer_save_wins_once_they_meet_again():
    """Not fresh: what a machine sends when another comes (back) online. A press of Save (fresh) always wins."""
    s, clock, told, _ = shared_store()
    s.put_pdf("a.pdf", 0.6, None, None)                       # saved here at 1000
    older = {"name": "a.pdf", "at": 900.0, "parts": {"pdf_split": 0.3}}
    newer = {"name": "a.pdf", "at": 1100.0, "parts": {"pdf_split": 0.8}}
    same = {"name": "a.pdf", "at": 1000.0, "parts": {"pdf_split": 0.2}}
    undated = {"name": "a.pdf", "parts": {"pdf_split": 0.1}}
    clock.t = 1200.0
    for entry in (older, same, undated):
        assert s.take(entry, fresh=False, system="windows", sender_now=1200.0) == (False, deck_views.NEWER_HERE)
        assert s.pdf_view("a.pdf") == {"split": 0.6}
    assert s.take(newer, fresh=False, system="windows", sender_now=1200.0) == (True, "")
    assert s.pdf_view("a.pdf") == {"split": 0.8}
    assert s.take(older, fresh=True, system="windows", sender_now=1200.0) == (True, "")     # a press of Save
    assert s.pdf_view("a.pdf") == {"split": 0.3}
    # a name not saved here is simply taken; a save from before 1.16.0 (no date) gives way to a dated one
    assert s.take({"name": "b.pdf", "at": 1.0, "parts": {"pdf_split": 0.5}}, fresh=False, system="windows",
                  sender_now=1200.0) == (True, "")
    s2, _, _, _ = shared_store({"c.pdf": {"pdf_split": 0.5}})
    assert s2.take({"name": "c.pdf", "at": 1.0, "parts": {"pdf_split": 0.9}}, fresh=False, system="windows",
                   sender_now=1000.0) == (True, "")
    assert told == ["a.pdf"]


def test_s7_two_clocks_that_disagree_do_not_decide_which_save_is_newer():
    """The other machine says what time it has: a save is dated by how long ago it was made."""
    s, clock, _, _ = shared_store(t=1000.0)
    s.put_pdf("a.pdf", 0.6, None, None)                       # here, 100 s ago by this clock
    clock.t = 1100.0
    ahead = {"name": "a.pdf", "at": 9000.0, "parts": {"pdf_split": 0.3}}       # 500 s ago by a clock far ahead
    assert s.take(ahead, fresh=False, system="windows", sender_now=9500.0) == (False, deck_views.NEWER_HERE)
    behind = {"name": "a.pdf", "at": 40.0, "parts": {"pdf_split": 0.9}}        # 10 s ago by a clock far behind
    assert s.take(behind, fresh=False, system="windows", sender_now=50.0) == (True, "")
    assert s.shared("a.pdf")["at"] == 1090.0
    future = {"name": "b.pdf", "at": 99999.0, "parts": {"pdf_split": 0.9}}     # dated after its own "now"
    assert s.take(future, fresh=True, system="windows", sender_now=50.0) == (True, "")
    assert s.shared("b.pdf")["at"] == 1100.0


def test_s8_a_keynote_layout_goes_from_mac_to_mac_only():
    view = {"sets": [{"name": "Custom", "layout": [1, 2, 3]}], "active": "Custom"}
    entry = {"name": "Talk.key", "at": 5.0, "parts": {"key_view": view}}
    s, _, _, _ = shared_store()
    assert s.take(entry, fresh=True, system="mac", sender_now=5.0) == (True, "")
    assert s.key_view("talk.key") == view
    s, _, _, _ = shared_store()
    assert s.take(entry, fresh=True, system="windows", sender_now=5.0) == (False, deck_views.OTHER_SYSTEM)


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
    print(f"\nDECK-VIEWS {'PASS' if not fails else 'FAIL'}: {len(tests) - fails}/{len(tests)}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
