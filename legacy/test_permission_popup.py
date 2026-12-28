"""
test_permission_popup.py — SlideQueue's own pop-up that asks for a macOS permission (1.16.0 build 9).

    python legacy/test_permission_popup.py

The owner, 2026-12-27: Save view for Keynote answered that SlideQueue needs Full Disk Access, in a rehearsal.
"Why wouldn't they just ask for the Mac's permission and give a pop-up for the request for the user to be able
to apply it. Any kind of privacy and security requests."

The pop-up comes up ahead of the show (mac_permissions.Asker decides when). It names each permission that is
needed and missing, says what SlideQueue uses it for and what does not work without it, and has one button per
permission that asks: macOS's own box where macOS has one, the exact page in System Settings where it has none
(Full Disk Access). "Later" closes it until the next start; "Don't ask again" is remembered.
The window is plain Tk, so this runs on Windows too.
"""
from __future__ import annotations

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

import mac_permissions as P                     # noqa: E402
import test_queue_redraw as Q                   # noqa: E402
import ui                                       # noqa: E402
from test_layout import pump                    # noqa: E402
from test_settings_fit import SettingsController  # noqa: E402
from testkit import run_tests                   # noqa: E402


def _buttons(widget, out=None) -> dict:
    out = {} if out is None else out
    for child in widget.winfo_children():
        try:
            label = child.cget("text")
        except Exception:                               # noqa: BLE001
            label = None
        if label and getattr(child, "_command", None):
            out[label] = child
        _buttons(child, out)
    return out


_UI = []


def _popup(keys, states):
    if not _UI:                                         # one window for the whole run
        _UI.append(ui.PlaylistUI(Q.Playlist(), SettingsController()))
    u = _UI[0]
    pump(u)
    did = []
    dlg = u.show_permissions(keys, ask=lambda key: did.append(("ask", key)), skip=lambda ks: did.append(("skip", ks)),
                             states=states)
    pump(u)
    return u, dlg, did


def test_it_says_what_each_missing_permission_is_for_and_asks_with_one_button():
    u, dlg, did = _popup(["accessibility", "full_disk"], lambda: {"accessibility": "not given", "full_disk": "not given"})
    try:
        texts = " | ".join(x for x in Q.texts(dlg) if x.strip())
        by_key = {p["key"]: p for p in P.PERMISSIONS}
        for key in ("accessibility", "full_disk"):
            assert by_key[key]["name"] in texts, texts
            assert by_key[key]["uses"] in texts and by_key[key]["without"] in texts, texts
        assert by_key["screen_recording"]["name"] not in texts            # only what is missing
        assert P.ASK_INTRO in texts and P.FULL_DISK_HOW in texts, texts
        buttons = _buttons(dlg)
        assert P.ASK_MACOS in buttons and P.OPEN in buttons, sorted(buttons)   # macOS's box / the settings page
        buttons[P.OPEN].invoke()
        buttons[P.ASK_MACOS].invoke()
        assert did == [("ask", "full_disk"), ("ask", "accessibility")], did
    finally:
        dlg.destroy()


def test_later_closes_it_and_dont_ask_again_is_passed_on():
    u, dlg, did = _popup(["full_disk"], lambda: {"full_disk": "not given"})
    try:
        _buttons(dlg)[P.LATER].invoke()
        pump(u)
        assert not dlg.winfo_exists() and did == [], did
    finally:
        pass
    u, dlg, did = _popup(["full_disk"], lambda: {"full_disk": "not given"})
    try:
        _buttons(dlg)[P.NEVER].invoke()
        pump(u)
        assert not dlg.winfo_exists() and did == [("skip", ["full_disk"])], did
    finally:
        pass


def test_it_closes_by_itself_once_everything_is_allowed():
    now = {"full_disk": "not given"}
    u, dlg, did = _popup(["full_disk"], lambda: dict(now))
    try:
        assert dlg.winfo_exists()
        now["full_disk"] = "given"
        dlg.look_again()
        pump(u)
        assert not dlg.winfo_exists()
    finally:
        pass


if __name__ == "__main__":
    sys.exit(run_tests(globals(), sys.argv[1:], "PERMISSION-POPUP"))
