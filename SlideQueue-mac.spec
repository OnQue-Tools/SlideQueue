# -*- mode: python ; coding: utf-8 -*-
"""
SlideQueue-mac.spec — PyInstaller spec for SlideQueue.app on macOS (Apple Silicon). One-folder app bundle.

    python build_mac.py          (runs this, signs the app with "OnQue Mac Build", makes the .dmg)

Entry is legacy/main.py, which imports player_mac as `player` on macOS. Bundling traps handled: customtkinter
(theme JSON), tkinterdnd2 (the macOS tkdnd), pymupdf/fitz, selenium + undetected-chromedriver (Google Slides),
PyObjC (AppKit/Quartz: screens, the hotkey tap, the PDF window level). files/ (icons) is added as data.
"""
import re

from PyInstaller.utils.hooks import collect_all

with open("legacy/version.py", encoding="utf-8") as _f:
    _text = _f.read()
    VERSION = re.search(r'__version__\s*=\s*"([^"]+)"', _text).group(1)
    BUILD = re.search(r'^BUILD\s*=\s*(\d+)', _text, re.M).group(1)     # which build of it (version.py says why)
    BUNDLE_VERSION = VERSION if BUILD == "0" else BUILD                 # 0, the published build: the version

datas, binaries, hidden = [], [], []
for _pkg in ("customtkinter", "tkinterdnd2", "fitz", "pymupdf", "selenium", "undetected_chromedriver"):
    try:
        _d, _b, _h = collect_all(_pkg)
        datas += _d; binaries += _b; hidden += _h
    except Exception as _e:                                   # pragma: no cover
        print(f"[spec] collect_all({_pkg!r}) skipped: {_e}")

datas += [("files", "files")]

hidden += [
    # shared modules the legacy app imports from the PARENT folder at runtime
    "hotkey", "pdf_viewer", "monitors", "paths", "mac_window",
    # legacy app modules (Mac player and its parts; the rest as on Windows)
    "player_mac", "mac_decks", "mac_script", "mac_slides", "keynote_screens", "file_types",
    "playlist", "sq_core", "watch_folder", "remote_server", "web_remote", "osc_server", "tray", "startup",
    "fleet", "room_control", "version", "machine_id", "single_instance", "ndi_output",
    # NDI on a Mac and the Permissions page (1.16.0)
    "ndi_mac", "mac_permissions",
    # added on Windows between 1.6.0 and 1.15.0, all loaded on a Mac as well
    "i18n", "theme", "icons", "display", "holding", "deck_views", "day_folders", "room_files", "drives",
    "fingerprints", "google_signin", "scaling_guard", "web_decks", "clicker",
    # PyObjC
    "objc", "AppKit", "Foundation", "Quartz", "ScreenCaptureKit", "CoreMedia",
    # imaging, customtkinter's darkdetect
    "PIL", "PIL.Image", "PIL.ImageTk", "darkdetect",
]

a = Analysis(
    ["legacy/main.py"],
    pathex=["."],
    binaries=binaries,
    datas=datas,
    hiddenimports=hidden,
    hookspath=[],
    runtime_hooks=[],
    # Windows-only (COM, keyboard hook, tray backend, the Windows NDI capture) and heavy unused libraries
    excludes=["player", "pv_input", "win32com", "pythoncom", "pywintypes", "win32api", "win32con", "win32gui",
              "keyboard", "pystray", "dxcam", "comtypes", "pyaudiowpatch", "cyndilib",
              "cv2", "PyQt6", "PyQt5", "PySide6", "matplotlib", "scipy", "pandas"],
)
pyz = PYZ(a.pure, a.zipped_data)

exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="SlideQueue",
    console=False,
    disable_windowed_traceback=False,
    target_arch="arm64",
    icon="files/slidequeue.icns",
)
coll = COLLECT(exe, a.binaries, a.zipfiles, a.datas, name="SlideQueue")
app = BUNDLE(
    coll,
    name="SlideQueue.app",
    icon="files/slidequeue.icns",
    bundle_identifier="io.onque.slidequeue",
    version=VERSION,
    info_plist={
        "CFBundleName": "SlideQueue",
        "CFBundleDisplayName": "SlideQueue",
        "CFBundleShortVersionString": VERSION,
        "CFBundleVersion": BUNDLE_VERSION,
        "LSMinimumSystemVersion": "26.0",
        "LSApplicationCategoryType": "public.app-category.productivity",
        "NSHighResolutionCapable": True,
        "NSAppSleepDisabled": True,           # App Nap would slow the remote, the poll and the clicker
        "NSAppleEventsUsageDescription": "SlideQueue controls PowerPoint and Keynote to play your decks.",
        "NSLocalNetworkUsageDescription": "SlideQueue finds and talks to the other SlideQueues and OnQue Room "
                                          "Control on your network, and NDI receivers find its NDI output there.",
    },
)
