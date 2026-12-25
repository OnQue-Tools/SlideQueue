"""
paths.py — Asset path resolution for dev and PyInstaller-packaged exe.
"""
from __future__ import annotations

import os
import sys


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
