"""
machine_id.py — this SlideQueue's id on the network (beacon, /status, OnQue Room Control).

Event PCs are often cloned from one disk image, which copies the saved id too. So the id remembers
the computer name it was made on ("id_host"), and a PC that now has a different name (each imaged PC
gets its own name when it is deployed) makes a fresh id. An id saved before this rule (no name
recorded) may have been copied to every PC made from an old image, so it is replaced once too.
"""
from __future__ import annotations

import sys
import uuid
from typing import Callable


def platform_name(platform: str = sys.platform) -> str:
    """The system this SlideQueue runs on, as /status and the beacon report it: "mac" or "windows".
    OnQue Room Control pairs only machines of one system (a Windows PC can't play a .key)."""
    return "mac" if platform == "darwin" else "windows"


def resolve(machines: dict, hostname: str, new_id: Callable[[], str] = lambda: uuid.uuid4().hex) -> tuple:
    """(id, id_host, changed) for the "machines" config section on a PC called *hostname*."""
    mid = (machines or {}).get("id") or ""
    host = (machines or {}).get("id_host") or ""
    if mid and host and host.lower() == (hostname or "").lower():
        return mid, host, False
    return new_id(), hostname, True
