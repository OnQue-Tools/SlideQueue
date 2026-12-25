# -*- mode: python ; coding: utf-8 -*-
"""
SlideQueue.spec — PyInstaller spec for the SlideQueue agent (the legacy tkinter
presentation switcher + remote/upload/tray).  One-FOLDER build.

    pyinstaller --noconfirm --clean SlideQueue.spec   (or: python build_installer.py)

Entry is legacy/main.py; it pulls shared modules (hotkey, pdf_viewer, monitors,
paths) from the parent folder, so pathex includes the root. Bundling traps handled:
customtkinter (theme JSON), tkinterdnd2 (tkdnd binaries), pystray (win32 backend),
pymupdf/fitz (mupdf DLLs), pywin32 (PowerPoint COM), selenium + undetected-chromedriver
(URL playback). files/ (icons) is added as data and resolved via _files_path (MEIPASS).
"""
import sys

from PyInstaller.utils.hooks import collect_all

sys.path.insert(0, SPECPATH)
from build_installer import without_ndi_runtime   # 1.14.2: NDI's own runtime is not shipped (AGPL)

datas, binaries, hidden = [], [], []
for _pkg in ("customtkinter", "tkinterdnd2", "pystray", "fitz", "pymupdf",
             "selenium", "undetected_chromedriver", "webdriver_manager",
             # NDI output: cyndilib (its copy of the NDI runtime DLL is taken out below, see
             # without_ndi_runtime), dxcam needs comtypes for DXGI Desktop Duplication, pyaudiowpatch for
             # WASAPI loopback.
             "cyndilib", "dxcam", "comtypes", "pyaudiowpatch"):
    try:
        _d, _b, _h = collect_all(_pkg)
        datas += _d; binaries += _b; hidden += _h
    except Exception as _e:                                   # pragma: no cover
        print(f"[spec] collect_all({_pkg!r}) skipped: {_e}")

datas, binaries = without_ndi_runtime(datas), without_ndi_runtime(binaries)

# App assets: the files/ folder (icons + wordmarks), loaded via _files_path (MEIPASS-aware).
datas += [("files", "files")]

hidden += [
    # shared modules the legacy app imports from the PARENT folder at runtime
    "hotkey", "pdf_viewer", "monitors", "paths",
    # legacy app modules (found via the entry dir; listed for safety / lazy imports)
    "player", "playlist", "sq_core", "watch_folder", "remote_server",
    "web_remote", "osc_server", "tray", "startup", "fleet", "room_control", "version",
    "machine_id", "single_instance", "i18n", "clicker",
    # pywin32 — PowerPoint COM + window arranging (imported lazily inside player)
    "win32com", "win32com.client", "pythoncom", "pywintypes",
    "win32api", "win32con", "win32gui", "win32process",
    # keyboard hook, imaging, customtkinter's darkdetect, pystray's win32 backend
    "keyboard", "PIL", "PIL.Image", "PIL.ImageTk", "darkdetect", "pystray._win32",
    # NDI output (legacy/ndi_output.py) + its deps (lazy-imported inside the capture threads)
    "ndi_output", "numpy",
    "dxcam", "comtypes", "pyaudiowpatch",
    "cyndilib", "cyndilib.sender", "cyndilib.video_frame", "cyndilib.audio_frame",
    "cyndilib.wrapper", "cyndilib.wrapper.ndi_structs",
]

block_cipher = None

a = Analysis(
    ["legacy/main.py"],
    pathex=["."],                          # root → hotkey/pdf_viewer/monitors/paths; legacy dir auto-added
    binaries=binaries,
    datas=datas,
    hiddenimports=hidden,
    hookspath=[],
    runtime_hooks=[],
    # numpy is now REQUIRED by the NDI capture path (dxcam frames + audio planes).
    excludes=["cv2", "PyQt6", "PyQt5", "PySide6", "matplotlib", "scipy", "pandas"],
    cipher=block_cipher,
)
# The dependency scan of cyndilib's compiled modules finds the runtime DLL again: take it out here too.
a.binaries = without_ndi_runtime(a.binaries)
a.datas = without_ndi_runtime(a.datas)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="SlideQueue",
    console=False,                         # GUI/tray agent — no console window
    disable_windowed_traceback=False,
    icon="files/slidequeue_icon.ico",
    version="version_info.txt",
)
coll = COLLECT(
    exe, a.binaries, a.zipfiles, a.datas,
    name="SlideQueue",
)
