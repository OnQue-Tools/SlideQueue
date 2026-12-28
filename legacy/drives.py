"""
drives.py — this PC's drives and folders, for OnQue Room Control's file browser (M2).

list_drives() names the local, USB, network and CD drives with their label and free space (a drive
with no media in it is skipped). On a Mac (1.16.0) they are the volumes under /Volumes. browse() lists one folder's sub-folders, decks and other files, never
hidden or system entries, PowerPoint's "~$" lock files or SlideQueue's own ".…uploading" temp files.
"""
from __future__ import annotations

import os
import stat
import subprocess
import sys
from typing import Optional

from playlist import DECK_EXTS, file_type, kept_out, name_order   # noqa: F401  (DECK_EXTS: used by others)

_KINDS = {2: "removable", 3: "fixed", 4: "network", 5: "cdrom", 6: "fixed"}   # 6: a RAM disk
_HIDDEN = getattr(stat, "FILE_ATTRIBUTE_HIDDEN", 0x2) | getattr(stat, "FILE_ATTRIBUTE_SYSTEM", 0x4)
_MAC_HIDDEN = 0x8000                                       # UF_HIDDEN


class _Kernel:
    """The four Windows calls list_drives needs (ctypes, no dependency)."""

    def __init__(self):
        import ctypes
        self._ct = ctypes
        self._k = ctypes.windll.kernel32
        self._k.SetErrorMode(0x0001 | 0x8000)   # no "insert a disk" box for an empty drive

    def logical_drives(self) -> int:
        return int(self._k.GetLogicalDrives())

    def drive_type(self, root: str) -> int:
        return int(self._k.GetDriveTypeW(root))

    def volume_label(self, root: str) -> Optional[str]:
        """The label ('' when none), or None when the drive has no media."""
        ct = self._ct
        buf = ct.create_unicode_buffer(261)
        ok = self._k.GetVolumeInformationW(ct.c_wchar_p(root), buf, 261, None, None, None, None, 0)
        return buf.value if ok else None

    def free_space(self, root: str) -> tuple:
        ct = self._ct
        free, total = ct.c_ulonglong(0), ct.c_ulonglong(0)
        if not self._k.GetDiskFreeSpaceExW(ct.c_wchar_p(root), ct.byref(free), ct.byref(total), None):
            return 0, 0
        return int(free.value), int(total.value)


# ── a Mac (1.16.0): its drives are the volumes under /Volumes ───────────────────────────────────────────────
_MAC_NETWORK = ("smbfs", "afpfs", "nfs", "webdav", "ftp")
_MAC_DISC = ("cd9660", "udf", "cddafs")
_MAC_OWN = ("apfs", "hfs")                        # a disk formatted for a Mac: a second disk, not a stick


class _Volumes:
    """The four things list_drives needs of a Mac (no dependency)."""

    def names(self) -> list:
        return os.listdir("/Volumes")

    def real(self, path: str) -> str:
        return os.path.realpath(path)

    def mounts(self) -> dict:
        """{mount point: "smbfs, nodev, …"}, from `mount`: "//u@host/share on /Volumes/share (smbfs, nodev, …)"."""
        out = {}
        try:
            text = subprocess.run(["/sbin/mount"], capture_output=True, text=True, timeout=5).stdout
        except (OSError, subprocess.SubprocessError):
            return out
        for line in text.splitlines():
            head, sep, tail = line.rpartition(" (")
            where = head.partition(" on ")[2]
            if sep and where:
                out[where] = tail.rstrip(" )")
        return out

    def space(self, path: str) -> tuple:
        st = os.statvfs(path)
        return int(st.f_bavail * st.f_frsize), int(st.f_blocks * st.f_frsize)


def _mac_drives(volumes) -> list:
    """The startup disk first (its folder is "/"), then the other volumes by name. Left out: a volume that is
    hidden, one Finder does not show (macOS's own, "nobrowse"), one that cannot be read (not ready, pulled)."""
    try:
        names = [n for n in volumes.names() if not kept_out(n)]
        mounts = volumes.mounts()
    except OSError:
        return [{"root": "/", "label": "", "kind": "fixed", "free": 0, "total": 0}]
    first, rest = [], []
    for name in sorted(names, key=name_order):
        try:
            real = volumes.real("/Volumes/" + name)
            free, total = volumes.space(real)
        except OSError:
            continue
        if real == "/":
            first.append({"root": "/", "label": name, "kind": "fixed", "free": free, "total": total})
            continue
        how = [w.strip() for w in str(mounts.get(real, "")).lower().split(",")]
        if "nobrowse" in how:
            continue
        fs = how[0]
        kind = ("network" if fs in _MAC_NETWORK else "cdrom" if fs in _MAC_DISC
                else "fixed" if fs in _MAC_OWN else "removable")
        rest.append({"root": real.rstrip("/") + "/", "label": name, "kind": kind, "free": free, "total": total})
    if not first:
        try:
            free, total = volumes.space("/")
        except OSError:
            free = total = 0
        first.append({"root": "/", "label": "", "kind": "fixed", "free": free, "total": total})
    return first + rest


def list_drives(kernel=None, platform: str = sys.platform, volumes=None) -> list:
    """[{"root": "E:\\", "label", "kind": fixed|removable|network|cdrom, "free", "total"}]. On a Mac the roots
    are "/" and "/Volumes/<name>/"."""
    if kernel is None:
        if platform == "darwin" or volumes is not None:
            return _mac_drives(volumes or _Volumes())
        if os.name != "nt":
            return [{"root": "/", "label": "", "kind": "fixed", "free": 0, "total": 0}]
        kernel = _Kernel()
    mask = kernel.logical_drives()
    out = []
    for i in range(26):
        if not mask & (1 << i):
            continue
        root = f"{chr(ord('A') + i)}:\\"
        kind = _KINDS.get(kernel.drive_type(root))
        if kind is None:
            continue                                  # unknown, or no root directory
        label = kernel.volume_label(root)
        if label is None:
            continue                                  # no media (an empty card reader or CD drive)
        free, total = kernel.free_space(root)
        out.append({"root": root, "label": label, "kind": kind, "free": free, "total": total})
    return out


def hidden(entry: os.DirEntry) -> bool:
    name = entry.name
    if kept_out(name):
        return True
    try:
        st = entry.stat(follow_symlinks=False)
    except OSError:
        return True
    if getattr(st, "st_flags", 0) & _MAC_HIDDEN:              # a Mac: what Finder does not show (~/Library, /private)
        return True
    return bool(getattr(st, "st_file_attributes", 0) & _HIDDEN)


def browse(path: str) -> dict:
    """One folder: {"path", "parent", "folders": [name], "decks": [{"filename", "size"}],
    "files": [{"filename", "size"}], "error"}. "files": what isn't a deck (1.9.0)."""
    path = os.path.abspath(path or "")
    parent = os.path.dirname(path)
    out = {"path": path, "parent": parent if parent and parent != path else None,
           "folders": [], "decks": [], "files": [], "error": None}
    folders, decks, files = [], [], []
    try:
        with os.scandir(path) as it:
            for entry in it:
                try:
                    if hidden(entry):
                        continue
                    if entry.is_dir():
                        folders.append(entry.name)
                    elif entry.is_file():
                        (files if file_type(entry.name) == "other" else decks).append(
                            {"filename": entry.name, "size": entry.stat().st_size})
                except OSError:
                    continue
    except OSError as exc:
        out["error"] = _reason(exc)
        return out
    out["folders"] = sorted(folders, key=name_order)
    out["decks"] = sorted(decks, key=lambda d: name_order(d["filename"]))
    out["files"] = sorted(files, key=lambda d: name_order(d["filename"]))
    return out


def plain_name(name) -> Optional[str]:
    """*name* if it is a plain file or folder name (no path, not '.'/'..'), else None."""
    if not isinstance(name, str):
        return None
    name = name.strip()
    if not name or name in (".", "..") or any(c in name for c in '/\\:*?"<>|') or len(name) > 255:
        return None
    return name


def create_folder(parent: str, name: str) -> tuple:
    """Make *parent*/*name*. → (status, answer)."""
    name = plain_name(name)
    if name is None:
        return 400, {"ok": False, "error": "not a folder name"}
    parent = os.path.abspath(parent or "")
    if not os.path.isdir(parent):
        return 404, {"ok": False, "error": "that folder can't be reached"}
    target = os.path.join(parent, name)
    if os.path.exists(target):
        return 409, {"ok": False, "error": "exists"}
    try:
        os.mkdir(target)
    except OSError as exc:
        return 500, {"ok": False, "error": _reason(exc)}
    return 200, {"ok": True, "path": target}


def _reason(exc: OSError) -> str:
    if isinstance(exc, FileNotFoundError):
        return "that folder can't be reached"
    if isinstance(exc, PermissionError):
        return "no permission to read that folder"
    return exc.strerror or str(exc)
