"""
test_day_folders.py — one folder per show day inside the watch folder, and the day picker (1.10.0).

    python legacy/test_day_folders.py              (all tests)
    python legacy/test_day_folders.py test_name …  (some)

  D1  POST /days/set {show, days}: OnQue Room Control names the show; this PC makes <watch folder>/<show>/
      and a folder per day inside it. Asked again, nothing is duplicated and a new day is added. Only the
      Room Control token opens it.
  D2  The watch folder stays the parent. Decks loose in it keep working: they are "Unsorted", and a PC
      that has loose decks stays on Unsorted when the day folders first arrive.
  D3  Picking a day changes only the queue on screen: the deck on air stays live and stays listed, with
      its day. Arm works from any day; a deck of another day leaves the queue once it is no longer live.
  D4  Every day's files are reported (state.tree), so Room Control sees a day this PC is not showing.
  D5  A pick from outside (Room Control's day switch) is refused while a deck is on air.
  D6  A new show gets its own folder and the picker moves to it; the old show's folder is left alone.
  D7  The file endpoints reach a day's folder by its path: rename, download, copy-in, move.
  D8  The show and the picked day survive a restart.
  D9  POST /folder/clean: a whole day's files, or single decks, deleted from disk; the deck on screen is
      kept; the space freed is reported. GET /days/usage: what each show and day holds.
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import time
from urllib.parse import quote

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except AttributeError:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

from playlist import DeckState                                              # noqa: E402
from test_machines import wait                                              # noqa: E402
from test_room_files import (Side, TOKEN, get, post, request, upload_to,    # noqa: E402
                             queue_names, live_name)

SHOW = "כנס בקר 2026-12-21"
D1, D2, D3 = "2026-12-21", "2026-12-22", "2026-12-23"
A1, A2 = "09-00_פתיחה.pptx", "10-30_Keynote.pdf"
B1 = "09-00_בוקר.pptx"


def write(folder, name, size=500, fill=b"A"):
    with open(os.path.join(folder, name), "wb") as f:
        f.write(fill * size)


def make_root(*loose) -> str:
    root = tempfile.mkdtemp(prefix="sq_days_")
    for i, n in enumerate(loose):
        write(root, n, fill=bytes([70 + i]))
    return root


def day_dir(root, day, show=SHOW) -> str:
    return os.path.join(root, show, day)


def days(side) -> dict:
    return side.status().get("days") or {}


def tree(side, day) -> list:
    return [f["filename"] for f in (side.status().get("tree") or {}).get(day, [])]


def set_show(side, show=SHOW, dlist=(D1, D2, D3), **more):
    return post(side.port, "/days/set", {"show": show, "days": list(dlist), **more})


def filled(today=D1, loose=()):
    """A PC on a show with decks in two days, the picker on *today*."""
    root = make_root(*loose)
    for day, names in ((D1, (A1, A2)), (D2, (B1,))):
        os.makedirs(day_dir(root, day))
        for i, n in enumerate(names):
            write(day_dir(root, day), n, fill=bytes([65 + i]))
    side = Side(folder=root, today=lambda: today)
    st, res = set_show(side)
    assert st == 200 and res["ok"], (st, res)
    return root, side


def close(side, *dirs):
    side.close()
    for d in dirs:
        shutil.rmtree(d, ignore_errors=True)


# ----------------------------------------------------------------------
# D1
# ----------------------------------------------------------------------

def test_days_set_makes_the_show_folder_and_a_folder_per_day():
    root = make_root()
    side = Side(folder=root, today=lambda: D2)
    try:
        assert side.status().get("days") is None, side.status().get("days")      # nothing until a show is named
        st, res = set_show(side, dlist=(D1, D2))
        assert st == 200 and res["ok"], (st, res)
        assert sorted(os.listdir(os.path.join(root, SHOW))) == [".onque-show", D1, D2]
        wait(lambda: days(side).get("list") == [D1, D2], "the days are listed")
        d = days(side)
        assert d["show"] == SHOW and d["day"] == D2, d                            # today's folder
        assert os.path.samefile(d["dirs"][D1], day_dir(root, D1)) and os.path.samefile(d["dirs"][""], root), d
        assert os.path.samefile(side.status()["watch_folder"], root)             # the parent, as chosen
        # asked again with one more day: the same folders, one added
        write(day_dir(root, D1), A1)
        st, res = set_show(side)
        assert st == 200, (st, res)
        assert sorted(os.listdir(os.path.join(root, SHOW))) == [".onque-show", D1, D2, D3]
        assert os.listdir(day_dir(root, D1)) == [A1]
        assert [n for n in os.listdir(root)] == [SHOW], os.listdir(root)
        wait(lambda: days(side).get("list") == [D1, D2, D3], "the new day is listed")
        assert days(side)["day"] == D2                                           # the picker stayed
    finally:
        close(side, root)


def test_days_set_needs_the_room_control_token_and_plain_names():
    root = make_root()
    side = Side(folder=root, extra_tokens=("OLDTOKEN",))
    try:
        st, res = post(side.port, "/days/set", {"show": SHOW, "days": [D1]}, token="OLDTOKEN")
        assert st == 401, (st, res)
        for bad in ({"show": "..", "days": [D1]}, {"show": "a/b", "days": [D1]}, {"show": SHOW, "days": ["x\\y"]},
                    {"show": "", "days": [D1]}, {"show": SHOW, "days": "2026"}, {"show": SHOW, "days": [".."]}):
            st, res = post(side.port, "/days/set", bad)
            assert st == 400 and not res["ok"], (bad, st, res)
        assert os.listdir(root) == [], os.listdir(root)
    finally:
        close(side, root)


def test_no_watch_folder_no_day_folders():
    side = Side()
    try:
        st, res = set_show(side)
        assert st == 400 and "folder" in res["error"], (st, res)
    finally:
        side.close()


# ----------------------------------------------------------------------
# D2
# ----------------------------------------------------------------------

def test_loose_decks_stay_queued_under_unsorted_when_the_day_folders_arrive():
    root = make_root(A1, A2)
    side = Side(folder=root, today=lambda: D1)
    try:
        wait(lambda: queue_names(side) == [A1, A2], "the loose decks are queued")
        st, res = set_show(side)
        assert st == 200, (st, res)
        wait(lambda: days(side).get("list") == [D1, D2, D3], "days listed")
        assert days(side)["day"] == "", days(side)                                # Unsorted: the queue is untouched
        assert queue_names(side) == [A1, A2], queue_names(side)
        assert [f["filename"] for f in side.status()["folder"]] == [A1, A2]
        assert tree(side, "") == [A1, A2] and tree(side, D1) == [], side.status().get("tree")
        assert days(side)["loose"] == 2, days(side)
    finally:
        close(side, root)


def test_with_no_loose_decks_the_picker_goes_to_today_or_the_next_day():
    for today, want in ((D2, D2), ("2026-12-01", D1), ("2027-01-05", D1)):
        root = make_root()
        side = Side(folder=root, today=lambda t=today: t)
        try:
            st, res = set_show(side)
            assert st == 200 and res["day"] == want, (today, st, res)
        finally:
            close(side, root)


# ----------------------------------------------------------------------
# D3
# ----------------------------------------------------------------------

def test_picking_a_day_changes_only_the_queue_on_screen():
    root, side = filled()
    try:
        wait(lambda: queue_names(side) == [A1, A2], "day 1 queued")
        assert days(side)["day"] == D1
        assert side.core.call(lambda: side.core.arm(0))["ok"]
        wait(lambda: live_name(side) == A1, "the first deck is live")
        res = side.core.call(lambda: side.days.pick(D2, source="local"))
        assert res["ok"], res
        wait(lambda: queue_names(side) == [A1, B1], "day 2 on screen, the live deck kept")
        s = side.status()
        assert live_name(side) == A1 and s["live_state"] == DeckState.LIVE, s
        assert [q.get("day") for q in s["queue"]] == [D1, D2], s["queue"]         # the badge's day
        assert [f["filename"] for f in s["folder"]] == [B1], s["folder"]
        assert s["days"]["day"] == D2
        # back to day 1: its decks again, each once, the live one still live
        assert side.core.call(lambda: side.days.pick(D1, source="local"))["ok"]
        wait(lambda: queue_names(side) == [A1, A2], "day 1 again")
        assert live_name(side) == A1
        assert side.core.call(lambda: side.core.next())["ok"]
        wait(lambda: live_name(side) == A2, "Next goes on in day 1")
    finally:
        close(side, root)


def test_arm_works_from_any_day_and_the_other_days_deck_leaves_when_it_is_no_longer_live():
    root, side = filled(today=D2)
    try:
        wait(lambda: queue_names(side) == [B1], "day 2 queued")
        # from outside, by name and day (Room Control), while this PC shows day 2
        st, res = post(side.port, "/deck/arm", {"filename": A2, "day": D1})
        assert st == 200 and res["ok"], (st, res)
        wait(lambda: live_name(side) == A2, "day 1's deck is live")
        s = side.status()
        live = s["queue"][s["active_index"]]
        assert live["day"] == D1 and s["days"]["day"] == D2, (live, s["days"])
        assert sorted(queue_names(side)) == sorted([A2, B1])
        # a name that is in no such day folder
        st, res = post(side.port, "/deck/arm", {"filename": B1, "day": D1})
        assert not res["ok"] and "no such file" in res["error"], res
        st, res = post(side.port, "/deck/arm", {"filename": A1, "day": "2030-01-01"})
        assert not res["ok"], res
        # today's deck next: the other day's deck is gone from the queue
        st, res = post(side.port, "/deck/arm", {"filename": B1})
        assert res["ok"], res
        wait(lambda: live_name(side) == B1, "day 2's deck is live")
        assert queue_names(side) == [B1], queue_names(side)
        # the same name in two days: the day says which
        write(day_dir(root, D1), B1, size=900, fill=b"Z")
        wait(lambda: B1 in tree(side, D1), "the twin is listed")
        st, res = post(side.port, "/deck/disarm", {})
        st, res = post(side.port, "/deck/arm", {"filename": B1, "day": D1})
        assert res["ok"], res
        wait(lambda: live_name(side) == B1, "live")
        s = side.status()
        assert s["queue"][s["active_index"]]["day"] == D1, s["queue"]
    finally:
        close(side, root)


# ----------------------------------------------------------------------
# D4
# ----------------------------------------------------------------------

def test_a_deck_sent_to_another_days_folder_is_listed_there_and_not_queued():
    root, side = filled()
    try:
        wait(lambda: queue_names(side) == [A1, A2], "day 1 queued")
        st, res = upload_to(side.port, day_dir(root, D3), "11-00_Closing.pptx", b"C" * 800)
        assert st == 200, (st, res)
        wait(lambda: tree(side, D3) == ["11-00_Closing.pptx"], "listed under its day")
        f = side.status()["tree"][D3][0]
        assert f["size"] == 800 and f["day"] == D3, f
        wait(lambda: side.status()["tree"][D3][0]["ready"] and side.status()["tree"][D3][0]["sha256"], "fingerprinted")
        assert queue_names(side) == [A1, A2], queue_names(side)
        assert [f["filename"] for f in side.status()["folder"]] == [A1, A2]
        # and a loose deck dropped in the watch folder while a day is on screen: Unsorted, not queued
        write(root, "loose.pptx")
        wait(lambda: tree(side, "") == ["loose.pptx"], "the loose deck is listed")
        time.sleep(1.2)
        assert queue_names(side) == [A1, A2], queue_names(side)
        assert days(side)["loose"] == 1
    finally:
        close(side, root)


# ----------------------------------------------------------------------
# D5
# ----------------------------------------------------------------------

def test_a_pick_from_outside_is_refused_while_a_deck_is_on_air():
    root, side = filled()
    try:
        wait(lambda: queue_names(side) == [A1, A2], "day 1 queued")
        st, res = post(side.port, "/days/pick", {"day": "2030-01-01"})
        assert st == 404 and not res["ok"], (st, res)
        st, res = post(side.port, "/days/pick", {"day": D2})
        assert st == 200 and res["ok"] and res["day"] == D2, (st, res)
        wait(lambda: queue_names(side) == [B1], "day 2 on screen")
        assert side.core.call(lambda: side.core.arm(0))["ok"]
        wait(lambda: live_name(side) == B1, "live")
        st, res = post(side.port, "/days/pick", {"day": D1})
        assert st == 409 and "on air" in res["error"], (st, res)
        assert days(side)["day"] == D2 and queue_names(side) == [B1]
        st, res = post(side.port, "/days/pick", {"day": ""})                      # Unsorted
        assert st == 409, (st, res)
        post(side.port, "/deck/disarm", {})
        st, res = post(side.port, "/days/pick", {"day": D1})
        assert st == 200 and res["ok"], (st, res)
    finally:
        close(side, root)


# ----------------------------------------------------------------------
# D6
# ----------------------------------------------------------------------

def test_a_new_show_gets_its_own_folder_and_the_old_one_is_left_alone():
    root, side = filled()
    new = "Next show 2027-01-10"
    try:
        wait(lambda: queue_names(side) == [A1, A2], "day 1 queued")
        st, res = post(side.port, "/days/set", {"show": new, "days": ["2027-01-10", "2027-01-11"]})
        assert st == 200 and res["ok"], (st, res)
        wait(lambda: days(side).get("show") == new and days(side).get("list") == ["2027-01-10", "2027-01-11"], "the new show")
        assert days(side)["day"] == "2027-01-10", days(side)
        wait(lambda: queue_names(side) == [], "the old show's decks left the queue")
        assert sorted(os.listdir(day_dir(root, D1))) == sorted([A1, A2])          # nothing deleted
        assert sorted(os.listdir(root)) == sorted([SHOW, new])
        assert set(side.status()["tree"]) == {"", "2027-01-10", "2027-01-11"}, side.status()["tree"]
        st, usage = get(side.port, "/days/usage")
        assert st == 200 and [(s["show"], s["current"]) for s in usage["shows"]] == [(new, True), (SHOW, False)] \
            or [(s["show"], s["current"]) for s in usage["shows"]] == [(SHOW, False), (new, True)], usage
    finally:
        close(side, root)


# ----------------------------------------------------------------------
# D7
# ----------------------------------------------------------------------

def test_rename_download_and_copy_in_reach_a_day_folder_by_its_path():
    root, side = filled()
    stick = tempfile.mkdtemp(prefix="sq_stick_")
    try:
        wait(lambda: queue_names(side) == [A1, A2] and tree(side, D2) == [B1], "read")
        d2 = day_dir(root, D2)
        st, res = post(side.port, "/folder/rename", {"dir": d2, "from": B1, "to": "09-15_בוקר.pptx"})
        assert st == 200 and res["ok"], (st, res)
        assert os.listdir(d2) == ["09-15_בוקר.pptx"]
        wait(lambda: tree(side, D2) == ["09-15_בוקר.pptx"], "listed under its new name")
        st, body = get(side.port, "/folder/file?name=" + quote("09-15_בוקר.pptx") + "&dir=" + quote(d2))
        assert st == 200 and body == b"A" * 500, (st, body[:20])
        st, body = get(side.port, "/folder/file?name=" + quote("09-15_בוקר.pptx"))  # not in the day on screen
        assert st == 404, st
        write(stick, "USB talk.pptx", size=300, fill=b"U")
        st, res = post(side.port, "/folder/import", {"path": os.path.join(stick, "USB talk.pptx"), "dir": d2})
        assert st == 200 and res["ok"], (st, res)
        wait(lambda: "USB talk.pptx" in tree(side, D2), "copied into day 2")
        assert sorted(os.listdir(day_dir(root, D1))) == sorted([A1, A2])
        assert queue_names(side) == [A1, A2]
        # without a dir: the day on screen, as before
        st, res = post(side.port, "/folder/rename", {"from": A2, "to": "10-45_Keynote.pdf"})
        assert st == 200, (st, res)
        assert sorted(os.listdir(day_dir(root, D1))) == sorted([A1, "10-45_Keynote.pdf"])
        wait(lambda: queue_names(side) == [A1, "10-45_Keynote.pdf"], "the queue keeps it under the new name")
        st, res = request(side.port, "POST", "/folder/upload?name=" + quote("12-00_Late.pptx"), raw=b"L" * 200,
                          headers={"Content-Type": "application/octet-stream"})
        assert st == 200, (st, res)
        assert "12-00_Late.pptx" in os.listdir(day_dir(root, D1))
    finally:
        close(side, root, stick)


def test_a_deck_moves_from_one_day_to_another():
    root, side = filled()
    try:
        wait(lambda: queue_names(side) == [A1, A2] and tree(side, D2) == [B1], "read")
        d1, d2 = day_dir(root, D1), day_dir(root, D2)
        st, res = post(side.port, "/folder/move", {"filename": A2, "from": d1, "to": d2})
        assert st == 200 and res["ok"], (st, res)
        assert os.listdir(d1) == [A1] and sorted(os.listdir(d2)) == sorted([A2, B1])
        wait(lambda: queue_names(side) == [A1], "it left the queue with its day")
        wait(lambda: tree(side, D1) == [A1] and sorted(tree(side, D2)) == sorted([A2, B1]), "listed where it is")
        assert not side.status()["queue"][0]["file_missing"]
        # into the day on screen: queued there
        st, res = post(side.port, "/folder/move", {"filename": B1, "from": d2, "to": d1})
        assert st == 200, (st, res)
        wait(lambda: sorted(queue_names(side)) == sorted([A1, B1]), "queued in the day on screen")
        # a loose deck into a day, under the name asked for
        write(root, "loose.pptx")
        wait(lambda: tree(side, "") == ["loose.pptx"], "loose listed")
        st, res = post(side.port, "/folder/move", {"filename": "loose.pptx", "from": root, "to": d2, "as": "11-00_loose.pptx"})
        assert st == 200 and res["filename"] == "11-00_loose.pptx", (st, res)
        assert sorted(os.listdir(d2)) == sorted([A2, "11-00_loose.pptx"]) and "loose.pptx" not in os.listdir(root)
        # refused: a name taken there, the deck on screen, a folder outside the watch folder, no such file
        write(d1, A2)
        st, res = post(side.port, "/folder/move", {"filename": A2, "from": d1, "to": d2})
        assert st == 409 and res["error"] == "exists", (st, res)
        os.remove(os.path.join(d1, A2))
        assert side.core.call(lambda: side.core.arm_file(A1))["ok"]
        wait(lambda: live_name(side) == A1, "live")
        st, res = post(side.port, "/folder/move", {"filename": A1, "from": d1, "to": d2})
        assert st == 409 and res["error"].startswith("in use"), (st, res)
        other = tempfile.mkdtemp(prefix="sq_other_")
        try:
            st, res = post(side.port, "/folder/move", {"filename": B1, "from": d1, "to": other})
            assert st == 400, (st, res)
        finally:
            shutil.rmtree(other, ignore_errors=True)
        st, res = post(side.port, "/folder/move", {"filename": "nope.pptx", "from": d1, "to": d2})
        assert st == 404, (st, res)
        st, res = post(side.port, "/folder/move", {"filename": B1, "from": d1, "to": d2}, token="")
        assert st == 401, (st, res)
    finally:
        close(side, root)


# ----------------------------------------------------------------------
# D8
# ----------------------------------------------------------------------

def test_the_show_and_the_picked_day_survive_a_restart():
    root, side = filled()
    try:
        wait(lambda: queue_names(side) == [A1, A2], "day 1 queued")
        assert side.core.call(lambda: side.days.pick(D2, source="local"))["ok"]
        saved = dict(side.days_saved[-1])
        assert saved == {"show": SHOW, "day": D2}, side.days_saved
    finally:
        side.close()
    again = Side(folder=root, days=saved, today=lambda: D1)
    try:
        wait(lambda: queue_names(again) == [B1], "day 2 queued after the restart")
        assert days(again)["show"] == SHOW and days(again)["day"] == D2
    finally:
        close(again, root)


# ----------------------------------------------------------------------
# D9
# ----------------------------------------------------------------------

def test_clean_a_whole_day_frees_the_space_and_keeps_the_deck_on_screen():
    root, side = filled()
    try:
        wait(lambda: queue_names(side) == [A1, A2] and tree(side, D2) == [B1], "read")
        d1, d2 = day_dir(root, D1), day_dir(root, D2)
        write(d1, "notes.mp4", size=3000)
        st, usage = get(side.port, "/days/usage")
        assert st == 200 and usage["ok"], (st, usage)
        show = usage["shows"][0]
        assert show["show"] == SHOW and show["current"] is True, show
        assert {d["day"]: (d["files"], d["bytes"]) for d in show["days"]} == {D1: (3, 4000), D2: (1, 500), D3: (0, 0)}, show
        assert usage["free"] > 0 and usage["loose"] == {"files": 0, "bytes": 0}, usage
        # single decks
        st, res = post(side.port, "/folder/clean", {"dir": d1, "filenames": [A2, "not there.pptx"]})
        assert st == 200 and res["ok"] and res["deleted"] == [A2] and res["freed"] == 500, (st, res)
        assert res["kept"] == [{"filename": "not there.pptx", "error": "no such file"}], res
        wait(lambda: queue_names(side) == [A1], "the cleaned deck left the queue")
        # the whole day, with a deck on screen: that one stays
        assert side.core.call(lambda: side.core.arm_file(A1))["ok"]
        wait(lambda: live_name(side) == A1, "live")
        st, res = post(side.port, "/folder/clean", {"dir": d1})
        assert st == 200 and res["deleted"] == ["notes.mp4"] and res["freed"] == 3000, (st, res)
        assert res["kept"] == [{"filename": A1, "error": "in use: clear the screen first"}], res
        assert os.listdir(d1) == [A1]
        # another day while day 1 is on air
        st, res = post(side.port, "/folder/clean", {"dir": d2})
        assert st == 200 and res["deleted"] == [B1] and res["freed"] == 500 and res["kept"] == [], (st, res)
        assert os.path.isdir(d2) and os.listdir(d2) == []                         # this show's folder stays
        wait(lambda: tree(side, D2) == [], "day 2 is empty")
        # refused: outside the watch folder, no token
        other = tempfile.mkdtemp(prefix="sq_other_")
        try:
            write(other, "x.pptx")
            st, res = post(side.port, "/folder/clean", {"dir": other})
            assert st == 400 and os.listdir(other) == ["x.pptx"], (st, res)
        finally:
            shutil.rmtree(other, ignore_errors=True)
        st, res = post(side.port, "/folder/clean", {"dir": d1}, token="")
        assert st == 401, (st, res)
    finally:
        close(side, root)


def test_cleaning_an_old_show_removes_its_empty_folders():
    root, side = filled()
    new = "Next show 2027-01-10"
    try:
        wait(lambda: queue_names(side) == [A1, A2], "day 1 queued")
        st, res = post(side.port, "/days/set", {"show": new, "days": ["2027-01-10"]})
        assert st == 200, (st, res)
        wait(lambda: days(side).get("show") == new, "the new show")
        for day in (D1, D2, D3):
            st, res = post(side.port, "/folder/clean", {"dir": day_dir(root, day), "remove_folder": True})
            assert st == 200 and res["ok"], (st, res)
        assert os.listdir(root) == [new], os.listdir(root)                        # the old show is gone, whole
        st, res = post(side.port, "/folder/clean", {"dir": day_dir(root, "2027-01-10", new), "remove_folder": True})
        assert st == 200 and os.path.isdir(day_dir(root, "2027-01-10", new)), (st, res)   # never this show's
        # loose decks can be cleaned too, the watch folder itself is never removed
        write(root, "loose.pptx", size=100)
        st, res = post(side.port, "/folder/clean", {"dir": root, "remove_folder": True})
        assert st == 200 and res["deleted"] == ["loose.pptx"] and os.path.isdir(root), (st, res)
        assert os.listdir(root) == [new]
    finally:
        close(side, root)


# ======================================================================

def main(argv) -> int:
    tests = [(n, f) for n, f in globals().items() if n.startswith("test_") and callable(f)]
    if argv:
        tests = [(n, f) for n, f in tests if n in argv]
    passed = failed = 0
    for name, fn in tests:
        t0 = time.time()
        try:
            fn()
        except Exception as exc:                                   # noqa: BLE001
            failed += 1
            print(f"FAIL {name}: {type(exc).__name__}: {exc}", flush=True)
        else:
            passed += 1
            print(f"ok   {name}  ({time.time() - t0:.1f} s)", flush=True)
    print(f"\nDAY-FOLDERS {'PASS' if not failed else 'FAIL'}: {passed}/{passed + failed}", flush=True)
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
