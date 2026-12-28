"""
testkit.py — the runner the plain test scripts share (same output as test_hardening.py).

    from testkit import run_tests, mac_only
    ...
    if __name__ == "__main__":
        sys.exit(run_tests(globals(), sys.argv[1:], "MAC-SHELL"))

`mac_only` marks a test that needs macOS (real NSScreen, AppleScript, a Keynote install): elsewhere it is
listed as skipped and not counted.
"""
from __future__ import annotations

import os
import sys
import time

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except AttributeError:
    pass


def mac_only(fn):
    fn.mac_only = True
    return fn


def windows_only(fn):
    """A test of the Windows player (player.py does not import elsewhere): skipped on a Mac."""
    fn.windows_only = True
    return fn


def mac_gui_only(fn):
    """A test that drives real apps (Apple events, windows): it runs only in the Mac's GUI session, which
    `./mac_dev.sh gui` provides (SQ_GUI=1). Over plain SSH macOS would block it on a permission prompt."""
    fn.mac_only = True
    fn.mac_gui_only = True
    return fn


def run_tests(namespace: dict, argv: list, label: str) -> int:
    tests = [(n, f) for n, f in namespace.items() if n.startswith("test_") and callable(f)]
    if argv:
        tests = [(n, f) for n, f in tests if n in argv]
    passed = failed = 0
    for name, fn in tests:
        if getattr(fn, "mac_only", False) and sys.platform != "darwin":
            print(f"skip {name} (Mac only)", flush=True)
            continue
        if getattr(fn, "windows_only", False) and sys.platform != "win32":
            print(f"skip {name} (Windows only)", flush=True)
            continue
        if getattr(fn, "mac_gui_only", False) and os.environ.get("SQ_GUI") != "1":
            print(f"skip {name} (Mac GUI session only: ./mac_dev.sh gui)", flush=True)
            continue
        t0 = time.time()
        try:
            fn()
        except Exception as exc:                                   # noqa: BLE001
            failed += 1
            print(f"FAIL {name}: {type(exc).__name__}: {exc}", flush=True)
        else:
            passed += 1
            print(f"ok   {name}  ({time.time() - t0:.1f} s)", flush=True)
    print(f"\n{label} {'PASS' if not failed else 'FAIL'}: {passed}/{passed + failed}", flush=True)
    return 0 if not failed else 1
