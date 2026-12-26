"""
keynote_screens.py — tell Keynote which screens a show uses.

Keynote keeps its show screens in its preferences, PlaybackDisplayAllocations =
{ShowPlayback: [{Playback: <screen id>, PresenterDisplays: [<ids>], PrimaryPresenterDisplay: <id>}]}, with the
Mac's screen numbers (NSScreenNumber, monitors.MonitorInfo.screen_id). Rewriting it with `defaults export/import`
while Keynote runs, right before a show starts, puts the slides and presenter display on those screens (tested
on the owner's Mac, 2026-11-20). Only that one key is changed.
"""
from __future__ import annotations

import plistlib
import subprocess

DOMAIN = "com.apple.Keynote"
KEY = "PlaybackDisplayAllocations"
DEFAULTS_TIMEOUT_S = 5.0
FULL_DISK_ACCESS = ("SlideQueue needs Full Disk Access to choose Keynote's screens: "
                    "System Settings → Privacy & Security → Full Disk Access")


class NeedsFullDiskAccess(OSError):
    """Keynote is sandboxed, so its settings sit in its container. Without Full Disk Access macOS holds every
    read on an "access data from other apps" box, and asks again each time (owner's Mac, 2026-11-21)."""


def targets(output_id: int, presenter_id: int, presenter_view: bool) -> tuple:
    """(slides screen, presenter screens) for a show. Presenter view off, or both on one screen → no presenter
    display."""
    if not presenter_view or presenter_id == output_id:
        return output_id, []
    return output_id, [presenter_id]


def allocations(output_id: int, presenter_ids: list) -> dict:
    entry = {"Playback": int(output_id), "PresenterDisplays": [int(i) for i in presenter_ids]}
    if presenter_ids:
        entry["PrimaryPresenterDisplay"] = int(presenter_ids[0])
    return {"ShowPlayback": [entry]}


def apply_to_plist(data: bytes, output_id: int, presenter_ids: list) -> bytes:
    """Keynote's exported preferences *data* with only the screen map replaced."""
    prefs = plistlib.loads(data) if data else {}
    prefs[KEY] = allocations(output_id, presenter_ids)
    return plistlib.dumps(prefs, fmt=plistlib.FMT_BINARY)


def write(output_id: int, presenter_ids: list, run=subprocess.run) -> None:
    """Rewrite Keynote's screen map (works while Keynote runs; the next show uses it). Raises
    NeedsFullDiskAccess when macOS holds the read on its permission box, and when the write did not take:
    macOS 27 without Full Disk Access answers the export with an empty list and the import with success, and
    changes nothing (build Mac, 2026-12-25), so the map is read back."""
    try:
        exported = run(["defaults", "export", DOMAIN, "-"], capture_output=True, timeout=DEFAULTS_TIMEOUT_S)
        data = exported.stdout if exported.returncode == 0 else b""
        done = run(["defaults", "import", DOMAIN, "-"], input=apply_to_plist(data, output_id, presenter_ids),
                   capture_output=True, timeout=DEFAULTS_TIMEOUT_S)
        if done.returncode == 0:
            back = run(["defaults", "export", DOMAIN, "-"], capture_output=True, timeout=DEFAULTS_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        raise NeedsFullDiskAccess(FULL_DISK_ACCESS) from None
    if done.returncode != 0:
        raise OSError(f"could not write Keynote's screens: {(done.stderr or b'').decode(errors='replace').strip()}")
    try:
        now = plistlib.loads(back.stdout).get(KEY) if back.returncode == 0 and back.stdout else None
    except Exception:
        now = None
    if now != allocations(output_id, presenter_ids):
        raise NeedsFullDiskAccess(FULL_DISK_ACCESS)
