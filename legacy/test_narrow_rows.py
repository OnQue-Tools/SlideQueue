"""
test_narrow_rows.py — the queue's rows in a narrow list (1.10.0).

    python legacy/test_narrow_rows.py        (opens the real window: run it on a hidden desktop)

  1. With room to spare a row shows every column, and Arm / Reload.
  2. At 640 px and at 480 px, with long English and Hebrew names: Arm (Reload on the deck on air) is on screen
     and whole in every row, nothing in a row is cut off or sits on top of something else, and the name is
     still readable: shortened with an ellipsis, never clipped.
  3. The name shortens first: going narrower, the name is shortened before the first column goes, and a column
     that went stays gone (no flicker back).
  4. The same columns go in every row, so the names stay in line; a short name stays whole.
  5. A shortened Hebrew name keeps its ellipsis at the end of the Hebrew, and in Hebrew the rows fit too.
  6. Widening again brings every column and the whole name back.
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
from test_day_picker import D1, D2, DayController, ROOT, SHOW, state  # noqa: E402
from test_layout import close, pump, settle  # noqa: E402

FAILS: list = []
LONG_EN = "09-30_Plenary keynote - The next decade of cardiovascular imaging and intervention (final v7 approved).pptx"
LONG_HE = "10-15_הרצאת מליאה - העשור הבא של הדמיה וצנתורים קרדיווסקולריים בישראל (גרסה סופית מאושרת).pptx"
SHORT = "11-00_Panel.pdf"
MARKS = "\u202a\u202b\u202c\u200e\u200f"
ALL = {"up", "down", "index", "type", "play", "remove"}     # 1.14.0: no "folder" chip, no state on a waiting deck


def check(cond: bool, msg: str) -> None:
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


def make():
    pl = Playlist()
    pl.add(f"{ROOT}/{SHOW}/{D1}/{LONG_EN}")          # on air, from another day than the one on screen
    pl.add(f"{ROOT}/{SHOW}/{D2}/{LONG_HE}")
    pl.add(f"{ROOT}/{SHOW}/{D2}/{SHORT}")
    pl.add(f"{ROOT}/{SHOW}/{D2}/{LONG_EN}")
    for it in pl.items:                              # the queue keeps them in time order, not as added
        it.source = "folder"
        if it.path_or_url == f"{ROOT}/{SHOW}/{D1}/{LONG_EN}":
            it.state = DeckState.LIVE
        elif it.display_name == LONG_EN:
            it.updated_on_disk = True
    c = DayController(state(day=D2))
    c.config = {"ui_window": {"zoomed": False, "geometry": "1500x900+0+0"}}
    u = ui.PlaylistUI(pl, c)
    u.refresh()
    pump(u, 6)
    settle(u, 1500, 900)
    return u, pl


def rows_of(pl):
    """Which row is which: (the deck on air, the long Hebrew name, the short name, the long English name)."""
    names = [it.display_name for it in pl.items]
    live = next(i for i, it in enumerate(pl.items) if it.state == DeckState.LIVE)
    long_ = next(i for i, it in enumerate(pl.items) if it.display_name == LONG_EN and i != live)
    return live, names.index(LONG_HE), names.index(SHORT), long_


def pane(u, width: int) -> int:
    """Drag the divider so the list is *width* px wide."""
    u._body.sash_place(0, u._body.winfo_width() - width, 0)
    pump(u, 12)
    return u._list_pane.winfo_width()


def plain(text: str) -> str:
    return "".join(ch for ch in text if ch not in MARKS)


def edges(w):
    x = w.winfo_rootx()
    return x, x + w.winfo_width()


def look(u):
    """Per row: what shows, and whether it all fits."""
    out = []
    for p in u._row_parts:
        row_l, row_r = edges(p["row"])
        shown = [w for w in [p["name"], p["arm"], *p["cols"].values(), *p["keep"]] if w.winfo_ismapped()]
        spans = sorted(edges(w) for w in shown)
        inside = all(l >= row_l and r <= row_r for l, r in spans)
        apart = all(spans[i][1] <= spans[i + 1][0] + 1 for i in range(len(spans) - 1))
        whole = all(w.winfo_width() >= w.winfo_reqwidth() - 1 for w in shown)
        text = plain(p["name"].cget("text"))
        out.append({"arm": p["arm"].winfo_ismapped() and p["arm"].winfo_viewable(), "arm_text": p["arm"].cget("text"),
                    "inside": inside, "apart": apart, "whole": whole, "text": text, "full": p["full"],
                    "hidden": {k for k, w in p["cols"].items() if not w.winfo_ismapped()},
                    "cols": set(p["cols"])})
    return out


def fits(u, pl, label: str):
    rows = look(u)
    live, he, short, long_ = rows_of(pl)
    check(len(rows) == 4, f"{label}: four rows ({len(rows)})")
    check(all(r["arm"] for r in rows), f"{label}: Arm / Reload is on screen in every row")
    check(rows[live]["arm_text"] == i18n.t("Reload") and rows[he]["arm_text"] == i18n.t("Arm"),
          f"{label}: Reload on the deck on air, Arm on the others ({rows[live]['arm_text']!r}, {rows[he]['arm_text']!r})")
    check(all(r["inside"] for r in rows), f"{label}: nothing runs past the end of its row")
    check(all(r["apart"] for r in rows), f"{label}: nothing sits on top of something else")
    check(all(r["whole"] for r in rows), f"{label}: nothing is clipped (each piece has the width it asks for)")
    for i, r in enumerate(rows):
        t, full = r["text"], r["full"]
        ok = t == full or (t.endswith("…") and full.startswith(t[:-1]) and len(t) >= 9)
        check(ok, f"{label}: row {i + 1}'s name is whole or shortened with an ellipsis ({t!r})")
    return rows


def main() -> int:
    u, pl = make()
    check(u._layout == "wide", f"the window is in its two-column layout ({u._layout})")
    LIVE, HE, SHORT_ROW, LONG = rows_of(pl)
    check(len({LIVE, HE, SHORT_ROW, LONG}) == 4, f"the four decks are in the queue ({rows_of(pl)})")

    # 1
    w = pane(u, 1100)
    rows = fits(u, pl, f"{w} px")
    check(all(not r["hidden"] for r in rows), f"{w} px: every column shows ({[sorted(r['hidden']) for r in rows]})")
    check(all(r["cols"] >= ALL - {"up", "down"} for r in rows) and all(r["cols"] >= ALL for r in rows[1:3]),
          f"the rows have their columns ({[sorted(r['cols']) for r in rows]})")
    check("day" in rows[LIVE]["cols"] and "day" not in rows[HE]["cols"], "the deck on air from another day has its day badge")
    check(len(u._row_parts[LONG]["keep"]) == 1 and not u._row_parts[HE]["keep"], "the updated-on-disk offer is on its deck")

    # 3: step narrower; the name goes first, then columns, and none comes back
    first_short = first_hide = None
    before = [set() for _ in rows]
    back = False
    for width in range(1100, 430, -30):
        w = pane(u, width)
        now = look(u)
        if first_short is None and now[LONG]["text"] != now[LONG]["full"]:
            first_short = w
        if first_hide is None and now[LONG]["hidden"]:
            first_hide = w
        if now[LONG]["hidden"] and now[LONG]["text"] == now[LONG]["full"]:
            check(False, f"{w} px: a column is hidden while the name is still whole")
        for i, r in enumerate(now):
            if not r["hidden"] >= before[i]:
                back = True
            before[i] = r["hidden"]
        if not all(r["arm"] and r["inside"] and r["whole"] for r in now):
            check(False, f"{w} px: a row does not fit ({[(r['arm'], r['inside'], r['whole']) for r in now]})")
    check(first_short is not None, f"a long name is shortened as the list narrows (from {first_short} px)")
    check(first_hide is None or first_short > first_hide,
          f"the name shortens first (name from {first_short} px, first column from {first_hide} px)")
    check(first_hide is not None, f"columns do go in a narrow list (from {first_hide} px)")
    check(not back, "a column that went stays gone while the list narrows")

    # 2
    for width in (640, 480):
        w = pane(u, width)
        check(abs(w - width) <= 10, f"the list is {width} px wide ({w})")
        rows = fits(u, pl, f"{width} px")
        print(f"     {width} px:", [(r["text"], sorted(r["hidden"])) for r in rows])
        check(all("…" in rows[i]["text"] for i in (LIVE, HE, LONG)), f"{width} px: the long names are shortened")
        check(all(len(rows[i]["text"]) >= 14 for i in (LIVE, HE, LONG)), f"{width} px: enough of each long name is left to read")
        check(len(u._row_parts[LONG]["keep"]) == 1 and u._row_parts[LONG]["keep"][0].winfo_ismapped(),
              f"{width} px: the updated-on-disk offer stays")
        # 4
        short = rows[SHORT_ROW]
        check(short["text"] == SHORT, f"{width} px: the short name is whole ({short['text']!r})")
        gone = set().union(*(r["hidden"] for r in rows))
        check(all(r["hidden"] == gone & r["cols"] for r in rows), f"{width} px: the same columns are gone in every row ({sorted(gone)})")
        lefts = {u._row_parts[i]["name"].winfo_rootx() for i in range(4)}
        check(len(lefts) == 1, f"{width} px: the names start in line ({sorted(lefts)})")
        # 5
        raw = u._row_parts[HE]["name"].cget("text")
        check(any("\u0590" <= ch <= "\u05ff" for ch in raw), f"{width} px: the Hebrew name still shows Hebrew ({plain(raw)!r})")
        strong = [ch for ch in plain(raw)[:-1] if ch.isalpha()]
        if strong and "\u0590" <= strong[-1] <= "\u05ff":
            check(raw.endswith("…\u200f"), f"{width} px: the ellipsis stays at the end of the Hebrew ({raw!r})")

    # 6
    w = pane(u, 1100)
    rows = look(u)
    check(all(not r["hidden"] for r in rows), f"wide again ({w} px): every column is back")
    check(rows[SHORT_ROW]["text"] == SHORT and len(rows[LONG]["text"]) > 60, f"wide again: the names are back ({rows[LONG]['text']!r})")
    close(u)

    # 5: in Hebrew
    i18n.set_language("he")
    try:
        u, pl = make()
        for width in (640, 480):
            pane(u, width)
            fits(u, pl, f"Hebrew, {width} px")
        close(u)
    finally:
        i18n.set_language("en")

    print("\nall passed" if not FAILS else f"\n{len(FAILS)} FAILED")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
