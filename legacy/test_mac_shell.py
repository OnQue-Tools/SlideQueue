"""
test_mac_shell.py — SlideQueue's own shell on macOS: its folder, one copy per Mac, start at login, the
screens, the global hotkey, the PDF window. Platform-neutral parts run anywhere; @mac_only ones on the Mac:

    python legacy/test_mac_shell.py                       (Windows: the neutral tests)
    ./mac_dev.sh test test_mac_shell.py                    (Mac over SSH: no window server)
    ./mac_dev.sh gui '$PY legacy/test_mac_shell.py'        (Mac GUI session: everything)
"""
from __future__ import annotations

import os
import sys
import tempfile
import threading
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

import paths  # noqa: E402
import single_instance  # noqa: E402
import startup  # noqa: E402
from testkit import mac_gui_only, mac_only, run_tests  # noqa: E402


# ── the app folder ────────────────────────────────────────────────────────────

def test_app_data_dir():
    assert paths.app_data_dir("darwin", {}, "/Users/m") == "/Users/m/Library/Application Support/SlideQueue"
    assert paths.app_data_dir("win32", {"APPDATA": r"C:\U\AppData\Roaming"}, "C:/U") == \
        os.path.join(r"C:\U\AppData\Roaming", "SlideQueue")
    assert paths.app_data_dir("win32", {}, "C:/U") == os.path.join("C:/U", "SlideQueue")


# ── start at login ────────────────────────────────────────────────────────────

def test_launch_agent_plist():
    assert startup.launch_agent(["/Applications/SlideQueue.app/Contents/MacOS/SlideQueue"]) == {
        "Label": "io.onque.slidequeue",
        "ProgramArguments": ["/Applications/SlideQueue.app/Contents/MacOS/SlideQueue", "--agent"],
        "RunAtLoad": True,
        "ProcessType": "Interactive",
    }


@mac_only
def test_login_item_on_and_off():
    real_home = os.environ.get("HOME")
    with tempfile.TemporaryDirectory() as home:
        os.environ["HOME"] = home
        try:
            plist = os.path.join(home, "Library", "LaunchAgents", "io.onque.slidequeue.plist")
            assert not startup.is_enabled()
            assert startup.enable() and startup.is_enabled() and os.path.isfile(plist)
            import plistlib
            with open(plist, "rb") as f:
                data = plistlib.load(f)
            assert data["ProgramArguments"][-1] == "--agent" and data["RunAtLoad"] is True, data
            assert startup.disable() and not startup.is_enabled() and not os.path.exists(plist)
            assert startup.disable()                               # already off: still fine
        finally:
            os.environ["HOME"] = real_home


# ── one copy per Mac ──────────────────────────────────────────────────────────

@mac_only
def test_second_copy_is_refused_and_shows_the_first():
    name = "OnQue.SQTest." + uuid.uuid4().hex[:8]
    shown = threading.Event()
    first = single_instance.acquire(name)
    assert first is not None
    first.listen(shown.set)
    try:
        assert single_instance.acquire(name) is None
        assert single_instance.request_show(name) and shown.wait(2.0)
    finally:
        first.close()
    again = single_instance.acquire(name)
    assert again is not None
    again.close()
    os.remove(os.path.join(paths.app_data_dir(), f"{name}.lock"))      # test litter only


@mac_only
def test_request_show_without_a_running_copy_is_false():
    assert single_instance.request_show("OnQue.SQTest.none." + uuid.uuid4().hex[:8]) is False


# ── screens ───────────────────────────────────────────────────────────────────

def test_mac_frames_to_monitors():
    from monitors import monitors_from_mac_frames
    mons = monitors_from_mac_frames([(0, 0, 1512, 982, 1, "Built-in Retina Display"),
                                     (-800, 382, 800, 600, 2, "GT-191")], 982)
    assert [(m.index, m.x, m.y, m.width, m.height, m.screen_id, m.device_num, m.is_primary) for m in mons] == [
        (1, -800, 0, 800, 600, 2, 2, False), (2, 0, 0, 1512, 982, 1, 1, True)]
    assert mons[0].label == "Monitor 1  800×600  GT-191"
    assert mons[1].label == "Monitor 2 (primary)  1512×982  Built-in Retina Display"
    assert mons[0].name == "GT-191"


def test_mac_screen_above_main_has_negative_top():
    from monitors import monitors_from_mac_frames
    mons = monitors_from_mac_frames([(0, 0, 1512, 982, 1, "A"), (0, 982, 1920, 1080, 3, "B")], 982)
    assert [(m.screen_id, m.x, m.y) for m in mons] == [(3, 0, -1080), (1, 0, 0)]


def test_windows_monitor_info_keeps_its_old_fields():
    from monitors import MonitorInfo
    m = MonitorInfo(index=1, label="Monitor 1 (primary)  1920×1080", is_primary=True, width=1920, height=1080)
    assert (m.x, m.y, m.device_num, m.screen_id, m.name) == (0, 0, 1, 0, "")


@mac_only
def test_list_monitors_on_this_mac():
    from monitors import list_monitors
    mons = list_monitors()
    assert mons and all(m.screen_id > 0 for m in mons), mons
    assert sum(m.is_primary for m in mons) == 1, mons
    assert [m.index for m in mons] == list(range(1, len(mons) + 1))


# ── the global hotkey (Ctrl+Shift+N = next) ───────────────────────────────────

CTRL, SHIFT, OPT, CMD = 0x40000, 0x20000, 0x80000, 0x100000
KEY_N, KEY_B = 45, 11


def test_hotkey_match():
    from hotkey import is_hotkey
    assert is_hotkey(KEY_N, CTRL | SHIFT)
    assert is_hotkey(KEY_N, CTRL | SHIFT | 0x100)              # a device-dependent bit doesn't matter
    assert not is_hotkey(KEY_N, CTRL | SHIFT | CMD)
    assert not is_hotkey(KEY_N, CTRL | SHIFT | OPT)
    assert not is_hotkey(KEY_B, CTRL | SHIFT)
    assert not is_hotkey(KEY_N, CTRL)
    assert not is_hotkey(KEY_N, SHIFT)


@mac_gui_only
def test_hotkey_registers_without_the_keyboard_module():
    import hotkey
    hotkey.register(lambda: None)
    hotkey.unregister()
    assert "keyboard" not in sys.modules


# ── PDF slides above the menu bar ─────────────────────────────────────────────

def test_raise_above_menu_bar_is_a_no_op_off_macos():
    import mac_window
    if sys.platform != "darwin":
        assert mac_window.raise_above_menu_bar("SlideQueue — PDF Viewer") is False


def test_the_background_is_lifted_just_above_the_menu_bar_and_stays_in_its_own_space():
    # The PDF slides go to the screen-saver level and into every Space; the background between talks only
    # just above the menu bar (24) and nowhere else: a deck still opens above it, and it never sits on top
    # of another program's full screen (Chrome's, for a Google deck).
    import mac_window

    class Win:
        def __init__(self, title):
            self._title, self.level, self.behavior = title, 0, None
        def title(self):
            return self._title
        def setLevel_(self, level):
            self.level = level
        def setCollectionBehavior_(self, behavior):
            self.behavior = behavior

    pdf, back, other = Win("SlideQueue — PDF  [1 / 2]"), Win("SlideQueue — Background"), Win("SlideQueue")
    wins = [other, pdf, back]
    assert mac_window.raise_window(wins, "SlideQueue — Background", mac_window.ABOVE_MENU_BAR, False) is True
    assert (back.level, back.behavior) == (25, None), (back.level, back.behavior)
    assert mac_window.raise_window(wins, "SlideQueue — PDF") is True
    assert pdf.level == 1000 and pdf.behavior == (1 << 0) | (1 << 8), (pdf.level, pdf.behavior)
    assert (other.level, other.behavior) == (0, None)
    assert mac_window.raise_window(wins, "SlideQueue — Nothing") is False


@mac_gui_only
def test_background_window_sits_above_the_menu_bar():
    import tkinter as tk

    import Quartz
    from AppKit import NSApplication
    from PIL import Image

    import holding
    from monitors import list_monitors
    mons = list_monitors()
    out = ([m for m in mons if not m.is_primary] or mons)[0]
    folder = tempfile.mkdtemp(prefix="sq-hold-")
    picture = os.path.join(folder, "back.png")
    Image.new("RGB", (160, 90), (20, 40, 200)).save(picture)
    store = holding.HoldingStore(folder)
    with open(picture, "rb") as f:
        store.put(f.read(), "back.png")
    root = tk.Tk()
    root.withdraw()

    def level():
        root.update()
        return [w.level() for w in NSApplication.sharedApplication().windows()
                if str(w.title()) == holding.TITLE and w.isVisible()]
    try:
        screen = holding.HoldingScreen(root, lambda: (out.x, out.y, out.width, out.height), store)
        menu_bar = Quartz.CGWindowLevelForKey(Quartz.kCGMainMenuWindowLevelKey)
        screen.update("IDLE")
        assert level() == [menu_bar + 1], (level(), menu_bar)
        screen.update("LIVE")
        assert level() == []
        screen.update("IDLE")                              # back after a deck: still above the bar
        assert level() == [menu_bar + 1], (level(), menu_bar)
    finally:
        root.destroy()
        import shutil
        shutil.rmtree(folder, ignore_errors=True)


@mac_gui_only
def test_pdf_window_sits_above_the_menu_bar():
    import tkinter as tk

    import fitz
    from AppKit import NSApplication
    from monitors import list_monitors
    from pdf_viewer import PDFViewer
    mons = list_monitors()
    out = ([m for m in mons if not m.is_primary] or mons)[0]
    folder = tempfile.mkdtemp(prefix="sq-pdf-")
    pdf = os.path.join(folder, "two pages.pdf")
    doc = fitz.open()
    doc.new_page()
    doc.new_page()
    doc.save(pdf)
    root = tk.Tk()
    try:
        v = PDFViewer(root, pdf, screen_x=out.x, screen_y=out.y, screen_w=out.width, screen_h=out.height,
                      presenter_view=False)
        v.open()
        root.update()
        wins = [(str(w.title()), w.level()) for w in NSApplication.sharedApplication().windows()]
        levels = [lv for t, lv in wins if t.startswith("SlideQueue — PDF")]     # "… PDF  [1 / 2]" once shown
        assert levels == [1000], wins
        v.close()
    finally:
        root.destroy()
        os.remove(pdf)
        os.rmdir(folder)


if __name__ == "__main__":
    sys.exit(run_tests(globals(), sys.argv[1:], "MAC-SHELL"))
