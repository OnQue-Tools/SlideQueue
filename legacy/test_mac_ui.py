"""
test_mac_ui.py — the window and Settings on each system: on a Mac the "Play PowerPoint files with" choice, NDI
with what a Mac needs for it, the Permissions page, Mac wording, the Mac font; on Windows nothing changes. Builds the real window (needs a display: on the Mac run it
in the GUI session):

    python legacy/test_mac_ui.py
    ./mac_dev.sh gui '$PY legacy/test_mac_ui.py'
"""
from __future__ import annotations

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

import ui  # noqa: E402
from playlist import Playlist  # noqa: E402
from testkit import mac_only, run_tests  # noqa: E402

MAC = sys.platform == "darwin"


class Controller:
    """Stand-in for main.App, as in test_layout.py."""

    def __init__(self, config=None):
        self.config = dict(config or {})

    def _on_config_changed(self, changes: dict) -> None:
        self.config.update(changes)

    def get_config(self) -> dict:
        return self.config

    def __getattr__(self, name):
        d = {"get_ticked": [], "get_together": False, "get_run_at_login": False, "tray_available": False,
             "get_watch_folder": "", "watch_enabled": False,
             "get_remote_config": {"enabled": False, "host": "127.0.0.1", "port": 18760, "token": ""},
             "remote_url": "", "remote_running": False,
             "get_machines_config": {"id": "me", "name": "This PC", "find": True, "token": "", "added": [],
                                     "ticked": []},
             "identity": {"mid": "me", "id": "me", "name": "This PC"},
             "get_osc_config": {"enabled": False, "host": "127.0.0.1", "port": 18000}, "osc_running": False,
             "get_ndi_config": {"enabled": False, "audience": "", "presenter": ""}, "ndi_available": (False, ""),
             "list_ndi_monitors": [], "ndi_status": {}, "ndi_running": False,
             "get_room_control": {"enabled": False, "token": ""}, "machines_snapshot": {"machines": []}}
        return (lambda *a, **k: d[name]) if name in d else (lambda *a, **k: None)


def pump(u, n: int = 6) -> None:
    for _ in range(n):
        u._root.update_idletasks()
        u._root.update()


def texts(widget) -> list:
    """Every text shown in *widget* and below it."""
    found = []
    for child in widget.winfo_children():
        try:
            t = child.cget("text")
            if t:
                found.append(str(t))
        except Exception:                                          # noqa: BLE001
            pass
        found.extend(texts(child))
    return found


def count(widget, kind, wanted) -> int:
    """How many widgets of *kind* below *widget* show a text that *wanted* accepts. (texts() has a button's
    or a label's text twice: its own and its inner label's.)"""
    n = 0
    for child in widget.winfo_children():
        if isinstance(child, kind):
            try:
                n += 1 if wanted(str(child.cget("text"))) else 0
            except Exception:                                      # noqa: BLE001
                pass
        n += count(child, kind, wanted)
    return n


def build(config=None):
    c = Controller(config)
    u = ui.PlaylistUI(playlist=Playlist(), controller=c)
    pump(u)
    return u, c


def test_settings_sections_follow_the_system():
    u, _ = build()
    try:
        u._open_settings()
        pump(u)
        shown = texts(u._settings_dlg)
        if MAC:
            assert "PLAYBACK ON THIS MAC" in shown and "NDI output" in shown, shown   # NDI on a Mac: 1.16.0
            assert "CLICKER" in shown, shown        # 1.16.0: the clicker works in other programs on a Mac too
            assert "Start SlideQueue at Mac login (window hidden)" in shown, shown
        else:
            assert "NDI output" in shown and "PLAYBACK ON THIS MAC" not in shown, shown
            assert "CLICKER" in shown, shown
            assert "Start SlideQueue at Windows login (minimised to tray)" in shown, shown
    finally:
        u._root.destroy()


def test_ndi_page_says_what_this_system_needs():
    u, _ = build()
    try:
        u._open_settings()
        pump(u)
        shown = texts(u._settings_dlg)
        assert "ndi" in u._settings_dlg.settings["pages"] and "ndi_enabled" in u._settings_dlg.settings["vars"]
        permission = count(u._settings_dlg, ui.ctk.CTkLabel, lambda s: s.startswith("Screen Recording:"))
        if MAC:
            import ndi_mac
            assert [s for s in shown if "this Mac’s name" in s] and not [s for s in shown if "this PC’s name" in s]
            assert permission == 1, permission                 # allowed or not: said before NDI is switched on
            assert ndi_mac.MONTHLY_NOTE in shown, shown
        else:
            assert [s for s in shown if "this PC’s name" in s] and not [s for s in shown if "this Mac’s name" in s]
            assert not permission and not [s for s in shown if "once a month" in s], shown
    finally:
        u._root.destroy()


def test_permissions_page_is_on_a_mac_only():
    import mac_permissions
    u, _ = build()
    try:
        u._open_settings()
        pump(u)
        shown = texts(u._settings_dlg)
        pages = u._settings_dlg.settings["pages"]
        if not MAC:
            assert "permissions" not in pages and "Permissions" not in shown, shown
            assert "Open in System Settings" not in shown
            return
        assert "permissions" in pages and "Permissions" in shown, shown
        assert mac_permissions.INTRO in shown
        states = set(mac_permissions.STATE_TEXT.values())
        for p in mac_permissions.PERMISSIONS:
            assert p["name"] in shown, p["name"]
            assert p["access"] in shown, p["key"]
            assert "SlideQueue uses it for: " + p["uses"] in shown, p["key"]
            assert "Without it: " + p["without"] in shown, p["key"]
        page = pages["permissions"]
        assert count(page, ui.ctk.CTkLabel, lambda s: s in states) == len(mac_permissions.PERMISSIONS)
        assert count(page, ui._Button, lambda s: s == "Open in System Settings") == len(mac_permissions.PERMISSIONS)
    finally:
        u._root.destroy()


def test_no_note_that_powerpoint_always_uses_presenter_view():
    # 1.16.0: with presenter view off PowerPoint plays without it on a Mac too (a show in a window, full screen).
    u, _ = build()
    try:
        assert not [s for s in texts(u._root) if "always uses presenter view" in s], texts(u._root)
    finally:
        u._root.destroy()


@mac_only
def test_choosing_keynote_saves_and_tells_the_player():
    import player_mac
    u, c = build({"mac_pptx_app": "powerpoint"})
    try:
        u._open_settings()
        pump(u)
        assert u._pptx_app_var.get() == "PowerPoint"
        u._choose_pptx_app("Keynote")
        assert c.config["mac_pptx_app"] == "keynote" and player_mac._pptx_app == "keynote"
        u._choose_pptx_app("PowerPoint")
        assert c.config["mac_pptx_app"] == "powerpoint" and player_mac._pptx_app == "powerpoint"
    finally:
        u._root.destroy()


@mac_only
def test_the_screen_pickers_and_refresh_are_not_cut():
    # A Mac's screens carry their names ("Monitor 1 (primary)  1512×982  Built-in Retina Display"), and the row
    # under them an extra note: beside its label a picker cut the name, and the note squeezed "Refresh
    # screens" down to its icon (build Mac, 2026-12-26, the window as it opens).
    import tkinter.font as tkfont

    def below(widget):
        for child in widget.winfo_children():
            yield child
            yield from below(child)

    u, _ = build()
    try:
        pump(u, 12)
        for menu, var in ((u._monitor_menu, u._monitor_var),
                          (u._presenter_monitor_menu, u._presenter_monitor_var)):
            need = tkfont.Font(font=menu._text_label.cget("font")).measure(var.get())
            have = menu._text_label.winfo_width()
            assert have >= need, f"{var.get()!r} needs {need} px, its picker shows {have}"
        section = u._monitor_menu.master.master
        for w in below(section):
            if isinstance(w, ui._Button):
                assert w.winfo_width() >= w.winfo_reqwidth(), \
                    f"{w.cget('text')!r} is {w.winfo_width()} px wide, needs {w.winfo_reqwidth()}"
    finally:
        u._root.destroy()


@mac_only
def test_mac_font():
    assert ui.FONT == "Helvetica Neue"


def test_config_file_is_in_the_app_folder():
    import main
    import paths
    assert main._CONFIG_FILE == os.path.join(paths.app_data_dir(), "config.json")


if __name__ == "__main__":
    sys.exit(run_tests(globals(), sys.argv[1:], "MAC-UI"))
