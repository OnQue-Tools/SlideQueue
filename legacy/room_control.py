"""
room_control.py — Room Control mode: one switch that lets OnQue Room Control drive this PC.

Turning it on puts the web remote on the LAN (all interfaces, the port it already had or 8760) with
the event's token, and turns on network discovery (so the beacon says "here, reachable"). It
remembers the remote settings and the discovery choice it replaced; turning it off puts those back
exactly. Either answer (on, off, or "Not now" on the one-time prompt) counts as asked.

Pure functions over the app's config dict: each returns a new config and never changes the one
given. The app (main.py) saves the result and restarts the remote and discovery.

    config["room_control"] = {"enabled": bool, "asked": bool,
                              "prev_remote": <config["remote"] before, or None>,      (while on)
                              "prev_find": <config["machines"]["find"] before, or None>,
                              "room": {"key", "name"}}       (while on, once Room Control has said)

The room (1.9.1): OnQue Room Control tells this PC which room it is in. The PC then lists and obeys
only that room's SlideQueue PCs (fleet.py, remote_server.py). Turning the mode off forgets the room.
"""
from __future__ import annotations

import copy

DEFAULT_PORT = 8760
BLANK_TOKEN = "Enter the Room Control token"
MODE_OFF = "Room Control mode is off"
NO_ROOM = {"key": "", "name": ""}


def turn_on(config: dict, token: str, port: int = DEFAULT_PORT) -> dict:
    """Config with Room Control on. Raises ValueError(BLANK_TOKEN) for a blank token: the web
    remote never goes on the LAN without one."""
    token = (token or "").strip()
    if not token:
        raise ValueError(BLANK_TOKEN)
    cfg = copy.deepcopy(config or {})
    rc = cfg.get("room_control") or {}
    if rc.get("enabled"):                       # on already (a new token): keep what it replaced
        prev_remote, prev_find = rc.get("prev_remote"), rc.get("prev_find")
    else:
        prev_remote = copy.deepcopy(cfg.get("remote"))
        prev_find = (cfg.get("machines") or {}).get("find")
    try:
        lan_port = int((cfg.get("remote") or {}).get("port") or port)
    except (TypeError, ValueError):
        lan_port = int(port)
    cfg["room_control"] = {"enabled": True, "asked": True,
                           "prev_remote": prev_remote, "prev_find": prev_find}
    if rc.get("enabled") and rc.get("room"):    # a new token: still the same room
        cfg["room_control"]["room"] = copy.deepcopy(rc["room"])
    cfg["remote"] = {"enabled": True, "host": "0.0.0.0", "port": lan_port, "token": token}
    machines = dict(cfg.get("machines") or {})
    machines["find"] = True
    cfg["machines"] = machines
    return cfg


def turn_off(config: dict) -> dict:
    """Config with Room Control off and the remote settings + discovery choice it replaced back."""
    cfg = copy.deepcopy(config or {})
    rc = cfg.get("room_control") or {}
    if rc.get("enabled"):
        prev_remote = rc.get("prev_remote")
        if prev_remote is None:
            cfg.pop("remote", None)
        else:
            cfg["remote"] = copy.deepcopy(prev_remote)
        machines = dict(cfg.get("machines") or {})
        if rc.get("prev_find") is None:
            machines.pop("find", None)
        else:
            machines["find"] = rc["prev_find"]
        cfg["machines"] = machines
    cfg["room_control"] = {"enabled": False, "asked": True}
    return cfg


def legacy_access(config: dict) -> dict:
    """Who could reach the web remote before Room Control mode, and still can while it is on, so
    Companion and other SlideQueues keep working: the previous token (if it had one), and, when the
    previous web remote needed no token, clients on this PC itself (never the LAN) without one.

        {"extra_tokens": [str], "open_loopback": bool}"""
    rc = (config or {}).get("room_control") or {}
    prev = rc.get("prev_remote") if rc.get("enabled") else None
    if not prev or not prev.get("enabled"):
        return {"extra_tokens": [], "open_loopback": False}
    token = (prev.get("token") or "").strip()
    current = ((config or {}).get("remote") or {}).get("token") or ""
    return {"extra_tokens": [token] if token and token != current else [], "open_loopback": not token}


def room_of(config: dict) -> dict:
    """{"key", "name"} of the room OnQue Room Control put this PC in; both "" when it has not (or the
    mode is off)."""
    rc = (config or {}).get("room_control") or {}
    room = rc.get("room") if rc.get("enabled") else None
    if not isinstance(room, dict) or not room.get("key"):
        return dict(NO_ROOM)
    return {"key": str(room["key"]), "name": str(room.get("name") or "")}


def set_room(config: dict, key: str, name: str = "") -> dict:
    """Config with this PC in room *key* (a blank key: in no room). Raises ValueError(MODE_OFF)
    outside Room Control mode."""
    cfg = copy.deepcopy(config or {})
    rc = dict(cfg.get("room_control") or {})
    if not rc.get("enabled"):
        raise ValueError(MODE_OFF)
    key = (key or "").strip()
    if key:
        rc["room"] = {"key": key, "name": (name or "").strip()}
    else:
        rc.pop("room", None)
    cfg["room_control"] = rc
    return cfg


def mark_asked(config: dict) -> dict:
    """Config with the one-time prompt answered ("Not now")."""
    cfg = copy.deepcopy(config or {})
    rc = dict(cfg.get("room_control") or {})
    rc.setdefault("enabled", False)
    rc["asked"] = True
    cfg["room_control"] = rc
    return cfg


def needs_prompt(config: dict) -> bool:
    """True until the operator has answered "Will OnQue Room Control drive this PC?"."""
    return not ((config or {}).get("room_control") or {}).get("asked")
