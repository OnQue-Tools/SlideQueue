"""
main.py — Entry point for SlideQueue.

Thread model
------------
Main thread   tkinter event loop (UI + PDF viewer Toplevels)
pptx-worker   Long-lived COM thread in player.py (serialises PPTX operations)
kb-hook       keyboard library hook thread (fires hotkey callback)

The hotkey callback schedules work on the main thread via root.after(0, ...)
so that tkinter is never touched from a foreign thread.
"""
from __future__ import annotations

# 1.16.0, before anything else is loaded: Python starts helper processes of its own by running its program
# again with arguments of its own, and in the built app that program is SlideQueue. The browser library
# (undetected_chromedriver) makes a multiprocessing lock, so on a Mac Python starts its "resource tracker":
#     SlideQueue -B -S -I -c "from multiprocessing.resource_tracker import main;main(6)"
# SlideQueue did not look at the arguments and started as SlideQueue. While the app ran, that copy found the
# one-copy lock taken and left; at Quit the lock had just been let go of, Python asked for its helper again
# to clear the lock away, and that copy stayed: "I try to quit it and it's popping back up" (2026-12-27).
# freeze_support() is where the app builder does the helper's work and exits (pyi_rth_multiprocessing);
# from source it does nothing.
import multiprocessing
multiprocessing.freeze_support()

import json
import os
import socket
import sys
import threading
import time
import uuid

# Give the app its own taskbar identity (prevents grouping with python.exe)
if sys.platform == "win32":
    import ctypes
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("onque.slidequeue.1.0")
    # 1.16.0: tell Windows now that SlideQueue handles each screen's scaling itself (per-monitor aware), before
    # any window exists. Without this the window was built at 100 %, the NDI check (it loads dxcam, which makes
    # this same call) switched the process over a moment later, and every widget of the window that had just
    # appeared was resized: frozen for 2.4 to 4.7 s on a 3840x2400 screen at 150 % (measured 2026-12-27).
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:                                # noqa: BLE001  (an old Windows: as before)
        pass

# Shared modules (hotkey, pdf_viewer, monitors, paths) live in the parent SlideQueue
# folder — make it importable so `python legacy/main.py` works from anywhere.
_PARENT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _PARENT not in sys.path:
    sys.path.insert(0, _PARENT)

import webbrowser

MAC = sys.platform == "darwin"
if MAC:
    import player_mac as player                  # Keynote/PowerPoint through AppleScript (player_mac.py)
else:
    import player
import machine_id
import room_control
import single_instance
import startup
import ndi_output
from hotkey import register as register_hotkey, register_escape, register_keys, unregister as unregister_hotkey
from hotkey import active as hotkey_active, retry as hotkey_retry
from clicker import Clicker
from playlist import DeckState, Playlist
from fleet import Fleet, parse_address
from holding import MAX_BYTES, HoldingError, HoldingScreen, HoldingStore
import deck_views
import view_sync
import display
import i18n
from remote_server import dispatch
from sq_core import CommandCore
from tray import TrayAgent
from version import __version__
from watch_folder import WatchFolder
from ui import PlaylistUI
from paths import app_data_dir

# Config file: %APPDATA%\SlideQueue\config.json (Windows), ~/Library/Application Support/SlideQueue/config.json (Mac)
_CONFIG_DIR  = app_data_dir()
_CONFIG_FILE = os.path.join(_CONFIG_DIR, "config.json")

# Defaults for the remote-operation settings (everything OFF by default).
_DEFAULT_REMOTE = {"enabled": False, "host": "127.0.0.1", "port": 8760, "token": ""}
_DEFAULT_OSC    = {"enabled": False, "host": "127.0.0.1", "port": 8000}
_DEFAULT_NDI    = {"enabled": False, "presenter": False}   # 1.10.2: no screens to pick, see ndi_output.py
# Other SlideQueues on the network: this PC's name, auto-find, the token to use with the others,
# machines added by address, and which machines the window's "together" buttons also drive.
_DEFAULT_MACHINES = {"id": "", "name": "", "find": True, "token": "", "added": [], "ticked": [], "alone": False}


def _load_config() -> dict:
    try:
        with open(_CONFIG_FILE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


_SAVE_LOCK = threading.Lock()


def _save_config(data: dict) -> None:
    """Write the settings file whole, or leave the old one (1.11.0): it is written next to itself and then
    put in place in one step. Since 1.11.0 a save can also come from the PowerPoint worker as SlideQueue
    closes; a process ending half way through a plain write would leave an empty file, and every setting lost."""
    tmp = _CONFIG_FILE + ".tmp"
    with _SAVE_LOCK:
        try:
            os.makedirs(_CONFIG_DIR, exist_ok=True)
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
            os.replace(tmp, _CONFIG_FILE)
        except Exception as exc:
            print(f"[config] Could not save config: {exc}")
            try:
                os.remove(tmp)
            except OSError:
                pass


# Made fresh at every start and announced with the machine id: two PCs sharing an id (cloned from one
# image) show different tags, one PC seen through two network cards shows the same tag on both.
RUN_INSTANCE = uuid.uuid4().hex


class SlideQueueApp:
    def __init__(self) -> None:
        self._playlist = Playlist()
        self._config   = _load_config()
        self._remote = None
        self._osc = None
        # NDI: the senders, kept on the screens Display Setup names (1.10.2)
        self._ndi_run = ndi_output.Follower(log=self._log_ndi)

        # Settings › Language (SlideQueue 1.8.7): every label is looked up when the window is built.
        i18n.set_language(self._config.get("language"))

        # UI first (it builds the tk root); it takes `controller=self` and routes
        # every operator action through the command core.
        self._ui = PlaylistUI(playlist=self._playlist, controller=self)
        root = self._ui.get_root()

        def schedule(fn):
            # marshal any thread's work onto the tk main loop
            root.after(0, fn)
        self._schedule = schedule

        # The background between talks (OnQue Room Control): kept in the settings folder, shown on the
        # output screen whenever no deck is live.
        self._holding_store = HoldingStore(_CONFIG_DIR)
        self._holding_screen = HoldingScreen(root, self._output_rect, self._holding_store)

        def on_core_state(snap):
            self._ui.on_core_state(snap)
            self._holding_screen.update(snap.get("live_state"))
            # 1.16.0, Windows: PowerPoint runs before the first PowerPoint deck is armed (player.queue_holds)
            player.queue_holds(self._playlist.count("pptx"))
            if MAC:                                    # a permission this queue needs is asked for now
                self._look_at_permissions()

        self._make_views()

        # The one command core every transport (local UI / web / OSC) flows through.
        self.core = CommandCore(
            self._playlist,
            schedule,
            open_item=self._open_item,           # wraps player.open_item to pause NDI during the open
            close_current=player.close_current,
            slide=self._do_slide,
            live_type=player.current_type,
            live_slide=player.get_live_slide,
            folder_provider=lambda: self._folder_files(),
            ui_log=self._ui.on_remote_log,
            ui_state=on_core_state,                    # refresh local UI (and the background) on any state change
            identity=self.identity,
            machines=lambda: self._fleet.snapshot(),
            ui_slide=self._ui.on_slide,
            watch_folder=lambda: self._watcher.folder if getattr(self, "_watcher", None) else None,
            room_control=lambda: self.get_room_control()["enabled"],
            room=self.get_room,
            version=__version__,
            holding=self._holding_store.info,
            display=self.display_state,
            folder_ok=lambda: self._watcher.folder_ok if getattr(self, "_watcher", None) else True,
            folder_scanned=lambda: self._watcher.scanned if getattr(self, "_watcher", None) else True,
            imports=lambda: self._room_files.imports() if getattr(self, "_room_files", None) else [],
            # day folders (1.10.0): the show's folder per day inside the watch folder, and the day on screen
            days=lambda: self._days.state() if getattr(self, "_days", None) else None,
            tree=lambda: self._days.tree() if getattr(self, "_days", None) else {},
            day_of=lambda p: self._watcher.day_of(p) if getattr(self, "_watcher", None) else None,
            view_dir=lambda: self._watcher.view_dir if getattr(self, "_watcher", None) else None,
            views=self._views,
            save_view=player.save_view,
            notes_open=player.notes_open,
            pptx_in_keynote=lambda: self._config.get("mac_pptx_app", "powerpoint") == "keynote",
            alone=self.get_alone,
        )

        # The other SlideQueues on the network (found or added by address).
        self._fleet = Fleet(
            identity=self.identity,
            own_port=self._lan_port,
            own_auth=lambda: bool(self.get_remote_config().get("token")),
            token_for_others=lambda: (self.get_machines_config()["token"]
                                      or self.get_remote_config().get("token") or ""),
            local_send=lambda path, body: dispatch(self.core, path, body, source="remote"),
            on_change=lambda snap: schedule(lambda: self._on_machines(snap)),
            own_room_control=lambda: self.get_room_control()["enabled"],
            own_room=lambda: self.get_room()["key"],
            version=__version__,
            alone=self.get_alone,
            on_online=lambda mid: schedule(lambda: self._view_sync.joined(mid)),
        )
        self._ui.set_core(self.core)

        # player reports open completion / slide moves back into the core
        self._ndi_resume_timer = None
        player.set_event_callback(self._on_player_event)
        player.set_view_sink(self._on_view_panes)     # a saved deck's pane sizes, when its show ends

        # watch folder (disabled until a folder is chosen)
        self._watcher = WatchFolder(self.core, schedule)
        from day_folders import Days
        self._days = Days(self.core, self._watcher, saved=self._config.get("days"),
                          save=lambda d: self._on_config_changed({"days": d}))
        # OnQue Room Control's file endpoints (M2): drives, browse, the room folder, copy-in, rename.
        from room_files import RoomFiles
        self._room_files = RoomFiles(self.core, self._watcher, schedule,
                                     save_folder=lambda p: self._on_config_changed({"watch_folder": p or ""}))

        # Restore Chrome profile / slides-warning flag from saved config
        chrome_path = self._config.get("chrome_profile_path")
        if chrome_path:
            self._ui.set_chrome_profile_path(chrome_path)
        if self._config.get("slides_warning_shown"):
            self._ui.set_slides_warning_shown(True)
        if MAC:                                          # who plays .pptx on this Mac (Settings)
            player.set_pptx_app(self._config.get("mac_pptx_app", "powerpoint"))

        # Give player a reference to the root so it can create PDF Toplevels
        player.set_root(root)
        player.set_pdf_fade(self._pdf_fade())     # 1.15.0: a cut or a fade between a PDF's pages

        # Hotkey → advance the queue (through the core, so it is gated + logged)
        register_hotkey(lambda: root.after(0, lambda: self.core.next(source="hotkey")))
        register_escape(self._on_escape)
        # The clicker's keys, whichever program is in front (clicker.py); the hook thread never touches Tk.
        def clicker_key(action, key):                 # keyboard thread: note the time, hand over to Tk
            at = time.monotonic()
            root.after(0, lambda: self._on_clicker(action, key, at))
        register_keys(Clicker(clicker_key).on_event)
        if MAC:                                       # the keys are heard once Accessibility is given
            self._watch_key_tap()
            # 1.16.0 build 9: a macOS permission that the queue or the settings need and that is missing is
            # asked for ahead of the show, with SlideQueue's own pop-up (mac_permissions.Asker says when).
            import mac_permissions
            self._perm_asker = mac_permissions.Asker(
                states=mac_permissions.states, show=self._ask_permissions,
                skipped=self._config.get("mac_permissions_skipped") or [])
            if "--agent" not in sys.argv:             # started hidden at login: it asks when a deck is added
                root.after(2500, self._look_at_permissions)

        # Bring up remote transports + folder watcher from saved config
        self._start_services()

        # ── background-agent behaviour (tray + run-at-login) ──────────────
        self._quitting = False
        self._tray_hint_shown = False
        self._agent_mode = "--agent" in sys.argv
        self._tray = None
        self._setup_tray(root)

        # First run of the agent feature: honour the operator's "start at login" choice.
        if not self._config.get("startup_initialized"):
            startup.enable()
            self._on_config_changed({"startup_initialized": True})

        # Closing the window hides to tray (keeps serving the remote); Quit really exits.
        root.protocol("WM_DELETE_WINDOW", self._hide_to_tray)
        if MAC:
            # No tray on a Mac: SlideQueue lives in the Dock. A Dock click shows the hidden window; the app
            # menu's Quit (⌘Q) really quits.
            root.createcommand("::tk::mac::ReopenApplication", self._show_window)
            root.createcommand("tk::mac::Quit", self._quit)
        if self._agent_mode:
            root.after(0, root.withdraw)               # launch minimised to the tray

        # One-time question, after the window shows: will OnQue Room Control drive this PC?
        self._rc_prompted = False
        root.after(1500, self._maybe_prompt_room_control)

    # ------------------------------------------------------------------
    # Tray / background agent
    # ------------------------------------------------------------------

    def _setup_tray(self, root):
        if MAC or not TrayAgent.available:      # pystray's Mac backend would need the main thread Tk owns
            return
        # In the frozen build the bundled data lives under sys._MEIPASS (_internal/), not _PARENT;
        # using _PARENT there made Image.open fail so pystray fell back to its red-square icon.
        icon_base = getattr(sys, "_MEIPASS", _PARENT)
        icon = os.path.join(icon_base, "files", "slidequeue_icon_256.png")
        self._tray = TrayAgent(
            icon, lambda fn: root.after(0, fn),
            on_show=self._show_window,
            on_open_remote=self._open_remote,
            on_toggle_login=self._toggle_login,
            on_quit=self._quit,
            status=self._tray_status,
        )
        self._tray.start()

    def _tray_status(self) -> dict:
        return {"remote_url": self.remote_url() if self.remote_running() else None,
                "login": startup.is_enabled()}

    def _hide_to_tray(self):
        # The X button folds SlideQueue into the background like a service — it never quits.
        # With a tray, hide the window entirely (and tell the operator once where it went);
        # without a tray, just minimise so the app is never lost on close. Quit is explicit
        # (tray "Quit SlideQueue").
        root = self._ui.get_root()
        if MAC:
            root.withdraw()                            # back with a Dock click (ReopenApplication)
        elif self._tray is not None:
            root.withdraw()
            if not self._tray_hint_shown:
                self._tray_hint_shown = True
                try:
                    self._tray.notify(i18n.t("SlideQueue is still running in the tray. "
                                             "Right-click the tray icon to reopen or quit."))
                except Exception:
                    pass
        else:
            root.iconify()                             # no tray → minimise, never lose the app

    def _show_window(self):
        root = self._ui.get_root()
        root.deiconify(); root.lift(); root.focus_force()
        root.after(300, self._maybe_prompt_room_control)   # started in the tray: ask now

    def _open_remote(self):
        if not self.remote_running():
            self._start_remote()
            self._refresh_tray()
        url = self.remote_url()
        if url:
            webbrowser.open(url)

    def _toggle_login(self):
        (startup.disable if startup.is_enabled() else startup.enable)()
        self._refresh_tray()

    def _quit(self):
        self._quitting = True
        try:
            self._ui.get_root().destroy()              # ends mainloop → run() cleans up
        except Exception:
            pass

    def _refresh_tray(self):
        if self._tray is not None:
            self._tray.refresh()

    # -- run-at-login (used by the Settings toggle) --
    def get_run_at_login(self) -> bool:
        return startup.is_enabled()

    def set_run_at_login(self, on: bool) -> bool:
        ok = startup.enable() if on else startup.disable()
        self._refresh_tray()
        return ok

    def tray_available(self) -> bool:
        return self._tray is not None

    # ------------------------------------------------------------------
    # Config
    # ------------------------------------------------------------------

    def _on_config_changed(self, changes: dict) -> None:
        self._config.update(changes)
        _save_config(self._config)
        if "pdf" in changes:                      # 1.15.0: the fade between a PDF's pages
            player.set_pdf_fade(self._pdf_fade())

    def _pdf_fade(self):
        pdf = self._config.get("pdf")
        return pdf.get("fade") if isinstance(pdf, dict) else None

    def get_config(self) -> dict:
        return self._config

    # ── core action hook ──────────────────────────────────────────────
    def _do_slide(self, action: str, n: int) -> None:
        if action == "next":
            player.slide_next()
        elif action == "prev":
            player.slide_prev()
        elif action == "goto":
            player.slide_goto(n)

    def _folder_files(self) -> list:
        return self._watcher.list_files() if getattr(self, "_watcher", None) else []

    # ==================================================================
    # Controller API used by the UI (watch folder + remote + OSC settings)
    # ==================================================================

    # -- watch folder --
    def get_watch_folder(self) -> str:
        return self._config.get("watch_folder", "") or ""

    def set_watch_folder(self, path: str) -> None:
        if path and self.get_room_control()["enabled"]:
            # OnQue Room Control (one folder per day): the queue follows the folder, as when the
            # manager chooses it, so the technician's Next can't reach yesterday's decks.
            self._room_files.switch_folder(path, on_main=True)
            return
        self._on_config_changed({"watch_folder": path or ""})
        self._watcher.set_folder(path or None)

    def watch_enabled(self) -> bool:
        return self._watcher.enabled

    # -- day folders (1.10.0) --
    def get_days(self):
        """{"show", "day", "list", "dirs", "loose"} or None: the day picker at the top of the window."""
        return self._days.state()

    def pick_day(self, day: str) -> dict:
        """The operator picks the day on screen ("" = Unsorted). Only the queue on screen changes."""
        return self._days.pick(day, source="local")

    def day_of(self, path: str):
        """The day a queued file belongs to ("" = loose in the watch folder, None = elsewhere): its badge."""
        return self._watcher.day_of(path)

    # -- remote (HTTP + web) --
    def get_remote_config(self) -> dict:
        return {**_DEFAULT_REMOTE, **self._config.get("remote", {})}

    def remote_url(self) -> str:
        return self._remote.url if self._remote else ""

    def remote_running(self) -> bool:
        return self._remote is not None and self._remote.running

    def apply_remote_config(self, enabled: bool, host: str, port: int, token: str) -> dict:
        cfg = {"enabled": bool(enabled), "host": host, "port": int(port), "token": token or ""}
        self._on_config_changed({"remote": cfg})
        self._stop_remote()
        if enabled:
            return self._start_remote()
        return {"ok": True, "running": False}

    # ── outputs and presenter view, for the web remote (main thread) ─────

    def display_state(self) -> dict:
        ui = getattr(self, "_ui", None)
        st = ui.display_state() if ui is not None and hasattr(ui, "_monitor_var") else \
            {"monitors": [], "output": None, "presenter": None, "presenter_view": True}
        st["ndi"] = self._ndi_view()
        return st

    @property
    def _ndi(self):
        """The running NDI senders, or None."""
        return self._ndi_run.out

    def _ndi_view(self) -> dict:
        ok = bool(ndi_output.available()[0])
        cfg = self.get_ndi_config()
        status = self.ndi_status()
        return {"available": ok, "enabled": bool(cfg.get("enabled")), "presenter": bool(cfg.get("presenter")),
                "sends": self.ndi_sends(),
                "status": {"audience": (status.get("audience") or {}).get("state", "off"),
                           "presenter": (status.get("presenter") or {}).get("state", "off")}}

    def set_display(self, output=None, presenter=None, presenter_view=None) -> dict:
        self._ui.set_display(output=output, presenter=presenter, presenter_view=presenter_view)
        return self.display_state()

    def refresh_displays(self) -> dict:
        self._ui.refresh_displays()
        self._ndi_follow()
        return self.display_state()

    def on_display_changed(self) -> None:
        self._ndi_follow()                        # NDI sends the screens Display Setup names
        core = getattr(self, "core", None)
        if core is not None:
            core.publish_state()

    # ── the background between talks ─────────────────────────────────────

    @staticmethod
    def _output_rect():
        """The output screen for the background, or None when the output is the main screen (0, 0): the
        background never covers the operator's own screen."""
        x, y, w, h = player.output_rect()
        return None if (x, y) == (0, 0) else (x, y, w, h)

    def get_holding(self):
        return self._holding_store.info()

    def holding_can_show(self) -> bool:
        """False while the output is the main screen: the background is never shown there."""
        return self._output_rect() is not None

    def set_holding_from_file(self, path: str) -> dict:
        try:
            with open(path, "rb") as f:
                data = f.read(MAX_BYTES + 1)            # one byte more than allowed: an oversize file is refused
            info = self._holding_store.put(data, os.path.basename(path))
        except (OSError, HoldingError) as exc:
            return {"ok": False, "error": str(exc)}
        self.core.publish_state()
        return {"ok": True, "holding": info}

    def clear_holding(self) -> dict:
        self._holding_store.clear()
        self.core.publish_state()
        return {"ok": True}

    def remote_access(self) -> dict:
        """While Room Control mode is on, the web remote also lets in who could before (Companion,
        other SlideQueues): see room_control.legacy_access."""
        return room_control.legacy_access(self._config)

    def _start_remote(self) -> dict:
        from remote_server import RemoteServer
        cfg = self.get_remote_config()
        access = self.remote_access()
        try:
            self._remote = RemoteServer(self.core, host=cfg["host"],
                                        port=int(cfg["port"]), token=cfg["token"],
                                        upload_dir=lambda: self._watcher.view_dir,
                                        days=self._days,
                                        fleet=lambda: self._fleet, identity=self.identity,
                                        extra_tokens=access["extra_tokens"],
                                        open_loopback=access["open_loopback"],
                                        new_machine_id=self.new_machine_id,
                                        holding=self._holding_store,
                                        display=self, room_files=self._room_files,
                                        room=lambda: {"enabled": self.get_room_control()["enabled"],
                                                      "key": self.get_room()["key"]},
                                        set_room=self.set_room,
                                        alone=self.get_alone, set_alone=self.set_alone,
                                        views=self._view_sync.take)
            self._remote.start()
            return {"ok": True, "running": True, "url": self._remote.url}
        except OSError as exc:
            self._remote = None
            return {"ok": False, "error": f"could not bind {cfg['host']}:{cfg['port']} — {exc}"}

    def _stop_remote(self) -> None:
        if self._remote is not None:
            self._remote.stop()
            self._remote = None

    # -- Room Control mode (OnQue Room Control drives this PC; see room_control.py) --
    def get_room_control(self) -> dict:
        on = bool((self._config.get("room_control") or {}).get("enabled"))
        return {"enabled": on, "token": (self.get_remote_config().get("token") or "") if on else ""}

    def get_room(self) -> dict:
        """{"key", "name"} of the room OnQue Room Control put this PC in ("" = none yet)."""
        return room_control.room_of(self._config)

    def set_room(self, key: str, name: str = "") -> dict:
        """OnQue Room Control says which room this PC is in (POST /room/set). From then on this PC
        lists, and obeys, only that room's SlideQueue PCs. Main thread."""
        try:
            new = room_control.set_room(self._config, key, name)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        if room_control.room_of(new) != self.get_room():
            self._set_config(new)
            self._fleet.refilter()
            self.core.publish_state()
            ui = getattr(self, "_ui", None)
            if ui is not None:
                ui.refresh_room_control_badge()
        return {"ok": True, "room": self.get_room()}

    def room_control_needs_prompt(self) -> bool:
        return room_control.needs_prompt(self._config)

    def mark_room_control_asked(self) -> None:
        self._set_config(room_control.mark_asked(self._config))

    def apply_room_control(self, enabled: bool, token: str = "") -> dict:
        """One switch: on = web remote on the LAN with *token* + discovery on; off = the previous
        remote settings and discovery choice back. Saves, then restarts the remote and discovery."""
        try:
            new = room_control.turn_on(self._config, token) if enabled \
                else room_control.turn_off(self._config)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        self._set_config(new)
        self._stop_remote()
        res = self._start_remote() if self.get_remote_config().get("enabled") else {"ok": True}
        self._fleet.start(self.get_machines_config()["find"], self._added_addresses())
        self._refresh_tray()
        if not res.get("ok"):
            return {"ok": False, "error": res.get("error") or "the web remote did not start"}
        return {"ok": True}

    def _set_config(self, new: dict) -> None:
        # Swapped in whole (never cleared then refilled): the beacon thread reads it meanwhile.
        self._config = new
        _save_config(self._config)

    def _maybe_prompt_room_control(self) -> None:
        """Once per launch, until answered: ask whether OnQue Room Control drives this PC. Waits
        while the window is in the tray (agent start) and asks when it is first shown."""
        if self._rc_prompted or not self.room_control_needs_prompt():
            return
        root = self._ui.get_root()
        try:
            if root.state() == "withdrawn":
                return
        except Exception:
            return
        self._rc_prompted = True
        self._ui.prompt_room_control()

    # -- other SlideQueues (machines) --
    def get_machines_config(self) -> dict:
        cfg = {**_DEFAULT_MACHINES, **self._config.get("machines", {})}
        # this PC's id: made once, and again if the PC was cloned and renamed (machine_id.py)
        mid, host, changed = machine_id.resolve(cfg, socket.gethostname())
        if changed:
            cfg["id"], cfg["id_host"] = mid, host
            self._on_config_changed({"machines": cfg})
        return cfg

    def new_machine_id(self) -> dict:
        """A fresh machine id for this PC (it was cloned from another one's disk image). From Settings or
        from OnQue Room Control ("Give this PC a new ID"); runs on the main thread."""
        cfg = self.get_machines_config()
        cfg["id"], cfg["id_host"] = uuid.uuid4().hex, socket.gethostname()
        self._on_config_changed({"machines": cfg})
        self.core.publish_state()                 # the manager and the web remote see the new id at once
        return {"ok": True, "id": cfg["id"]}

    def identity(self) -> dict:
        cfg = self.get_machines_config()
        return {"id": cfg["id"], "name": cfg["name"].strip() or socket.gethostname(), "instance": RUN_INSTANCE}

    def _lan_port(self):
        """Our remote port when other PCs can reach it (bound to the LAN), else None."""
        if self.remote_running() and self.get_remote_config().get("host") == "0.0.0.0":
            return self._remote.bound_port
        return None

    def _added_addresses(self) -> list:
        out = []
        for a in self.get_machines_config()["added"]:
            parsed = parse_address(a)
            if parsed:
                out.append(parsed)
        return out

    def apply_machines_config(self, name: str, find: bool, token: str, added: list) -> dict:
        bad = [a for a in added if parse_address(a) is None]
        if bad:
            return {"ok": False, "error": f"not an address: {bad[0]}"}
        cfg = self.get_machines_config()
        cfg.update({"name": (name or "").strip(), "find": bool(find), "token": token or "",
                    "added": [a.strip() for a in added if a.strip()]})
        self._on_config_changed({"machines": cfg})
        self._fleet.start(cfg["find"], self._added_addresses())   # reports the new list itself
        return {"ok": True}

    def machines_snapshot(self) -> dict:
        return self._fleet.snapshot()

    def get_ticked(self) -> list:
        return list(self.get_machines_config()["ticked"])

    def get_together(self) -> bool:
        return bool(self.get_machines_config().get("together"))

    def set_together(self, on: bool) -> None:
        cfg = self.get_machines_config()
        cfg["together"] = bool(on)
        self._on_config_changed({"machines": cfg})

    def get_alone(self) -> bool:
        """This machine works alone (1.16.0): it takes no command from another SlideQueue and sends none.
        Kept in the settings, so it is as it was left after a restart. Any thread."""
        return bool((self._config.get("machines") or {}).get("alone"))

    def set_alone(self, on: bool) -> dict:
        """Switch working alone, from the window, the web remote or Companion. Main thread. Nothing on air
        changes: only which commands are taken and sent from now on."""
        cfg = self.get_machines_config()
        if bool(cfg.get("alone")) != bool(on):
            cfg["alone"] = bool(on)
            self._on_config_changed({"machines": cfg})
            self.core.log("local", "this machine works alone: other machines no longer drive it, and it drives "
                                   "none" if on else "this machine no longer works alone")
            self.core.publish_state()
        ui = getattr(self, "_ui", None)
        if ui is not None:
            ui.refresh_alone()
        return {"ok": True, "alone": self.get_alone()}

    def set_ticked(self, mids: list) -> None:
        cfg = self.get_machines_config()
        new = [m for m in mids if m not in cfg["ticked"]]
        cfg["ticked"] = list(mids)
        self._on_config_changed({"machines": cfg})
        for mid in new:                           # 1.16.0: a machine that is ticked gets the saved views
            self._view_sync.joined(mid)

    def _make_views(self) -> None:
        """Each deck keeps its Presenter View (1.11.0): the saved views, by presentation name, in the config.
        Since 1.16.0 a view saved here goes to the machines ticked in the window (view_sync.py), so the backup
        has it; while SlideQueue closes nothing is sent (it goes when the machines next meet)."""
        self._shutting_down = False
        if not isinstance(self._config.get("presenter_views"), dict):
            self._config["presenter_views"] = {}

        def log(message: str, level: str = "info") -> None:
            self._schedule(lambda: self.core.log("system", message, level=level))

        def saved(key: str) -> None:
            if not self._shutting_down:
                self._view_sync.saved(key)

        self._views = deck_views.Store(self._config["presenter_views"], lambda: _save_config(self._config),
                                       on_put=saved)
        self._view_sync = view_sync.ViewSync(
            self._views, lambda: getattr(self, "_fleet", None), ticked=self.get_ticked,
            system="mac" if MAC else "windows", name=lambda: self.identity()["name"], log=log,
            on_air=lambda: self.core.live_view_name(), names_here=lambda: self.core.view_names_here(),
            changed=lambda: self.core.publish_state())

    def machines_send(self, targets: list, path: str, body: dict, done) -> None:
        """Send one command to several machines without blocking the window; `done(results)`
        runs on the main thread."""
        self._fleet.send_async(targets, path, body,
                               lambda res: self._schedule(lambda: done(res)))

    def open_machine_remote(self, mid: str) -> None:
        """Open this PC's web remote driving machine *mid* (starts the remote if it is off)."""
        if not self.remote_running():
            self._start_remote()
            self._refresh_tray()
        url = self.remote_url()
        if url:
            tok = self.get_remote_config().get("token")
            webbrowser.open(url + f"?m={mid}" + (f"&token={tok}" if tok else ""))

    def _on_machines(self, snap: dict) -> None:
        self.core.publish_machines(snap)
        self._ui.on_machines(snap)

    # -- OSC --
    def get_osc_config(self) -> dict:
        return {**_DEFAULT_OSC, **self._config.get("osc", {})}

    def osc_running(self) -> bool:
        return self._osc is not None and self._osc.running

    def apply_osc_config(self, enabled: bool, host: str, port: int) -> dict:
        cfg = {"enabled": bool(enabled), "host": host, "port": int(port)}
        self._on_config_changed({"osc": cfg})
        self._stop_osc()
        if enabled:
            return self._start_osc()
        return {"ok": True, "running": False}

    def _start_osc(self) -> dict:
        from osc_server import OSCServer
        cfg = self.get_osc_config()
        try:
            self._osc = OSCServer(self.core, host=cfg["host"], port=int(cfg["port"]))
            self._osc.start()
            return {"ok": True, "running": True}
        except OSError as exc:
            self._osc = None
            return {"ok": False, "error": f"could not bind UDP {cfg['host']}:{cfg['port']} — {exc}"}

    def _stop_osc(self) -> None:
        if self._osc is not None:
            self._osc.stop()
            self._osc = None

    # -- NDI output (per-monitor screen capture published as NDI senders) --
    def get_ndi_config(self) -> dict:
        return {**_DEFAULT_NDI, **ndi_output.normal_config(self._config.get("ndi"))}

    def ndi_available(self) -> tuple:
        return ndi_output.available()

    # -- open path: pause NDI capture while a presentation loads, resume when it settles --
    def _open_item(self, item):
        """Every open flows through here. If NDI is streaming, pause the capture so the 4K grab
        burst during the transition doesn't slow the render (PDF, in-process, was hit hardest).
        Resume on the player's open_done/open_failed event, with a main-thread failsafe."""
        ndi = self._ndi
        if ndi is not None:
            try:
                ndi.pause()
                self._schedule(self._arm_ndi_failsafe)   # main thread: 12 s failsafe resume
            except Exception:
                pass
        return player.open_item(item, view=self.core.view_for(item))

    def _on_view_panes(self, name: str, split: str, notes: str) -> None:
        """PowerPoint worker thread: the show of a deck whose view was saved has ended, and these are the pane
        sizes PowerPoint wrote. Kept on the main thread like every other settings change; while SlideQueue is
        closing there is no main loop left, so they are kept here and now."""
        if self._shutting_down:
            self._views.put_panes(name, split, notes)
            return

        def keep():
            self._views.put_panes(name, split, notes)
            self.core.log("system", f"view saved: {name} (pane sizes kept)")
            self.core.publish_state()
        self._schedule(keep)

    def _on_player_event(self, ev):
        try:
            if isinstance(ev, dict) and ev.get("type") in ("open_done", "open_failed") and self._ndi is not None:
                self._ndi.resume()                       # resume clears an Event — thread-safe
        except Exception:
            pass
        self.core.on_player_event(ev)

    def _on_clicker(self, action: str, key: str, at: float | None = None) -> None:
        """Main thread: a clicker key was pressed in some program. Move the slide unless the setting is off,
        no deck is on screen, or the presentation is in front and acts on that key itself (no double count).
        A press that waited (the main thread was opening a deck) is dropped, and arrows are left to SlideQueue's
        own text boxes (renaming a deck, the link box, Settings).

        One clicker for several SlideQueues (1.9.2): with "also to the ticked machines" on, a press that moves
        this PC's slide (by SlideQueue, or by the presentation in front) goes to the ticked SlideQueues too."""
        enabled = (self._config.get("clicker") or {}).get("enabled", True)
        if at is not None and time.monotonic() - at > 1.0:
            return
        if key in ("right", "left"):
            try:
                focus = self._ui.get_root().focus_get()
                if focus is not None and focus.winfo_class() in ("Entry", "Text"):
                    return
            except Exception:
                pass
        if self.core.status().get("live_state") != DeckState.LIVE:
            return
        handled = player.deck_handles_key(key)       # the presentation is in front: it moves on that key itself
        if not handled and not enabled:
            return                                    # this PC's slide stays where it is: so do the others'
        self._clicker_to_ticked(action)
        if not handled:
            (self.core.slide_next if action == "next" else self.core.slide_prev)(source="clicker")

    def _clicker_to_ticked(self, action: str) -> None:
        """The clicker press goes to the ticked SlideQueues as well, like a footer button does."""
        if not self.get_together() or self.get_alone():
            return
        fleet = getattr(self, "_fleet", None)
        if fleet is None:
            return
        listed = {m["mid"] for m in fleet.snapshot().get("machines") or []}
        targets = [mid for mid in self.get_ticked() if mid in listed]
        if not targets:
            return

        def done(results: dict) -> None:
            report = getattr(getattr(self, "_ui", None), "_machines_result", None)
            if report is not None:
                report(results)                       # a machine that refused or is unreachable: on the status line
        self.machines_send(targets, "/slide/next" if action == "next" else "/slide/prev", {}, done)

    def _watch_key_tap(self) -> None:
        """Mac, main thread: keys in other programs (Ctrl+Shift+N, the clicker, Esc) are heard only with the
        Accessibility permission. It can be given while SlideQueue runs: look again every few seconds until
        the keys are heard, so no restart is needed."""
        if hotkey_active() or hotkey_retry():
            return
        self._ui.get_root().after(5000, self._watch_key_tap)

    def _look_at_permissions(self) -> None:
        """Mac, main thread: ask for what the queue and the settings need now, unless a deck is on air."""
        asker = getattr(self, "_perm_asker", None)
        if asker is None:
            return
        try:
            asker.look([kind for kind in ("key", "pptx") if self._playlist.count(kind)],
                       self._config.get("mac_pptx_app", "powerpoint"),
                       ndi=bool((self._config.get("ndi") or {}).get("enabled")),
                       live=bool(player.current_type()))
        except Exception as exc:                      # noqa: BLE001  (asking must never stop the app)
            print(f"[permissions] {exc}")

    def _ask_permissions(self, keys: list) -> None:
        import mac_permissions
        self._ui.show_permissions(keys, ask=mac_permissions.ask, skip=self._skip_permissions,
                                  states=mac_permissions.states)

    def _skip_permissions(self, keys: list) -> None:
        """"Don't ask again" in the pop-up: remembered in the settings. Settings › Permissions still has them."""
        skipped = sorted(set(self._config.get("mac_permissions_skipped") or []) | set(keys))
        self._on_config_changed({"mac_permissions_skipped": skipped})

    def clicker_ready(self) -> bool:
        """Whether keys in other programs are heard (on a Mac: Accessibility was given). For Settings."""
        return bool(hotkey_active())

    def _on_escape(self) -> None:
        """Esc on a web deck clears the screen. Chrome ignores it in kiosk mode. Keyboard hook thread."""
        if MAC:                                       # the tap's thread: the main thread asks who is in front
            self._ui.get_root().after(
                0, lambda: player.web_deck_in_front() and self.core.disarm(source="hotkey"))
            return
        if player.web_deck_in_front():
            self._ui.get_root().after(0, lambda: self.core.disarm(source="hotkey"))

    def _arm_ndi_failsafe(self):
        root = self._ui.get_root()
        if self._ndi_resume_timer is not None:
            try: root.after_cancel(self._ndi_resume_timer)
            except Exception: pass
        self._ndi_resume_timer = root.after(12000, self._ndi_failsafe_resume)

    def _ndi_failsafe_resume(self):
        self._ndi_resume_timer = None
        if self._ndi is not None:
            try: self._ndi.resume()
            except Exception: pass

    def _ndi_screens(self) -> tuple:
        """(the screens as Display Setup lists them, its choice): what NDI follows."""
        ui = getattr(self, "_ui", None)
        if ui is None or not hasattr(ui, "_monitor_var"):
            return [], {}
        st = ui.display_state()
        return (ndi_output.screens_from(getattr(ui, "_monitors_cache", None) or []),
                {"output": st.get("output"), "presenter": st.get("presenter"),
                 "presenter_view": st.get("presenter_view")})

    def ndi_sends(self) -> dict:
        """{"audience": label, "presenter": label} of the screens NDI sends (or would, when switched on)."""
        try:
            screens, choice = self._ndi_screens()
            labels = {s["label"] for s in screens}
            out = choice.get("output") if choice.get("output") in labels else ""
            pres = ""
            if (self.get_ndi_config()["presenter"] and choice.get("presenter_view")
                    and choice.get("presenter") in labels and choice.get("presenter") != out):
                pres = choice.get("presenter")
            return {"audience": out or "", "presenter": pres}
        except Exception:                             # noqa: BLE001
            return {"audience": "", "presenter": ""}

    def _ndi_follow(self) -> None:
        """Display Setup changed: NDI moves to the new screens (nothing happens while NDI is off)."""
        try:
            if not self._ndi_run.wanted:
                return
            screens, choice = self._ndi_screens()
            if self._ndi_run.follow(screens, choice, self.get_ndi_config()["presenter"]):
                self._log_ndi("NDI follows the output screen: " + (choice.get("output") or "?"))
        except Exception as exc:                      # noqa: BLE001
            print(f"[ndi] follow failed: {exc}")

    def ndi_running(self) -> bool:
        return self._ndi is not None

    def ndi_status(self) -> dict:
        if self._ndi is not None:
            return self._ndi.status()
        return {"available": ndi_output.available()[0],
                "audience": {"state": "off", "fps": 0.0},
                "presenter": {"state": "off", "fps": 0.0}}

    def apply_ndi_config(self, enabled: bool, presenter: bool = False) -> dict:
        cfg = {"enabled": bool(enabled), "presenter": bool(presenter)}
        self._on_config_changed({"ndi": cfg})
        self._stop_ndi()
        if enabled:
            return self._start_ndi()
        return {"ok": True, "running": False}

    def _log_ndi(self, message: str, level: str = "info") -> None:
        # NDI worker threads call this — marshal onto the UI thread before logging.
        self._schedule(lambda: self.core.log("ndi", message, level))

    def _start_ndi(self) -> dict:
        cfg = self.get_ndi_config()
        try:
            screens, choice = self._ndi_screens()
            return self._ndi_run.start(screens, choice, cfg["presenter"])
        except Exception as exc:                       # noqa: BLE001
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    def _stop_ndi(self) -> None:
        self._ndi_run.stop()

    def _start_services(self) -> None:
        wf = self._config.get("watch_folder")
        if wf:
            self._watcher.set_folder(wf)
        if self.get_remote_config().get("enabled"):
            self._start_remote()
        if self.get_osc_config().get("enabled"):
            self._start_osc()
        if self.get_ndi_config().get("enabled"):
            self._start_ndi()
        self._fleet.start(self.get_machines_config()["find"], self._added_addresses())

    # ------------------------------------------------------------------
    # Application lifecycle
    # ------------------------------------------------------------------

    def run(self) -> None:
        try:
            self._ui.run()          # blocks until the window is destroyed (tray Quit)
        finally:
            if self._tray is not None:
                self._tray.stop()
            unregister_hotkey()
            self._fleet.stop()
            self._stop_remote()
            self._stop_osc()
            self._stop_ndi()
            self._watcher.stop()
            self._room_files.stop()
            # 1.11.0: a deck on air whose view was saved gives its pane sizes as its show ends; wait for
            # the worker to read them, or they are lost with the process.
            self._shutting_down = True
            panes_due = bool(player.panes_wanted())
            player.close_current()  # close whatever is playing (main thread safe for pdf/url)
            player.shutdown(wait_s=3.0 if panes_due else 0.0)   # enqueues pptx close + worker stop


INSTANCE_NAME = "OnQue.SlideQueue"


def helper_start(argv: list, frozen: bool) -> bool:
    """Whether this start of the built program is not SlideQueue being started, but something running "the
    Python interpreter" (-c code, -m module), which in the built app is SlideQueue's own program. The helpers
    Python itself starts are done at the top of this file; whatever else asks, it never gets a SlideQueue."""
    return bool(frozen) and any(a in ("-c", "-m") for a in argv[1:])


def main() -> None:
    if helper_start(sys.argv, getattr(sys, "frozen", False)):
        return
    # One copy per PC: a second start shows the running copy's window instead (single_instance.py).
    inst = single_instance.acquire(INSTANCE_NAME)
    if inst is None:
        single_instance.request_show(INSTANCE_NAME)
        return
    try:
        app = SlideQueueApp()
        inst.listen(lambda: app._schedule(app._show_window))
        app.run()
    finally:
        inst.close()


if __name__ == "__main__":
    main()
