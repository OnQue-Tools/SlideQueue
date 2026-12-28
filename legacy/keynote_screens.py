"""
keynote_screens.py — tell Keynote which screens a show uses.

Keynote keeps its show screens in its preferences, PlaybackDisplayAllocations =
{ShowPlayback: [{Playback: <screen id>, PresenterDisplays: [<ids>], PrimaryPresenterDisplay: <id>}]}, with the
Mac's screen numbers (NSScreenNumber, monitors.MonitorInfo.screen_id). Rewriting it with `defaults export/import`
while Keynote runs, right before a show starts, puts the slides and presenter display on those screens (tested
on the owner's Mac, 2026-11-20). Only that one key is changed.

The presenter display's layout (1.16.0) is in the same settings, for every deck together:
KNMacPresenterDisplayConfigurationSets (per set: which items are shown, the notes size, dark notes, and each
item's place and size once one was moved) and KNMacPresenterDisplayActiveConfigurationSet. Measured with
Keynote 16.0 on the build Mac, 2026-12-26: Keynote writes a change there the moment it is made (a tick in
Customize Presenter Display, a drag, before OK), and a layout written from outside while Keynote runs is the
one its next show comes up with. read_view and write_view take and give those two keys whole, so a deck's
saved layout is exactly what Keynote wrote. PresenterDisplayConfigurations, which looks like a second copy,
is not written by Keynote 16 and is left alone.
"""
from __future__ import annotations

import json
import os
import plistlib
import subprocess

DOMAIN = "com.apple.Keynote"
KEY = "PlaybackDisplayAllocations"
DEFAULTS_TIMEOUT_S = 5.0
FULL_DISK_ACCESS = ("SlideQueue needs Full Disk Access to choose Keynote's screens: "
                    "System Settings → Privacy & Security → Full Disk Access")


VIEW_KEYS = {"sets": "KNMacPresenterDisplayConfigurationSets",
             "active": "KNMacPresenterDisplayActiveConfigurationSet"}
VIEW_NEEDS_ACCESS = ("SlideQueue needs Full Disk Access for Keynote's presenter display: "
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


# ── the presenter display's layout (1.16.0) ──────────────────────────────────

def _export(run) -> dict:
    """Keynote's settings. Raises NeedsFullDiskAccess when macOS holds the read, or answers with nothing."""
    try:
        done = run(["defaults", "export", DOMAIN, "-"], capture_output=True, timeout=DEFAULTS_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        raise NeedsFullDiskAccess(VIEW_NEEDS_ACCESS) from None
    try:
        prefs = plistlib.loads(done.stdout) if done.returncode == 0 and done.stdout else {}
    except Exception:
        prefs = {}
    if not prefs:                         # Keynote that has run has settings: nothing at all is a refused read
        raise NeedsFullDiskAccess(VIEW_NEEDS_ACCESS)
    return prefs


def _view_of(prefs: dict) -> dict:
    return {part: prefs.get(key) for part, key in VIEW_KEYS.items()}


def read_view(run=subprocess.run) -> dict:
    """The presenter display's layout as Keynote has it now: {"sets": its configuration sets, "active": the
    one in use}; both None for a Keynote whose layout was never touched. Plain lists, texts and numbers: it
    goes into SlideQueue's settings file as it is."""
    view = _view_of(_export(run))
    json.dumps(view)                      # raises for a value the settings file could not hold
    return view


def write_view(view: dict, run=subprocess.run) -> None:
    """Make *view* (as read_view gave it) Keynote's layout: its next show comes up with it. Only the two
    layout keys change; a part that is None is removed. Raises NeedsFullDiskAccess when it did not take."""
    prefs = _export(run)
    for part, key in VIEW_KEYS.items():
        if view.get(part) is None:
            prefs.pop(key, None)
        else:
            prefs[key] = view[part]
    try:
        done = run(["defaults", "import", DOMAIN, "-"], input=plistlib.dumps(prefs, fmt=plistlib.FMT_BINARY),
                   capture_output=True, timeout=DEFAULTS_TIMEOUT_S)
        if done.returncode != 0:
            raise OSError("could not write Keynote's presenter display: "
                          f"{(done.stderr or b'').decode(errors='replace').strip()}")
        for part, key in VIEW_KEYS.items():       # an import adds and replaces, it removes nothing
            if view.get(part) is None:
                run(["defaults", "delete", DOMAIN, key], capture_output=True, timeout=DEFAULTS_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        raise NeedsFullDiskAccess(VIEW_NEEDS_ACCESS) from None
    if _view_of(_export(run)) != {part: view.get(part) for part in VIEW_KEYS}:
        raise NeedsFullDiskAccess(VIEW_NEEDS_ACCESS)


# Keynote's own layout, while a deck's saved one is in Keynote: kept in a file so that it is given back even
# after a SlideQueue that was cut short in the middle of a show.

def remember_own(path: str, view: dict) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(view, fh)
    os.replace(tmp, path)


def pending_own(path: str):
    """The layout remember_own kept, or None (no file, or one that cannot be read)."""
    try:
        with open(path, encoding="utf-8") as fh:
            view = json.load(fh)
    except (OSError, ValueError):
        return None
    return view if isinstance(view, dict) and set(view) == set(VIEW_KEYS) else None


def forget_own(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass
