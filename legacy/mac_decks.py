"""
mac_decks.py — play a deck in Keynote or PowerPoint on a Mac, through AppleScript.

Every deck class has the same methods (player_mac.py relies on them):
    open(path, cancelled)  start(cancelled) → Position  next()  prev()  goto(n)  position() → Position
    close()  windows() → [ShowWindow]

Opening has no fixed time limit (a 2 GB deck on a USB stick, or a .pptx Keynote converts on every open, takes
what it takes): it fails only when the app reports an error, quits, or makes no progress for OPEN_STALL_S.
`cancelled()` is asked on every poll, so a disarm stops the wait at once.

Every script starts with a "-- sq:<name>" line; tests answer scripts by that name.
"""
from __future__ import annotations

import re
import subprocess
import time
from typing import Callable, NamedTuple, Optional

import mac_script
from mac_script import ScriptError, ScriptTimeout, q

START_TIMEOUT_S = 15.0                   # the start script: its key press is the one thing that must not be cut short
START_RETRY_S = 1.0                      # PowerPoint was not in front for the start key: try again
START_AGAIN_S = 20.0                     # the key was pressed with PowerPoint in front, and still no show
START_PRESSES = 5
KEYNOTE_NO_WINDOW = -1708                # "show next" while Keynote's show is hidden (see Keynote._turn)

KEYNOTE_ID = "com.apple.Keynote"
POWERPOINT_ID = "com.microsoft.Powerpoint"
OPEN_STALL_S = 180.0
NAV_TIMEOUT_S = 5.0
# What goes through System Events (windows, Presenter View, keys). It normally answers in about 0.1 s, but it
# answers one asker at a time: a slow question from any other program holds ours up (seen at 3 to 5 s, from a
# test's own watcher, build Mac, 2026-12-26; first read wrongly as PowerPoint being slow with two screens).
# Cut off at 5 s then, a saved view was not applied and macOS put up its Accessibility warning for SlideQueue
# although the permission was given (System Events checks the asker as it answers, and the asker was gone).
# So these wait longer (1.16.0).
UI_TIMEOUT_S = 15.0
POLL_STEP_S = 0.25


class Position(NamedTuple):
    current: int
    count: int
    playing: bool


class ShowWindow(NamedTuple):
    title: str
    x: int
    y: int
    w: int
    h: int


class OpenStalled(Exception):
    pass


class OpenCancelled(Exception):
    pass


def app_installed(bundle_id: str) -> bool:
    from AppKit import NSWorkspace
    return NSWorkspace.sharedWorkspace().URLForApplicationWithBundleIdentifier_(bundle_id) is not None


def open_file(bundle_id: str, path: str, run=subprocess.run) -> None:
    """Open *path* in the app (sandboxed apps get the file this way)."""
    done = run(["open", "-b", bundle_id, path], capture_output=True, text=True, timeout=30)
    if done.returncode != 0:
        raise ScriptError((done.stderr or "").strip() or f"could not open {path}")


def _parse_windows(text: str) -> list:
    wins = []
    for line in (text or "").splitlines():
        parts = line.split("\t")
        if len(parts) == 5:
            try:
                # "-1920,0": AppleScript writes a number the way the Mac's region does
                wins.append(ShowWindow(parts[0], *(int(float(p.replace(",", "."))) for p in parts[1:])))
            except ValueError:
                continue
    return wins


def _windows_script(bundle_id: str) -> str:
    return f"""-- sq:windows
tell application "System Events"
  set out to ""
  repeat with w in windows of (first process whose bundle identifier is {q(bundle_id)})
    set t to ""
    try
      set t to (name of w) as text
    end try
    set {{x, y}} to position of w
    set {{ww, hh}} to size of w
    set out to out & t & tab & x & tab & y & tab & ww & tab & hh & linefeed
  end repeat
  return out
end tell"""


class _Deck:
    app_name = ""
    bundle_id = ""

    def __init__(self, script=None, opener=open_file, clock=time.monotonic, sleep=time.sleep) -> None:
        self._script = script or mac_script.run
        self._opener = opener
        self._clock = clock
        self._sleep = sleep
        self._count = 0
        self.show_over = False              # by the last position(): the program has no show of this deck any more

    def _running(self) -> bool:
        return self._script(f"-- sq:running\nreturn (application id {q(self.bundle_id)} is running) as text",
                            timeout=NAV_TIMEOUT_S) == "true"

    def _wait(self, step: Callable[[], object], cancelled: Callable[[], bool]):
        """Poll *step* until it returns something truthy. Fails when cancelled, when the app quits, or after
        OPEN_STALL_S without an answer. An answer that comes too late (the app is busy opening, or macOS is:
        about 5 s were measured at the first show after SlideQueue started, with two screens) is "not yet"
        (1.16.0)."""
        since = self._clock()
        while True:
            if cancelled():
                raise OpenCancelled()
            try:
                got = step()
                if got:
                    return got
                gone = not self._running()
            except ScriptTimeout:
                gone = False
            if gone:
                raise ScriptError(f"{self.app_name} quit while opening")
            if self._clock() - since > OPEN_STALL_S:
                raise OpenStalled(f"{self.app_name} made no progress for 3 minutes")
            self._sleep(POLL_STEP_S)

    def windows(self) -> list:
        return _parse_windows(self._script(_windows_script(self.bundle_id), timeout=UI_TIMEOUT_S))


class KeynoteDeck(_Deck):
    app_name = "Keynote"
    bundle_id = KEYNOTE_ID

    def __init__(self, *a, **kw) -> None:
        super().__init__(*a, **kw)
        self.doc_id = ""

    def _tell(self, name: str, body: str, timeout: float = NAV_TIMEOUT_S) -> str:
        return self._script(f"-- sq:{name}\ntell application id {q(KEYNOTE_ID)}\n{body}\nend tell", timeout=timeout)

    def _doc(self) -> str:
        return f"document id {q(self.doc_id)}"

    def open(self, path: str, cancelled: Callable[[], bool]) -> None:
        # A script sent to a Keynote that isn't running fails (-600); with Keynote closed no document is open,
        # and `open -b` below starts it.
        known = []
        if self._running():
            listed = self._tell("ids", "  if (count of documents) = 0 then return \"\"\n"
                                       "  set AppleScript's text item delimiters to linefeed\n"
                                       "  return (id of every document) as text")
            known = [i for i in listed.splitlines() if i]
        self._opener(KEYNOTE_ID, path)
        wanted = path.rstrip("/")
        # the document whose file is the path; else (an imported .pptx has no file) one that wasn't open before
        find = (f"  set wanted to {q(wanted)}\n"
                f"  set known to {{{', '.join(q(i) for i in known)}}}\n"
                "  repeat with d in documents\n"
                "    try\n"
                "      set p to POSIX path of ((file of d) as alias)\n"
                "      if p is wanted or p is (wanted & \"/\") then return id of d\n"
                "    end try\n"
                "  end repeat\n"
                "  repeat with d in documents\n"
                "    if known does not contain (id of d) then return id of d\n"
                "  end repeat\n"
                "  return \"\"")
        self.doc_id = self._wait(lambda: self._tell("find doc", find), cancelled)

    def start(self, cancelled: Callable[[], bool]) -> Position:
        d = self._doc()
        self._tell("start", f"  start {d} from slide 1 of {d}")

        def playing():
            pos = self._read()
            return pos if pos.playing and pos.current >= 1 else None    # just after start: no slide yet
        pos = self._wait(playing, cancelled)
        self._count = pos.count
        return pos

    def _read(self) -> Position:
        d = self._doc()
        # Right after `start` Keynote has no current slide for a moment: read that as slide 0.
        text = self._tell("position", f"  set d to {d}\n"
                                      "  set c to count of slides of d\n"
                                      "  try\n"
                                      "    set n to slide number of current slide of d\n"
                                      "  on error\n"
                                      "    set n to 0\n"
                                      "  end try\n"
                                      "  return (n as text) & \",\" & (c as text) & \",\" & (playing as text)")
        cur, count, playing = text.split(",")
        return Position(int(cur), int(count), playing.strip() == "true")

    def position(self) -> Position:
        """Where the show is; a show that ended (or was stopped in Keynote) reads as its last slide."""
        pos = self._read()
        self._count = pos.count
        self.show_over = not pos.playing
        return pos if pos.playing else Position(pos.count, pos.count, False)

    def next(self) -> None:
        self._turn("next", "  show next", +1)

    def prev(self) -> None:
        self._turn("prev", "  show previous", -1)

    def _turn(self, name: str, body: str, step: int) -> None:
        """Next / previous. With one screen Keynote hides its show while another program is in front (the
        clicker's case) and then refuses both with "No window"; it still takes a slide number, so the deck
        goes to the slide after / before (1.16.0; a slide's builds are then not played one by one)."""
        try:
            self._tell(name, body)
        except ScriptError as exc:
            if exc.code != KEYNOTE_NO_WINDOW:
                raise
            pos = self._read()
            if pos.playing and 1 <= pos.current + step <= pos.count:
                self._count = pos.count
                self.goto(pos.current + step)

    def goto(self, n: int) -> None:
        if not self._count:
            self.position()
        n = max(1, min(int(n), self._count or 1))
        d = self._doc()
        self._tell("goto", f"  set current slide of {d} to slide {n} of {d}")

    def close(self) -> None:
        if not self.doc_id:
            return
        d = self._doc()
        self._tell("close", "  try\n    if playing then stop\n  end try\n"
                            f"  try\n    close {d} saving no\n  end try")
        self.doc_id = ""


# The top-row digit keys, by key code. PowerPoint 16.118 on macOS 27 takes neither typed characters
# (`keystroke "4"`: nothing, so the Return alone moved one slide on) nor the number pad's keys in its show
# (build Mac, 2026-12-25); these it takes. Tried with the ABC keyboard layout only.
DIGIT_KEYS = {"0": 29, "1": 18, "2": 19, "3": 20, "4": 21, "5": 23, "6": 22, "7": 26, "8": 28, "9": 25}


def type_digits(n: int, script=None) -> None:
    """Press *n*'s digits and Return in PowerPoint's show (its own go-to-slide: scripts can't jump there).
    Needs Accessibility; brings PowerPoint to the front, where it stays for the presenter's clicker."""
    # The keys go to whatever is in front, so they wait until PowerPoint is (up to 2 s): pressed 0.1 s after
    # asking for it, some landed in the program that was in front (the built app, 2026-12-26). Not in front
    # by then: an error and no keys, so a number is never typed into another program knowingly.
    keys = "".join(f"  key code {DIGIT_KEYS[c]}\n" for c in str(int(n)))
    (script or mac_script.run)(f"-- sq:type\ntell application id {q(POWERPOINT_ID)} to activate\n"
                               "tell application \"System Events\"\n"
                               f"  set pp to first process whose bundle identifier is {q(POWERPOINT_ID)}\n"
                               "  repeat 40 times\n    if frontmost of pp then exit repeat\n    delay 0.05\n"
                               "  end repeat\n  delay 0.1\n"
                               "  if not (frontmost of pp) then error \"PowerPoint did not come to the front\"\n"
                               f"{keys}  key code 36\nend tell", timeout=UI_TIMEOUT_S)


# PowerPoint's Presenter View, as System Events shows it (PowerPoint 16.118, build Mac, 2026-12-26). It is the
# PowerPoint window that is not a standard window and has a split group with a divider in it: found by that, not
# by its title, which is in PowerPoint's language. In it: the left divider (current slide against the right
# column), in the right column's split group the right divider (next slide against the notes), and two buttons
# under the notes named after the notes zoom ("133%. Zoom In Notes"). PowerPoint stores none of this; from one
# show to the next it keeps the left divider (some 15 px less each time) and the zoom, not the right divider.
_PV_FIND = (
    "tell application \"System Events\" to tell (first process whose bundle identifier is @ID@)\n"
    "  set pv to missing value\n"
    "  repeat with w in windows\n"
    "    try\n"
    "      if (subrole of w is not \"AXStandardWindow\") and ((count of splitter groups of w) > 0) then\n"
    "        if (count of splitters of splitter group 1 of w) > 0 then set pv to w\n"
    "      end if\n"
    "    end try\n"
    "  end repeat\n"
    "  if pv is missing value then return \"none\"\n"
    "  set g to splitter group 1 of pv\n"
    "  set s1 to splitter 1 of g\n"
    "  set s2 to splitter 1 of splitter group 1 of g\n")
_PV_READ = (
    "  set t to \"\"\n"
    "  repeat with b in buttons of g\n"
    "    set t to t & (name of b) & \"|\"\n"
    "  end repeat\n"
    "  set v1 to value of s1\n  set a1 to minimum value of s1\n  set b1 to maximum value of s1\n"
    "  set v2 to value of s2\n  set a2 to minimum value of s2\n  set b2 to maximum value of s2\n"
    "  return ((v1 as integer) as text) & linefeed & ((a1 as integer) as text) & linefeed"
    " & ((b1 as integer) as text) & linefeed & ((v2 as integer) as text) & linefeed"
    " & ((a2 as integer) as text) & linefeed & ((b2 as integer) as text) & linefeed & t\n"
    "end tell")
PV_NEAR_PX = 3                  # PowerPoint settles a divider a pixel or two from where it is put
PV_ZOOM_PRESSES = 14            # more than its ladder is long (67, 100, 133, 200, 267, 333 %)


def _share(value: int, low: int, high: int) -> float:
    return round((value - low) / (high - low), 4) if high > low else 0.0


def _parse_view(text: str) -> Optional[dict]:
    """What a "view …" script answered: {"left": (value, min, max), "right": (…), "zoom": per cent or None}.
    None when there is no Presenter View on the screen."""
    lines = (text or "").strip("\n").split("\n")
    if len(lines) < 7:
        return None
    try:
        n = [int(v) for v in lines[:6]]
    except ValueError:
        return None
    named = [b for b in lines[6].split("|") if "%" in b]          # the two zoom buttons; the number is the zoom
    m = re.search(r"\d+", named[0]) if len(named) >= 2 else None
    return {"left": tuple(n[:3]), "right": tuple(n[3:]), "zoom": int(m.group()) if m else None}


class PowerPointDeck(_Deck):
    """A deck in PowerPoint. With Presenter View: `start`. Without it (1.16.0): `start_alone`, then `fill`.
    Window roles come from PowerPoint itself ("slides" = its slide show window; "presenter" = the PowerPoint
    window the size of its presenter view window), so they don't depend on the UI language."""
    app_name = "PowerPoint"
    bundle_id = POWERPOINT_ID

    def __init__(self, *a, keys=type_digits, **kw) -> None:
        super().__init__(*a, **kw)
        self._keys = keys
        self.name = ""
        self._alone = False                  # the show was started without Presenter View
        self._home = None                    # then: where the editor window was (x, y, w, h), until it is back

    def _tell(self, name: str, body: str, timeout: float = NAV_TIMEOUT_S) -> str:
        return self._script(f"-- sq:{name}\ntell application id {q(POWERPOINT_ID)}\n{body}\nend tell",
                            timeout=timeout)

    def _pres(self) -> str:
        return f"presentation {q(self.name)}"

    def _editor(self) -> str:
        return f"document window 1 of {self._pres()}"

    def open(self, path: str, cancelled: Callable[[], bool]) -> None:
        import os
        self.name = os.path.basename(path.rstrip("/"))
        self._opener(POWERPOINT_ID, path)
        find = (f"  set wanted to {q(self.name)}\n  set hit to 0\n"
                "  repeat with i from 1 to count of presentations\n"
                "    if name of presentation i is wanted then set hit to i\n"
                "  end repeat\n  return hit as text")
        self._wait(lambda: int(self._tell("find doc", find) or "0"), cancelled)
        self._left_to_right()

    def _left_to_right(self) -> None:
        """Show the deck left to right whatever direction it was saved with (as on Windows since 1.10.3).

        In the show of a deck made right-to-left PowerPoint reverses the arrow keys: the right arrow goes back
        (build Mac, 2026-12-26, PowerPoint 16.118). The layout direction is the direction of PowerPoint's
        interface for this deck, not of the text on its slides; it is set on the open presentation only, which
        is never saved. A deck that is already left to right is not written to."""
        try:
            was = self._tell("direction", f"  return (layout direction of {self._pres()}) as text")
            if was != "left to right":
                self._tell("set direction", f"  set layout direction of {self._pres()} to left to right")
                print("[player] PowerPoint: the deck was right-to-left, showing it left to right")
        except Exception as exc:                                   # noqa: BLE001  the show still plays
            print(f"[player] PowerPoint: could not set the deck's direction (ignored): {exc}")

    def start(self, cancelled: Callable[[], bool]) -> Position:
        # Presenter view is started the way a person starts it, Option+Return from slide 1 of the editor:
        # a scripted `run slide show` with presenter view wedges PowerPoint 16.115 (no show until it is
        # restarted). Needs Accessibility. Without presenter view: start_alone.
        #
        # 1.16.0: a key goes to whatever program is in front. Another program taking the front in that half
        # second (SlideQueue's own Chrome, just started) lost the key and the deck stayed "loading" for
        # 3 minutes. So the key is pressed only with PowerPoint in front and no show yet; when PowerPoint was
        # not in front it is tried again at once, and when it was but no show came, after START_AGAIN_S (not
        # sooner: a big deck takes its time, and a second Option+Return would land in the show).
        try:
            answer = self._press_start()
        except ScriptTimeout:                      # pressed or not: unknown, so wait as if it was
            answer = "pressed"
        pressed, at = 1, self._clock()

        def showing():
            nonlocal answer, pressed, at
            pos = self._read()
            if pos.playing and pos.current >= 1:
                return pos
            no_show = not pos.playing and pos.current == 0
            wait = START_AGAIN_S if answer == "pressed" else START_RETRY_S
            if no_show and pressed < START_PRESSES and self._clock() - at >= wait:
                try:
                    answer = self._press_start()
                except ScriptError as exc:
                    print(f"[player] PowerPoint: starting the show again failed (still waiting): {exc}")
                pressed, at = pressed + 1, self._clock()
            return None
        pos = self._wait(showing, cancelled)
        self._count = pos.count
        return pos

    def _press_start(self) -> str:
        """Option+Return in PowerPoint's editor. "pressed", "not in front" (no key was sent) or "showing"."""
        return self._script(
            f"-- sq:start\ntell application id {q(POWERPOINT_ID)}\n"
            "  if (count of slide show windows) > 0 then return \"showing\"\n  activate\n"
            "  try\n    go to slide (view of document window 1) number 1\n  end try\nend tell\n"
            # A script through System Events can be held up for seconds by another program's question to it
            # (hence the limit). In that wait another program can take the front (SlideQueue's own Chrome,
            # warming up just after the start): PowerPoint had said it was in front, the key went to Chrome,
            # and the show came 20 s late. So System Events says who is in front, in the same step that
            # presses the key.
            # While one program hands the front to another there is none in front for a moment, and the
            # question fails (-1719, 1 of 5 starts): "not in front" too.
            "delay 0.5\ntell application \"System Events\"\n"
            "  try\n    set who to bundle identifier of first process whose frontmost is true\n"
            "  on error msg number n\n    if n is -1719 then return \"not in front\"\n"
            "    error msg number n\n  end try\n"
            f"  if who is not {q(POWERPOINT_ID)} then return \"not in front\"\n"
            "  key code 36 using option down\nend tell\nreturn \"pressed\"",
            timeout=START_TIMEOUT_S)

    # ── without Presenter View (1.16.0) ──
    # PowerPoint for Mac has two shows without Presenter View. The speaker's mirrors every screen (owner's Mac,
    # 2026-11-21). The other plays in a window, which is the deck's own window: put on a screen and made full
    # screen there it is the slides alone, the other screens stay as they are, and slides turn by script with
    # any program in front (build Mac, two screens, 2026-12-26, PowerPoint 16.118). That one is used.

    def editor_place(self) -> tuple:
        """Where the deck's editor window is: (x, y, w, h)."""
        w = self._editor()
        text = self._tell("editor", f"  return \"\" & ((left position of {w}) as integer) & tab & "
                                    f"((top of {w}) as integer) & tab & ((width of {w}) as integer) & tab & "
                                    f"((height of {w}) as integer)")
        x, y, wide, high = (int(v) for v in text.split("\t"))
        return x, y, wide, high

    def start_alone(self, cancelled: Callable[[], bool]) -> Position:
        """Start the show without Presenter View: in a window, for `fill` to put on a screen. Started by
        script, with no key (Option+Return is what brings Presenter View; the scripted start only wedged
        PowerPoint with Presenter View)."""
        self._alone, self._home = True, None
        home = None
        try:
            home = self.editor_place()             # the editor goes back there when the show ends: position()
        except (ScriptError, ValueError) as exc:
            print(f"[player] PowerPoint: where its editor is was not read (ignored): {exc}")
        try:
            self._tell("start alone", f"  set ss to slide show settings of {self._pres()}\n"
                                      "  set show type of ss to slide show type window\n"
                                      "  set show with presenter of ss to false\n"
                                      "  run slide show ss", timeout=START_TIMEOUT_S)
        except ScriptTimeout:
            pass                                   # asked or not: unknown, so wait as if it was

        def showing():
            pos = self._read()
            return pos if pos.playing and pos.current >= 1 else None
        pos = self._wait(showing, cancelled)
        self._count, self._home = pos.count, home
        return pos

    def fill(self, screen: tuple) -> bool:
        """Put the show `start_alone` started on *screen* (x, y, w, h), full screen. True when it is.

        The window is found by where PowerPoint says its show window is: its title is in PowerPoint's
        language. It is given the screen's size before it is made full screen because macOS does that on the
        screen holding most of the window. Needs Accessibility. With "Displays have separate Spaces" switched
        off in macOS (it is on unless someone changed it), a full-screen window blanks the other screens."""
        x, y, w, h = (int(v) for v in screen)
        show = "slide show window 1"
        answer = self._script(
            f"-- sq:fill\ntell application id {q(POWERPOINT_ID)}\n"
            f"  set p to {{(left position of {show}) as integer, (top of {show}) as integer}}\n"
            f"  set s to {{(width of {show}) as integer, (height of {show}) as integer}}\nend tell\n"
            f"tell application \"System Events\" to tell (first process whose bundle identifier is "
            f"{q(POWERPOINT_ID)})\n"
            "  set nm to missing value\n  repeat with i from 1 to count of windows\n"
            "    if (position of window i) is p and (size of window i) is s then\n"
            "      set nm to name of window i\n      exit repeat\n    end if\n  end repeat\n"
            "  if nm is missing value then return \"not found\"\n"
            f"  set position of window nm to {{{x}, {y}}}\n  set size of window nm to {{{w}, {h}}}\n"
            "  set value of attribute \"AXFullScreen\" of window nm to true\n"
            "  repeat 24 times\n    delay 0.25\n    try\n"
            "      if (value of attribute \"AXFullScreen\" of window nm) then return \"full\"\n"
            "    end try\n  end repeat\n  return \"window\"\nend tell", timeout=UI_TIMEOUT_S)
        return answer == "full"

    def _editor_back(self, home: tuple) -> None:
        """The show in a window has ended (Esc, or next after the "end of show" screen): PowerPoint's editor
        is in that window now, on the audience's screen. Put it where it was before the show."""
        x, y, w, h = home
        win = self._editor()
        try:
            self._tell("editor back", f"  set left position of {win} to {x}\n  set top of {win} to {y}\n"
                                      f"  try\n    set width of {win} to {w}\n    set height of {win} to {h}\n"
                                      "  end try")
        except ScriptError as exc:
            print(f"[player] PowerPoint: its editor was not put back (ignored): {exc}")

    def _read(self) -> Position:
        text = self._tell("position", f"  set c to count of slides of {self._pres()}\n"
                                      "  if (count of slide show windows) = 0 then return \"0,\" & c & \",false\"\n"
                                      "  set v to slideshow view of slide show window 1\n"
                                      "  set n to 0\n"
                                      "  try\n    set n to current show position of v\n  end try\n"
                                      "  set running to ((slide state of v) is not slide show state done)\n"
                                      "  return (n as text) & \",\" & (c as text) & \",\" & (running as text)")
        cur, count, playing = text.split(",")
        return Position(int(cur), int(count), playing.strip() == "true")

    def position(self) -> Position:
        """Where the show is; no show window, the "done" screen or past the end reads as the last slide."""
        pos = self._read()
        self._count = pos.count
        self.show_over = not pos.playing and pos.current == 0          # no show window; the "done" screen is one
        if self._home and not pos.playing and pos.current == 0:        # a show in a window that has ended
            home, self._home = self._home, None
            self._editor_back(home)
        if not pos.playing or pos.current > pos.count:
            return Position(pos.count, pos.count, False)
        return pos

    def next(self) -> None:
        self._tell("next", "  go to next slide (slideshow view of slide show window 1)")

    def prev(self) -> None:
        self._tell("prev", "  go to previous slide (slideshow view of slide show window 1)")

    def goto(self, n: int) -> None:
        if not self._count:
            self.position()
        n = max(1, min(int(n), self._count or 1))
        # Keys can miss (another program takes the front as they are pressed), so the show is read back and
        # the number pressed once more if it is somewhere else: a miss used to leave the show where it was.
        for last in (False, True):
            try:
                self._keys(n, script=self._script)
            except ScriptError:
                if last:
                    raise
                continue
            if last or self._at(n):
                return

    # ── Presenter View: a deck's saved view (1.16.0, deck_views.MAC_PARTS) ──

    def _view(self, name: str, actions: str = "") -> Optional[dict]:
        """Do *actions* in Presenter View, then read it."""
        return _parse_view(self._script(f"-- sq:view {name}\n" + _PV_FIND.replace("@ID@", q(POWERPOINT_ID))
                                        + actions + _PV_READ, timeout=UI_TIMEOUT_S))

    def read_view(self) -> Optional[dict]:
        """Presenter View as it is now: {"split", "notes"} (each divider's share of the way it can go) and
        "zoom" (the notes zoom in per cent). None when Presenter View is not on the screen. Needs
        Accessibility."""
        now = self._view("read")
        if now is None:
            return None
        view = {"split": _share(*now["left"]), "notes": _share(*now["right"])}
        if now["zoom"] is not None:
            view["zoom"] = now["zoom"]
        return view

    def apply_view(self, view: dict) -> bool:
        """Put Presenter View at *view* ({"split"?, "notes"?, "zoom"?}); a part that is already there is left
        alone. True when every part asked for was reached."""
        now = self._view("read")
        if now is None:
            return False
        sides = {"left": "s1", "right": "s2"}
        wanted, sets, was = {}, "", {side: now[side][0] for side in sides}
        for part, side in (("split", "left"), ("notes", "right")):
            if part in view:
                _, low, high = now[side]
                wanted[side] = int(round(low + float(view[part]) * (high - low)))
                if abs(wanted[side] - now[side][0]) > PV_NEAR_PX:
                    sets += f"  set value of {sides[side]} to {wanted[side]}\n"
        if sets:
            now = self._view("set", sets + "  delay 0.3\n")
            if now is None:
                return False
        missed = [side for side, px in wanted.items() if abs(px - now[side][0]) > PV_NEAR_PX]
        if missed:
            # PowerPoint did not take it: under a certain width it folds the current slide's pane away and
            # the divider lands at its end (measured: asked for anything under about 445 of 1261, got 0). A
            # view saved on a larger screen can ask for that. The divider goes back where it was.
            now = self._view("set", "".join(f"  set value of {sides[s]} to {was[s]}\n" for s in missed)
                             + "  delay 0.3\n")
            if now is None:
                return False
        reached = not missed
        if view.get("zoom") is None:
            return reached
        target = int(view["zoom"])
        larger, known = 1, False                    # which of the two buttons enlarges: the first, until seen
        for _ in range(PV_ZOOM_PRESSES):
            before = now["zoom"]
            if before is None or before == target:
                break
            press = larger if target > before else 3 - larger
            now = self._view("zoom", "  set n to 0\n  repeat with b in buttons of g\n"
                                     "    if (name of b) contains \"%\" then\n      set n to n + 1\n"
                                     f"      if n is {press} then click b\n"
                                     "    end if\n  end repeat\n  delay 0.3\n")
            if now is None:
                return False
            after = now["zoom"]
            if after == before:                     # nothing moved: the end of the ladder, or the other button
                if known:
                    break
                larger, known = 3 - larger, True
            elif (after > before) != (target > before):
                larger, known = 3 - larger, True    # it went the other way: the buttons are the other way round
            else:
                known = True
                if (before < target < after) or (after < target < before):
                    break                           # passed it: not a size PowerPoint has
        return reached and now["zoom"] == target

    def _at(self, n: int) -> bool:
        """Is the show on slide *n* (asked twice, 0.3 s apart)? An ended show counts: nothing to jump in."""
        for again in (False, True):
            pos = self._read()
            if pos.current == n or not pos.playing:
                return True
            if not again:
                self._sleep(0.3)
        return False

    def close(self) -> None:
        if not self.name:
            return
        body = ("  try\n    repeat 10 times\n"
                "      if (count of slide show windows) = 0 then exit repeat\n"
                "      exit slide show (slideshow view of slide show window 1)\n"
                "      delay 0.3\n    end repeat\n  end try\n"
                f"  try\n    close {self._pres()} saving no\n  end try")
        if self._alone:
            # Straight from the show (0.2 s on the build Mac): ending the show first would leave PowerPoint's
            # editor on the audience's screen until the deck is closed. The usual way only if that fails.
            body = f"  try\n    close {self._pres()} saving no\n    return \"\"\n  end try\n" + body
        self._tell("close", body)
        self.name, self._home = "", None

    def windows(self) -> list:
        own = _parse_windows(self._tell(
            "ppt windows",
            "  set res to \"\"\n"            # not "out": a reserved word in PowerPoint's dictionary
            "  if (count of slide show windows) > 0 then\n"
            "    set w to slide show window 1\n"
            "    set res to \"slides\" & tab & (left position of w) & tab & (top of w) & tab & (width of w) & tab "
            "& (height of w) & linefeed\n"
            "  end if\n"
            "  try\n"            # PowerPoint answers for presenter view window 1 while counting none of them
            "    set w to presenter view window 1\n"
            "    set res to res & \"presenter\" & tab & 0 & tab & 0 & tab & (width of w) & tab & (height of w)\n"
            "  end try\n"
            "  return res"))
        slides = next((w for w in own if w.title == "slides"), None)
        pres = next((w for w in own if w.title == "presenter"), None)
        result = [slides] if slides else []
        if pres:
            for w in super().windows():           # PowerPoint can't say where presenter view is: match its size
                if (w.w, w.h) == (pres.w, pres.h) and not (slides and (w.x, w.y) == (slides.x, slides.y)):
                    result.append(ShowWindow("presenter", w.x, w.y, w.w, w.h))
                    break
        return result

    def move_window(self, role: str, x: int, y: int) -> None:
        """Move the "slides" or "presenter" window (PowerPoint keeps each window's size)."""
        if role == "slides":
            self._tell("move", f"  set left position of slide show window 1 to {int(x)}\n"
                               f"  set top of slide show window 1 to {int(y)}")
            return
        cur = next((w for w in self.windows() if w.title == role), None)
        if cur is None:
            return
        self._script(f"-- sq:move\ntell application \"System Events\" to tell "
                     f"(first process whose bundle identifier is {q(POWERPOINT_ID)})\n"
                     "  repeat with w in windows\n"
                     f"    if (position of w) is {{{cur.x}, {cur.y}}} and (size of w) is {{{cur.w}, {cur.h}}} then\n"
                     f"      set position of w to {{{int(x)}, {int(y)}}}\n"
                     "      exit repeat\n    end if\n  end repeat\nend tell", timeout=UI_TIMEOUT_S)


def screen_of(win, monitors: list):
    """The screen holding the centre of *win* (None when it is on none)."""
    cx, cy = win.x + win.w / 2, win.y + win.h / 2
    for m in monitors:
        if m.x <= cx < m.x + m.width and m.y <= cy < m.y + m.height:
            return m
    return None


def _short(m) -> str:
    return f"Monitor {m.index}"


def place_show(slides, presenter, output, presenter_mon, monitors: list) -> tuple:
    """The window moves that put PowerPoint's slides on *output* and presenter view on *presenter_mon*, or no
    moves and a notice when PowerPoint's windows can't go there (it won't resize them)."""
    on_out = screen_of(slides, monitors) == output
    pres_ok = presenter is None or screen_of(presenter, monitors) == presenter_mon
    if on_out and pres_ok:
        return [], None
    fits = (slides.w, slides.h) == (output.width, output.height) and (
        presenter is None or (presenter.w, presenter.h) == (presenter_mon.width, presenter_mon.height))
    if not fits:
        where = screen_of(slides, monitors)
        return [], f"PowerPoint chose the screens: slides on {_short(where) if where else 'another screen'}"
    moves = [("slides", output.x, output.y)]
    if presenter is not None:
        moves.append(("presenter", presenter_mon.x, presenter_mon.y))
    return moves, None


def check_placement(slides, output, monitors: list):
    """A notice when the show's slides are not on the Output screen (None when they are, or unknown)."""
    if slides is None:
        return None
    where = screen_of(slides, monitors)
    if where is None or where == output:
        return None
    return f"Slides are on {_short(where)}, not {_short(output)}"
