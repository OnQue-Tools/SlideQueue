"""
startup.py — register SlideQueue to run at Windows login (per-user, no admin).

Writes an HKCU\\...\\Run entry that launches the app minimised to the tray with
`--agent`. Uses pythonw.exe (no console) in the dev checkout, or the frozen exe
when packaged. All operations are best-effort and reversible.
"""
from __future__ import annotations

import os
import sys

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


def is_enabled() -> bool:
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY) as k:
            winreg.QueryValueEx(k, _NAME)
        return True
    except Exception:
        return False


def enable() -> bool:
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
