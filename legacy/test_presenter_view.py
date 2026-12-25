"""
test_presenter_view.py — the presenter view stays on the Presenter screen; only the slideshow goes
to the Output screen.

    python legacy/test_presenter_view.py

Reported (2026-11-17): "when i do it from the powerpoint it works fine but when i use slidequeue it
moves the presenter view to the same display of the slides view even when its not set as so ...
it opens fine and changes after a second". PowerPoint places both windows right; a second later
_arrange_pptx_windows sent EVERY window of class screenClass to the output. A PowerPoint whose
presenter view is a screenClass window (not PodiumParent) had it moved onto the slides display.

No real window is touched: win32gui / win32con / win32process are fakes holding pretend windows,
and every move is recorded instead of made.

  1. presenter view that is a second screenClass window: it goes to the Presenter screen, and only
     the slideshow PowerPoint names (SlideShowWindow.HWND) goes to the Output screen
  2. classic PodiumParent presenter view: the same
  3. another program's screenClass window is never moved
  4. PowerPoint gives no slideshow handle and two screenClass windows are up: neither is moved to
     the Output screen (PowerPoint's own placement stands); a PodiumParent still goes to Presenter
  5. no handle, one screenClass + a PodiumParent: the old behaviour (output / presenter)
  6. _open_pptx hands _arrange_pptx_windows the handle ss.Run() returns
"""
from __future__ import annotations

import os
import sys
import time
import types

HERE = os.path.dirname(os.path.abspath(__file__))
# SQ_PLAYER_DIR: run the same checks against another copy of player.py (e.g. the 1.3.0 backup).
sys.path[:0] = [os.environ.get("SQ_PLAYER_DIR", HERE), os.path.dirname(HERE)]

OUTPUT = (3840, 0, 1920, 1080)      # the Output screen (slides)
PRESENTER = (0, 0, 2560, 1600)      # the Presenter screen (the primary)
PPT_PID, OTHER_PID = 100, 999

results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok)))
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}{('  ' + detail) if detail else ''}", flush=True)


class Desk:
    """Pretend windows + a record of every move."""

    def __init__(self, windows):
        self.windows = {w["hwnd"]: dict(w) for w in windows}
        self.moves = []          # (hwnd, x, y, w, h)
        self.minimized = []

    # win32gui
    def EnumWindows(self, cb, extra):
        for h in list(self.windows):
            if cb(h, extra) is False:
                break

    def IsWindowVisible(self, h):
        return True

    def GetClassName(self, h):
        return self.windows[h]["cls"]

    def GetWindowText(self, h):
        return self.windows[h].get("title", "")

    def GetWindowRect(self, h):
        x, y, w, hh = self.windows[h]["rect"]
        return (x, y, x + w, y + hh)

    def SetWindowPos(self, h, _after, x, y, w, hh, _flags):
        self.moves.append((h, x, y, w, hh))
        self.windows[h]["rect"] = (x, y, w, hh)

    def ShowWindow(self, h, cmd):
        if cmd == 6:
            self.minimized.append(h)

    def InvalidateRect(self, *a):
        pass

    def UpdateWindow(self, *a):
        pass

    # win32process
    def GetWindowThreadProcessId(self, h):
        return (1, self.windows[h]["pid"])

    def final_rect(self, h):
        return self.windows[h]["rect"]

    def moved_to(self, h, rect):
        return any(m[0] == h and tuple(m[1:]) == rect for m in self.moves)


def install(desk):
    g = types.ModuleType("win32gui")
    for name in ("EnumWindows", "IsWindowVisible", "GetClassName", "GetWindowText", "GetWindowRect",
                 "SetWindowPos", "ShowWindow", "InvalidateRect", "UpdateWindow"):
        setattr(g, name, getattr(desk, name))
    c = types.ModuleType("win32con")
    c.HWND_TOP, c.SWP_SHOWWINDOW, c.SW_MINIMIZE, c.SW_SHOW = 0, 0x40, 6, 5
    p = types.ModuleType("win32process")
    p.GetWindowThreadProcessId = desk.GetWindowThreadProcessId
    sys.modules.update({"win32gui": g, "win32con": c, "win32process": p})


time.sleep = lambda *_a: None        # the arrange loop's waits, instantly

import player  # noqa: E402

player._force_foreground = lambda h: None      # never focus anything real
player._pptx_monitor_x, player._pptx_monitor_y, player._pptx_monitor_w, player._pptx_monitor_h = OUTPUT
player._notes_monitor_x, player._notes_monitor_y, player._notes_monitor_w, player._notes_monitor_h = PRESENTER

EDIT, SHOW, PRES, FOREIGN = 0x1001, 0x2001, 0x2002, 0x3001


def desk_with(presenter_cls, foreign=True):
    wins = [
        {"hwnd": EDIT, "cls": "PPTFrameClass", "pid": PPT_PID, "rect": (100, 100, 1600, 900)},
        # As PowerPoint opens them — both already on the right screens ("it opens fine").
        {"hwnd": SHOW, "cls": "screenClass", "pid": PPT_PID, "rect": OUTPUT},
        {"hwnd": PRES, "cls": presenter_cls, "pid": PPT_PID, "rect": PRESENTER},
    ]
    if foreign:
        wins.append({"hwnd": FOREIGN, "cls": "screenClass", "pid": OTHER_PID, "rect": (5760, 0, 2880, 1280)})
    return Desk(wins)


def arrange(desk, show_hwnd):
    install(desk)
    try:
        player._arrange_pptx_windows(show_hwnd)
    except TypeError:
        player._arrange_pptx_windows()             # 1.3.0 takes no handle


print("test_presenter_view", flush=True)

# 1
d = desk_with("screenClass")
arrange(d, SHOW)
check("1. a screenClass presenter view stays on the Presenter screen",
      d.final_rect(PRES) == PRESENTER and not d.moved_to(PRES, OUTPUT),
      f"presenter ended at {d.final_rect(PRES)}")
check("   ...and the slideshow PowerPoint names is the one on the Output screen",
      d.final_rect(SHOW) == OUTPUT, f"slideshow at {d.final_rect(SHOW)}")
check("   ...nothing but the slideshow was moved to the Output screen",
      {m[0] for m in d.moves if tuple(m[1:]) == OUTPUT} <= {SHOW},
      f"{[hex(m[0]) for m in d.moves if tuple(m[1:]) == OUTPUT]}")
check("   ...the editor is minimised", EDIT in d.minimized)

# 2
d = desk_with("PodiumParent")
arrange(d, SHOW)
check("2. a PodiumParent presenter view goes to the Presenter screen",
      d.final_rect(PRES) == PRESENTER and d.final_rect(SHOW) == OUTPUT,
      f"presenter {d.final_rect(PRES)}, slideshow {d.final_rect(SHOW)}")

# 3
check("3. another program's screenClass window is never moved",
      not any(m[0] == FOREIGN for m in d.moves), f"{[m for m in d.moves if m[0] == FOREIGN]}")

# 4
d = desk_with("screenClass", foreign=False)
arrange(d, 0)
check("4. no slideshow handle, two screenClass windows: neither is moved to the Output screen",
      not d.moved_to(PRES, OUTPUT) and d.final_rect(PRES) == PRESENTER,
      f"presenter ended at {d.final_rect(PRES)}")
d = Desk([
    {"hwnd": SHOW, "cls": "screenClass", "pid": PPT_PID, "rect": OUTPUT},
    {"hwnd": 0x2003, "cls": "screenClass", "pid": PPT_PID, "rect": PRESENTER},
    {"hwnd": PRES, "cls": "PodiumParent", "pid": PPT_PID, "rect": (3840, 0, 1920, 1080)},
])
arrange(d, 0)
check("   ...while a PodiumParent still goes to the Presenter screen",
      d.final_rect(PRES) == PRESENTER, f"{d.final_rect(PRES)}")

# 5
d = Desk([
    {"hwnd": SHOW, "cls": "screenClass", "pid": PPT_PID, "rect": (0, 0, 2560, 1600)},
    {"hwnd": PRES, "cls": "PodiumParent", "pid": PPT_PID, "rect": (3840, 0, 1920, 1080)},
])
arrange(d, 0)
check("5. no handle, one screenClass + a PodiumParent: slideshow to Output, presenter to Presenter",
      d.final_rect(SHOW) == OUTPUT and d.final_rect(PRES) == PRESENTER,
      f"slideshow {d.final_rect(SHOW)}, presenter {d.final_rect(PRES)}")

# 6
seen = []


class _SSW:
    HWND = SHOW


class _SS:
    ShowType = ShowPresenterView = DisplayMonitor = 0

    def Run(self):
        return _SSW()


class _Pres:
    SlideShowSettings = _SS()
    SlideShowWindow = types.SimpleNamespace(View=types.SimpleNamespace(CurrentShowPosition=1))
    Slides = types.SimpleNamespace(Count=3)


class _App:
    Visible = False
    Presentations = types.SimpleNamespace(Open=lambda *a: _Pres())


real_arrange = player._arrange_pptx_windows
player._arrange_pptx_windows = lambda *a: seen.append(a)
player._get_pptx_app = lambda: _App()
player._do_close_pptx = lambda: None
player._set_pptx_presenter_view_registry = lambda _on: None
player._pptx_presenter_view = True
player._open_pptx(os.path.join(HERE, "deck.pptx"))
player._arrange_pptx_windows = real_arrange
check("6. _open_pptx hands the arrange step the slideshow handle ss.Run() returns",
      seen == [(SHOW,)], f"called with {seen}")

print()
ok = all(v for _, v in results)
print(f"PRESENTER-VIEW {'PASS' if ok else 'FAIL'}: {sum(v for _, v in results)}/{len(results)}", flush=True)
sys.exit(0 if ok else 1)
