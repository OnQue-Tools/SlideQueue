"""
test_mac_apps.py — SlideQueue talking to Keynote and PowerPoint on a Mac: the AppleScript runner, Keynote's
screen map, the deck drivers. Script-level tests use fakes and run anywhere; @mac_only tests talk to the real
apps and need the Mac's GUI session (Automation permission):

    python legacy/test_mac_apps.py
    ./mac_dev.sh gui '$PY legacy/test_mac_apps.py'
"""
from __future__ import annotations

import os
import plistlib
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

from testkit import mac_gui_only, mac_only, run_tests  # noqa: E402


def raises(exc_type, fn, *args, match: str = "", **kw):
    try:
        fn(*args, **kw)
    except exc_type as exc:
        assert match in str(exc), f"{exc!r} does not mention {match!r}"
        return exc
    raise AssertionError(f"{exc_type.__name__} not raised")


# ── the script runner ─────────────────────────────────────────────────────────

def test_q_escapes_quotes_and_backslashes():
    from mac_script import q
    assert q('a "b" \\ c') == '"a \\"b\\" \\\\ c"'
    assert q('/Users/x/אולם "A" deck.key') == '"/Users/x/אולם \\"A\\" deck.key"'
    assert q("") == '""'


def test_parse_error_codes():
    from mac_script import NeedsAccessibilityError, NotAllowedError, ScriptError, parse_error
    e = parse_error("0:12: execution error: Not authorized to send Apple events to Keynote. (-1743)\n")
    assert isinstance(e, NotAllowedError) and e.code == -1743
    assert isinstance(parse_error("execution error: System Events got an error: not allowed. (-25211)"),
                      NeedsAccessibilityError)
    assert isinstance(parse_error("execution error: Access not allowed. (-1719)"), NeedsAccessibilityError)
    e = parse_error("execution error: Microsoft PowerPoint got an error: Parameter error. (-50)")
    assert type(e) is ScriptError and e.code == -50
    e = parse_error("osascript: no such file")
    assert type(e) is ScriptError and e.code == 0 and "no such file" in str(e)


def test_user_messages():
    from mac_script import NeedsAccessibilityError, NotAllowedError, ScriptError, user_message
    assert user_message(NotAllowedError("x", -1743), "Keynote") == \
        "SlideQueue is not allowed to control Keynote: System Settings → Privacy & Security → Automation"
    assert user_message(NeedsAccessibilityError("x", -25211), "PowerPoint") == \
        "SlideQueue needs Accessibility: System Settings → Privacy & Security → Accessibility"
    assert user_message(ScriptError("Keynote got an error: boom", -2700), "Keynote") == "Keynote got an error: boom"


@mac_only
def test_run_for_real():
    from mac_script import ScriptError, ScriptTimeout, run
    assert run("return 1 + 1") == "2"
    assert run('return "אולם"') == "אולם"
    raises(ScriptError, run, "this is not applescript")
    raises(ScriptTimeout, run, "delay 3", timeout=0.5)


# ── Keynote's screen map ──────────────────────────────────────────────────────

def test_keynote_targets():
    from keynote_screens import targets
    assert targets(2, 1, True) == (2, [1])
    assert targets(2, 1, False) == (2, [])
    assert targets(2, 2, True) == (2, [])


def test_keynote_allocations_match_what_keynote_wrote():
    from keynote_screens import allocations
    # the value Keynote itself stored on the owner's Mac (defaults read, 2026-11-20)
    assert allocations(2, [1]) == {"ShowPlayback": [{"Playback": 2, "PresenterDisplays": [1],
                                                     "PrimaryPresenterDisplay": 1}]}
    assert allocations(3, []) == {"ShowPlayback": [{"Playback": 3, "PresenterDisplays": []}]}


def test_apply_to_plist_keeps_other_settings():
    from keynote_screens import apply_to_plist
    old = plistlib.dumps({"KNShowSlideNumbers": True, "PlaybackDisplayAllocations":
                          {"ShowPlayback": [{"Playback": 1, "PresenterDisplays": [2], "PrimaryPresenterDisplay": 2}]}})
    new = plistlib.loads(apply_to_plist(old, 2, [1]))
    assert new == {"KNShowSlideNumbers": True, "PlaybackDisplayAllocations":
                   {"ShowPlayback": [{"Playback": 2, "PresenterDisplays": [1], "PrimaryPresenterDisplay": 1}]}}


class _Done:
    def __init__(self, stdout=b"", returncode=0):
        self.stdout, self.returncode, self.stderr = stdout, returncode, b""


def test_write_exports_then_imports():
    from keynote_screens import write
    calls = []

    def fake_run(args, input=None, capture_output=False, timeout=None):
        calls.append((args, input))
        if args[1] == "import":
            return _Done()
        return _Done(calls[1][1] if len(calls) > 1 else plistlib.dumps({"Other": 1}))

    write(2, [1], run=fake_run)
    assert [c[0] for c in calls] == [["defaults", "export", "com.apple.Keynote", "-"],
                                     ["defaults", "import", "com.apple.Keynote", "-"],
                                     ["defaults", "export", "com.apple.Keynote", "-"]]     # read back
    assert plistlib.loads(calls[1][1]) == {"Other": 1, "PlaybackDisplayAllocations":
                                           {"ShowPlayback": [{"Playback": 2, "PresenterDisplays": [1],
                                                              "PrimaryPresenterDisplay": 1}]}}


def test_write_starts_fresh_when_keynote_has_no_settings():
    from keynote_screens import write
    calls = []

    def fake_run(args, input=None, capture_output=False, timeout=None):
        calls.append((args, input))
        if args[1] == "import":
            return _Done()
        return _Done(calls[1][1]) if len(calls) > 1 else _Done(b"", returncode=1)

    write(3, [], run=fake_run)
    assert plistlib.loads(calls[1][1]) == {"PlaybackDisplayAllocations":
                                           {"ShowPlayback": [{"Playback": 3, "PresenterDisplays": []}]}}


def test_write_without_full_disk_access_says_so():
    # Without Full Disk Access, macOS holds every read of Keynote's (sandboxed) settings on an
    # "access data from other apps" box, every time (owner's Mac, 2026-11-21): give up and say what to do.
    import subprocess
    from keynote_screens import NeedsFullDiskAccess, write
    calls = []

    def fake_run(args, input=None, capture_output=False, timeout=None):
        calls.append((args, timeout))
        raise subprocess.TimeoutExpired(args, timeout)

    exc = raises(NeedsFullDiskAccess, write, 3, [1], run=fake_run)
    assert str(exc) == ("SlideQueue needs Full Disk Access to choose Keynote's screens: "
                        "System Settings → Privacy & Security → Full Disk Access")
    assert len(calls) == 1 and calls[0][1] <= 5          # gave up on the export, quickly, never imported


def test_write_that_did_not_take_says_full_disk_access():
    # macOS 27 holds nothing: without Full Disk Access the export answers with an empty list and the import
    # with success, and Keynote's settings stay as they were (build Mac, 2026-12-25). Read back to know.
    from keynote_screens import NeedsFullDiskAccess, write
    calls = []

    def fake_run(args, input=None, capture_output=False, timeout=None):
        calls.append(args[1])
        return _Done(plistlib.dumps({}) if args[1] == "export" else b"")

    exc = raises(NeedsFullDiskAccess, write, 3, [1], run=fake_run)
    assert "Full Disk Access" in str(exc)
    assert calls == ["export", "import", "export"]


# ── Keynote's presenter display: a deck's saved layout (1.16.0) ───────────────
# Keynote 16 keeps the layout in its settings, for every deck together: the "configuration sets" (which items
# are shown, the notes size, each item's place once one was moved) and which set is in use. Measured on the
# build Mac, 2026-12-26: Keynote writes a change the moment it is made, and takes a set written from outside
# at the next show, while it runs.

SETS = "KNMacPresenterDisplayConfigurationSets"
ACTIVE = "KNMacPresenterDisplayActiveConfigurationSet"
LAYOUT = {"sets": [{"ConfigurationSetUUID": "5BB0", "ConfigurationSetLocked": False,
                    "ConfigurationSetConfigurationData": [{
                        "PresenterNotesTextScaleFactor": 2.0, "Version": 1,
                        "VisibleElementIdentifiers": ["KNMacPresenterDisplayCurrentSlideElementIdentifier",
                                                      "KNMacPresenterDisplayPresenterNotesElementIdentifier"],
                        "Metrics": {"HasCustomMetrics": True, "Metrics": {
                            "KNMacPresenterDisplayTimerElementIdentifier": "{{838.28, 663.36}, {388, 60}}"}}}]}],
          "active": "5BB0"}
OWN = {"sets": [{"ConfigurationSetUUID": "5BB0", "ConfigurationSetConfigurationData": [{
    "PresenterNotesTextScaleFactor": 1.0, "Version": 1,
    "VisibleElementIdentifiers": ["KNMacPresenterDisplayCurrentSlideElementIdentifier"]}]}], "active": "5BB0"}


class FakeDefaults:
    """Keynote's settings behind the `defaults` tool: export, import (merges, as the tool does) and delete."""
    def __init__(self, prefs=None, access=True):
        self.prefs = dict(prefs if prefs is not None else {"Other": 1, SETS: OWN["sets"], ACTIVE: OWN["active"]})
        self.access = access                       # False: macOS 27 without Full Disk Access
        self.calls = []

    def __call__(self, args, input=None, capture_output=False, timeout=None):
        assert args[0] == "defaults" and args[2] == "com.apple.Keynote", args
        self.calls.append(args[1] if args[1] != "delete" else "delete " + args[3])
        if args[1] == "export":
            return _Done(plistlib.dumps(self.prefs if self.access else {}))
        if args[1] == "import" and self.access:
            self.prefs.update(plistlib.loads(input))
        if args[1] == "delete" and self.access:
            self.prefs.pop(args[3], None)
        return _Done()


def test_read_view_gives_keynotes_layout():
    from keynote_screens import read_view
    run = FakeDefaults()
    assert read_view(run=run) == OWN
    assert run.calls == ["export"]


def test_read_view_of_a_keynote_whose_layout_was_never_touched():
    from keynote_screens import read_view
    assert read_view(run=FakeDefaults({"Other": 1})) == {"sets": None, "active": None}


def test_read_view_without_full_disk_access_says_so():
    import subprocess
    from keynote_screens import NeedsFullDiskAccess, read_view
    exc = raises(NeedsFullDiskAccess, read_view, run=FakeDefaults(access=False))
    assert str(exc) == ("SlideQueue needs Full Disk Access for Keynote's presenter display: "
                        "System Settings → Privacy & Security → Full Disk Access"), str(exc)

    def held(args, input=None, capture_output=False, timeout=None):
        raise subprocess.TimeoutExpired(args, timeout)
    assert "Full Disk Access" in str(raises(NeedsFullDiskAccess, read_view, run=held))


def test_write_view_changes_the_layout_and_nothing_else():
    from keynote_screens import read_view, write_view
    run = FakeDefaults({"Other": 1, "PlaybackDisplayAllocations": {"ShowPlayback": []},
                        SETS: OWN["sets"], ACTIVE: OWN["active"]})
    write_view(LAYOUT, run=run)
    assert run.prefs == {"Other": 1, "PlaybackDisplayAllocations": {"ShowPlayback": []},
                         SETS: LAYOUT["sets"], ACTIVE: LAYOUT["active"]}, run.prefs
    assert run.calls == ["export", "import", "export"]               # read back
    assert read_view(run=run) == LAYOUT


def test_write_view_of_a_layout_that_was_never_touched_removes_it():
    # giving Keynote back a layout it did not have yet: the two settings go, Keynote shows its own default
    from keynote_screens import write_view
    run = FakeDefaults({"Other": 1, SETS: LAYOUT["sets"], ACTIVE: LAYOUT["active"]})
    write_view({"sets": None, "active": None}, run=run)
    assert run.prefs == {"Other": 1}, run.prefs


def test_write_view_that_did_not_take_says_full_disk_access():
    from keynote_screens import NeedsFullDiskAccess, write_view
    exc = raises(NeedsFullDiskAccess, write_view, LAYOUT, run=FakeDefaults(access=False))
    assert "Keynote's presenter display" in str(exc)


def test_a_layout_passes_through_the_settings_file_unchanged():
    # it is kept in SlideQueue's settings (JSON) and must come back exactly as Keynote wrote it
    import json
    from keynote_screens import read_view, write_view
    run = FakeDefaults({SETS: LAYOUT["sets"], ACTIVE: LAYOUT["active"]})
    kept = json.loads(json.dumps(read_view(run=run)))
    run2 = FakeDefaults({"Other": 1})
    write_view(kept, run=run2)
    assert plistlib.dumps(run2.prefs[SETS]) == plistlib.dumps(LAYOUT["sets"])


def test_keynotes_own_layout_is_remembered_in_a_file():
    # while a deck's saved layout is in Keynote, Keynote's own waits in a file: it survives a SlideQueue that
    # was cut short in the middle of a show
    import tempfile
    from keynote_screens import forget_own, pending_own, remember_own
    path = os.path.join(tempfile.mkdtemp(prefix="sq_kn_"), "sub", "keynote_own_view.json")
    assert pending_own(path) is None
    remember_own(path, OWN)
    assert pending_own(path) == OWN
    remember_own(path, {"sets": None, "active": None})
    assert pending_own(path) == {"sets": None, "active": None}
    forget_own(path)
    assert pending_own(path) is None
    forget_own(path)                                                 # twice is fine
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("{ not json")
    assert pending_own(path) is None                                 # a broken file is no layout


@mac_only
def test_keynotes_layout_for_real_is_written_and_given_back():
    """Keynote's real settings: read the layout, write a changed one, read it back, give the first one back.
    Needs Full Disk Access for the program that runs it (over SSH the Mac's Remote Login has it)."""
    import copy
    from keynote_screens import read_view, write_view
    own = read_view()
    other = copy.deepcopy(own)
    if other["sets"]:
        data = other["sets"][0]["ConfigurationSetConfigurationData"][0]
        data["PresenterNotesTextScaleFactor"] = 1.0 if data.get("PresenterNotesTextScaleFactor") == 2.0 else 2.0
    else:
        other = {"sets": [{"ConfigurationSetUUID": "SQ-TEST", "ConfigurationSetVersion": 1,
                           "ConfigurationSetConfigurationData": [{"Version": 1,
                                                                  "PresenterNotesTextScaleFactor": 2.0}]}],
                 "active": "SQ-TEST"}
    try:
        write_view(other)
        assert read_view() == other
    finally:
        write_view(own)
    assert read_view() == own


@mac_only
def test_write_for_real_and_restore():
    import subprocess
    from keynote_screens import write
    backup = subprocess.run(["defaults", "export", "com.apple.Keynote", "-"], capture_output=True).stdout
    try:
        write(7, [5])
        now = plistlib.loads(subprocess.run(["defaults", "export", "com.apple.Keynote", "-"],
                                            capture_output=True).stdout)
        assert now["PlaybackDisplayAllocations"] == {"ShowPlayback": [{"Playback": 7, "PresenterDisplays": [5],
                                                                       "PrimaryPresenterDisplay": 5}]}
    finally:
        subprocess.run(["defaults", "import", "com.apple.Keynote", "-"], input=backup, check=True)


# ── deck drivers: fakes ───────────────────────────────────────────────────────

class FakeScript:
    """Answers each script by the name on its first line ("-- sq:<name>"); a name's answers are used in turn,
    the last one repeats. An answer that is an exception is raised."""

    def __init__(self, answers: dict):
        self.answers = {k: list(v) for k, v in answers.items()}
        self.calls = []                    # (name, script)

    def __call__(self, script: str, timeout: float = 5.0) -> str:
        first = script.lstrip().splitlines()[0]
        assert first.startswith("-- sq:"), first
        name = first[len("-- sq:"):].strip()
        self.calls.append((name, script))
        queue = self.answers.get(name, [""])
        answer = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(answer, Exception):
            raise answer
        return answer

    def names(self):
        return [n for n, _ in self.calls]

    def last(self, name: str) -> str:
        return [s for n, s in self.calls if n == name][-1]

    def joined(self) -> str:
        return "\n".join(s for _, s in self.calls)


class FakeClock:
    def __init__(self, step: float = 0.0):
        self.now, self.step = 0.0, step

    def __call__(self) -> float:
        self.now += self.step
        return self.now


def _noop(*a, **k):
    return None


def keynote(answers: dict, *, clock=None, opened=None):
    from mac_decks import KeynoteDeck
    base = {"ids": [""], "find doc": ["K1"], "running": ["true"], "start": [""], "position": ["1,10,true"]}
    base.update(answers)
    s = FakeScript(base)
    rec = opened if opened is not None else []
    deck = KeynoteDeck(script=s, opener=lambda b, p: rec.append((b, p)), clock=clock or FakeClock(), sleep=_noop)
    return deck, s


def started_keynote(answers: dict = None):
    deck, s = keynote(answers or {})
    deck.open("/x/talk.key", cancelled=lambda: False)
    deck.start(cancelled=lambda: False)
    return deck, s


# ── Keynote ───────────────────────────────────────────────────────────────────

def test_keynote_open_finds_the_document_and_starts():
    from mac_decks import Position
    opened = []
    deck, s = keynote({"find doc": ["", "", "K1"]}, opened=opened)
    deck.open("/x/talk.key", cancelled=lambda: False)
    assert opened == [("com.apple.Keynote", "/x/talk.key")]
    assert s.names().count("find doc") == 3
    assert deck.start(cancelled=lambda: False) == Position(1, 10, True)
    assert 'document id "K1"' in s.last("start")


def test_keynote_open_remembers_the_documents_already_open():
    deck, s = keynote({"ids": ["A1\nB2"]})
    deck.open("/x/talk.pptx", cancelled=lambda: False)
    assert '"A1"' in s.last("find doc") and '"B2"' in s.last("find doc")


def test_keynote_not_running_is_started_by_the_open():
    # A script sent to Keynote when it isn't running fails with -600 ("Application isn't running": owner's Mac,
    # 2026-11-21); no documents are open then, so don't ask, and let `open -b` start Keynote.
    from mac_script import ScriptError
    opened = []
    deck, s = keynote({"running": ["false", "true"], "ids": [ScriptError("Application isn't running.", -600)]},
                      opened=opened)
    deck.open("/x/talk.key", cancelled=lambda: False)
    assert "ids" not in s.names() and opened == [("com.apple.Keynote", "/x/talk.key")]
    assert deck.doc_id == "K1"


def test_keynote_open_gives_up_after_3_minutes_without_progress():
    from mac_decks import OpenStalled
    deck, s = keynote({"find doc": [""]}, clock=FakeClock(step=60))
    raises(OpenStalled, deck.open, "/x/talk.key", cancelled=lambda: False, match="3 minutes")
    assert 3 <= s.names().count("find doc") <= 4


def test_keynote_progress_resets_the_stall_timer():
    clock = FakeClock(step=10)                        # each poll costs 10 s
    deck, _ = keynote({"find doc": [""] * 17 + ["K1"], "position": ["1,10,false"] * 17 + ["1,10,true"]},
                      clock=clock)
    deck.open("/x/talk.key", cancelled=lambda: False)            # 170 s without a document, then found
    assert deck.start(cancelled=lambda: False).playing          # 170 s not playing, then playing
    assert clock.now >= 340


def test_keynote_quit_while_opening():
    from mac_script import ScriptError
    deck, _ = keynote({"find doc": [""], "running": ["false"]})
    raises(ScriptError, deck.open, "/x/a.key", cancelled=lambda: False, match="Keynote quit while opening")


def test_keynote_cancel_stops_the_open():
    from mac_decks import OpenCancelled
    deck, _ = keynote({"find doc": [""]})
    raises(OpenCancelled, deck.open, "/x/a.key", cancelled=lambda: True)


def test_keynote_cancel_stops_waiting_for_the_show():
    from mac_decks import OpenCancelled
    deck, _ = keynote({"position": ["1,10,false"]})
    deck.open("/x/a.key", cancelled=lambda: False)
    raises(OpenCancelled, deck.start, cancelled=lambda: True)


def test_keynote_start_waits_until_the_show_has_a_slide():
    from mac_decks import Position
    deck, s = keynote({"position": ["0,10,true", "1,10,true"]})     # just after start: no current slide yet
    deck.open("/x/a.key", cancelled=lambda: False)
    assert deck.start(cancelled=lambda: False) == Position(1, 10, True)
    assert s.names().count("position") == 2


def test_keynote_next_prev():
    deck, s = started_keynote()
    deck.next()
    deck.prev()
    assert "show next" in s.last("next") and "show previous" in s.last("prev")


def test_keynote_turns_the_slide_while_its_show_is_hidden():
    """1.16.0: with one screen Keynote hides its show when another program comes in front (the clicker's case)
    and answers "show next" with "No window" (-1708), measured with the real Keynote. It still takes a slide
    number, so Next and Previous go to the slide after and before."""
    from mac_script import ScriptError
    gone = ScriptError("Keynote got an error: No window", -1708)
    deck, s = started_keynote({"next": [gone], "prev": [gone], "position": ["4,10,true"]})
    deck.next()
    assert "to slide 5 of" in s.last("goto"), s.names()
    deck.prev()
    assert "to slide 3 of" in s.last("goto"), s.names()
    # at either end there is no slide to go to: nothing is sent
    for at, turn in (("10,10,true", deck.next), ("1,10,true", deck.prev)):
        s.answers["position"] = [at]
        sent = s.names().count("goto")
        turn()
        assert s.names().count("goto") == sent, s.names()


def test_keynote_any_other_refusal_of_next_is_still_reported():
    from mac_script import ScriptError
    deck, s = started_keynote({"next": [ScriptError("Keynote got an error: boom", -2700)]})
    try:
        deck.next()
    except ScriptError as exc:
        assert exc.code == -2700
    else:
        raise AssertionError("the error was swallowed")
    assert "goto" not in s.names(), s.names()


def test_keynote_goto_is_clamped():
    deck, s = started_keynote()                       # 10 slides
    deck.goto(42)
    assert "to slide 10 of" in s.last("goto")
    deck.goto(0)
    assert "to slide 1 of" in s.last("goto")
    deck.goto(4)
    assert "to slide 4 of" in s.last("goto")


def test_keynote_close_never_saves():
    deck, s = started_keynote()
    deck.close()
    assert "saving no" in s.last("close") and 'document id "K1"' in s.last("close")


def test_keynote_hebrew_path_with_quotes():
    from mac_script import q
    path = '/Users/x/אולם "A" deck.key'
    opened = []
    deck, s = keynote({}, opened=opened)
    deck.open(path, cancelled=lambda: False)
    assert opened == [("com.apple.Keynote", path)]
    assert q(path) in s.last("find doc")


def test_keynote_ended_show_reads_as_last_slide():
    from mac_decks import Position
    deck, s = started_keynote()
    s.answers["position"] = ["4,10,false"]
    assert deck.position() == Position(10, 10, False)


def test_keynote_says_when_its_show_is_over():
    """Esc in Keynote, or a click past the last slide: SlideQueue must hear of it (test_show_ended.py)."""
    deck, s = started_keynote()
    deck.position()
    assert deck.show_over is False
    s.answers["position"] = ["4,10,false"]
    deck.position()
    assert deck.show_over is True


def test_keynote_windows_are_read_from_system_events():
    from mac_decks import ShowWindow
    deck, s = started_keynote({"windows": ["Slide 1\t-1920\t0\t1920\t1080\nPresenter\t0\t33\t1512\t949\n"]})
    assert deck.windows() == [ShowWindow("Slide 1", -1920, 0, 1920, 1080), ShowWindow("Presenter", 0, 33, 1512, 949)]


def test_open_file_passes_the_path_as_one_argument():
    from mac_decks import open_file
    seen = []

    def fake_run(args, capture_output=False, text=False, timeout=None):
        seen.append(args)
        return _Done(returncode=0)

    open_file("com.apple.Keynote", '/x/אולם "A" deck.key', run=fake_run)
    assert seen == [["open", "-b", "com.apple.Keynote", '/x/אולם "A" deck.key']]


def _make_key(path: str) -> None:
    """A three-slide Keynote deck at *path*, made by Keynote itself. Keynote is started the way a person starts
    it first: after it was killed, macOS can go on listing it as running, and a script to that ghost fails
    with "Application isn't running" (build Mac, 2026-12-26); `open` clears that."""
    import subprocess
    import time
    from mac_script import ScriptError, q, run
    subprocess.run(["open", "-g", "-b", "com.apple.Keynote"], check=True)
    for _ in range(60):
        try:
            run('-- sq:count\ntell application id "com.apple.Keynote" to return (count of documents) as text')
            break
        except ScriptError:
            time.sleep(0.5)
    run("-- sq:make\ntell application id \"com.apple.Keynote\"\n  set d to make new document\n"
        "  tell d\n    make new slide\n    make new slide\n  end tell\n"
        f"  save d in POSIX file {q(path)}\n  close d saving no\nend tell", timeout=60)


@mac_gui_only
def test_real_keynote_round_trip():
    import subprocess
    import tempfile
    from keynote_screens import targets, write
    from mac_decks import KeynoteDeck, Position
    from monitors import list_monitors
    mons = list_monitors()
    main = [m for m in mons if m.is_primary][0]
    out = ([m for m in mons if not m.is_primary] or [main])[0]
    backup = subprocess.run(["defaults", "export", "com.apple.Keynote", "-"], capture_output=True).stdout
    folder = tempfile.mkdtemp(prefix="sq-kn-")
    path = os.path.join(folder, "SlideQueue test.key")
    try:
        _make_key(path)
        write(*targets(out.screen_id, main.screen_id, True))
        deck = KeynoteDeck()
        deck.open(path, cancelled=lambda: False)
        assert deck.start(cancelled=lambda: False) == Position(1, 3, True)
        deck.next()
        deck.goto(3)
        assert deck.position() == Position(3, 3, True), deck.position()
        print("   Keynote show windows:", deck.windows())
        deck.close()
    finally:
        subprocess.run(["defaults", "import", "com.apple.Keynote", "-"], input=backup)
        subprocess.run(["rm", "-rf", folder])


@mac_gui_only
def test_real_keynote_cold_open():
    """Keynote not running: the open starts it (SQ_TEST_KEY, default a deck made once beside the test .pptx,
    so a new build Mac needs nothing put there by hand)."""
    import time
    from mac_decks import KeynoteDeck
    from mac_script import ScriptError, run
    path = os.environ.get("SQ_TEST_KEY", "")
    if not path:
        path = os.path.expanduser("~/onque-build/probe/probe.key")
        if not os.path.exists(path):
            _make_key(path)
    if run('-- sq:running\nreturn (application id "com.apple.Keynote" is running) as text') == "true":
        try:
            docs = run('-- sq:count\ntell application id "com.apple.Keynote" to return (count of documents) as text')
        except ScriptError:                # listed as running, but gone (see _make_key): as cold as it gets
            docs = None
        if docs is not None:
            assert docs == "0", "Keynote has documents open: close them first"
            run('-- sq:quit\ntell application id "com.apple.Keynote" to quit')
            time.sleep(3)
    deck = KeynoteDeck()
    deck.open(path, cancelled=lambda: False)
    try:
        assert deck.start(cancelled=lambda: False).playing
    finally:
        deck.close()


# ── PowerPoint ────────────────────────────────────────────────────────────────

def MON(index, x, y, w, h, primary=False):
    from monitors import MonitorInfo
    return MonitorInfo(index=index, label=f"Monitor {index}", is_primary=primary, width=w, height=h, x=x, y=y)


def WIN(role, x, y, w, h):
    from mac_decks import ShowWindow
    return ShowWindow(role, x, y, w, h)


def powerpoint(answers: dict, *, keys=None, opened=None):
    from mac_decks import PowerPointDeck
    base = {"find doc": ["1"], "running": ["true"], "start": [""], "position": ["1,20,true"],
            "direction": ["left to right"]}
    base.update(answers)
    s = FakeScript(base)
    rec = opened if opened is not None else []
    deck = PowerPointDeck(script=s, opener=lambda b, p: rec.append((b, p)), clock=FakeClock(), sleep=_noop,
                          keys=keys or (lambda n, script=None: None))
    return deck, s


def started_powerpoint(answers: dict = None, keys=None):
    deck, s = powerpoint(answers or {}, keys=keys)
    deck.open("/x/a.pptx", cancelled=lambda: False)
    deck.start(cancelled=lambda: False)
    return deck, s


def ticking_powerpoint(answers: dict):
    """A PowerPoint deck whose clock moves a second at each look."""
    from mac_decks import PowerPointDeck
    base = {"find doc": ["1"], "running": ["true"], "start": ["pressed"], "position": ["1,20,true"],
            "direction": ["left to right"]}
    base.update(answers)
    s = FakeScript(base)
    deck = PowerPointDeck(script=s, opener=lambda b, p: None, clock=FakeClock(step=1.0), sleep=_noop,
                          keys=lambda n, script=None: None)
    deck.open("/x/a.pptx", cancelled=lambda: False)
    return deck, s


def test_powerpoint_start_presses_only_with_powerpoint_in_front_and_no_show_yet():
    """1.16.0: the show is started with a key (Option+Return), and a key goes to whatever program is in front.
    Found with the built app: another program (SlideQueue's own Chrome, just started) took the front in that
    half second, the key was lost and the deck stayed "loading" for 3 minutes."""
    deck, s = ticking_powerpoint({})
    deck.start(cancelled=lambda: False)
    start = s.last("start")
    assert "key code 36 using option down" in start
    assert "frontmost" in start and start.index("frontmost") < start.index("key code 36"), start
    # Who is in front is asked in the step that presses the key (see the next test). At the first show after
    # SlideQueue started (two screens, 2026-12-26) a script through System Events took up to 5 s: the start
    # script has 15 s for that.
    assert "count of slide show windows" in start and start.index("count of slide show windows") < start.index("activate")
    assert s.names().count("start") == 1                       # the show came up: pressed once


def test_the_start_key_is_pressed_by_what_checked_that_powerpoint_is_in_front():
    """Measured on the build Mac with two screens (2026-12-26, 5 of 8 starts of SlideQueue): PowerPoint said it
    was in front, System Events took 2.5 s to press the key, and SlideQueue's own Chrome, warming up, took the
    front meanwhile. The key went to Chrome and the first show came 20 s late. So System Events itself says
    which program is in front, in the step that presses the key."""
    deck, s = powerpoint({"start": ["pressed"]})
    deck.open("/x/a.pptx", cancelled=lambda: False)
    deck.start(cancelled=lambda: False)
    start = s.last("start")
    events = start.index('tell application "System Events"')
    assert events < start.index("frontmost is true") < start.index("key code 36 using option down"), start
    assert "com.microsoft.Powerpoint" in start[events:], start
    assert "to set inFront to frontmost" not in start, start    # PowerPoint's own word, 2.5 s before the key
    # While one program hands the front to another, macOS has none in front for a moment and the question
    # fails ("Can't get process 1 whose frontmost = true. Invalid index", 1 of 5 starts): that is "not in
    # front", to be tried again, and not a failed open. Any other error is still an error.
    assert "on error msg number n" in start and "if n is -1719 then return \"not in front\"" in start, start
    assert "error msg number n" in start.split("-1719")[1], start
    assert start.rindex("end try") < start.index("key code 36"), start      # a refused key is not swallowed


def test_powerpoint_start_tries_again_at_once_when_powerpoint_was_not_in_front():
    from mac_decks import Position
    deck, s = ticking_powerpoint({"start": ["not in front", "not in front", "pressed"],
                                  "position": ["0,20,false"] * 4 + ["1,20,true"]})
    assert deck.start(cancelled=lambda: False) == Position(1, 20, True)
    assert s.names().count("start") == 3, s.names()            # no key was pressed the first two times


def test_powerpoint_start_presses_again_only_after_a_long_while_without_a_show():
    """A key that was pressed with PowerPoint in front is not repeated in a hurry: a big deck takes its time,
    and a second Option+Return would land in the show."""
    from mac_decks import Position, START_AGAIN_S
    assert START_AGAIN_S >= 15
    deck, s = ticking_powerpoint({"position": ["0,20,false"] * 6 + ["1,20,true"]})      # up after a few seconds
    assert deck.start(cancelled=lambda: False) == Position(1, 20, True)
    assert s.names().count("start") == 1, s.names()
    deck, s = ticking_powerpoint({"position": ["0,20,false"] * 40 + ["1,20,true"]})     # nothing for a long while
    assert deck.start(cancelled=lambda: False) == Position(1, 20, True)
    assert s.names().count("start") >= 2, s.names()
    deck, s = ticking_powerpoint({"position": ["0,20,true"] * 60 + ["1,20,true"]})      # a show window, no slide yet
    assert deck.start(cancelled=lambda: False) == Position(1, 20, True)
    assert s.names().count("start") == 1, s.names()


def test_powerpoint_start_survives_answers_that_come_too_late():
    """Measured on two screens: at the first show after SlideQueue starts, one script can take 5 s. An answer
    that comes too late while the show is starting is "not yet", not a failed open."""
    from mac_decks import Position
    from mac_script import ScriptTimeout
    late = ScriptTimeout("no answer in 5 s")
    deck, s = ticking_powerpoint({"start": [late, "pressed"],
                                  "position": ["0,20,false", late, "0,20,true", late, "1,20,true"]})
    assert deck.start(cancelled=lambda: False) == Position(1, 20, True)


def test_an_open_survives_a_look_that_is_not_answered_in_time():
    from mac_script import ScriptTimeout
    late = ScriptTimeout("no answer in 5 s")
    deck, s = keynote({"find doc": ["", late, "K1"], "running": ["true", late, "true"]})     # the 2nd: in the wait
    deck.open("/x/talk.key", cancelled=lambda: False)
    assert deck.doc_id == "K1"
    deck, s = powerpoint({"find doc": ["0", late, "1"]})
    deck.open("/x/a.pptx", cancelled=lambda: False)
    assert s.names().count("find doc") == 3


def _limits(spy):
    """The time limit each script was given, by the first word of its name."""
    got = {}
    for name, limit in spy:
        got.setdefault(name.split()[0], []).append(limit)
    return got


def _timed(inner):
    """Wrap a fake script: (name, time limit) of every call, in order."""
    seen = []

    def run(script, timeout=5.0):
        seen.append((script.lstrip().splitlines()[0][len("-- sq:"):].strip(), timeout))
        return inner(script, timeout=timeout)
    return run, seen


def test_what_goes_through_system_events_gets_time_for_a_late_answer():
    """Measured with two screens (build Mac, 2026-12-26): PowerPoint lets System Events wait about 5 s for its
    windows around a show's start. Cut off at 5 s, the saved view was not applied ("no answer in 5 s") and macOS
    put up its Accessibility warning for SlideQueue, although the permission was given. So these get 15 s."""
    from mac_decks import PowerPointDeck, type_digits
    inner = FakeScript({"find doc": ["1"], "running": ["true"], "start": ["pressed"], "position": ["1,20,true"],
                        "direction": ["left to right"],
                        "ppt windows": ["slides\t0\t0\t1920\t1080\npresenter\t0\t0\t1920\t1080\n"],
                        "windows": ["a\t0\t0\t1920\t1080\nb\t1920\t0\t1920\t1080\n"]})
    run, seen = _timed(inner)
    deck = PowerPointDeck(script=run, opener=lambda b, p: None, clock=FakeClock(), sleep=_noop,
                          keys=lambda n, script=None: None)
    deck.open("/x/a.pptx", cancelled=lambda: False)
    deck.windows()
    deck.move_window("presenter", 0, 0)
    type_digits(12, script=run)
    limits = _limits(seen)
    for name in ("windows", "move", "type"):
        assert limits[name] and min(limits[name]) >= 15, (name, limits[name])


def test_presenter_view_gets_time_for_a_late_answer():
    from mac_decks import PowerPointDeck
    pv = FakePresenterView(left=620, right=255, zoom=100)
    run, seen = _timed(pv)
    deck = PowerPointDeck(script=run, clock=FakeClock(), sleep=_noop)
    assert deck.apply_view({"split": 0.6, "notes": 0.5, "zoom": 133}) is True
    limits = _limits(seen)["view"]
    assert len(limits) >= 3 and min(limits) >= 15, limits


def test_keynote_windows_get_time_for_a_late_answer():
    inner = FakeScript({"find doc": ["K1"], "running": ["true"], "position": ["1,10,true"],
                        "windows": ["Slide 1\t-1920\t0\t1920\t1080\n"]})
    run, seen = _timed(inner)
    from mac_decks import KeynoteDeck
    deck = KeynoteDeck(script=run, opener=lambda b, p: None, clock=FakeClock(), sleep=_noop)
    deck.windows()
    assert min(_limits(seen)["windows"]) >= 15, seen


def test_an_error_while_opening_is_still_an_error():
    from mac_script import ScriptError
    deck, s = keynote({"find doc": ["", ScriptError("Keynote got an error: boom", -2700)]})
    try:
        deck.open("/x/talk.key", cancelled=lambda: False)
    except ScriptError as exc:
        assert exc.code == -2700
    else:
        raise AssertionError("the error was swallowed")


def test_powerpoint_start_gives_up_pressing_after_a_few_times():
    from mac_decks import START_PRESSES
    from mac_decks import OpenStalled
    deck, s = ticking_powerpoint({"start": ["not in front"], "position": ["0,20,false"]})
    try:
        deck.start(cancelled=lambda: False)
    except OpenStalled:                                        # as before: no show for 3 minutes ends the wait
        pass
    else:
        raise AssertionError("a show that never came was reported as started")
    assert s.names().count("start") == START_PRESSES, s.names().count("start")


def test_powerpoint_open_waits_for_the_presentation():
    opened = []
    deck, s = powerpoint({"find doc": ["0", "0", "1"]}, opened=opened)
    deck.open("/x/Deck one.pptx", cancelled=lambda: False)
    assert opened == [("com.microsoft.Powerpoint", "/x/Deck one.pptx")]
    assert s.names().count("find doc") == 3 and '"Deck one.pptx"' in s.last("find doc")


# Left to right (1.16.0, as on Windows since 1.10.3). Measured on the build Mac, 2026-12-26, PowerPoint 16.118:
# in the show of a deck saved right-to-left the right arrow went back a slide and the left arrow forward (space
# and Page Down were not reversed); with the deck's layout direction set to left to right before the show the
# arrows were the usual way round. Keynote played the same file with the arrows the usual way round.

def test_powerpoint_open_shows_a_right_to_left_deck_left_to_right():
    deck, s = powerpoint({"direction": ["right to left"]})
    deck.open("/x/a.pptx", cancelled=lambda: False)
    assert 'set layout direction of presentation "a.pptx" to left to right' in s.last("set direction")
    deck.start(cancelled=lambda: False)
    names = s.names()
    assert names.index("find doc") < names.index("set direction") < names.index("start"), names


def test_powerpoint_open_leaves_a_left_to_right_deck_alone():
    deck, s = powerpoint({"direction": ["left to right"]})
    deck.open("/x/a.pptx", cancelled=lambda: False)
    assert 'layout direction of presentation "a.pptx"' in s.last("direction")
    assert "set direction" not in s.names(), s.names()


def test_powerpoint_that_refuses_the_direction_still_plays():
    from mac_decks import Position
    from mac_script import ScriptError, ScriptTimeout
    for answers in ({"direction": [ScriptError("PowerPoint got an error", -1728)]},
                    {"direction": [ScriptTimeout("no answer in 5 s")]},
                    {"direction": ["right to left"], "set direction": [ScriptError("refused", -10006)]}):
        deck, s = powerpoint(answers)
        deck.open("/x/a.pptx", cancelled=lambda: False)
        assert deck.start(cancelled=lambda: False) == Position(1, 20, True), answers


def test_powerpoint_start_with_presenter_view_is_option_return():
    # Presenter view starts with PowerPoint's own Option+Return from slide 1 of the editor: a scripted
    # `run slide show` with presenter view wedges PowerPoint 16.115 (no show until it is restarted; owner's
    # Mac, 2026-11-21). A show without presenter view is started another way: start_alone, below.
    from mac_decks import Position
    deck, s = powerpoint({"position": ["0,20,false", "1,20,true"]})
    deck.open("/x/a.pptx", cancelled=lambda: False)
    assert deck.start(cancelled=lambda: False) == Position(1, 20, True)
    start = s.last("start")
    assert "go to slide (view of document window 1) number 1" in start
    assert "key code 36 using option down" in start
    assert "run slide show" not in s.joined()


# ── PowerPoint without Presenter View (1.16.0) ───────────────────────────
# PowerPoint for Mac has two shows without Presenter View: the speaker's, which mirrors every screen (owner's
# Mac, 2026-11-21), and one in a window, which is the deck's own window. The window is used: put on the Output
# screen and made full screen there it is the slides alone, and the other screens stay as they are (build Mac,
# two screens, 2026-12-26, PowerPoint 16.118).

def alone_powerpoint(answers: dict = None):
    """A PowerPoint deck whose show was started without Presenter View: (deck, script, where it started)."""
    base = {"editor": ["0\t33\t1512\t863"]}
    base.update(answers or {})
    deck, s = powerpoint(base)
    deck.open("/x/a.pptx", cancelled=lambda: False)
    return deck, s, deck.start_alone(cancelled=lambda: False)


def test_powerpoint_without_presenter_view_plays_in_a_window_and_presses_no_key():
    from mac_decks import Position
    deck, s, pos = alone_powerpoint({"position": ["0,20,false", "1,20,true"]})
    assert pos == Position(1, 20, True)
    run = s.last("start alone")
    assert 'slide show settings of presentation "a.pptx"' in run
    assert "set show type of ss to slide show type window" in run
    assert "set show with presenter of ss to false" in run and "run slide show ss" in run
    assert "start" not in s.names() and "key code" not in s.joined()      # Option+Return is Presenter View


def test_powerpoint_start_without_presenter_view_survives_an_answer_that_comes_too_late():
    from mac_decks import Position
    from mac_script import ScriptTimeout
    late = ScriptTimeout("no answer in 15 s")
    deck, s, pos = alone_powerpoint({"start alone": [late], "position": ["0,20,false", late, "1,20,true"]})
    assert pos == Position(1, 20, True)


def test_powerpoint_show_in_a_window_is_put_on_the_screen_and_made_full_screen():
    deck, s, _ = alone_powerpoint({"fill": ["full"]})
    assert deck.fill((-1920, 0, 1920, 1080)) is True
    fill = s.last("fill")
    assert "to {-1920, 0}" in fill and "to {1920, 1080}" in fill, fill
    assert 'set value of attribute "AXFullScreen"' in fill, fill
    # The window is found by where PowerPoint says its show window is: its title is in PowerPoint's language.
    assert "left position of slide show window 1" in fill and "Slide Show" not in fill, fill
    for answer in ("window", "not found"):
        s.answers["fill"] = [answer]
        assert deck.fill((-1920, 0, 1920, 1080)) is False, answer


def test_filling_the_screen_gets_time_for_a_late_answer():
    inner = FakeScript({"find doc": ["1"], "running": ["true"], "position": ["1,20,true"],
                        "direction": ["left to right"], "editor": ["0\t33\t1512\t863"], "fill": ["full"]})
    run, seen = _timed(inner)
    from mac_decks import PowerPointDeck
    deck = PowerPointDeck(script=run, opener=lambda b, p: None, clock=FakeClock(), sleep=_noop)
    deck.open("/x/a.pptx", cancelled=lambda: False)
    deck.start_alone(cancelled=lambda: False)
    deck.fill((0, 0, 1920, 1080))
    limits = _limits(seen)
    assert min(limits["fill"]) >= 15 and min(limits["start"]) >= 15, limits      # "start alone"


def test_powerpoint_says_when_its_show_is_over():
    """Over = no show window any more. The "end of show" screen is still on the Output: not over."""
    deck, s = powerpoint({"position": ["1,20,true"]})
    deck.position()
    assert deck.show_over is False
    s.answers["position"] = ["21,20,false"]                    # the "end of show" screen
    deck.position()
    assert deck.show_over is False
    s.answers["position"] = ["0,20,false"]                     # no show window
    deck.position()
    assert deck.show_over is True
    s.answers["position"] = ["2,20,true"]
    deck.position()
    assert deck.show_over is False


def test_powerpoint_editor_goes_back_where_it_was_when_a_show_in_a_window_ends():
    # The show in a window is the deck's own window. When the show ends (Esc, or next after the "end of show"
    # screen) PowerPoint's editor is in that window, on the audience's screen: it goes back where it was.
    from mac_decks import Position
    deck, s, _ = alone_powerpoint()
    assert deck.position() == Position(1, 20, True)
    s.answers["position"] = ["21,20,true"]                     # the "end of show" screen: still a show
    deck.position()
    assert "editor back" not in s.names()
    s.answers["position"] = ["0,20,false"]                     # no show window any more
    assert deck.position() == Position(20, 20, False)
    back = s.last("editor back")
    window = 'document window 1 of presentation "a.pptx"'
    for part, value in (("left position", 0), ("top", 33), ("width", 1512), ("height", 863)):
        assert f"set {part} of {window} to {value}" in back, (part, back)
    deck.position()
    assert s.names().count("editor back") == 1                 # once


def test_powerpoint_with_presenter_view_never_moves_the_editor():
    deck, s = started_powerpoint()
    s.answers["position"] = ["0,20,false"]
    deck.position()
    assert "editor" not in s.names() and "editor back" not in s.names()


def test_powerpoint_without_presenter_view_plays_even_when_the_editor_could_not_be_read():
    from mac_decks import Position
    from mac_script import ScriptError
    deck, s, pos = alone_powerpoint({"editor": [ScriptError("no such window")]})
    assert pos == Position(1, 20, True)
    s.answers["position"] = ["0,20,false"]
    assert deck.position() == Position(20, 20, False)
    assert "editor back" not in s.names()                      # nowhere known to put it
    deck, s, _ = alone_powerpoint({"editor back": [ScriptError("no such window")]})
    s.answers["position"] = ["0,20,false"]
    assert deck.position() == Position(20, 20, False)          # a move that fails is not the show's problem


def test_powerpoint_show_in_a_window_is_closed_without_ending_the_show_first():
    # Ending the show first leaves PowerPoint's editor on the audience's screen until the deck is closed.
    deck, s, _ = alone_powerpoint()
    deck.close()
    close = s.last("close")
    assert "saving no" in close
    assert close.index('close presentation "a.pptx" saving no') < close.index("exit slide show"), close
    assert "editor back" not in s.names()


def test_powerpoint_next_prev():
    deck, s = started_powerpoint()
    deck.next()
    deck.prev()
    assert "go to next slide" in s.last("next") and "go to previous slide" in s.last("prev")


def typing_powerpoint(moves: bool = True, answers: dict = None):
    """A started fake PowerPoint whose show goes where the typed number says (*moves*), or stays put."""
    typed, box = [], {}

    def keys(n, script=None):
        typed.append(n)
        if moves:
            box["s"].answers["position"] = [f"{n},20,true"]

    deck, box["s"] = started_powerpoint(answers, keys=keys)
    return deck, box["s"], typed


def test_powerpoint_goto_types_the_number():
    deck, _, typed = typing_powerpoint()
    deck.goto(12)
    assert typed == [12]                                       # once: the show is read back and is there


def test_powerpoint_goto_presses_again_when_the_show_did_not_move():
    # The keys can still land in another program (one that takes the front just then): the show is read
    # back, and the number is pressed once more, never a third time.
    deck, s, typed = typing_powerpoint(moves=False)
    deck.goto(12)
    assert typed == [12, 12]
    s.answers["position"] = ["20,20,false"]                    # the show has ended: nothing to press again for
    deck.goto(5)
    assert typed == [12, 12, 5]


def test_powerpoint_goto_tries_again_when_powerpoint_did_not_come_to_the_front():
    from mac_script import ScriptError
    typed, box = [], {}

    def keys(n, script=None):
        typed.append(n)
        if len(typed) == 1:
            raise ScriptError("PowerPoint did not come to the front")
        box["s"].answers["position"] = [f"{n},20,true"]

    deck, box["s"] = started_powerpoint(keys=keys)
    deck.goto(7)
    assert typed == [7, 7]


def test_goto_presses_the_digit_keys_then_return():
    # PowerPoint 16.118 on macOS 27 takes no typed characters in its show (`keystroke "4"` did nothing, so
    # the Return alone moved one slide on) and no number-pad keys; the top-row digit keys by key code jump
    # (build Mac, 2026-12-25: 22 of 22 in a 12-slide deck).
    from mac_decks import type_digits
    sent = []
    type_digits(120, script=lambda script, timeout=5.0: sent.append(script) or "")
    lines = [ln.strip() for ln in sent[0].splitlines()]
    assert lines[0] == "-- sq:type" and "keystroke" not in sent[0]
    assert [ln for ln in lines if ln.startswith("key code")] == ["key code 18", "key code 19", "key code 29",
                                                                 "key code 36"]       # 1, 2, 0, Return
    assert "activate" in lines[1]                               # the show has to be in front to take keys
    # … and really in front before a key is pressed: 0.1 s after asking was sometimes too soon, and the keys
    # went to the program that was in front (the built app, 2026-12-26). Not in front after 2 s: no keys.
    waits = sent[0].index("if frontmost of pp then exit repeat")
    refuses = sent[0].index("if not (frontmost of pp) then error")
    assert waits < refuses < sent[0].index("key code 18")


def test_powerpoint_goto_is_clamped():
    deck, _, typed = typing_powerpoint()
    deck.goto(99)
    deck.goto(-3)
    assert typed == [20, 1]


def test_powerpoint_no_show_window_reads_as_last_slide():
    from mac_decks import Position
    deck, s = started_powerpoint()
    s.answers["position"] = ["0,20,false"]
    assert deck.position() == Position(20, 20, False)
    s.answers["position"] = ["21,20,true"]                     # past the end ("done" screen)
    assert deck.position() == Position(20, 20, False)


def test_powerpoint_close_never_saves():
    deck, s = started_powerpoint()
    deck.close()
    assert "saving no" in s.last("close") and "exit slide show" in s.last("close")


def test_powerpoint_windows_by_role():
    deck, _ = started_powerpoint({
        "ppt windows": ["slides\t-1920.0\t0.0\t1920.0\t1080.0\npresenter\t0\t0\t1512.0\t982.0\n"],
        "windows": ["Slide Show\t-1920\t0\t1920\t1080\nתצוגת מציג\t0\t0\t1512\t982\nDeck\t40\t60\t900\t700\n"]})
    assert deck.windows() == [WIN("slides", -1920, 0, 1920, 1080), WIN("presenter", 0, 0, 1512, 982)]


def test_powerpoint_windows_are_read_where_the_decimal_sign_is_a_comma():
    # AppleScript writes PowerPoint's numbers the way the Mac's region does: "-1920,0" in French or German.
    deck, _ = started_powerpoint({"ppt windows": ["slides\t-1920,0\t30,0\t1920,0\t1050,0\n"]})
    assert deck.windows() == [WIN("slides", -1920, 30, 1920, 1050)]


def test_powerpoint_windows_same_size_screens():
    deck, _ = started_powerpoint({
        "ppt windows": ["slides\t1920\t0\t1920\t1080\npresenter\t0\t0\t1920\t1080\n"],
        "windows": ["a\t1920\t0\t1920\t1080\nb\t0\t0\t1920\t1080\n"]})
    assert deck.windows() == [WIN("slides", 1920, 0, 1920, 1080), WIN("presenter", 0, 0, 1920, 1080)]


def test_powerpoint_move_slides_and_presenter():
    deck, s = started_powerpoint({
        "ppt windows": ["slides\t0\t0\t1920\t1080\npresenter\t0\t0\t1920\t1080\n"],
        "windows": ["a\t0\t0\t1920\t1080\nb\t1920\t0\t1920\t1080\n"]})
    deck.move_window("slides", 1920, 0)
    assert "set left position of slide show window 1 to 1920" in s.last("move")
    assert "set top of slide show window 1 to 0" in s.last("move")
    deck.move_window("presenter", 0, 0)
    assert "{1920, 0}" in s.last("move") and "to {0, 0}" in s.last("move")


def test_place_show_moves_between_same_size_screens():
    from mac_decks import place_show
    a, b = MON(1, 0, 0, 1920, 1080, primary=True), MON(2, 1920, 0, 1920, 1080)
    moves, note = place_show(WIN("slides", 0, 0, 1920, 1080), WIN("presenter", 1920, 0, 1920, 1080),
                             output=b, presenter_mon=a, monitors=[a, b])
    assert note is None and moves == [("slides", 1920, 0), ("presenter", 0, 0)]


def test_place_show_leaves_powerpoint_alone_when_sizes_differ():
    from mac_decks import place_show
    small, laptop = MON(1, -1920, 0, 1920, 1080), MON(2, 0, 0, 1512, 982, primary=True)
    moves, note = place_show(WIN("slides", 0, 0, 1512, 982), WIN("presenter", -1920, 0, 1920, 1080),
                             output=small, presenter_mon=laptop, monitors=[small, laptop])
    assert moves == [] and note == "PowerPoint chose the screens: slides on Monitor 2"


def test_place_show_nothing_to_do_when_already_right():
    from mac_decks import place_show
    small, laptop = MON(1, -1920, 0, 1920, 1080), MON(2, 0, 0, 1512, 982, primary=True)
    assert place_show(WIN("slides", -1920, 0, 1920, 1080), WIN("presenter", 0, 0, 1512, 982),
                      output=small, presenter_mon=laptop, monitors=[small, laptop]) == ([], None)


def test_check_placement_names_both_screens():
    from mac_decks import check_placement
    a, b = MON(1, 0, 0, 1920, 1080, primary=True), MON(2, 1920, 0, 1920, 1080)
    assert check_placement(WIN("slides", 0, 0, 1920, 1080), b, [a, b]) == "Slides are on Monitor 1, not Monitor 2"
    assert check_placement(WIN("slides", 1920, 0, 1920, 1080), b, [a, b]) is None
    assert check_placement(None, b, [a, b]) is None


# ── PowerPoint's Presenter View: a deck's saved view (1.16.0) ─────────────────

class FakePresenterView:
    """PowerPoint's Presenter View as System Events shows it (PowerPoint 16.118, build Mac, 2026-12-26): the
    left divider 0..1261 on a 1512-wide screen, the right one 150..520, the notes zoom on a ladder with two
    hard ends, and two buttons whose names start with the zoom. Answers the deck's "view …" scripts."""
    LADDER = [67, 100, 133, 200, 267, 333]
    FOLDS_UNDER = 445

    def __init__(self, left=620, right=255, zoom=100, there=True, names=("{z}%. Zoom In Notes", "{z}%. Zoom Out Notes"),
                 in_first=True):
        self.left, self.right, self.zoom, self.there = left, right, zoom, there
        self.names, self.in_first = names, in_first
        self.calls = []                                    # the script names, in order

    def __call__(self, script: str, timeout: float = 5.0) -> str:
        import re
        first = script.lstrip().splitlines()[0]
        assert first.startswith("-- sq:view "), first
        self.calls.append(first[len("-- sq:"):].strip())
        if not self.there:
            return "none"
        m = re.search(r"set value of s1 to (\d+)", script)
        if m:
            px = max(0, min(1261, int(m.group(1))))
            # measured: under about 445 the current slide's pane folds away and the divider goes to 0
            self.left = 0 if px < self.FOLDS_UNDER else px // 2 * 2       # it settles a pixel or two off
        m = re.search(r"set value of s2 to (\d+)", script)
        if m:
            self.right = max(150, min(520, int(m.group(1))))
        m = re.search(r"if n is (\d) then click b", script)
        if m:
            zoom_in = (m.group(1) == "1") == self.in_first
            i = self.LADDER.index(self.zoom) + (1 if zoom_in else -1)
            self.zoom = self.LADDER[max(0, min(len(self.LADDER) - 1, i))]
        buttons = ["Pause Timer", "Reset Timer"] + [n.format(z=self.zoom) for n in self.names]
        return "\n".join(str(v) for v in (self.left, 0, 1261, self.right, 150, 520)) + "\n" + "|".join(buttons) + "|"


def viewing_powerpoint(**kw):
    from mac_decks import PowerPointDeck
    pv = FakePresenterView(**kw)
    return PowerPointDeck(script=pv, clock=FakeClock(), sleep=_noop), pv


def test_view_is_read_as_shares_and_the_zoom():
    deck, pv = viewing_powerpoint(left=620, right=255, zoom=133)
    view = deck.read_view()
    assert view == {"split": round(620 / 1261, 4), "notes": round((255 - 150) / 370, 4), "zoom": 133}, view
    assert pv.calls == ["view read"]


def test_view_without_presenter_view_on_the_screen_is_none():
    deck, _ = viewing_powerpoint(there=False)
    assert deck.read_view() is None
    assert deck.apply_view({"split": 0.5, "notes": 0.5, "zoom": 200}) is False


def test_view_zoom_is_read_in_powerpoints_other_languages():
    # the buttons are named in PowerPoint's language: only the number with the % is counted on
    deck, _ = viewing_powerpoint(zoom=267, names=("{z} %. Ampliar notas", "{z} %. Reducir notas"))
    assert deck.read_view()["zoom"] == 267
    deck, _ = viewing_powerpoint(zoom=67, names=("הגדל הערות. %{z}", "הקטן הערות. %{z}"))
    assert deck.read_view()["zoom"] == 67


def test_apply_view_sets_the_dividers_for_this_screen_and_steps_the_zoom():
    deck, pv = viewing_powerpoint(left=620, right=255, zoom=100)
    assert deck.apply_view({"split": 0.75, "notes": 0.5, "zoom": 200}) is True
    assert abs(pv.left - 0.75 * 1261) <= 2 and pv.right == 335 and pv.zoom == 200, (pv.left, pv.right, pv.zoom)
    assert pv.calls == ["view read", "view set", "view zoom", "view zoom"], pv.calls   # 100 → 133 → 200


def test_apply_view_that_is_already_there_touches_nothing():
    deck, pv = viewing_powerpoint(left=468, right=255, zoom=133)
    assert deck.apply_view({"split": round(470 / 1261, 4), "notes": round(105 / 370, 4), "zoom": 133}) is True
    assert pv.calls == ["view read"], pv.calls              # 468 for 470: PowerPoint's own pixel or two


def test_apply_view_that_folds_the_current_slide_away_is_undone():
    # a view saved on a larger screen can ask for a place where this PowerPoint folds the pane away: the
    # speaker is never left without the current slide, the divider goes back where it was
    deck, pv = viewing_powerpoint(left=620, right=255, zoom=100)
    assert deck.apply_view({"split": 0.3, "notes": 0.5, "zoom": 200}) is False
    assert pv.left == 620, pv.left
    assert pv.right == 335 and pv.zoom == 200, "the parts that fit were not applied"
    # a view saved with the pane folded away (the divider at its end) is given back as it was saved
    deck, pv = viewing_powerpoint(left=620)
    assert deck.apply_view({"split": 0.0}) is True and pv.left == 0


def test_apply_view_takes_the_parts_it_is_given():
    deck, pv = viewing_powerpoint(left=620, right=255, zoom=200)
    assert deck.apply_view({"zoom": 100}) is True
    assert (pv.left, pv.right, pv.zoom) == (620, 255, 100)
    assert "view set" not in pv.calls


def test_apply_view_finds_which_button_enlarges():
    # the order of the two buttons is not counted on (a right-to-left PowerPoint may turn them round)
    deck, pv = viewing_powerpoint(zoom=100, in_first=False)
    assert deck.apply_view({"zoom": 267}) is True and pv.zoom == 267
    deck, pv = viewing_powerpoint(zoom=333, in_first=False)
    assert deck.apply_view({"zoom": 67}) is True and pv.zoom == 67


def test_apply_view_stops_at_the_end_of_the_ladder_and_at_a_size_powerpoint_has_not():
    deck, pv = viewing_powerpoint(zoom=267)
    assert deck.apply_view({"zoom": 500}) is False and pv.zoom == 333      # no larger size
    assert pv.calls.count("view zoom") <= 4, pv.calls
    deck, pv = viewing_powerpoint(zoom=100)
    assert deck.apply_view({"zoom": 150}) is False and pv.zoom == 200      # passed it: stops, never hunts
    assert pv.calls.count("view zoom") == 2, pv.calls


@mac_gui_only
def test_real_powerpoint_round_trip():
    import time
    from mac_decks import PowerPointDeck
    path = os.environ.get("SQ_TEST_PPTX", os.path.expanduser("~/onque-build/probe/probe.pptx"))
    deck = PowerPointDeck()
    deck.open(path, cancelled=lambda: False)
    try:
        pos = deck.start(cancelled=lambda: False)
        assert pos.current == 1 and pos.playing, pos
        deck.next()
        assert deck.position().current == 2, deck.position()
        assert pos.count >= 12, f"the test deck has {pos.count} slides, not 12: ./mac_dev.sh setup makes it again"
        for n in (4, 12, 2, 10, 10, 1):        # forward, back, two digits, the same slide: never "one on"
            deck.goto(n)
            time.sleep(0.6)
            assert deck.position().current == n, (n, deck.position())
        # Another program in front, as when Go is pressed in a browser on the same Mac: the keys must wait
        # for PowerPoint (pressed 0.1 s after asking for it, some landed in the other program: 1.16.0).
        import subprocess
        for n in (7, 3, 11, 5, 12, 1, 9, 2):
            subprocess.run(["open", "-b", "com.apple.finder"], check=True)
            time.sleep(0.5)
            deck.goto(n)
            time.sleep(0.6)
            assert deck.position().current == n, (n, deck.position())
        print("   PowerPoint show windows:", deck.windows())
    finally:
        deck.close()


@mac_gui_only
def test_real_powerpoint_without_presenter_view():
    """The real PowerPoint, the test deck, no Presenter View: one show window that fills a screen (the second
    one when there are two), no Presenter View window, slides turn, and the deck closes from the show."""
    import time
    import mac_script
    from mac_decks import POWERPOINT_ID, PowerPointDeck, screen_of
    from monitors import list_monitors
    mons = list_monitors()
    target = next((m for m in mons if not m.is_primary), mons[0])
    path = os.environ.get("SQ_TEST_PPTX", os.path.expanduser("~/onque-build/probe/probe.pptx"))
    deck = PowerPointDeck()
    deck.open(path, cancelled=lambda: False)
    try:
        pos = deck.start_alone(cancelled=lambda: False)
        assert pos.current == 1 and pos.playing, pos
        assert deck.fill((target.x, target.y, target.width, target.height)) is True
        wins = deck.windows()
        print("   PowerPoint's show without Presenter View:", wins, "on", target.label)
        assert [w.title for w in wins] == ["slides"], wins
        assert screen_of(wins[0], mons) == target and wins[0].w == target.width, (wins, target)
        assert deck.read_view() is None, "Presenter View is on the screen"
        deck.next()
        assert deck.position().current == 2, deck.position()
        deck.goto(7)
        time.sleep(0.6)
        assert deck.position().current == 7, deck.position()
    finally:
        deck.close()
    time.sleep(0.5)
    left = mac_script.run(f'tell application id "{POWERPOINT_ID}" to return (count of presentations) as text',
                          timeout=10)
    print("   presentations open after the close:", left)


@mac_gui_only
def test_real_powerpoint_editor_goes_back_when_the_show_in_a_window_ends():
    """The real PowerPoint: the show without Presenter View ends by itself (as with Esc); at the player's next
    look the editor window is back where it was before the show, not on the screen the show was on."""
    import time
    import mac_script
    from mac_decks import POWERPOINT_ID, PowerPointDeck
    from monitors import list_monitors
    mons = list_monitors()
    target = next((m for m in mons if not m.is_primary), mons[0])
    path = os.environ.get("SQ_TEST_PPTX", os.path.expanduser("~/onque-build/probe/probe.pptx"))
    deck = PowerPointDeck()
    deck.open(path, cancelled=lambda: False)
    try:
        home = deck.editor_place()
        deck.start_alone(cancelled=lambda: False)
        assert deck.fill((target.x, target.y, target.width, target.height)) is True
        mac_script.run(f'tell application id "{POWERPOINT_ID}" to exit slide show '
                       '(slideshow view of slide show window 1)', timeout=10)
        time.sleep(0.25)                                         # the player looks every quarter second
        pos = deck.position()
        assert not pos.playing, pos
        time.sleep(1.5)
        now = deck.editor_place()
        print("   the editor before the show:", home, "and after it ended:", now)
        assert now[:2] == home[:2], (home, now)
    finally:
        deck.close()


@mac_gui_only
def test_real_powerpoint_right_to_left_deck_plays_left_to_right():
    """The right-to-left test deck in the real PowerPoint: left to right once it is open, the right arrow goes
    forward in its show, and the file is as it was afterwards."""
    import hashlib
    import time
    import mac_script
    from mac_decks import PowerPointDeck
    path = os.path.expanduser("~/onque-build/probe/probe-rtl.pptx")
    assert os.path.exists(path), "no right-to-left test deck: ./mac_dev.sh setup makes it"
    before = hashlib.sha256(open(path, "rb").read()).hexdigest()
    deck = PowerPointDeck()
    deck.open(path, cancelled=lambda: False)
    try:
        said = mac_script.run('tell application id "com.microsoft.Powerpoint" to return '
                              '(layout direction of presentation "probe-rtl.pptx") as text', timeout=10)
        assert said == "left to right", said
        assert deck.start(cancelled=lambda: False).current == 1
        time.sleep(1.5)
        deck.next()
        time.sleep(1.0)
        assert deck.position().current == 2, deck.position()
        mac_script.run('tell application "System Events" to key code 124', timeout=10)      # right arrow
        time.sleep(1.2)
        assert deck.position().current == 3, deck.position()
    finally:
        deck.close()
    assert hashlib.sha256(open(path, "rb").read()).hexdigest() == before, "the deck's file was changed"


@mac_gui_only
def test_real_powerpoint_view_is_read_set_and_put_back():
    """The real Presenter View of the test deck: read it, set another view, read that back, put the first one
    back. What PowerPoint carries to its next show (the left divider, the zoom) is as it was afterwards."""
    import time
    from mac_decks import PowerPointDeck
    path = os.environ.get("SQ_TEST_PPTX", os.path.expanduser("~/onque-build/probe/probe.pptx"))
    deck = PowerPointDeck()
    deck.open(path, cancelled=lambda: False)
    try:
        deck.start(cancelled=lambda: False)
        first = None
        for _ in range(20):                                     # Presenter View comes up with the show
            first = deck.read_view()
            if first is not None:
                break
            time.sleep(0.25)
        assert first is not None and set(first) == {"split", "notes", "zoom"}, first
        print("   Presenter View as found:", first)
        other = {"split": 0.6, "notes": 0.6, "zoom": 200 if first["zoom"] != 200 else 133}
        try:
            assert deck.apply_view(other) is True
            now = deck.read_view()
            assert abs(now["split"] - 0.6) < 0.005 and abs(now["notes"] - 0.6) < 0.01 and now["zoom"] == other["zoom"], now
            assert deck.position().playing                       # the show goes on under it
            # a place where PowerPoint folds the current slide away: refused, and the divider is put back
            assert deck.apply_view({"split": 0.1}) is False
            assert abs(deck.read_view()["split"] - 0.6) < 0.005, deck.read_view()
        finally:
            assert deck.apply_view(first) is True
        back = deck.read_view()
        assert abs(back["split"] - first["split"]) < 0.005 and abs(back["notes"] - first["notes"]) < 0.01 \
            and back["zoom"] == first["zoom"], (first, back)
    finally:
        deck.close()


@mac_gui_only
def test_real_player_gives_each_powerpoint_show_its_view():
    """The Mac player and the real PowerPoint, the test deck three times: a view is saved at the press, the
    next show (a deck with nothing saved) gets the view PowerPoint had, and the saved deck gets its own back."""
    import importlib
    import time
    import player_mac
    from playlist import PlaylistItem
    importlib.reload(player_mac)
    path = os.environ.get("SQ_TEST_PPTX", os.path.expanduser("~/onque-build/probe/probe.pptx"))
    events = []
    player_mac.set_event_callback(events.append)

    def near(a, b):
        return abs(a["split"] - b["split"]) < 0.005 and abs(a["notes"] - b["notes"]) < 0.01 and a["zoom"] == b["zoom"]

    def show(view):
        del events[:]
        player_mac.open_item(PlaylistItem(path, platform="darwin"), view=view)
        assert player_mac._drain(120), "the player never went idle"
        assert any(e["type"] == "open_done" for e in events), events
        assert [e for e in events if e["type"] == "notice"] == [], events
        return player_mac._deck.read_view()

    def close():
        player_mac.close_current()
        assert player_mac._drain(60)

    found = None
    try:
        show(None)                                               # a queue with nothing saved yet
        for _ in range(12):                                      # the first look can be a moment too early
            found = player_mac._found_view or player_mac._deck.read_view()
            if found:
                break
            time.sleep(0.25)
        assert found, "Presenter View never came up"
        print("   PowerPoint's view as found:", found)
        mine = {"split": 0.62, "notes": 0.7, "zoom": 267 if found["zoom"] != 267 else 200}
        assert player_mac._deck.apply_view(mine)                 # the operator drags and zooms
        del events[:]
        player_mac.save_view("probe.pptx")
        assert player_mac._drain(30)
        saved = [e for e in events if e["type"] == "view_saved"]
        assert len(saved) == 1 and saved[0]["error"] == "" and near(saved[0]["mac"], mine), saved
        saved = saved[0]["mac"]
        close()
        carried = show(None)                                     # what PowerPoint does by itself
        print("   the next show, left to PowerPoint:", carried)
        close()
        assert near(show({}), found), "a deck with nothing saved did not get the view PowerPoint had"
        close()
        assert near(show(saved), mine), "the saved deck did not get its view back"
        close()
    finally:
        try:
            if found:
                show(found)                                      # leave PowerPoint as it was found
        finally:
            player_mac.close_current()
            player_mac._drain(60)
            player_mac.shutdown()


if __name__ == "__main__":
    sys.exit(run_tests(globals(), sys.argv[1:], "MAC-APPS"))
