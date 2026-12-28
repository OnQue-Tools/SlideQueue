"""
mac_permissions.py — the macOS permissions SlideQueue uses, said in full (1.16.0).

The rule (owner, 2026-12-26): when macOS wants a permission for a feature, SlideQueue has the feature and asks
for the permission. In return it says what access is given and what does not work without it, and everything
that does not need the permission keeps working. Settings › Permissions (ui.py) shows this list.

For each permission: its name as System Settings shows it, the access it gives a program, what SlideQueue does
with it, what does not work without it, and its page in System Settings.

The state is read without asking macOS for anything: "given", "not given", or "" where macOS only tells by
asking (Automation, Local Network: macOS asks by itself the first time they are needed).

Asking (build 9: SlideQueue asks for a permission itself, with a pop-up of its own, ahead of the show).
Asker decides when: as soon as the queue or the settings
need a permission that is missing, once a run, and never while a deck is on air. ask() does the asking:
macOS's own box where it has one (Accessibility, Screen Recording), the exact page in System Settings where it
has none. Full Disk Access has none: "There is no API for Full Disk Access. It must be enabled by the user"
(Apple's engineers, developer.apple.com/forums/thread/739236).

English here; i18n.py has the Hebrew. Nothing in this file needs macOS to be imported.
"""
from __future__ import annotations

import os
import subprocess
from typing import Callable, Optional

_PANE = "x-apple.systempreferences:com.apple.preference.security?Privacy_"

PAGE = "Permissions"
INTRO = ("macOS asks before a program may do certain things. These are the permissions SlideQueue uses on a Mac, "
         "what each one gives it, and what does not work without it. Everything else keeps working.")
USES = "SlideQueue uses it for: {what}"
WITHOUT = "Without it: {what}"
OPEN = "Open in System Settings"
ASK_TITLE = "macOS permissions"
ASK_INTRO = ("With the decks in the queue and the settings as they are, SlideQueue needs these permissions on this "
             "Mac. Better now than in the middle of a show.")
ASK_MACOS = "Ask macOS"
LATER = "Later"
NEVER = "Don't ask again"
FULL_DISK_HOW = ("macOS has no pop-up of its own for Full Disk Access. The button opens its page in System "
                 "Settings: switch SlideQueue on in the list there. macOS may then say that SlideQueue has to be "
                 "quit and opened again; do that before the show, quitting closes the deck that is playing.")
RESTART_NOTE = ("macOS gives Screen & System Audio Recording and Full Disk Access to a program as it starts: "
                "after allowing one of them, quit SlideQueue and open it again.")
STATE_TEXT = {"given": "Allowed", "not given": "Not allowed", "": "macOS asks the first time it is needed"}

PERMISSIONS = [
    {"key": "automation", "name": "Automation", "pane": _PANE + "Automation",
     "access": "Lets SlideQueue give commands to another program. macOS asks once for each program: Keynote, "
               "PowerPoint and System Events.",
     "uses": "Opening a deck in Keynote or PowerPoint, starting its show, moving the slide and closing it.",
     "without": "Keynote and PowerPoint decks do not play. PDFs, Google Slides and web decks do."},
    {"key": "accessibility", "name": "Accessibility", "pane": _PANE + "Accessibility", "ask": "macos",
     "access": "Lets SlideQueue hear the keys pressed in other programs, press keys in them, and read and move "
               "their windows.",
     "uses": "The clicker and the keyboard shortcuts while another program is in front; PowerPoint's Presenter "
             "View (starting it, swapping the screens, Save view); putting a show on the screen chosen in Display "
             "Setup.",
     "without": "The clicker and the shortcuts work only while SlideQueue's window is in front, PowerPoint does "
                "not start with Presenter View, and a show may stay on the wrong screen. The buttons in the "
                "window and the web remote still move the slides."},
    {"key": "full_disk", "name": "Full Disk Access", "pane": _PANE + "AllFiles",
     "access": "Lets SlideQueue read the files other programs keep for themselves, anywhere on this Mac. It is "
               "the widest of these permissions. SlideQueue uses it for Keynote's settings only.",
     "uses": "Keynote keeps its settings where macOS lets no other program in. SlideQueue sets two of them: the "
             "screens Keynote plays on, and the layout of its presenter display (Save view).",
     "without": "Keynote plays on the screens chosen in Keynote itself, and Save view does not work for Keynote. "
                "Everything else works."},
    {"key": "screen_recording", "name": "Screen & System Audio Recording", "pane": _PANE + "ScreenCapture",
     "ask": "macos",
     "access": "Lets SlideQueue read what is shown on the screens and the sound this Mac plays.",
     "uses": "NDI output: the output screen, and the presenter screen when asked for, are sent as NDI sources "
             "with the system audio. Nothing is recorded or kept.",
     "without": "NDI output does not work. Everything else works."},
    {"key": "local_network", "name": "Local Network", "pane": _PANE + "LocalNetwork",
     "access": "Lets SlideQueue find and talk to other devices on the network this Mac is on.",
     "uses": "Finding and controlling the other SlideQueues (Machines), OnQue Room Control, and NDI sources "
             "being found by receivers on other computers.",
     "without": "The other SlideQueues and Room Control are not reached from this Mac, and NDI sources may not "
                "show up on other computers. Playing decks on this Mac works."},
]


_TCC_LIST = "/Library/Application Support/com.apple.TCC/TCC.db"


def accessibility_given() -> bool:
    import hotkey
    return bool(hotkey.accessibility_given())


def screen_recording_given() -> bool:
    import ndi_mac
    return bool(ndi_mac.screen_recording_allowed())


def full_disk_given(opener: Callable = os.open, home: Optional[str] = None,
                    close: Callable = os.close) -> bool:
    """Whether this program has Full Disk Access. macOS has no call for it; its own lists of permissions are
    files only a program with Full Disk Access may open, and trying shows nothing. Keynote's own files are not
    touched for this: reading those without the permission puts macOS's "access data from other apps" box on
    the screen.
    The user's list is gone in macOS 27 (no such folder on the build Mac, 27.2), so until build 9 this said
    "not allowed" there whatever was allowed. The Mac's own list in /Library is there on every macOS: on 27.2
    it opens with Full Disk Access and is refused (EPERM) without (measured 2026-12-27)."""
    home = home or os.path.expanduser("~")
    for path in (home + _TCC_LIST, _TCC_LIST):
        try:
            fd = opener(path, os.O_RDONLY)
        except OSError:
            continue
        close(fd)
        return True
    return False


_CHECKS = {"accessibility": accessibility_given, "full_disk": full_disk_given,
           "screen_recording": screen_recording_given}


def states(checks: Optional[dict] = None) -> dict:
    """{key: "given" | "not given" | ""} for every permission. Asks macOS for nothing."""
    checks = _CHECKS if checks is None else checks
    out = {}
    for p in PERMISSIONS:
        check = checks.get(p["key"])
        if check is None:
            out[p["key"]] = ""
            continue
        try:
            out[p["key"]] = "given" if check() else "not given"
        except Exception:                                          # noqa: BLE001
            out[p["key"]] = "not given"
    return out


def open_settings(key: str, run: Callable = subprocess.run) -> None:
    """Open System Settings on *key*'s page."""
    pane = next(p["pane"] for p in PERMISSIONS if p["key"] == key)
    run(["open", pane], capture_output=True, timeout=10)


# ── asking ahead of the show (build 9) ───────────────────────────────────────

def needed(deck_types: list, pptx_app: str, ndi: bool) -> list:
    """The permissions whose state can be read that this queue and these settings need, in PERMISSIONS' order.
    Accessibility always (the clicker and the shortcuts); Full Disk Access once Keynote plays a deck (its
    screens, Save view); Screen Recording while NDI output is on. Automation and Local Network are not here:
    macOS tells their state only by asking, and asks by itself."""
    keynote = "key" in deck_types or ("pptx" in deck_types and pptx_app == "keynote")
    want = {"accessibility": True, "full_disk": keynote, "screen_recording": bool(ndi)}
    return [p["key"] for p in PERMISSIONS if want.get(p["key"])]


class Asker:
    """Decides when SlideQueue asks for a permission: when the need comes up, once a run, never during a show.
    *states* reads the states (states()), *show* puts the pop-up up for a list of keys, *skipped* are the ones
    the operator said never to ask for again."""

    def __init__(self, states: Callable, show: Callable, skipped: Optional[list] = None) -> None:
        self._states = states
        self._show = show
        self._done = set(skipped or [])

    def look(self, deck_types: list, pptx_app: str, ndi: bool, live: bool) -> None:
        if live:                                       # a deck is on air: this waits until it is not
            return
        new = [k for k in needed(deck_types, pptx_app, ndi) if k not in self._done]
        if not new:
            return                                     # macOS is questioned only when a need is new
        self._done.update(new)
        try:
            now = self._states()
        except Exception:                              # noqa: BLE001
            return
        missing = [k for k in new if now.get(k) == "not given"]
        if missing:
            self._show(missing)


def ask_accessibility() -> bool:
    """macOS's own box for Accessibility ("SlideQueue would like to control this computer using accessibility
    features", with a button to its page in System Settings). Shows nothing when it is given. True when given."""
    import ctypes
    ax = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
    cf = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    p = ctypes.c_void_p
    key = p.in_dll(ax, "kAXTrustedCheckOptionPrompt")
    yes = p.in_dll(cf, "kCFBooleanTrue")
    cf.CFDictionaryCreate.restype = p
    cf.CFDictionaryCreate.argtypes = [p, ctypes.POINTER(p), ctypes.POINTER(p), ctypes.c_long, p, p]
    options = cf.CFDictionaryCreate(None, (p * 1)(key), (p * 1)(yes), 1,
                                    ctypes.addressof(ctypes.c_char.in_dll(cf, "kCFTypeDictionaryKeyCallBacks")),
                                    ctypes.addressof(ctypes.c_char.in_dll(cf, "kCFTypeDictionaryValueCallBacks")))
    try:
        ax.AXIsProcessTrustedWithOptions.restype = ctypes.c_bool
        ax.AXIsProcessTrustedWithOptions.argtypes = [p]
        return bool(ax.AXIsProcessTrustedWithOptions(options))
    finally:
        cf.CFRelease.argtypes = [p]
        cf.CFRelease(options)


def _ask_screen_recording() -> None:
    import ndi_mac
    if ndi_mac._asked:                                 # macOS shows its box once only: after that, its page
        open_settings("screen_recording")
    else:
        ndi_mac.ask_screen_recording()


def ask(key: str, accessibility: Optional[Callable] = None, screen_recording: Optional[Callable] = None,
        settings: Optional[Callable] = None) -> str:
    """Ask for *key*: "macos" when macOS's own box was asked for, "settings" when its page in System Settings
    was opened (Full Disk Access has no box; Automation and Local Network are asked by macOS itself)."""
    boxes = {"accessibility": accessibility or ask_accessibility,
             "screen_recording": screen_recording or _ask_screen_recording}
    if key in boxes:
        boxes[key]()
        return "macos"
    (settings or open_settings)(key)
    return "settings"


def button(key: str, state: str):
    """The one button a permission gets, as (its text, what it calls with the key): "Ask macOS" where macOS
    has a box of its own and the permission is not allowed, else its page in System Settings."""
    perm = next(p for p in PERMISSIONS if p["key"] == key)
    if perm.get("ask") == "macos" and state == "not given":
        return ASK_MACOS, ask
    return OPEN, open_settings
