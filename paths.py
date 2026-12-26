"""
paths.py — Asset path resolution for dev and PyInstaller-packaged exe, and SlideQueue's own folder.
"""
from __future__ import annotations

import os
import sys
from typing import Mapping, Optional


def app_data_dir(platform: str = sys.platform, environ: Mapping = os.environ,
                 home: Optional[str] = None) -> str:
    """SlideQueue's folder for its config and support files: ~/Library/Application Support/SlideQueue on a
    Mac, %APPDATA%/SlideQueue on Windows (or ~/SlideQueue without APPDATA)."""
    home = home if home is not None else os.path.expanduser("~")
    if platform == "darwin":
        return f"{home}/Library/Application Support/SlideQueue"
    return os.path.join(environ.get("APPDATA") or home, "SlideQueue")


def resource_path(relative_path: str) -> str:
    """Return the absolute path to a bundled asset.

    In dev mode ``relative_path`` is resolved relative to this file's
    directory.  When running as a PyInstaller-packaged executable the
    runtime unpacks files into ``sys._MEIPASS``, so we resolve relative
    to that instead.
    """
    if hasattr(sys, "_MEIPASS"):
        base = sys._MEIPASS
    else:
        base = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, relative_path)
