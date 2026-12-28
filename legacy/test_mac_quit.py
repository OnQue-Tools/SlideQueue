"""
test_mac_quit.py — Quit means quit: Python's helper processes never become a second SlideQueue (1.16.0).

    python legacy/test_mac_quit.py

Reported 2026-12-27: "Slide queue on Mac won't quit. I try to quit it and it's popping back up." Reproduced
that day with the built app (build 6): after Quit a new SlideQueue process was there 0.3 s later, its
arguments `-B -S -I -c from multiprocessing.resource_tracker import main;main(6)`.

The library that drives SlideQueue's browser (undetected_chromedriver) makes a multiprocessing lock. For that,
Python on a Mac starts a helper (the "resource tracker") by running its own program again with those
arguments. In the built app the program is SlideQueue, which did not look at them and started as SlideQueue.
While the app runs, that copy finds the one-copy lock taken and leaves; at Quit the lock has just been let go
of, Python asks for its helper once more to clear the lock away, and this time the copy stays.

  1. Loading main.py hands Python's helper starts over (multiprocessing.freeze_support, which the app builder
     makes do the helper's work and exit) before anything else of SlideQueue is loaded.
  2. A start of the built program with interpreter arguments (-c, -m) is never a start of SlideQueue, whoever
     asked: it takes no lock, opens no window.
"""
from __future__ import annotations

import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

from testkit import run_tests  # noqa: E402

TRACKER = ["SlideQueue", "-B", "-S", "-I", "-c", "from multiprocessing.resource_tracker import main;main(6)"]


def test_pythons_helper_starts_are_handed_over_before_anything_else_loads():
    code = ("import sys, multiprocessing\n"
            f"sys.path[:0] = [{HERE!r}, {os.path.dirname(HERE)!r}]\n"
            "calls = []\n"
            "ours = ('ui', 'single_instance', 'customtkinter', 'tkinter', 'player', 'player_mac', 'sq_core')\n"
            "multiprocessing.freeze_support = lambda: calls.append([m for m in ours if m in sys.modules])\n"
            "import main\n"
            "print('CALLS', calls)\n")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120,
                         env={**os.environ, "APPDATA": os.path.join(HERE, "__no_such_settings__"),
                              "HOME": os.path.join(HERE, "__no_such_home__")})
    line = [ln for ln in out.stdout.splitlines() if ln.startswith("CALLS")]
    assert line, (out.stdout[-300:], out.stderr[-600:])
    assert line[0] == "CALLS [[]]", (
        f"{line[0]}: main.py must call multiprocessing.freeze_support() once, before it loads anything else")


def test_a_start_with_interpreter_arguments_is_not_a_start_of_slidequeue():
    import main
    assert main.helper_start(TRACKER, frozen=True) is True
    assert main.helper_start(["SlideQueue", "-m", "something"], frozen=True) is True
    assert main.helper_start(["SlideQueue"], frozen=True) is False
    assert main.helper_start(["SlideQueue", "--agent"], frozen=True) is False
    # from source the program is Python itself, which does its own helpers: nothing to guard
    assert main.helper_start(["main.py", "-c", "x"], frozen=False) is False


def test_such_a_start_takes_no_lock_and_opens_no_window():
    import main
    import single_instance
    taken = []
    real = (single_instance.acquire, single_instance.request_show, main.SlideQueueApp, sys.argv,
            getattr(sys, "frozen", None))
    single_instance.acquire = lambda name: taken.append(("acquire", name))
    single_instance.request_show = lambda name: taken.append(("show", name))
    main.SlideQueueApp = lambda: taken.append(("app",))
    sys.argv = list(TRACKER)
    sys.frozen = True
    try:
        main.main()
    finally:
        single_instance.acquire, single_instance.request_show, main.SlideQueueApp, sys.argv = real[:4]
        if real[4] is None:
            del sys.frozen
        else:
            sys.frozen = real[4]
    assert taken == [], taken


if __name__ == "__main__":
    sys.exit(run_tests(globals(), sys.argv[1:], "MAC-QUIT"))
