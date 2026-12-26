"""
startup.py — register SlideQueue to run at login (per-user, no admin).

Windows: an HKCU\\...\\Run entry that launches the app minimised to the tray with
`--agent`. Uses pythonw.exe (no console) in the dev checkout, or the frozen exe
when packaged.
macOS: a LaunchAgent (~/Library/LaunchAgents/io.onque.slidequeue.plist) that starts the app at login
with `--agent` (window hidden). All operations are best-effort and reversible.
"""
from __future__ import annotations

import os
import plistlib
import sys

_MAC = sys.platform == "darwin"
LABEL = "io.onque.slidequeue"
_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
_NAME = "SlideQueue"


def _command() -> str:
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --agent'
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    if not os.path.isfile(pyw):
        pyw = sys.executable
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "main.py")
    return f'"{pyw}" "{script}" --agent'


def launch_agent(args: list) -> dict:
    """The LaunchAgent that starts *args* (the app) at login, window hidden."""
    return {"Label": LABEL, "ProgramArguments": list(args) + ["--agent"], "RunAtLoad": True,
            "ProcessType": "Interactive"}


def _mac_args() -> list:
    if getattr(sys, "frozen", False):
        return [sys.executable]
    return [sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "main.py")]


def _agent_path() -> str:
    home = os.environ.get("HOME") or os.path.expanduser("~")
    return os.path.join(home, "Library", "LaunchAgents", f"{LABEL}.plist")


def is_enabled() -> bool:
    if _MAC:
        return os.path.isfile(_agent_path())
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY) as k:
            winreg.QueryValueEx(k, _NAME)
        return True
    except Exception:
        return False


def enable() -> bool:
    if _MAC:
        try:
            path = _agent_path()
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as f:
                plistlib.dump(launch_agent(_mac_args()), f)
            return True
        except Exception as exc:
            print(f"[startup] enable failed: {exc}")
            return False
    try:
        import winreg
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, _RUN_KEY, 0,
                                winreg.KEY_SET_VALUE) as k:
            winreg.SetValueEx(k, _NAME, 0, winreg.REG_SZ, _command())
        return True
    except Exception as exc:
        print(f"[startup] enable failed: {exc}")
        return False


def disable() -> bool:
    if _MAC:
        try:
            os.remove(_agent_path())
            return True
        except FileNotFoundError:
            return True
        except Exception as exc:
            print(f"[startup] disable failed: {exc}")
            return False
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY, 0,
                            winreg.KEY_SET_VALUE) as k:
            winreg.DeleteValue(k, _NAME)
        return True
    except FileNotFoundError:
        return True
    except Exception as exc:
        print(f"[startup] disable failed: {exc}")
        return False
