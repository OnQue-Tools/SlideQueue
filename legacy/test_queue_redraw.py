"""
test_queue_redraw.py — the queue is redrawn only where it changed (1.10.1).

    python legacy/test_queue_redraw.py        (opens the real window: run it on a hidden desktop)

Before 1.10.1 every state the core published rebuilt every row of the queue. A folder of 30 decks was 83
whole-queue rebuilds, and the window did not answer for a minute.

  1. A state that changes nothing in the queue (a fingerprint finished, a folder listing) builds no row:
     the rows on screen stay the same widgets.
  2. A deck added: the rows that did not change stay; the queue shows every deck, in order, numbered right.
  3. A deck going on air (and off): only the rows whose state changed are built again.
  4. Removing and moving decks: the rows show the queue as it is, in order.
  5. An empty queue shows the hint; the hint goes when a deck comes, and comes back when the last one goes.
  6. Renaming: Escape brings the name back, though nothing in the queue changed.
  7. While a deck is loading every Arm is off; when it is on air they are on again.
  8. Another day on screen: the decks of other days get their day chip.
  9. Thirty decks coming in one at a time, then fifty states that change nothing: at most two rows built for
     each deck, none for the rest, and the core is asked for its status once per redraw, not once per row.
 10. Arming a deck (1.10.4): only the row of the deck that loads, then goes on air, is built again; every
     Arm is still off while it loads and on again after.
 11. A deck whose Presenter View is saved (1.11.0) carries the "view saved" mark: only its row is built for
     it. The row of the deck on air offers Save view while the core says a view can be saved; a click
     reaches the core.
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

import ui  # noqa: E402
from playlist import DeckState, Playlist  # noqa: E402
from test_day_picker import D1, D2, DayController, ROOT, SHOW, state  # noqa: E402
from test_layout import close, pump, settle  # noqa: E402

FAILS: list = []
MARKS = "\u202a\u202b\u202c\u200e\u200f"


def check(cond: bool, msg: str) -> None:
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


class Core:
    """Just what the window asks the core while drawing: is a deck loading?"""

    def __init__(self, pl):
        self.pl = pl
        self.asked = 0
        self.can_save = False
        self.saved = []

    def status(self) -> dict:
        self.asked += 1
        return {"ok": True, "busy": any(it.state == DeckState.LOADING for it in self.pl.items),
                "can_save_view": self.can_save}

    def save_view(self, source="local"):
        self.saved.append(source)
        return {"ok": True}


def deck(i: int, day: str = D1) -> str:
    return f"{ROOT}/{SHOW}/{day}/{8 + i // 6:02d}-{(i % 6) * 10:02d}_Talk {i}.pptx"


def make(n: int = 0, day: str = D1):
    pl = Playlist()
    for i in range(n):
        pl.add(deck(i)).source = "folder"
    c = DayController(state(day=day))
    c.config = {"ui_window": {"zoomed": False, "geometry": "1500x900+0+0"}}
    u = ui.PlaylistUI(pl, c)
    core = Core(pl)
    u.set_core(core)
    built = []
    orig = u._build_row

    def counted(index, item, *a, **k):
        built.append(item.display_name)
        return orig(index, item, *a, **k)
    u._build_row = counted
    u.refresh()
    pump(u, 6)
    settle(u, 1500, 900)
    del built[:]
    return u, pl, core, built


def plain(text: str) -> str:
    return "".join(ch for ch in text if ch not in MARKS)


def texts(widget) -> list:
    out = []
    for w in widget.winfo_children():
        try:
            if w.winfo_class() == "Label" and w.winfo_manager():
                out.append(plain(str(w.cget("text"))))
        except Exception:                                 # noqa: BLE001
            pass
        out.extend(texts(w))
    return out


def on_screen(u) -> list:
    """The queue as drawn, top to bottom: (index text, name, the row's other texts)."""
    pump(u, 4)
    rows = [w for w in u._scroll.winfo_children() if w.winfo_manager()]
    rows.sort(key=lambda w: w.winfo_y())
    out = []
    for r in rows:
        tx = texts(r)
        num = next((x for x in tx if x.endswith(".") and x[:-1].isdigit()), "")
        out.append((num, tx))
    return out


def shows_queue(u, pl, what: str) -> None:
    rows = on_screen(u)
    items = list(pl.items)
    check(len(rows) == len(items) == len(u._row_widgets) == len(u._row_parts),
          f"{what}: one row for each of the {len(items)} decks ({len(rows)} drawn)")
    nums = [r[0] for r in rows]
    check(nums == [f"{i + 1}." for i in range(len(items))], f"{what}: the rows are numbered in order ({nums[:6]}…)")
    names_ok = all(any((it.label or it.display_name)[:20] in x for x in r[1]) for it, r in zip(items, rows))
    check(names_ok, f"{what}: each row shows its own deck, in the queue's order")
    full = [p["full"] for p in u._row_parts]
    check(full == [it.label or it.display_name for it in items], f"{what}: the fitted rows are the queue's rows")
    by_y = sorted(u._row_widgets, key=lambda w: w.winfo_y())
    check(by_y == list(u._row_widgets), f"{what}: the row list is in the order drawn")


def main() -> int:
    # 6 (first: the rename box keeps its text in a Tk variable of the process's first window)
    u, pl, core, built = make(4)
    name = u._row_parts[1]["name"]
    frame = name.master
    name._label.event_generate("<Button-1>")
    pump(u, 4)
    entries = [w for w in frame.winfo_children() if isinstance(w, ui.ctk.CTkEntry)]
    check(len(entries) == 1, "a click on the name opens the box to rename it")
    if entries:
        entries[0]._entry.event_generate("<Escape>")
        pump(u, 4)
        rows = on_screen(u)
        check(any("Talk 1" in x for x in rows[1][1]), f"Escape brings the name back ({rows[1][1]})")
        check(not [w for w in u._row_widgets[1].winfo_children()
                   for e in w.winfo_children() if isinstance(e, ui.ctk.CTkEntry)], "the box is gone")
    name = u._row_parts[2]["name"]
    frame = name.master
    name._label.event_generate("<Button-1>")
    pump(u, 4)
    entries = [w for w in frame.winfo_children() if isinstance(w, ui.ctk.CTkEntry)]
    if entries:
        entries[0].delete(0, "end")
        entries[0].insert(0, "Opening words")
        entries[0]._entry.event_generate("<Return>")
        pump(u, 4)
        rows = on_screen(u)
        check(any("Opening words" in x for x in rows[2][1]), f"Enter keeps the new name ({rows[2][1]})")
    shows_queue(u, pl, "after renaming")
    close(u)

    # 1
    u, pl, core, built = make(8)
    before = list(u._row_widgets)
    for _ in range(5):
        u.on_core_state({"slide": {"current": 0, "count": 0}})
    check(built == [], f"a state that changes nothing builds no row ({len(built)} built)")
    check(list(u._row_widgets) == before and all(w.winfo_exists() for w in before),
          "the rows on screen are the same widgets as before")
    shows_queue(u, pl, "nothing changed")

    # 2: a deck at the end, then one that sorts into the middle
    before = list(u._row_widgets)
    pl.add(deck(8)).source = "folder"
    u.on_core_state({})
    check(len(built) <= 2, f"a deck added at the end builds its row and the one above it, no more ({len(built)} built)")
    check(u._row_widgets[:7] == before[:7], "the rows above stay the same widgets")
    shows_queue(u, pl, "a deck added at the end")
    del built[:]
    pl.add(f"{ROOT}/{SHOW}/{D1}/08-25_Late addition.pptx").source = "folder"
    u.on_core_state({})
    at = next(i for i, it in enumerate(pl.items) if "Late addition" in it.display_name)
    check(0 < at < len(pl.items) - 1, f"(the late deck sorted into the middle: row {at + 1})")
    check(u._row_widgets[:at] == before[:at], "a deck sorted into the middle: the rows above it stay")
    shows_queue(u, pl, "a deck sorted into the middle")

    # 3
    del built[:]
    before = list(u._row_widgets)
    pl.items[2].state = DeckState.LIVE
    u.on_core_state({})
    check(len(built) == 1, f"a deck going on air builds its own row only ({len(built)} built)")
    check([i for i, w in enumerate(u._row_widgets) if w is not before[i]] == [2], "only that row changed")
    rows = on_screen(u)
    check("Reload" in rows[2][1] and "Arm" not in rows[2][1], f"the deck on air shows Reload ({rows[2][1]})")
    check(all("Arm" in r[1] for i, r in enumerate(rows) if i != 2), "every other row shows Arm")
    del built[:]
    pl.items[2].state = DeckState.IDLE
    pl.items[5].state = DeckState.LIVE
    u.on_core_state({})
    check(len(built) == 2, f"the next deck on air: two rows built, the old and the new ({len(built)})")
    rows = on_screen(u)
    check("Reload" in rows[5][1] and "Arm" in rows[2][1], "Reload moved to the new deck on air")
    shows_queue(u, pl, "after two decks on air")

    # 4
    pl.remove(1)
    u.on_core_state({})
    shows_queue(u, pl, "a deck removed")
    rows = on_screen(u)
    check("Reload" in rows[4][1], "the deck on air is still marked after the rows above it moved up")
    pl.move(0, 3)
    u.refresh()
    shows_queue(u, pl, "a deck moved down")
    pl.move(len(pl.items) - 1, 0)
    u.refresh()
    shows_queue(u, pl, "the last deck moved to the top")
    on_screen(u)
    # Since 1.14.0 the arrows are drawn icons with no text: read the rows' columns.
    first, last = sorted(u._row_parts[0]["cols"]), sorted(u._row_parts[-1]["cols"])
    check("up" not in first and "down" in first, f"the first row has no up arrow ({first})")
    check("down" not in last and "up" in last, f"the last row has no down arrow ({last})")
    close(u)

    # 5
    u, pl, core, built = make(0)
    hint = "The queue is empty"
    check(any(hint in x for x in texts(u._scroll)), "an empty queue shows the hint")
    pl.add(deck(0))
    u.on_core_state({})
    pump(u, 4)
    check(not any(hint in x for x in texts(u._scroll)), "the hint goes when a deck comes")
    shows_queue(u, pl, "the first deck")
    pl.add(deck(1))
    u.on_core_state({})
    shows_queue(u, pl, "the second deck")
    pl.remove(0)
    pl.remove(0)
    u.on_core_state({})
    pump(u, 4)
    check(any(hint in x for x in texts(u._scroll)) and not u._row_widgets, "the hint is back when the last deck goes")
    u.on_core_state({})
    pump(u, 4)
    check(sum(1 for x in texts(u._scroll) if hint in x) == 1, "the hint is there once, however many states come")
    close(u)

    # 7
    u, pl, core, built = make(5)
    pl.items[1].state = DeckState.LOADING
    u.on_core_state({})
    pump(u, 4)
    check(all(str(p["arm"].cget("state")) == "disabled" for p in u._row_parts), "while a deck loads every Arm is off")
    pl.items[1].state = DeckState.LIVE
    u.on_core_state({})
    pump(u, 4)
    check(all(str(p["arm"].cget("state")) == "normal" for p in u._row_parts), "once it is on air they are on again")
    shows_queue(u, pl, "after loading")

    # 8
    del built[:]
    chips = [x for r in on_screen(u) for x in r[1]]
    c = u._controller
    c.days = state(day=D2)
    u.on_core_state({})
    rows = on_screen(u)
    check(all(any("21" in x for x in r[1] if x not in chips and "Talk" not in x) for r in rows),
          f"another day on screen: each deck of the other day gets its day chip ({rows[0][1]})")
    c.days = state(day=D1)
    u.on_core_state({})
    after = [x for r in on_screen(u) for x in r[1]]
    check(sorted(after) == sorted(chips), "back on its own day the chips go again")
    close(u)

    # 9
    u, pl, core, built = make(0)
    core.asked = 0
    redraws = 0
    for i in range(30):
        pl.add(deck(i)).source = "folder"
        u.on_core_state({})
        redraws += 1
    check(len(built) <= 60, f"30 decks coming one at a time: at most two rows built for each ({len(built)} built)")
    shows_queue(u, pl, "30 decks")
    del built[:]
    for _ in range(50):
        u.on_core_state({})
        redraws += 1
    check(built == [], f"50 states that change nothing build no row ({len(built)} built)")
    check(core.asked <= redraws, f"the core is asked for its status once per redraw at most ({core.asked} for {redraws})")
    shows_queue(u, pl, "after the quiet states")
    close(u)

    # 10 (1.10.4): arming a deck. Until now "a deck is loading" was part of what every row is built from,
    # so each Arm built every row twice: 6 s of a window that did not answer with 30 decks.
    u, pl, core, built = make(8)
    before = list(u._row_widgets)
    pl.items[2].state = DeckState.LOADING
    u.on_core_state({})
    pump(u, 4)
    check(len(built) == 1, f"a deck starts loading: only its own row is built ({len(built)} built)")
    check([i for i, w in enumerate(u._row_widgets) if w is not before[i]] == [2], "the other rows are the same widgets")
    check(all(str(p["arm"].cget("state")) == "disabled" for p in u._row_parts),
          "...and every Arm is off all the same, also in the rows that were not built again")
    del built[:]
    before = list(u._row_widgets)
    pl.items[2].state = DeckState.LIVE
    u.on_core_state({})
    pump(u, 4)
    check(len(built) == 1, f"the deck is on air: only its own row is built ({len(built)} built)")
    check([i for i, w in enumerate(u._row_widgets) if w is not before[i]] == [2], "the other rows are the same widgets")
    check(all(str(p["arm"].cget("state")) == "normal" for p in u._row_parts), "...and every Arm is on again")
    shows_queue(u, pl, "after arming")
    close(u)

    # 11 (1.11.0): each deck keeps its Presenter View. Save view sits in the row of the deck on air: the
    # bottom bar has no room for one more button at the smallest window size.
    u, pl, core, built = make(3)

    def offers():
        return [p.get("save") is not None for p in u._row_parts]
    check(offers() == [False, False, False], f"nothing on air: no row offers Save view ({offers()})")
    before = list(u._row_widgets)
    pl.items[1].view_saved = True
    u.on_core_state({})
    pump(u, 4)
    check(len(built) == 1, f"a view saved for one deck: only its row is built ({len(built)} built)")
    check([i for i, w in enumerate(u._row_widgets) if w is not before[i]] == [1], "the other rows are the same widgets")
    rows = on_screen(u)
    check("view saved" in rows[1][1], f"that row carries the mark ({rows[1][1]})")
    check("view saved" not in rows[0][1] and "view saved" not in rows[2][1], "the other rows do not")
    del built[:]
    pl.items[1].state = DeckState.LIVE                     # on air, but Presenter View is off
    u.on_core_state({})
    pump(u, 4)
    check(offers() == [False, False, False], "on air without Presenter View: still no Save view")
    del built[:]
    core.can_save = True
    u.on_core_state({})
    pump(u, 4)
    check(len(built) == 1, f"Save view coming on builds the row of the deck on air only ({len(built)} built)")
    check(offers() == [False, True, False], f"the deck on air offers Save view, in its own row ({offers()})")
    check("Save view" in on_screen(u)[1][1], "...and says so")
    btn = u._row_parts[1].get("save")
    if btn is not None:
        btn.invoke()
        check(core.saved == ["local"], f"a click asks the core to save the view ({core.saved})")
        settle(u, 910, 780)
        pump(u, 6)
        btn = u._row_parts[1].get("save")
        check(btn is not None and bool(btn.winfo_manager()) and btn.winfo_width() >= btn.winfo_reqwidth(),
              "at the smallest window size Save view is still there, whole")
        check(bool(u._row_parts[1]["arm"].winfo_manager()), "...and so is Reload")
        settle(u, 1500, 900)
    del built[:]
    u.on_core_state({})
    pump(u, 4)
    check(built == [], f"a state that changes nothing builds no row ({len(built)} built)")
    pl.items[1].state = DeckState.IDLE
    core.can_save = False
    u.on_core_state({})
    pump(u, 4)
    check(offers() == [False, False, False], "the deck off air: Save view is gone")
    pl.items[1].view_saved = False
    u.on_core_state({})
    check("view saved" not in on_screen(u)[1][1], "the mark goes when the view is gone")
    close(u)

    print("\nall passed" if not FAILS else f"\n{len(FAILS)} FAILED")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
