"""
test_mac_permissions.py — what SlideQueue tells about the macOS permissions it uses (1.16.0).

    python legacy/test_mac_permissions.py
    ./mac_dev.sh gui '$PY legacy/test_mac_permissions.py'      (the states as the test runner has them)

The rule (owner, 2026-12-26): a feature that needs a macOS permission is built and asks for it; SlideQueue says
what access is given and what does not work without it; the rest keeps working.

  R1  Every permission SlideQueue uses on a Mac is listed, each with: what the access is, what SlideQueue does
      with it, what does not work without it, and the place in System Settings.
  R2  Every sentence has a Hebrew translation.
  R3  The state is "given", "not given", or "" where macOS does not tell without asking.
  R4  Reading the states asks macOS for nothing and opens nothing of another program.
  R5  "Open in System Settings" opens that permission's own page.
  R6  (Mac) The real states are read.
"""
from __future__ import annotations

import os
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except AttributeError:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

import mac_permissions as P                     # noqa: E402
from testkit import mac_gui_only, mac_only, run_tests         # noqa: E402

KEYS = ["automation", "accessibility", "full_disk", "screen_recording", "local_network"]


def test_every_permission_slidequeue_uses_is_listed():
    assert [p["key"] for p in P.PERMISSIONS] == KEYS


def test_each_says_what_it_is_what_uses_it_and_what_stops_without_it():
    for p in P.PERMISSIONS:
        for part in ("name", "access", "uses", "without"):
            assert isinstance(p[part], str) and len(p[part]) > 10 or part == "name" and p[part], (p["key"], part)
        assert p["pane"].startswith("x-apple.systempreferences:com.apple.preference.security?Privacy_"), p
    by = {p["key"]: p for p in P.PERMISSIONS}
    assert "NDI" in by["screen_recording"]["uses"] and "NDI" in by["screen_recording"]["without"]
    assert "Keynote" in by["full_disk"]["uses"] and "Keynote" in by["full_disk"]["without"]
    assert "clicker" in by["accessibility"]["uses"] and "clicker" in by["accessibility"]["without"]
    assert "Keynote" in by["automation"]["without"] and "PowerPoint" in by["automation"]["without"]
    # the wide one is called wide
    assert "widest" in by["full_disk"]["access"], by["full_disk"]["access"]


def test_the_names_are_the_ones_system_settings_shows():
    names = {p["key"]: p["name"] for p in P.PERMISSIONS}
    assert names == {"automation": "Automation", "accessibility": "Accessibility",
                     "full_disk": "Full Disk Access", "screen_recording": "Screen & System Audio Recording",
                     "local_network": "Local Network"}, names


def test_every_sentence_has_a_hebrew_translation():
    import i18n
    for p in P.PERMISSIONS:
        for part in ("access", "uses", "without"):
            assert p[part] in i18n.HE, (p["key"], part)
    for text in list(P.STATE_TEXT.values()) + [P.INTRO, P.PAGE, P.OPEN, P.USES, P.WITHOUT, P.RESTART_NOTE,
                                               P.ASK_TITLE, P.ASK_INTRO, P.ASK_MACOS, P.LATER, P.NEVER,
                                               P.FULL_DISK_HOW]:
        assert text in i18n.HE, text


def test_state_is_given_not_given_or_not_told():
    checks = {"accessibility": lambda: True, "full_disk": lambda: False, "screen_recording": lambda: True}
    got = P.states(checks)
    assert got == {"automation": "", "accessibility": "given", "full_disk": "not given",
                   "screen_recording": "given", "local_network": ""}, got
    assert set(P.STATE_TEXT) == {"given", "not given", ""}


def test_a_check_that_fails_reads_as_not_given():
    def broken():
        raise OSError("no such framework")
    assert P.states({"accessibility": broken, "full_disk": lambda: True,
                     "screen_recording": lambda: True})["accessibility"] == "not given"


def test_reading_full_disk_access_opens_macos_own_list_and_nothing_of_keynote():
    opened = []

    def refuse(path, flags):
        opened.append(path)
        raise PermissionError(1, "Operation not permitted")
    assert P.full_disk_given(opener=refuse, home="/Users/x") is False
    assert opened == ["/Users/x/Library/Application Support/com.apple.TCC/TCC.db",
                      "/Library/Application Support/com.apple.TCC/TCC.db"], opened
    closed = []
    assert P.full_disk_given(opener=lambda path, flags: 7, home="/Users/x", close=closed.append) is True
    assert closed == [7]
    assert not [p for p in opened if "Keynote" in p or "Containers" in p]


def test_full_disk_access_is_told_on_macos_27_too():
    """macOS 27 has no ~/Library/Application Support/com.apple.TCC (build Mac, 27.2, 2026-12-27), so the old
    test said "not allowed" whatever was allowed. The Mac's own list in /Library is there on every macOS:
    measured that day, it opens for a program with Full Disk Access and is refused (EPERM) for one without."""
    def macos27(given):
        def opener(path, flags):
            if path.startswith("/Users/"):
                raise FileNotFoundError(2, "No such file or directory")
            if given:
                return 9
            raise PermissionError(1, "Operation not permitted")
        return opener
    closed = []
    assert P.full_disk_given(opener=macos27(True), home="/Users/x", close=closed.append) is True
    assert closed == [9]
    assert P.full_disk_given(opener=macos27(False), home="/Users/x") is False


# ── asking ahead of the show (1.16.0 build 9) ─────────────────────────────────
# Save view for Keynote answered in a rehearsal that SlideQueue needs Full Disk Access, and giving it meant
# closing the presentation first. SlideQueue asks for a permission itself, with a pop-up, ahead of the show.

GIVEN = {"automation": "", "accessibility": "given", "full_disk": "given", "screen_recording": "given",
         "local_network": ""}


def _states(**not_given):
    return lambda: {**GIVEN, **{k: "not given" for k in not_given}}


def test_what_the_queue_and_the_settings_need():
    assert P.needed([], "powerpoint", ndi=False) == ["accessibility"]          # the clicker, the shortcuts
    assert P.needed(["key", "pdf"], "powerpoint", ndi=False) == ["accessibility", "full_disk"]
    assert P.needed(["pptx"], "keynote", ndi=False) == ["accessibility", "full_disk"]
    assert P.needed(["pptx"], "powerpoint", ndi=False) == ["accessibility"]
    assert P.needed(["pptx"], "powerpoint", ndi=True) == ["accessibility", "screen_recording"]


def test_a_missing_permission_is_asked_for_when_the_need_comes_up():
    shown = []
    a = P.Asker(states=_states(full_disk=1, screen_recording=1), show=shown.append)
    a.look(["pdf"], "powerpoint", ndi=False, live=False)
    assert shown == [], shown                              # nothing that is needed is missing
    a.look(["pdf", "key"], "powerpoint", ndi=False, live=False)
    assert shown == [["full_disk"]], shown                 # a Keynote deck came into the queue
    a.look(["pdf", "key"], "powerpoint", ndi=False, live=False)
    assert shown == [["full_disk"]], shown                 # once a run, not at every change of the queue
    a.look(["pdf", "key"], "powerpoint", ndi=True, live=False)
    assert shown == [["full_disk"], ["screen_recording"]], shown


def test_it_never_asks_in_the_middle_of_a_show():
    shown = []
    a = P.Asker(states=_states(full_disk=1), show=shown.append)
    a.look(["key"], "powerpoint", ndi=False, live=True)
    assert shown == [], shown                              # a deck is on air: not now
    a.look(["key"], "powerpoint", ndi=False, live=False)
    assert shown == [["full_disk"]], shown                 # the show is over: now


def test_what_is_allowed_or_was_turned_down_for_good_is_not_asked_for():
    shown, asked = [], []

    def states():
        asked.append(1)
        return dict(GIVEN)
    a = P.Asker(states=states, show=shown.append)
    a.look(["key"], "powerpoint", ndi=True, live=False)
    assert shown == [], shown
    b = P.Asker(states=_states(accessibility=1, full_disk=1), show=shown.append, skipped=["full_disk"])
    b.look(["key"], "powerpoint", ndi=False, live=False)
    assert shown == [["accessibility"]], shown
    # and macOS is not questioned at every change of the queue: only when a need is new
    asked.clear()
    a.look(["key"], "powerpoint", ndi=True, live=False)
    a.look(["key"], "powerpoint", ndi=True, live=False)
    assert asked == [], asked


def test_asking_uses_macos_own_box_where_it_has_one():
    """Accessibility and Screen Recording have a box of macOS's own; Full Disk Access has none (Apple: "There
    is no API for Full Disk Access. It must be enabled by the user"), so its page in System Settings opens."""
    did = []
    kw = {"accessibility": lambda: did.append("macOS asks for Accessibility"),
          "screen_recording": lambda: did.append("macOS asks for Screen Recording"),
          "settings": lambda key: did.append("settings " + key)}
    assert P.ask("accessibility", **kw) == "macos"
    assert P.ask("screen_recording", **kw) == "macos"
    assert P.ask("full_disk", **kw) == "settings"
    assert P.ask("automation", **kw) == "settings"
    assert did == ["macOS asks for Accessibility", "macOS asks for Screen Recording", "settings full_disk",
                   "settings automation"], did
    assert [p["key"] for p in P.PERMISSIONS if p.get("ask") == "macos"] == ["accessibility", "screen_recording"]


def test_the_app_looks_when_the_queue_changes_and_at_the_start():
    src = open(os.path.join(HERE, "main.py"), encoding="utf-8").read()
    state = src[src.index("def on_core_state(snap):"):]
    assert "self._look_at_permissions()" in state[:state.index("self._make_views()")]
    assert "mac_permissions.Asker(" in src and "self._ui.show_permissions(" in src


def test_the_settings_page_asks_macos_too_for_what_is_not_allowed():
    """Settings › Permissions: a permission macOS has a box for, and that is not allowed, gets "Ask macOS"
    there as well. Allowed, or without a box: the button opens its page in System Settings as before."""
    assert P.button("accessibility", "not given") == (P.ASK_MACOS, P.ask)
    assert P.button("screen_recording", "not given") == (P.ASK_MACOS, P.ask)
    assert P.button("accessibility", "given") == (P.OPEN, P.open_settings)
    assert P.button("full_disk", "not given") == (P.OPEN, P.open_settings)
    assert P.button("automation", "") == (P.OPEN, P.open_settings)
    src = open(os.path.join(HERE, "ui.py"), encoding="utf-8").read()
    page = src[src.index('_page("permissions"'):src.index("mac_permissions.RESTART_NOTE")]
    assert "mac_permissions.button(perm[\"key\"], state)" in page, "the Settings page does not use it"


def test_the_app_tells_the_asker_what_is_in_the_queue_and_whether_a_deck_is_on_air():
    import main

    class Queue:
        def count(self, kind):
            return {"key": 2, "pptx": 0, "pdf": 3}.get(kind, 0)

    class App:
        _playlist = Queue()
        _config = {"mac_pptx_app": "keynote", "ndi": {"enabled": True}}
        looks, shown, saved = [], [], []

        class _perm_asker:
            @staticmethod
            def look(types, pptx_app, ndi, live):
                App.looks.append((types, pptx_app, ndi, live))

        class _ui:
            @staticmethod
            def show_permissions(keys, ask, skip, states):
                App.shown.append((keys, ask, skip, states))

        def _on_config_changed(self, changes):
            App.saved.append(changes)

    app = App()
    app._skip_permissions = lambda keys: main.SlideQueueApp._skip_permissions(app, keys)
    real = main.player.current_type
    try:
        main.player.current_type = lambda: ""
        main.SlideQueueApp._look_at_permissions(app)
        main.player.current_type = lambda: "key"
        main.SlideQueueApp._look_at_permissions(app)
    finally:
        main.player.current_type = real
    assert App.looks == [(["key"], "keynote", True, False), (["key"], "keynote", True, True)], App.looks
    main.SlideQueueApp._ask_permissions(app, ["full_disk"])
    keys, ask, skip, states = App.shown[0]
    assert keys == ["full_disk"] and ask is P.ask and states is P.states
    skip(["full_disk"])                                   # "Don't ask again" is kept in the settings
    assert App.saved == [{"mac_permissions_skipped": ["full_disk"]}], App.saved


@mac_gui_only
def test_the_accessibility_box_call_works_on_this_mac():
    """The test runner has Accessibility, so macOS shows nothing and answers yes."""
    assert P.ask_accessibility() is True


def test_open_in_system_settings_opens_that_permissions_page():
    ran = []
    P.open_settings("screen_recording", run=lambda cmd, **kw: ran.append(cmd))
    assert ran == [["open", "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture"]], ran
    P.open_settings("full_disk", run=lambda cmd, **kw: ran.append(cmd))
    assert ran[-1][1].endswith("Privacy_AllFiles")


def test_the_screen_recording_page_is_the_one_ndi_names():
    import ndi_mac
    by = {p["key"]: p for p in P.PERMISSIONS}
    assert by["screen_recording"]["pane"] == ndi_mac.SCREEN_RECORDING_PANE


@mac_only
def test_real_states_are_read():
    got = P.states()
    print("   permissions of this test runner:", got)
    assert set(got) == set(KEYS)
    assert got["automation"] == "" and got["local_network"] == ""
    assert all(got[k] in ("given", "not given") for k in ("accessibility", "full_disk", "screen_recording"))


if __name__ == "__main__":
    sys.exit(run_tests(globals(), sys.argv[1:], "MAC-PERMISSIONS"))
