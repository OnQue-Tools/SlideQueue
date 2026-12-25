"""
test_resize_hold.py — while the window is being resized its contents hold still; they follow once the
resizing pauses (1.10.4).

    python legacy/test_resize_hold.py        (opens the real window: run it on a hidden desktop)

Measured on 1.10.2 with 30 decks in the queue: every 20 px of a resize laid out and redrew about a thousand
widgets, 0.8 s a step, so dragging the window's edge showed one frame a second. Now the body of the window
(the panels and the queue) keeps its size while the edge moves and is not repainted meanwhile: 0.1 s a step.
When the edge has been still for RESIZE_PAUSE_MS the body takes the window's size, once.

  H1  While the size keeps changing, the body and the rows of the queue keep the size they had.
  H2  Meanwhile Windows is told not to repaint the body (Windows only).
  H3  When the pause has passed the body has the room the window gives it, the rows are fitted to it, the
      layout is the one for that width (one column when narrow), and the body is repainted again.
  H4  The pause is on the clock: with nothing else done, the body follows by itself.
  H5  Only a resize by hand waits (a mouse button is down). A size that changes by itself, as when the
      window is first drawn, maximised or snapped to a side, is followed at once.
  H6  Dragging the divider between the panels and the queue moves a line; the panes follow on release.
"""
from __future__ import annotations

import ctypes
import os
import sys
import time

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except AttributeError:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))

import ui  # noqa: E402
from playlist import Playlist  # noqa: E402
from test_day_picker import D1, DayController, state  # noqa: E402
from test_layout import close  # noqa: E402
from test_queue_redraw import deck, make  # noqa: E402

FAILS: list = []
WS_VISIBLE = 0x10000000


def check(cond: bool, msg: str) -> None:
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


def turn(u, n: int = 8) -> None:
    """Let Tk work, without ending the pause (test_layout.pump ends it)."""
    for _ in range(n):
        u._root.update_idletasks()
        u._root.update()


def body_size(u) -> tuple:
    return (u._body.winfo_width(), u._body.winfo_height())


def painted(u) -> bool:
    """Does Windows repaint the body? (WM_SETREDRAW off takes the window's visible bit away.)"""
    return bool(ctypes.windll.user32.GetWindowLongW(ctypes.c_void_p(u._body.winfo_id()), -16) & WS_VISIBLE)


def main() -> int:
    u, pl, core, built = make(12)                       # 1500 x 900, two columns
    check(hasattr(u, "_follow_window") and hasattr(u, "RESIZE_PAUSE_MS"),
          "(the window has a pause after which its body follows)")
    if FAILS:
        close(u)
        print(f"\n{len(FAILS)} FAILED")
        return 1

    # H1, H2
    u._resizing_by_hand = lambda: True                  # as if the window's edge were held with the mouse
    u.RESIZE_PAUSE_MS = 600_000                         # the pause never passes by itself in this part
    before, row_w = body_size(u), u._row_widgets[0].winfo_width()
    room = (u._body_slot.winfo_width(), u._body_slot.winfo_height())
    check(before == room and before[0] > 1000, f"before: the body fills its room ({before} in {room})")
    for w in range(1480, 1180, -30):
        u._root.geometry(f"{w}x820+0+0")
        turn(u)
    now = u._root.winfo_width()
    check(now < 1300, f"(the window was resized: {now} px wide)")
    check(body_size(u) == before, f"H1 while resizing the body keeps its size ({body_size(u)}, was {before})")
    check(u._row_widgets[0].winfo_width() == row_w,
          f"H1 the rows keep their width ({u._row_widgets[0].winfo_width()}, was {row_w})")
    check(str(u._body.cget("orient")) == "horizontal", "H1 the layout does not flip while resizing")
    if sys.platform == "win32":
        check(not painted(u), "H2 Windows does not repaint the body while resizing")

    # H3
    u._follow_window()
    turn(u)
    room = (u._body_slot.winfo_width(), u._body_slot.winfo_height())
    check(body_size(u) == room and room[0] < before[0],
          f"H3 after the pause the body has the room the window gives it ({body_size(u)} in {room})")
    check(str(u._body.cget("orient")) == "vertical", "H3 the narrow window has one column")
    inner_w = u._row_parts[0]["inner"].winfo_width()
    check(0 < inner_w <= room[0], f"H3 the rows are fitted to the new width ({inner_w} of {room[0]})")
    if sys.platform == "win32":
        check(painted(u), "H3 the body is repainted again")
    check(u._follow_job is None, "H3 nothing is left waiting")

    # H4
    u.RESIZE_PAUSE_MS = 60
    u._root.geometry("1500x900+0+0")
    turn(u, 2)
    check(body_size(u) != (u._body_slot.winfo_width(), u._body_slot.winfo_height()),
          "(H4: the body has not followed yet)")
    deadline = time.time() + 5
    while time.time() < deadline and body_size(u) != (u._body_slot.winfo_width(), u._body_slot.winfo_height()):
        turn(u, 1)
        time.sleep(0.01)
    turn(u)
    check(body_size(u) == (u._body_slot.winfo_width(), u._body_slot.winfo_height()),
          f"H4 with the pause passed the body follows by itself ({body_size(u)})")
    check(str(u._body.cget("orient")) == "horizontal", "H4 wide again: two columns")
    if sys.platform == "win32":
        check(painted(u), "H4 the body is repainted again")

    # H6
    check(not int(u._body.cget("opaqueresize")), "H6 dragging the divider moves a line, not the panes")
    close(u)

    # H5: no mouse button down. A window as first drawn, then a size set from outside.
    ui.PlaylistUI._resizing_by_hand = lambda self: False
    pl = Playlist()
    for i in range(3):
        pl.add(deck(i)).source = "folder"
    c = DayController(state(day=D1))
    c.config = {"ui_window": {"zoomed": False, "geometry": "1500x900+0+0"}}
    u = ui.PlaylistUI(pl, c)
    u.RESIZE_PAUSE_MS = 600_000
    u.refresh()
    turn(u, 3)
    room = (u._body_slot.winfo_width(), u._body_slot.winfo_height())
    check(body_size(u) == room and room[0] > 300 and room[1] > 200,
          f"H5 as first drawn the body fills its room, without a wait ({body_size(u)} in {room})")
    u._root.geometry("1200x800+0+0")
    turn(u, 3)
    room = (u._body_slot.winfo_width(), u._body_slot.winfo_height())
    check(body_size(u) == room and u._follow_job is None,
          f"H5 a size set without the mouse is followed at once ({body_size(u)} in {room})")
    check(not sys.platform == "win32" or painted(u), "H5 ...and the body was never left unpainted")
    close(u)

    print("\nall passed" if not FAILS else f"\n{len(FAILS)} FAILED")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
