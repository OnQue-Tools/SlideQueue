"""
mac_script.py — run AppleScript for SlideQueue on a Mac (Keynote, PowerPoint, System Events).

    run('tell application id "com.apple.Keynote" to show next', timeout=5)   → stdout text
    q('/Users/x/My "deck".key')                                                → an AppleScript string literal

Scripts go to `osascript` as a child process of SlideQueue, so macOS asks "SlideQueue wants to control …" for
SlideQueue itself. The errors a person must act on get their own types and words (user_message).
"""
from __future__ import annotations

import re
import subprocess

NOT_ALLOWED = -1743                        # Automation refused (System Settings → Privacy & Security → Automation)
NEEDS_ACCESSIBILITY = (-25211, -1719)      # Accessibility refused (… → Accessibility)

_CODE = re.compile(r"\((-?\d+)\)\s*$")


class ScriptError(Exception):
    def __init__(self, message: str, code: int = 0) -> None:
        super().__init__(message)
        self.code = code


class NotAllowedError(ScriptError):
    pass


class NeedsAccessibilityError(ScriptError):
    pass


class ScriptTimeout(ScriptError):
    pass


def q(text: str) -> str:
    """*text* as an AppleScript string literal."""
    return '"' + str(text).replace("\\", "\\\\").replace('"', '\\"') + '"'


def parse_error(stderr: str) -> ScriptError:
    """The error osascript reported, typed by its code (the "(-NNNN)" at the end of its message)."""
    text = (stderr or "").strip()
    last = text.splitlines()[-1] if text else "AppleScript failed"
    m = _CODE.search(last)
    code = int(m.group(1)) if m else 0
    message = last.split("execution error:", 1)[-1].strip()
    message = _CODE.sub("", message).strip() or last
    if code == NOT_ALLOWED:
        return NotAllowedError(message, code)
    if code in NEEDS_ACCESSIBILITY:
        return NeedsAccessibilityError(message, code)
    return ScriptError(message, code)


def run(script: str, timeout: float = 5.0) -> str:
    """Run *script*; its result as text (no trailing newline). Raises ScriptError (typed) or ScriptTimeout."""
    try:
        done = subprocess.run(["osascript", "-"], input=script, capture_output=True, text=True,
                              encoding="utf-8", timeout=timeout)
    except subprocess.TimeoutExpired:
        raise ScriptTimeout(f"no answer in {timeout:g} s") from None
    if done.returncode != 0:
        raise parse_error(done.stderr)
    return done.stdout.rstrip("\n")


def user_message(err: ScriptError, app_name: str) -> str:
    """What to tell the operator about *err* while controlling *app_name* ("Keynote", "PowerPoint")."""
    if isinstance(err, NotAllowedError):
        return (f"SlideQueue is not allowed to control {app_name}: "
                "System Settings → Privacy & Security → Automation")
    if isinstance(err, NeedsAccessibilityError):
        return "SlideQueue needs Accessibility: System Settings → Privacy & Security → Accessibility"
    return str(err)
