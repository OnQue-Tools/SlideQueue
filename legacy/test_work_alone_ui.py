"""
test_work_alone_ui.py — the window's side of "Work alone" (1.16.0; the rules are in test_work_alone.py).

    python legacy/test_work_alone_ui.py

  U1  The Machines card has a "Work alone" box; ticking it asks the app to switch (and only that).
  U2  While this machine works alone the header says so, and nothing goes to the other machines: not the
      footer buttons with "also to the ticked machines" on, not a machine row's own buttons, which say why.
  U3  Switched from elsewhere (the web remote, Companion), the window follows.
  U4  A machine that itself works alone is marked in its row.
  U5  With no other machine listed the card still shows while this machine works alone.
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
from playlist import Playlist  # noqa: E402
from test_layout import Controller, MACHINES, close, pump  # noqa: E402

FAILS: list = []


def check(cond: bool, msg: str) -> None:
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


class App(Controller):
    def __init__(self):
        super().__init__({})
        self.alone = False
        self.asked = []
        self.sent = []

    def get_alone(self):
        return self.alone

    def set_alone(self, on):
        self.asked.append(on)
        self.alone = bool(on)
        return {"ok": True, "alone": self.alone}

    def get_ticked(self):
        return ["m0", "m1"]

    def get_together(self):
        return True

    def machines_send(self, targets, path, body, done):
        self.sent.append((sorted(targets), path))


def shown(w) -> bool:
    return bool(w.winfo_manager())


def main() -> int:
    pl = Playlist()
    pl.add("C:/decks/1 Talk.pptx")
    app = App()
    u = ui.PlaylistUI(pl, app)
    u.on_machines({"machines": MACHINES})
    u.refresh()
    pump(u, 5)

    box = u._alone_box
    check(box.winfo_ismapped() and box.cget("text") == "Work alone", "U1 the Machines card has a Work alone box")
    check(not shown(u._alone_badge), "U1 no badge in the header while the switch is off")
    u._send_ticked("/slide/next")
    check(app.sent == [(["m0", "m1"], "/slide/next")], f"U1 switch off: a footer button goes to the ticked machines {app.sent}")
    app.sent.clear()

    box.toggle()                           # a click: flips the box and runs its command
    pump(u, 3)
    check(app.asked == [True], f"U1 ticking the box asks the app to switch on, once {app.asked}")

    check(shown(u._alone_badge) and "ALONE" in u._alone_badge.cget("text"), "U2 the header says this machine works alone")
    check(str(u._together_box.cget("state")) == "disabled", "U2 the 'also to the ticked machines' box is greyed")
    u._send_ticked("/slide/next")
    u._send_machine("m0", "/slide/next")
    check(app.sent == [], f"U2 nothing is sent to the other machines {app.sent}")
    check("alone" in u._status_var.get().lower(), f"U2 a machine row's button says why: {u._status_var.get()!r}")

    app.alone = False                      # switched off from the web remote
    u.refresh_alone()
    pump(u, 3)
    check(not shown(u._alone_badge) and not u._alone_var.get(), "U3 switched off elsewhere: the badge goes, the box is unticked")
    check(str(u._together_box.cget("state")) == "normal", "U3 ...and the ticked-machines box works again")
    u._send_machine("m0", "/slide/next")
    check(app.sent == [(["m0"], "/slide/next")], f"U3 ...and a row's button is sent again {app.sent}")

    ms = [dict(m) for m in MACHINES]
    ms[1]["alone"] = True
    u.on_machines({"machines": ms})
    pump(u, 3)
    stat0 = u._machine_rows["m0"]["stat"].cget("text")
    stat1 = u._machine_rows["m1"]["stat"].cget("text")
    check("alone" in stat1.lower() and "alone" not in stat0.lower(), f"U4 the machine that works alone is marked: {stat1!r} / {stat0!r}")

    # U5: no other machine listed. The card is hidden then, but not while this machine works alone: a machine
    # that added this one by address can still send to it, and the box is how the switch is turned off again.
    u.on_machines({"machines": []})
    pump(u, 3)
    check(not u._machines_card.winfo_manager(), "U5 no machines listed, switch off: the Machines card is hidden")
    app.alone = True
    u.refresh_alone()
    pump(u, 3)
    check(bool(u._machines_card.winfo_manager()) and u._alone_box.winfo_ismapped(),
          "U5 no machines listed, working alone: the card with the box is shown")
    app.alone = False
    u.refresh_alone()
    pump(u, 3)
    check(not u._machines_card.winfo_manager(), "U5 switched off again: the card hides")

    close(u)
    print("\nall passed" if not FAILS else f"\n{len(FAILS)} FAILED")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
