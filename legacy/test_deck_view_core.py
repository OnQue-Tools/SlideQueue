"""
test_deck_view_core.py — the core's part in a deck's Presenter View (1.11.0): which view a deck goes on air
with, Save view, what the state says, the rename and the three-day rule, and the remote route.

    python legacy/test_deck_view_core.py

The real CommandCore and deck_views.Store over a plain dict; the player is a recorder. No PowerPoint, no window.

  C1  No saved view in the queue: no deck gets a view (SlideQueue behaves as before 1.11.0).
  C2  One saved deck switches it on for the whole queue: the others get PowerPoint's default view.
  C3  Presenter View off, or not a PowerPoint deck: no view.
  C4  Save view with nothing on air is refused with a reason.
  C5  Save view asks the player; the player's answer stores the level and marks the deck in the state.
  C6  A failed save stores nothing and logs the reason.
  C7  The state says when saving is possible.
  C8  A rename through SlideQueue carries the view to the new name.
  C9  The three days do not start counting while the watch folder is unread or unreachable.
  C10 The remote route /deck/save-view reaches save_view.
  C11 A deck with no notes anywhere: the answer without a level still marks the save as wanted (panes only).
  C12 With no saved view at all, a state costs nothing new: the watch folder is not read for the three-day rule.
  C13 The web remote's page has the button, its route, the rule that switches it on, and the mark on a deck.
  C14 On a PC with no watch folder the three-day rule runs all the same (it has only the queue to go by).
  C15 The settings file is replaced whole or not at all: a save that fails half way leaves the old one.

Google Slides (1.12.0):
  G1  A link file gets its saved view by its file name, a pasted address by the Google deck's id.
  G2  Save view on a Google deck: refused while its notes window is not open; else the player is asked, and
      its answer stores the two values and marks the deck.
  G3  A pasted address: its view is kept while the address is in the queue, and counted down once it is gone.
  G4  A web deck that is not Google's has no view and no Save view.
  G5  A Google save does not switch PowerPoint's default view on for the rest of the queue.
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except AttributeError:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))

import deck_views  # noqa: E402
import remote_server  # noqa: E402
from playlist import Playlist  # noqa: E402
from sq_core import CommandCore  # noqa: E402

TMP = tempfile.mkdtemp(prefix="sq_deckview_")
NOTHING = "no deck with a presenter screen is on air"
GOOGLE = "https://docs.google.com/presentation/d/1AbC_dEf-123/edit?usp=sharing"
GOOGLE_NAME = "google-slides-1AbC_dEf-123"


def path(name):
    p = os.path.join(TMP, name)
    if not os.path.exists(p):
        with open(p, "wb") as fh:
            fh.write(b"x")
    return p


class Rig:
    def __init__(self, presenter_view=True, folder=None, scanned=True, folder_ok=True, watch="W:/watch",
                 notes_open=True, platform="win32", pptx_in_keynote=False):
        self.notes_open = notes_open
        self.pptx_in_keynote = pptx_in_keynote
        self.data, self.clock = {}, [1000.0]
        self.store = deck_views.Store(self.data, lambda: None, now=lambda: self.clock[0])
        self.calls, self.logs, self.opened = [], [], []
        self.presenter_view, self.folder, self.scanned, self.folder_ok = presenter_view, folder or [], scanned, folder_ok
        self.watch = watch
        self.core = CommandCore(
            Playlist(platform=platform), lambda fn: fn(), open_item=self.opened.append, close_current=lambda: None,
            slide=lambda a, n: None, live_type=lambda: "pptx", ui_log=self.logs.append,
            display=lambda: {"presenter_view": self.presenter_view},
            folder_provider=lambda: list(self.folder), folder_scanned=lambda: self.scanned,
            folder_ok=lambda: self.folder_ok, watch_folder=lambda: self.watch,
            views=self.store, save_view=self.calls.append, notes_open=lambda: self.notes_open,
            platform=platform, pptx_in_keynote=lambda: self.pptx_in_keynote)

    def add(self, *names):
        for n in names:
            self.core.add(path(n))
        return [self.item(n) for n in names]

    def item(self, name):
        return next(it for it in self.core._pl.items if it.display_name == name)

    def go_live(self, name):
        idx = self.core._pl.index_of_id(self.item(name).id)
        assert self.core.arm(idx)["ok"]
        self.core.on_player_event({"type": "open_done"})

    def messages(self):
        return [e["message"] for e in self.logs]


def test_c1_no_saved_view_in_the_queue_means_no_view_for_any_deck():
    r = Rig()
    a, b = r.add("A.pptx", "B.pptx")
    assert r.core.view_for(a) is None and r.core.view_for(b) is None
    r.store.put_text("Elsewhere.pptx", 7)                   # saved, but that presentation is not in the queue
    assert r.core.view_for(a) is None


def test_c2_one_saved_deck_switches_it_on_for_the_whole_queue():
    r = Rig()
    a, b = r.add("A.pptx", "B.pptx")
    r.store.put_text("a.PPTX", 7)
    assert r.core.view_for(a) == {"split": "0.333333", "notes": "0.666667", "text": 7}
    assert r.core.view_for(b) == deck_views.default_view()


def test_c3_presenter_view_off_or_not_powerpoint_means_no_view():
    r = Rig()
    a, n = r.add("A.pptx", "N.pdf")
    r.store.put_text("A.pptx", 7)
    r.store.put_text("N.pdf", 3)
    assert r.core.view_for(n) is None
    r.presenter_view = False
    assert r.core.view_for(a) is None


def test_c4_save_view_is_refused_with_a_reason_when_nothing_is_on_air():
    r = Rig()
    r.add("A.pptx", "N.html")
    res = r.core.save_view()
    assert res == {"ok": False, "error": NOTHING} and r.calls == [], res
    r.go_live("N.html")
    assert r.core.save_view()["error"] == NOTHING and r.calls == []
    r.go_live("A.pptx")
    r.presenter_view = False
    assert r.core.save_view() == {"ok": False, "error": "Presenter View is off"} and r.calls == []


def test_c5_save_view_asks_the_player_and_the_event_stores_the_level():
    r = Rig()
    r.add("A.pptx", "B.pptx")
    r.go_live("A.pptx")
    res = r.core.save_view(source="remote")
    assert res.get("ok") and res.get("name") == "A.pptx" and r.calls == ["A.pptx"], (res, r.calls)
    assert r.core.status()["queue"][0]["view_saved"] is False
    r.core.on_player_event({"type": "view_saved", "name": "A.pptx", "text": 6, "error": ""})
    assert r.store.get("a.pptx")["text"] == 6
    q = r.core.status()["queue"]
    assert q[0]["view_saved"] is True and q[1]["view_saved"] is False, q
    assert any(m.startswith("view saved: A.pptx") for m in r.messages()), r.messages()


def test_c6_a_failed_save_stores_nothing_and_logs_the_reason():
    r = Rig()
    r.add("A.pptx")
    r.go_live("A.pptx")
    r.core.save_view()
    r.core.on_player_event({"type": "view_saved", "name": "A.pptx", "text": None,
                            "error": "Show a slide with notes, then save again"})
    assert r.store.get("A.pptx") is None and r.core.status()["queue"][0]["view_saved"] is False
    errors = [e for e in r.logs if e.get("level") == "error"]
    assert errors and "Show a slide with notes, then save again" in errors[-1]["message"], r.logs


def test_c7_status_says_when_saving_is_possible():
    r = Rig()
    r.add("A.pptx", "N.html")
    assert r.core.status()["can_save_view"] is False
    r.go_live("A.pptx")
    assert r.core.status()["can_save_view"] is True
    r.presenter_view = False
    assert r.core.status()["can_save_view"] is False
    r.presenter_view = True
    r.go_live("N.html")
    assert r.core.status()["can_save_view"] is False


def test_c8_rename_carries_the_view():
    r = Rig()
    (a,) = r.add("Old name.pptx")
    r.store.put_text("Old name.pptx", 6)
    new = os.path.join(TMP, "New name.pptx")
    os.replace(a.path_or_url, new)
    r.core.rename_path(a.path_or_url, new)
    assert r.store.get("Old name.pptx") is None and r.store.get("New name.pptx")["text"] == 6
    assert r.core.status()["queue"][0]["view_saved"] is True


def test_c9_the_three_days_do_not_start_while_the_folder_is_not_read():
    r = Rig(scanned=False)
    r.store.put_text("A.pptx", 6)
    r.core.publish_state()
    assert "gone_since" not in r.store.get("A.pptx"), "counting started before the folder was read"
    r.scanned, r.folder_ok = True, False
    r.core.publish_state()
    assert "gone_since" not in r.store.get("A.pptx"), "counting started while the folder could not be reached"
    r.folder_ok = True
    r.folder = [{"filename": "a.pptx", "path": os.path.join(TMP, "a.pptx"), "type": "pptx", "ready": True}]
    r.core.publish_state()
    assert "gone_since" not in r.store.get("A.pptx"), "a presentation in the watch folder counts as there"
    r.folder = []
    r.core.publish_state()
    assert r.store.get("A.pptx").get("gone_since") == 1000.0
    r.clock[0] += deck_views.KEEP_S + 1
    r.core.publish_state()
    assert r.store.get("A.pptx") is None


def test_c10_the_remote_route_reaches_save_view():
    r = Rig()
    assert remote_server.dispatch(r.core, "/deck/save-view", {}) == {"ok": False, "error": NOTHING}
    r.add("A.pptx")
    r.go_live("A.pptx")
    assert remote_server.dispatch(r.core, "/deck/save-view", {}).get("ok") and r.calls == ["A.pptx"]


def test_c11_a_deck_without_notes_is_marked_once_its_panes_arrive():
    r = Rig()
    r.add("A.pptx")
    r.go_live("A.pptx")
    r.core.save_view()
    r.core.on_player_event({"type": "view_saved", "name": "A.pptx", "text": None, "error": ""})
    assert any("panes only" in m for m in r.messages()), r.messages()
    assert r.store.get("A.pptx") is None                    # nothing to keep until the show ends
    r.store.put_panes("A.pptx", "0.5", "0.4")               # what main.py does with the player's pane sizes
    r.core.publish_state()
    assert r.core.status()["queue"][0]["view_saved"] is True


def test_c12_no_saved_view_means_the_folder_is_not_read_for_the_rule():
    r = Rig()
    r.add("A.pptx")
    asked, sweep = [], r.store.sweep
    r.store.sweep = lambda present: asked.append(sorted(present)) or sweep(present)
    r.core.publish_state()
    r.core.status()
    assert asked == [], f"the three-day rule ran with nothing saved ({len(asked)} times)"
    r.store.put_text("A.pptx", 6)
    r.core.publish_state()
    assert asked and asked[-1] == ["A.pptx"], f"with a saved view the rule runs over the names there ({asked})"


def test_c13_the_web_remote_page_has_the_button_the_route_and_the_mark():
    import web_remote
    page = web_remote.REMOTE_HTML
    for part in ('id="saveview"', '"/deck/save-view"', "can_save_view", "it.view_saved", ".t-view{"):
        assert part in page, f"the web remote's page has no {part}"
    off = page[page.index("function renderEmpty"):]
    off = off[:off.index("forEach")]
    assert '"saveview"' in off, "Save view is not switched off when the connection drops"


def test_c14_without_a_watch_folder_the_three_day_rule_still_runs():
    # WatchFolder.scanned stays False for ever when no folder is chosen: that must not switch the rule off
    r = Rig(watch=None, scanned=False)
    r.store.put_text("Keynote.pptx", 6)                     # saved at an earlier event; the deck is gone
    r.core.publish_state()
    assert r.store.get("Keynote.pptx").get("gone_since") == 1000.0, r.store.get("Keynote.pptx")
    r.clock[0] += deck_views.KEEP_S + 1
    r.core.publish_state()
    assert r.store.get("Keynote.pptx") is None, "another event's Keynote.pptx would get this view"


def test_c15_a_settings_save_that_fails_half_way_leaves_the_old_file():
    import main as app_main
    saved = (app_main._CONFIG_DIR, app_main._CONFIG_FILE)
    d = tempfile.mkdtemp(prefix="sq_cfg_")
    try:
        app_main._CONFIG_DIR, app_main._CONFIG_FILE = d, os.path.join(d, "config.json")
        app_main._save_config({"language": "he", "presenter_views": {"a.pptx": {"text": 6}}})
        app_main._save_config({"language": "he", "broken": object()})     # cannot be written: fails part way
        assert app_main._load_config() == {"language": "he", "presenter_views": {"a.pptx": {"text": 6}}}, \
            f"the settings file was left cut off: {open(app_main._CONFIG_FILE, encoding='utf-8').read()!r}"
        app_main._save_config({"language": "en"})
        assert app_main._load_config() == {"language": "en"}
        assert os.listdir(d) == ["config.json"], os.listdir(d)
    finally:
        app_main._CONFIG_DIR, app_main._CONFIG_FILE = saved
        shutil.rmtree(d, ignore_errors=True)


def test_g1_a_link_file_goes_by_its_name_and_a_pasted_address_by_the_deck():
    r = Rig()
    (link,) = r.add("Talk.url")
    r.core.add(GOOGLE)
    url = r.item(GOOGLE)
    assert r.core.view_for(link) is None and r.core.view_for(url) is None        # nothing saved: left alone
    r.store.put_web("talk.URL", 3, 0.61)
    r.store.put_web(GOOGLE_NAME, -1, 0.45)
    assert r.core.view_for(link) == {"zoom": 3, "split": 0.61}, r.core.view_for(link)
    assert r.core.view_for(url) == {"zoom": -1, "split": 0.45}, r.core.view_for(url)
    q = {e["display_name"]: e["view_saved"] for e in r.core.status()["queue"]}
    assert q == {"Talk.url": True, GOOGLE: True}, q
    r.presenter_view = False
    assert r.core.view_for(link) is None and r.core.view_for(url) is None


def test_g2_save_view_on_a_google_deck():
    r = Rig(notes_open=False)
    r.add("Talk.url")
    r.go_live("Talk.url")
    res = r.core.save_view()
    assert not res["ok"] and "notes window is not open" in res["error"] and r.calls == [], res
    assert r.core.status()["can_save_view"] is False
    r.notes_open = True
    assert r.core.status()["can_save_view"] is True
    r.presenter_view = False
    assert r.core.save_view() == {"ok": False, "error": "Presenter View is off"}
    r.presenter_view = True
    res = r.core.save_view()
    assert res.get("ok") and r.calls == ["Talk.url"], (res, r.calls)
    r.core.on_player_event({"type": "view_saved", "name": "Talk.url", "text": None, "error": "the page did not answer"})
    assert r.store.get("Talk.url") is None and r.core.status()["queue"][0]["view_saved"] is False
    r.core.on_player_event({"type": "view_saved", "name": "Talk.url", "text": None, "error": "",
                            "web": {"zoom": 2, "split": 0.6}})
    assert r.store.web_view("Talk.url") == {"zoom": 2, "split": 0.6}
    assert r.core.status()["queue"][0]["view_saved"] is True
    assert any(m.startswith("view saved: Talk.url") for m in r.messages()), r.messages()


def test_g3_a_pasted_address_keeps_its_view_while_it_is_in_the_queue():
    r = Rig(watch="")
    r.core.add(GOOGLE)
    r.go_live(GOOGLE)
    assert r.core.save_view().get("ok") and r.calls == [GOOGLE_NAME], r.calls
    r.core.on_player_event({"type": "view_saved", "name": GOOGLE_NAME, "text": None, "error": "",
                            "web": {"zoom": -3, "split": 0.5}})
    assert any(m.startswith("view saved: ") and "google-slides-" not in m for m in r.messages()), r.messages()
    r.clock[0] += 10 * 24 * 3600
    r.core.status()
    assert r.store.web_view(GOOGLE_NAME) == {"zoom": -3, "split": 0.5}, "swept while its address is in the queue"
    r.core.disarm()
    r.core.remove(r.core._pl.index_of_id(r.item(GOOGLE).id))
    r.core.status()
    assert "gone_since" in r.store.get(GOOGLE_NAME), r.data
    r.clock[0] += deck_views.KEEP_S + 1
    r.core.status()
    assert r.store.get(GOOGLE_NAME) is None, r.data


def test_g4_a_web_deck_that_is_not_googles_has_no_view():
    r = Rig()
    canva = "https://www.canva.com/design/DAF123/abc/view"
    r.core.add(canva)
    r.go_live(canva)
    assert r.core.view_for(r.item(canva)) is None
    assert r.core.save_view() == {"ok": False, "error": NOTHING} and r.calls == []
    assert r.core.status()["can_save_view"] is False


def test_g5_a_google_save_does_not_switch_powerpoints_default_view_on():
    r = Rig()
    a, link = r.add("A.pptx", "Talk.url")
    r.store.put_web("Talk.url", 2, 0.6)
    assert r.core.view_for(a) is None, "a PowerPoint deck got default panes because a Google deck was saved"
    assert r.core.view_for(link) == {"zoom": 2, "split": 0.6}


def test_d1_a_pdf_gets_its_saved_view_and_only_its_own_kind():
    """1.13.0: the PDF presenter screen."""
    r = Rig()
    a, d = r.add("A.pptx", "Deck.pdf")
    assert r.core.view_for(d) is None
    r.store.put_pdf("deck.PDF", 0.5, 0.3, 28)
    assert r.core.view_for(d) == {"split": 0.5, "notes": 0.3, "text": 28}, r.core.view_for(d)
    assert r.core.view_for(a) is None, "a PowerPoint deck got default panes because a PDF was saved"
    assert {e["display_name"]: e["view_saved"] for e in r.core.status()["queue"]} == {"A.pptx": False, "Deck.pdf": True}
    r.presenter_view = False
    assert r.core.view_for(d) is None


def test_d2_save_view_on_a_pdf():
    r = Rig(notes_open=False)                              # one screen: no whole presenter screen to read
    r.add("Deck.pdf")
    r.go_live("Deck.pdf")
    res = r.core.save_view()
    assert not res["ok"] and "presenter screen is not open" in res["error"] and r.calls == [], res
    r.notes_open = True
    assert r.core.status()["can_save_view"] is True
    assert r.core.save_view().get("ok") and r.calls == ["Deck.pdf"], r.calls
    r.core.on_player_event({"type": "view_saved", "name": "Deck.pdf", "text": None, "error": "",
                            "pdf": {"split": 0.55, "notes": 0.4, "text": 32}})
    assert r.store.pdf_view("Deck.pdf") == {"split": 0.55, "notes": 0.4, "text": 32}
    assert r.core.status()["queue"][0]["view_saved"] is True
    assert any(m.startswith("view saved: Deck.pdf") for m in r.messages()), r.messages()
    r.core.on_player_event({"type": "view_saved", "name": "Deck.pdf", "text": None, "error": "",
                            "pdf": {"split": 0.7}})                          # a PDF without comments
    assert r.store.pdf_view("Deck.pdf")["split"] == 0.7


def test_m1_on_a_mac_a_powerpoint_deck_gets_the_view_saved_on_a_mac():
    """1.16.0: PowerPoint for Mac. A saved deck gets its view; once one deck in the queue has one, every other
    PowerPoint deck gets an empty view, which the player reads as "PowerPoint as it was found"."""
    r = Rig(platform="darwin")
    a, b = r.add("A.pptx", "B.pptx")
    assert r.core.view_for(a) is None and r.core.view_for(b) is None
    r.store.put_mac("A.pptx", 0.49, 0.28, 133)
    assert r.core.view_for(a) == {"split": 0.49, "notes": 0.28, "zoom": 133}, r.core.view_for(a)
    assert r.core.view_for(b) == {}, r.core.view_for(b)
    assert {e["display_name"]: e["view_saved"] for e in r.core.status()["queue"]} == {"A.pptx": True, "B.pptx": False}
    r.presenter_view = False
    assert r.core.view_for(a) is None


def test_m2_a_view_saved_on_the_other_system_is_not_used():
    r = Rig(platform="darwin")
    a, b = r.add("A.pptx", "B.pptx")
    r.store.put_panes("A.pptx", "0.78", "0.62")                          # saved on a PC: registry values
    r.store.put_text("A.pptx", 5)
    assert r.core.view_for(a) is None and r.core.view_for(b) is None, (r.core.view_for(a), r.core.view_for(b))
    w = Rig()                                                       # a PC, the settings file from a Mac
    a, b = w.add("A.pptx", "B.pptx")
    w.store.put_mac("A.pptx", 0.49, 0.28, 133)
    assert w.core.view_for(a) is None and w.core.view_for(b) is None, (w.core.view_for(a), w.core.view_for(b))


def test_m3_save_view_on_a_mac_stores_what_the_player_read():
    r = Rig(platform="darwin")
    r.add("A.pptx")
    r.go_live("A.pptx")
    assert r.core.status()["can_save_view"] is True
    assert r.core.save_view().get("ok") and r.calls == ["A.pptx"], r.calls
    r.core.on_player_event({"type": "view_saved", "name": "A.pptx", "text": None, "error": "",
                            "mac": {"split": 0.4917, "notes": 0.2838, "zoom": 133}})
    assert r.store.mac_view("A.pptx") == {"split": 0.4917, "notes": 0.2838, "zoom": 133}, r.store.mac_view("A.pptx")
    assert r.core.status()["queue"][0]["view_saved"] is True
    assert "view saved: A.pptx" in r.messages(), r.messages()
    assert r.core.view_for(r.item("A.pptx")) == {"split": 0.4917, "notes": 0.2838, "zoom": 133}


KEY_LAYOUT = {"sets": [{"ConfigurationSetUUID": "5BB0", "ConfigurationSetConfigurationData": [
    {"PresenterNotesTextScaleFactor": 2.0, "VisibleElementIdentifiers": ["a", "b"]}]}], "active": "5BB0"}


def test_k1_a_keynote_deck_gets_its_saved_layout_and_the_others_nothing():
    """1.16.0: Keynote's presenter display. A deck with nothing saved gets no view even when another has one:
    the player gives Keynote its own layout back when a saved deck comes off air."""
    r = Rig(platform="darwin")
    a, b = r.add("A.key", "B.key")
    assert r.core.view_for(a) is None
    r.store.put_key("A.key", KEY_LAYOUT)
    assert r.core.view_for(a) == KEY_LAYOUT and r.core.view_for(b) is None, (r.core.view_for(a), r.core.view_for(b))
    assert {e["display_name"]: e["view_saved"] for e in r.core.status()["queue"]} == {"A.key": True, "B.key": False}
    r.presenter_view = False
    assert r.core.view_for(a) is None


def test_k2_a_powerpoint_file_gets_the_view_of_the_program_that_plays_it():
    r = Rig(platform="darwin")
    a, b = r.add("A.pptx", "B.pptx")
    r.store.put_key("A.pptx", KEY_LAYOUT)                           # saved while Keynote played it
    r.store.put_mac("A.pptx", 0.49, 0.28, 133)                      # and while PowerPoint did
    assert r.core.view_for(a) == {"split": 0.49, "notes": 0.28, "zoom": 133}
    r.pptx_in_keynote = True                                        # Settings: play PowerPoint files with Keynote
    assert r.core.view_for(a) == KEY_LAYOUT and r.core.view_for(b) is None, (r.core.view_for(a), r.core.view_for(b))


def test_k3_save_view_on_a_keynote_deck_stores_keynotes_layout():
    r = Rig(platform="darwin", notes_open=False)                    # no notes window to ask about: Keynote's own
    r.add("A.key")
    r.go_live("A.key")
    assert r.core.status()["can_save_view"] is True
    assert r.core.save_view().get("ok") and r.calls == ["A.key"], r.calls
    r.core.on_player_event({"type": "view_saved", "name": "A.key", "text": None, "error": "", "key": KEY_LAYOUT})
    assert r.store.key_view("A.key") == KEY_LAYOUT
    assert r.core.status()["queue"][0]["view_saved"] is True
    assert "view saved: A.key" in r.messages(), r.messages()
    r.presenter_view = False
    assert r.core.save_view()["error"] == "Presenter View is off"


def main() -> int:
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    fails = 0
    try:
        for fn in tests:
            try:
                fn()
                print(f"ok   {fn.__name__}")
            except Exception as exc:                          # noqa: BLE001
                fails += 1
                print(f"FAIL {fn.__name__}: {type(exc).__name__}: {exc}")
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    print(f"\nDECK-VIEW-CORE {'PASS' if not fails else 'FAIL'}: {len(tests) - fails}/{len(tests)}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
