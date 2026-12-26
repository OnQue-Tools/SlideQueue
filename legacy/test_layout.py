"""
test_layout.py — the deck list stays usable on a Full HD screen: resizable / foldable panels, two columns when wide.

    python legacy/test_layout.py

Reported (2026-11-18): "slidequeue takes too much space; on a full HD display we are unable to see the ppt list".
Measured before the fix (window ~990 px tall, as Windows allows on 1080p): the list got ~200 px with no other
machines, 30 px with 2 machines in the Machines panel, 0 px with 4 machines or at 125 % scaling.

Builds the real window with a stand-in controller and checks:
  1. wide (1900x990, 4 machines): two columns, the list starts right under the header and is >= 700 px tall,
     the panels column is 560 px wide by default
  2. narrow (1145x990, 4 machines): one column, the list still shows at least 4 decks (4 x 52 px)
  3. folding a panel hides its body (title row stays) and saves the fold; unfolding brings it back
  4. saved folds and divider positions are restored at start
  5. dragging the divider saves its position for that layout
  6. the layout follows the window width both ways
  7. files can still be dropped on the deck list
 12. the bottom bar has Disarm (missing until 1.8.3): it clears this PC, and the ticked machines when "also to
     ticked machines" is on; at the window's smallest size every button and the status still fit
"""
from __future__ import annotations

import os
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")   # messages contain ▾ / ▸
except AttributeError:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))

import ui  # noqa: E402
from playlist import Playlist  # noqa: E402

DECK_PITCH = 52          # one deck row incl. its gap, at the app's 1.3 widget scaling
MAC = sys.platform == "darwin"
FAILS: list[str] = []


def check(cond: bool, msg: str) -> None:
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


class Controller:
    """Stand-in for main.App: just enough for PlaylistUI, with a real config dict."""

    def __init__(self, config: dict | None = None):
        self.config = dict(config or {})

    def _on_config_changed(self, changes: dict) -> None:
        self.config.update(changes)

    def get_config(self) -> dict:
        return self.config

    def __getattr__(self, name):
        d = {"get_ticked": [], "get_together": False, "get_run_at_login": False, "tray_available": False,
             "get_watch_folder": "", "watch_enabled": False, "get_remote_config": {}, "remote_url": "",
             "get_machines_config": {}, "identity": {"mid": "me", "name": "This PC"}, "get_osc_config": {},
             "get_ndi_config": {}, "ndi_available": (False, ""), "list_ndi_monitors": [], "ndi_status": {}}
        return (lambda *a, **k: d[name]) if name in d else (lambda *a, **k: None)


MACHINES = [{"mid": f"m{i}", "name": f"Stage {i}", "status": "online", "live_name": "Deck.pptx",
             "live_state": "LIVE", "slide": {"current": 3, "count": 12}} for i in range(4)]


def pump(u, n: int = 8) -> None:
    """Let Tk work until the window shows what it should. Since 1.10.4 the body of the window follows a
    resize only after a pause (test_resize_hold.py): here the pause is taken as passed."""
    for _ in range(n):
        u._root.update_idletasks()
        u._root.update()
    if getattr(u, "_follow_job", None) is not None:
        u._follow_window()
        for _ in range(n):
            u._root.update_idletasks()
            u._root.update()


def settle(u, w: int, h: int) -> None:
    if u._root.state() == "zoomed":
        u._root.state("normal")
    u._root.geometry(f"{w}x{h}+0+0")
    pump(u)


def make(config: dict | None = None):
    pl = Playlist()
    for i in range(6):
        pl.add(f"C:/decks/{i + 1} Talk {i + 1}.pptx")
    c = Controller(config)
    u = ui.PlaylistUI(pl, c)
    u.on_machines({"machines": MACHINES})
    u.refresh()
    pump(u, 5)          # let startup finish (a first launch maximises) before a test sizes the window
    return u, c


def close(u) -> None:
    """Cancel the app's pending timers first, so closing the window prints no Tcl errors."""
    for a in u._root.tk.call("after", "info"):
        try:
            u._root.after_cancel(a)
        except Exception:  # noqa: BLE001
            pass
    u._root.destroy()


def rel_top(u, w) -> int:
    return w.winfo_rooty() - u._root.winfo_rooty()


def main() -> int:
    # 1. wide → two columns
    u, c = make()
    settle(u, 1900, 990)
    check(hasattr(u, "_body") and str(u._body.cget("orient")) == "horizontal", "1. wide window: two columns")
    if hasattr(u, "_body"):
        header_bottom = u._root.winfo_children()[0].winfo_height()
        check(rel_top(u, u._list_pane) <= header_bottom + 20, "1. list starts right under the header")
        # A Mac laptop can't hold a 990 px window (982-point screen less menu bar and Dock): ask the same of
        # the height it gets — everything but the header's 290 px goes to the list.
        need = u._root.winfo_height() - 290 if MAC else 700
        check(u._list_pane.winfo_height() >= need, f"1. list pane >= {need} px tall (got {u._list_pane.winfo_height()})")
        check(abs(u._panels_pane.winfo_width() - 560) <= 10, f"1. panels column 560 px by default (got {u._panels_pane.winfo_width()})")
        # 8. every machine's controls fit the 560 px column (nothing cut off on the left or right)
        for mid, row in sorted(u._machine_rows.items()):
            card_left = u._machines_card.winfo_rootx()
            card_right = card_left + u._machines_card.winfo_width()
            cut = [name for name in ("prev", "slide", "next_slide", "next", "disarm", "open")
                   if not row[name].winfo_ismapped() or row[name].winfo_width() <= 1
                   or row[name].winfo_rootx() < card_left or row[name].winfo_rootx() + row[name].winfo_width() > card_right]
            check(not cut, f"8. {mid}: all machine controls visible in the 560 px column (cut: {cut})")

        # 6. width switches the layout both ways (2. narrow measured in between)
        settle(u, 1145, 990)
        check(str(u._body.cget("orient")) == "vertical", "6. narrow window: one column")
        visible = u._scroll._parent_frame.winfo_height()
        check(visible >= 4 * DECK_PITCH, f"2. narrow with 4 machines: list shows >= 4 decks ({visible} px >= {4 * DECK_PITCH})")
        settle(u, 1900, 990)
        check(str(u._body.cget("orient")) == "horizontal", "6. wide again: two columns")

        # 3. fold / unfold
        u._set_folded("display", True)
        settle(u, 1900, 990)
        check(not u._section_bodies["display"].winfo_ismapped(), "3. folded Display setup hides its body")
        check(u._section_titles["display"].winfo_ismapped(), "3. folded Display setup keeps its title row")
        check(c.config.get("ui_folded", {}).get("display") is True, "3. the fold is saved")
        u._set_folded("display", False)
        settle(u, 1900, 990)
        check(u._section_bodies["display"].winfo_ismapped(), "3. unfolding shows it again")
        check(c.config.get("ui_folded", {}).get("display") is False, "3. the unfold is saved")

        # 5. dragging the divider saves it for the wide layout
        u._body.sash_place(0, 700, 0)
        settle(u, 1900, 990)
        u._save_split()
        check(abs(int(c.config.get("ui_split_wide", 0)) - 700) <= 10, f"5. divider saved for two columns (got {c.config.get('ui_split_wide')})")

        # 7. drop on the list still registered
        check("<<Drop>>" in u._scroll.bind(), "7. files can still be dropped on the deck list")
    close(u)

    # 4. saved state restored at start
    u, c = make({"ui_folded": {"add": True}, "ui_split_wide": 640})
    settle(u, 1900, 990)
    if hasattr(u, "_section_bodies"):
        check(not u._section_bodies["add"].winfo_ismapped(), "4. saved fold restored (Add folded)")
        check(abs(u._panels_pane.winfo_width() - 640) <= 10, f"4. saved divider restored (got {u._panels_pane.winfo_width()})")
    else:
        check(False, "4. saved state restored (no sections yet)")
    close(u)

    # ── 1.4.1: first launch maximised, window remembered, folded panels say what's inside, "more below" cue ──
    # 9. first launch (nothing saved) opens maximised
    u, c = make()
    pump(u, 15)
    check(u._root.state() == "zoomed", f"9. first launch opens maximised (state {u._root.state()})")
    close(u)

    # 9. a saved window is restored instead (normal size and position)
    u, c = make({"ui_window": {"zoomed": False, "geometry": "1200x900+60+40"}})
    pump(u, 15)
    size = (u._root.winfo_width(), u._root.winfo_height())
    restored = size[0] == 1200 if MAC else size == (1200, 900)        # a Mac laptop clamps the height
    check(u._root.state() == "normal" and restored,
          f"9. saved window restored (state {u._root.state()}, {size[0]}x{size[1]})")
    # 9. the window is remembered: size/position when normal, and maximised when maximised
    settle(u, 1300, 950)
    if hasattr(u, "_save_window"):
        u._save_window()
    win = c.config.get("ui_window") or {}
    check(win.get("zoomed") is False and str(win.get("geometry", "")).startswith("1300x" if MAC else "1300x950"),
          f"9. normal window saved ({win})")
    if MAC:
        # no "zoomed" state on a Mac: maximising fills the screen and is remembered as a size and position
        u._zoom()
        pump(u)
        u._save_window()
        win = c.config.get("ui_window") or {}
        check(win.get("zoomed") is False and str(win.get("geometry", "")).startswith(f"{u._root.winfo_screenwidth()}x"),
              f"9. maximised window saved as its size ({win})")
    else:
        u._root.state("zoomed")
        pump(u)
        if hasattr(u, "_save_window"):
            u._save_window()
        check((c.config.get("ui_window") or {}).get("zoomed") is True, "9. maximised window saved")
    close(u)

    # 10. a folded panel says what's inside, on its title row
    u, c = make()
    settle(u, 1900, 990)
    summaries = getattr(u, "_fold_summaries", {})
    for key, words in (("display", ("Output:", "Presenter:")), ("add", ("drop files",)), ("machines", ("ticked",))):
        u._set_folded(key, True)
        pump(u)
        lab = summaries.get(key)
        text = lab.cget("text") if lab is not None else ""
        check(lab is not None and lab.winfo_ismapped() and all(w in text for w in words),
              f"10. folded {key} shows what's inside ({text!r})")
        u._set_folded(key, False)
        pump(u)
        check(lab is None or not lab.winfo_ismapped(), f"10. unfolded {key} hides the summary")
    close(u)

    # 11. "more below" cue when the panels don't fit their pane
    u, c = make()
    settle(u, 1145, 990)
    pump(u)
    cue = getattr(u, "_more_cue", None)
    check(cue is not None and cue.winfo_ismapped() and "Machines" in cue.cget("text"),
          f"11. one column with 4 machines: 'more below' cue names Machines ({cue.cget('text') if cue is not None else None!r})")
    if cue is not None:
        cue.invoke()
        pump(u)
        bottom = u._panels_scroll._parent_canvas.yview()[1]
        check(bottom >= 0.999 and not cue.winfo_ismapped(), f"11. clicking it scrolls to the end and the cue goes (view bottom {bottom:.3f})")
        for key in ("display", "add", "machines"):
            u._set_folded(key, True)
        pump(u)
        check(not cue.winfo_ismapped(), "11. no cue when everything fits")
    close(u)

    # 12. Disarm in the bottom bar
    u, c = make()
    sent = []

    class Core:
        def disarm(self, source):
            sent.append(("this PC", source))
            return {"ok": True}

    u._core = Core()
    c.machines_send = lambda mids, path, body, done: sent.append((sorted(mids), path))
    found = []

    def walk(w):
        for ch in w.winfo_children():
            if isinstance(ch, ui.ctk.CTkButton) and ch.cget("text") == "Disarm" and ch.master is footer:
                found.append(ch)
            walk(ch)
    footer = u._footer_bar if hasattr(u, "_footer_bar") else None
    walk(u._root)
    check(len(found) == 1, "12. the bottom bar has a Disarm button")
    if found:
        found[0].invoke()
        check(sent == [("this PC", "local")], f"12. it clears this PC's output ({sent})")
        sent.clear()
        u._together_var.set(True)
        u._ticked = type(u._ticked)(["m1", "m2"])
        found[0].invoke()
        pump(u)
        check(sent == [("this PC", "local"), (["m1", "m2"], "/deck/disarm")],
              f"12. with 'also to ticked machines' it clears them too ({sent})")
        u._together_var.set(False)
        u._slide_var.set("123 / 456")
        u.set_status("Ready")
        settle(u, 910, 780)
        right = u._root.winfo_rootx() + u._root.winfo_width()
        cut = [str(w.cget("text")) if hasattr(w, "cget") and "text" in w.configure() else type(w).__name__
               for w in footer.winfo_children()
               if not w.winfo_ismapped() or w.winfo_rootx() + w.winfo_width() > right or w.winfo_width() < w.winfo_reqwidth()]
        check(not cut, f"12. at the smallest window size the whole bar fits (cut: {cut})")
    close(u)

    print(f"\n{'FAILED: ' + str(len(FAILS)) if FAILS else 'all passed'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
