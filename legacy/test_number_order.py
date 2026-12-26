"""
test_number_order.py — numbered decks line up in number order, however they arrive.

    python legacy/test_number_order.py

Reported (2026-11-17): "numbered ppt should be set by number order". Every new deck went to the
END of the queue in arrival order: web uploads run side by side and land in whatever order they
finish, and a batch dropped into the watch folder was read in Windows' name order, where
"10 Closing" comes before "2 Keynote".

A deck is numbered when its file name starts with a number ("1 Intro", "02_Talk", "10. Closing").

  1. numbered decks arriving in any order queue as 1, 2, 3, 10
  2. leading zeros and separators ("003", "02_", "1.", "10-") count as plain numbers
  3. decks without a number keep their place (added at the end); a numbered deck that has no
     higher number queued goes right after the last lower one, not after the unnumbered ones
  4. a numbered deck is never put in front of the current deck (Next must still reach it); the
     current deck stays current
  5. URLs and unnumbered files still go to the end
  6. CommandCore.add reports the index the deck actually landed at
  7. watch folder: its file list is in number order, and a batch of numbered files dropped in
     at once queues in number order
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.environ.get("SQ_PLAYER_DIR", HERE), os.path.dirname(HERE)]
DECKS = os.path.join(os.path.abspath(os.sep), "decks")     # C:\decks on Windows, /decks on the Mac

from playlist import Playlist  # noqa: E402

results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok)))
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}{('  ' + detail) if detail else ''}", flush=True)


def names(pl):
    return [it.display_name for it in pl.items]


def add_all(pl, files):
    for f in files:
        pl.add(os.path.join(DECKS, f))
    return names(pl)


print("test_number_order", flush=True)

# 1
pl = Playlist()
got = add_all(pl, ["10 Closing.pptx", "2 Keynote.pptx", "1 Welcome.pptx", "3 Panel.pdf"])
check("1. numbered decks arriving 10, 2, 1, 3 queue as 1, 2, 3, 10",
      got == ["1 Welcome.pptx", "2 Keynote.pptx", "3 Panel.pdf", "10 Closing.pptx"], f"{got}")

# 2
pl = Playlist()
got = add_all(pl, ["10-Close.pptx", "003 Talk.pptx", "02_Intro.pptx", "1. Doors.pptx"])
check("2. leading zeros and separators count as plain numbers",
      got == ["1. Doors.pptx", "02_Intro.pptx", "003 Talk.pptx", "10-Close.pptx"], f"{got}")

# 3
pl = Playlist()
got = add_all(pl, ["Walk-in loop.pdf", "3 Panel.pptx", "1 Welcome.pptx", "Walk-out.pdf",
                   "2 Keynote.pptx", "4 Awards.pptx"])
check("3. unnumbered decks keep their place; numbered ones line up between them",
      got == ["Walk-in loop.pdf", "1 Welcome.pptx", "2 Keynote.pptx", "3 Panel.pptx", "4 Awards.pptx",
              "Walk-out.pdf"], f"{got}")

# 4
pl = Playlist()
add_all(pl, ["1 Welcome.pptx", "2 Keynote.pptx", "3 Panel.pptx", "10 Closing.pptx"])
pl.set_current(2)                                   # "3 Panel" has been armed
got = add_all(pl, ["5 Sponsor.pptx", "1b Late welcome.pptx"])
cur = pl.current()
check("4. a deck numbered below the current one goes right after it, never in front",
      got == ["1 Welcome.pptx", "2 Keynote.pptx", "3 Panel.pptx", "1b Late welcome.pptx",
              "5 Sponsor.pptx", "10 Closing.pptx"], f"{got}")
nxt = pl.advance()
check("   ...the current deck stays current, and Next reaches the new deck",
      cur is not None and cur.display_name == "3 Panel.pptx"
      and nxt is not None and nxt.display_name == "1b Late welcome.pptx",
      f"current {cur!r}, next {nxt!r}")
pl = Playlist()
add_all(pl, ["1 Welcome.pptx", "2 Keynote.pptx"])
pl.set_current(1)
got = add_all(pl, ["0 Pre-show.pptx"])
check("   ...also when it is the lowest number of all",
      got == ["1 Welcome.pptx", "2 Keynote.pptx", "0 Pre-show.pptx"] and pl.current_index == 1,
      f"{got}, current {pl.current_index}")

# 5
pl = Playlist()
add_all(pl, ["2 Keynote.pptx"])
pl.add("https://docs.google.com/presentation/d/abc")
got = add_all(pl, ["Notes.pdf", "1 Welcome.pptx"])
check("5. URLs and unnumbered files go to the end; numbered ones still line up",
      got == ["1 Welcome.pptx", "2 Keynote.pptx", "https://docs.google.com/presentation/d/abc",
              "Notes.pdf"], f"{got}")

# 6
from sq_core import CommandCore  # noqa: E402

pl = Playlist()
core = CommandCore(pl, lambda fn: fn(), open_item=lambda it: None, close_current=lambda: None,
                   slide=lambda a, n: None)
core.add(os.path.join(DECKS, "2 Keynote.pptx"))
core.add(os.path.join(DECKS, "3 Panel.pptx"))
res = core.add(os.path.join(DECKS, "1 Welcome.pptx"))
check("6. CommandCore.add reports where the deck landed", res.get("index") == 0, f"{res}")

# 7
from watch_folder import WatchFolder  # noqa: E402

tmp = tempfile.mkdtemp(prefix="sq_numorder_")
try:
    for f in ["10 Closing.pptx", "2 Keynote.pptx", "1 Welcome.pptx", "3 Panel.pdf", "Walk-in.pdf"]:
        with open(os.path.join(tmp, f), "wb") as fh:
            fh.write(b"deck")
    pl = Playlist()

    class _Core:
        def add(self, path, source="", provenance=""):
            pl.add(path, source=provenance)

        def is_queued(self, path):
            return pl.find_by_path(path) is not None

        def notify_folder_changed(self):      # a poll that changed the listing publishes it
            pass

    w = WatchFolder(_Core(), lambda fn: fn(), stable_polls=2)
    w._folder = tmp                       # point it at the folder without starting its thread
    w._poll_once()
    w._poll_once()
    listing = [f["filename"] for f in w.list_files()]
    check("7. the watch folder lists its files in number order",
          listing == ["1 Welcome.pptx", "2 Keynote.pptx", "3 Panel.pdf", "10 Closing.pptx", "Walk-in.pdf"],
          f"{listing}")
    got = names(pl)
    check("   ...and a batch dropped in at once queues in number order",
          [n for n in got if n[0].isdigit()] == ["1 Welcome.pptx", "2 Keynote.pptx", "3 Panel.pdf",
                                                 "10 Closing.pptx"] and len(got) == 5, f"{got}")
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print()
ok = all(v for _, v in results)
print(f"NUMBER-ORDER {'PASS' if ok else 'FAIL'}: {sum(v for _, v in results)}/{len(results)}", flush=True)
sys.exit(0 if ok else 1)
