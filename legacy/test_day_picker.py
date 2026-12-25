"""
test_day_picker.py — the day picker at the top of the window, and the day badge on a deck (1.10.0).

    python legacy/test_day_picker.py        (opens the real window: run it on a hidden desktop)

  1. No show named: no day bar; the window is as it was.
  2. A show with day folders: the bar shows under the header with the days by date, the day on screen picked,
     and "Unsorted" only while there are loose decks (or Unsorted is the day on screen).
  3. Picking a day asks the controller for that day and nothing else.
  4. A deck in the queue from another day (the one on air) carries a badge with its day; decks of the day on
     screen carry none.
  5. In Hebrew the day names are Hebrew.
"""
from __future__ import annotations

import os
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except AttributeError:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))

import i18n  # noqa: E402
import ui  # noqa: E402
from playlist import DeckState, Playlist  # noqa: E402
from test_layout import Controller, close, pump  # noqa: E402

FAILS: list = []
D1, D2, D3 = "2026-12-21", "2026-12-22", "2026-12-23"
ROOT = "C:/decks"
SHOW = "Kenes 2026-12-21"


def check(cond: bool, msg: str) -> None:
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


class DayController(Controller):
    def __init__(self, days=None):
        super().__init__({"ui_window": {"zoomed": False, "geometry": "1145x900+0+0"}})
        self.days = days
        self.picked = []

    def get_days(self):
        return self.days

    def pick_day(self, day):
        self.picked.append(day)
        self.days = {**self.days, "day": day}
        return {"ok": True, "day": day}

    def day_of(self, path):
        parts = path.replace("\\", "/").split("/")
        if len(parts) >= 2 and "/".join(parts[:-1]) == ROOT:
            return ""
        return parts[-2] if len(parts) >= 3 and parts[-3] == SHOW else None


def state(day=D1, loose=0, days=(D1, D2, D3)):
    return {"show": SHOW, "day": day, "list": list(days), "loose": loose,
            "dirs": {"": ROOT, **{d: f"{ROOT}/{SHOW}/{d}" for d in days}}}


def make(days, decks=()):
    pl = Playlist()
    for path in decks:
        pl.add(path)
    c = DayController(days)
    u = ui.PlaylistUI(pl, c)
    chips = []
    real = u._chip

    def chip(parent, text, *a, **k):
        chips.append(text)
        return real(parent, text, *a, **k)
    u._chip = chip
    u.refresh()
    pump(u, 6)
    return u, c, pl, chips


def row_texts(u) -> list:
    """Every text the queue's rows show now (1.10.1: a row that did not change is not built again, so the
    chips are read off the screen, not counted as they are made)."""
    out = []

    def walk(w):
        for child in w.winfo_children():
            try:
                if child.winfo_class() == "Label" and child.winfo_manager():
                    out.append(str(child.cget("text")))
            except Exception:                             # noqa: BLE001
                pass
            walk(child)
    for row in u._row_widgets:
        walk(row)
    return out


def shown(u) -> bool:
    bar = getattr(u, "_days_bar", None)
    return bool(bar is not None and bar.winfo_manager())


def main() -> int:
    # 1
    u, c, pl, chips = make(None, [f"{ROOT}/1 Talk.pptx"])
    check(not shown(u), "no show named: no day bar")
    # 2: appears when the show arrives, without a restart
    c.days = state()
    u.refresh()
    pump(u)
    check(shown(u), "the day bar shows once a show is named")
    values = list(u._day_menu.cget("values"))
    check(values == ["Mon 21 Dec", "Tue 22 Dec", "Wed 23 Dec"], f"the days by date, no Unsorted without loose decks: {values}")
    check(u._day_var.get() == "Mon 21 Dec", f"the day on screen is picked: {u._day_var.get()!r}")
    # 1.14.0: the Day picker is inside the header (it was a bar of its own under it)
    top, bottom = u._hdr.winfo_rooty(), u._hdr.winfo_rooty() + u._hdr.winfo_height()
    bar_top, bar_bottom = u._days_bar.winfo_rooty(), u._days_bar.winfo_rooty() + u._days_bar.winfo_height()
    check(top <= bar_top and bar_bottom <= bottom, f"the day picker sits inside the header: {(top, bottom)} {(bar_top, bar_bottom)}")
    check(SHOW in u._days_note.cget("text"), f"the show is named: {u._days_note.cget('text')!r}")
    c.days = state(loose=2)
    u.refresh()
    pump(u)
    values = list(u._day_menu.cget("values"))
    check(values == ["Mon 21 Dec", "Tue 22 Dec", "Wed 23 Dec", "Unsorted"], f"Unsorted while there are loose decks: {values}")
    check("2" in u._days_note.cget("text"), f"the loose decks are counted: {u._days_note.cget('text')!r}")
    # 3
    u._pick_day("Tue 22 Dec")
    pump(u)
    check(c.picked == [D2], f"picking asks for that day: {c.picked}")
    check(u._day_var.get() == "Tue 22 Dec", "the picker shows the new day")
    u._pick_day("Unsorted")
    check(c.picked == [D2, ""], f"Unsorted is the watch folder itself: {c.picked}")
    close(u)

    # 4
    live = f"{ROOT}/{SHOW}/{D1}/09-00_Opening.pptx"
    u, c, pl, chips = make(state(day=D2), [live, f"{ROOT}/{SHOW}/{D2}/09-00_Morning.pptx", f"{ROOT}/{SHOW}/{D2}/10-00_Panel.pdf"])
    pl.items[0].state = DeckState.LIVE
    u.refresh()
    pump(u)
    chips = row_texts(u)
    check(chips.count("Mon 21 Dec") == 1, f"the deck on air from another day carries its day: {chips}")
    check("Tue 22 Dec" not in chips, "decks of the day on screen carry no day badge")
    c.days = state(day="", loose=1)
    pl2 = [f"{ROOT}/loose.pptx"]
    close(u)
    u, c, pl, chips = make(state(day="", loose=1), pl2)
    check(u._day_var.get() == "Unsorted" and "Unsorted" not in chips, "on Unsorted the loose decks carry no badge")
    close(u)

    # 5
    i18n.set_language("he")
    try:
        u, c, pl, chips = make(state(loose=1))
        values = list(u._day_menu.cget("values"))
        check(all(any("\u0590" <= ch <= "\u05ff" for ch in v) for v in values), f"Hebrew day names: {values}")
        check(len(values) == 4, "three days and Unsorted")
        u._pick_day(values[1])
        check(c.picked == [D2], f"a Hebrew label still picks its day: {c.picked}")
        close(u)
    finally:
        i18n.set_language("en")

    print("\nall passed" if not FAILS else f"\n{len(FAILS)} FAILED")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
