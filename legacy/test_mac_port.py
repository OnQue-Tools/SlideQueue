"""
test_mac_port.py — the Mac build keeps up with the Windows one.

The app talks to "the player" (player.py on Windows, player_mac.py on a Mac) and loads a set of modules at
start. Every feature added on Windows since the Mac branch (1.5.1) put a new call or a new module there. These
tests fail when a call the app makes has no counterpart in the Mac player, and when a module the app loads
would need a Windows-only library on a Mac. They run anywhere:

    python legacy/test_mac_port.py
"""
from __future__ import annotations

import ast
import glob
import io
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, ROOT]

from testkit import run_tests  # noqa: E402


def _functions(path: str) -> dict:
    tree = ast.parse(io.open(path, encoding="utf-8").read())
    return {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}


def _player_calls() -> dict:
    """name -> the app files that use player.<name> (tests and the players themselves left out)."""
    used: dict = {}
    for path in glob.glob(os.path.join(HERE, "*.py")) + [os.path.join(ROOT, "pdf_viewer.py")]:
        name = os.path.basename(path)
        if name.startswith("test_") or name in ("player.py", "player_mac.py"):
            continue
        src = io.open(path, encoding="utf-8").read()
        for m in re.finditer(r"\bplayer\.([A-Za-z_]\w*)", src):
            used.setdefault(m.group(1), set()).add(name)
    return used


def test_mac_player_has_every_call_the_app_makes():
    win = _functions(os.path.join(HERE, "player.py"))
    mac = _functions(os.path.join(HERE, "player_mac.py"))
    missing = {n: sorted(files) for n, files in _player_calls().items() if n in win and n not in mac}
    assert not missing, f"player_mac.py lacks: {missing}"


def test_shared_player_calls_take_the_same_arguments():
    win = _functions(os.path.join(HERE, "player.py"))
    mac = _functions(os.path.join(HERE, "player_mac.py"))
    differ = {}
    for name in _player_calls():
        if name in win and name in mac:
            w = [a.arg for a in win[name].args.args + win[name].args.kwonlyargs]
            m = [a.arg for a in mac[name].args.args + mac[name].args.kwonlyargs]
            if [a for a in w if a not in m]:                  # the Mac may take more, never less
                differ[name] = (w, m)
    assert not differ, f"arguments the Mac player does not take: {differ}"


# Runs in a child: the system says "darwin", the Windows-only libraries cannot be imported, ctypes has no
# windll, and the Mac-only libraries (not installed on a PC) are stand-ins. Then the app's modules are loaded.
_LOAD = r'''
import importlib, sys, types, ctypes
from unittest import mock
sys.path[:0] = [{here!r}, {root!r}]
real_platform = sys.platform
if real_platform != "darwin":
    import customtkinter, tkinterdnd2, fitz, PIL.Image, PIL.ImageTk, selenium   # noqa: F401  (as on this system)
    import urllib.request, http.server, webbrowser, subprocess, socket      # noqa: F401, E401
    for name in ("winreg", "pythoncom", "pywintypes", "win32com", "win32com.client", "win32gui", "win32api",
                 "win32con", "win32process", "keyboard", "dxcam", "msvcrt", "comtypes", "pystray", "cyndilib"):
        sys.modules[name] = None                     # "import x" raises ImportError, as on a Mac
    for name in ("Quartz", "AppKit", "Foundation", "objc", "fcntl", "_scproxy"):
        sys.modules.setdefault(name, mock.MagicMock(name=name))
    if hasattr(ctypes, "windll"):
        del ctypes.windll
    sys.platform = "darwin"
failed = []
for name in {modules!r}:
    try:
        importlib.import_module(name)
    except Exception as exc:                          # noqa: BLE001
        failed.append(f"{{name}}: {{type(exc).__name__}}: {{exc}}")
print("LOAD-RESULT " + (" | ".join(failed) if failed else "ok"))
'''

APP_MODULES = ["playlist", "file_types", "watch_folder", "sq_core", "machine_id", "fleet", "remote_server",
               "web_remote", "room_control", "room_files", "day_folders", "drives", "single_instance", "startup",
               "ndi_output", "hotkey", "clicker", "holding", "deck_views", "display", "i18n", "icons", "theme",
               "scaling_guard", "web_decks", "tray", "player_mac", "google_signin", "pdf_viewer", "monitors",
               "paths", "ui", "main"]


def test_the_apps_modules_load_without_windows_libraries():
    code = _LOAD.format(here=HERE, root=ROOT, modules=APP_MODULES)
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, encoding="utf-8",
                         errors="replace", timeout=180, env=env, cwd=HERE)
    line = next((l for l in out.stdout.splitlines() if l.startswith("LOAD-RESULT ")), None)
    assert line is not None, f"the child did not finish: {out.stderr[-600:]}"
    assert line == "LOAD-RESULT ok", line


# ── what the Mac player answers for the calls added since 1.5.1 ──────────────────────────────────────

def _fresh_player():
    import importlib
    import player_mac
    importlib.reload(player_mac)
    events = []
    player_mac.set_event_callback(
        lambda ev: events.append((ev["type"], {k: v for k, v in ev.items() if k != "type"})))
    return player_mac, events


def test_output_rect_is_the_output_screen():
    p, _events = _fresh_player()
    p._out = (-1920, 0, 1920, 1080)
    assert p.output_rect() == (-1920, 0, 1920, 1080)


def test_pdf_fade_is_kept_for_the_next_pdf_and_given_to_the_one_on_air():
    p, _events = _fresh_player()

    class Viewer:
        closed = False
        fade = None

        def set_fade(self, seconds):
            self.fade = seconds
    p._pdf_viewer = v = Viewer()
    p.set_pdf_fade(0.5)
    assert p._pdf_fade == 0.5 and v.fade == 0.5
    p.set_pdf_fade("nonsense")
    assert p._pdf_fade == 0.0 and v.fade == 0.0


def test_notes_are_open_only_for_a_pdf_with_its_presenter_screen():
    p, _events = _fresh_player()
    assert p.notes_open() is False

    class Viewer:
        def has_presenter_screen(self):
            return True
    p._current_type, p._pdf_viewer = "pdf", Viewer()
    assert p.notes_open() is True
    p._current_type = "pptx"
    assert p.notes_open() is False


def test_save_view_of_a_pdf_reads_its_presenter_screen():
    p, events = _fresh_player()

    class Viewer:
        def presenter_view_state(self):
            return {"split": 0.4, "notes": 0.5, "text": 2}
    p._current_type, p._pdf_viewer = "pdf", Viewer()
    p.save_view("1 Opening.pdf")
    saved = [d for k, d in events if k == "view_saved"]
    assert saved == [{"name": "1 Opening.pdf", "text": None, "error": "",
                      "pdf": {"split": 0.4, "notes": 0.5, "text": 2}}], saved


def test_save_view_with_nothing_on_the_screen_answers_with_a_reason():
    # 1.16.0: every kind of deck with a presenter view has Save view on a Mac (test_player_mac.py); a press
    # that finds no deck there still gets an answer, never silence
    import time
    p, events = _fresh_player()
    for kind in ("pptx", "key", "url"):
        del events[:]
        p._current_type = kind
        p.save_view("talk")
        end = time.monotonic() + 5
        while time.monotonic() < end and not events:
            time.sleep(0.01)
        saved = [d for k, d in events if k == "view_saved"]
        assert len(saved) == 1 and saved[0]["name"] == "talk" and saved[0]["error"], (kind, saved)
    p.shutdown()


def test_the_windows_only_calls_answer_quietly():
    p, _events = _fresh_player()
    p.set_view_sink(lambda *a: None)
    assert p.panes_wanted() == ""
    assert p.deck_handles_key("next") is False
    assert p.web_deck_in_front() is False
    assert p.google_signed_in() is False
    assert p.begin_sign_in() is None             # 1.16.0: signing in works on a Mac (test_mac_signin.py)
    assert p.queue_holds(3) is None              # 1.16.0: Windows starts PowerPoint ahead (test_pptx_warm.py)
    p.end_sign_in()


def test_a_file_opens_with_the_systems_own_program():
    import ui
    calls = []
    ui._open_file("/x/LICENSE.txt", platform="darwin", popen=lambda cmd: calls.append(("popen", cmd)),
                  startfile=lambda p: calls.append(("startfile", p)))
    ui._open_file("C:\\x\\LICENSE.txt", platform="win32", popen=lambda cmd: calls.append(("popen", cmd)),
                  startfile=lambda p: calls.append(("startfile", p)))
    assert calls == [("popen", ["open", "/x/LICENSE.txt"]), ("startfile", "C:\\x\\LICENSE.txt")], calls


def test_the_chrome_profile_on_a_mac_is_the_one_the_mac_player_uses():
    import google_signin
    mac = google_signin.default_profile(platform="darwin", app_data=lambda: "/Users/x/Library/Application Support/SlideQueue")
    assert mac == os.path.join("/Users/x/Library/Application Support/SlideQueue", "ChromeProfile"), mac


if __name__ == "__main__":
    sys.exit(run_tests(globals(), sys.argv[1:], "MAC-PORT"))
