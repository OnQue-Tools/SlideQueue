"""
remote_server.py — HTTP + Server-Sent-Events transport for the command core.

Pure stdlib (http.server) so the controlling PC needs nothing installed — it just
opens a browser. Live state is pushed with SSE (EventSource), which needs no
WebSocket framing and no dependency; /status polling is the documented fallback.

Every request is translated into a CommandCore call marshalled onto the UI thread,
so the web remote is gated by exactly the same safety rules as the local UI.

Auth: if a shared token is configured, every request must present it — either as
the `X-SlideQueue-Token` header or a `?token=` query param (EventSource cannot set
headers, so the query form exists for /events and for shareable links). With no
token the API is open — intended for a trusted LAN, and the settings UI says so.
"""
from __future__ import annotations

import json
import os
import re
import socket
import sys
import threading
import unicodedata
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

from web_remote import REMOTE_HTML

# Rooms (1.9.1): a PC in Room Control mode takes a command from another SlideQueue only when that one
# is in the same room (fleet.command_headers says who asks). Room Control, Companion and this PC's own
# remote page send no X-SlideQueue-From and are not affected.
OTHER_ROOM = "this PC takes commands only from its own room's PCs and from Room Control"
# Working alone (1.16.0): with the switch on, whatever another SlideQueue passes on is refused. Such a request
# says who sends it (X-SlideQueue-From, since 1.9.1); this machine's own window, clicker, web remote page,
# Companion and OnQue Room Control send none and go on working. An older SlideQueue sends none either and
# cannot be told from a web remote.
ALONE_REFUSED = "this machine works alone: it takes no commands from other machines"
ALONE_OWN_SWITCH = "working alone is switched at the machine itself"
ROOM_KEY = re.compile(r"^[A-Za-z0-9_.:-]{0,64}$")


MAX_UPLOAD = 20 * 1024 * 1024 * 1024             # any file (1.9.0: a video too), not only a deck
UPLOAD_IDLE_S = 30.0       # an upload that sends nothing for this long gives up (a half-open link)

# An idle event stream sends a ": ping" comment this often, so a controller (OnQue Room Control)
# can call a PC offline after a few seconds of silence instead of waiting out a long timeout.
SSE_PING_S = 2.0

# OnQue Room Control's file endpoints (M2): only the Room Control token opens them.
ROOM_FILE_GET = ("/drives", "/browse", "/folder/file", "/days/usage")
ROOM_FILE_POST = ("/folder/create", "/folder/set", "/folder/delete", "/folder/import", "/folder/rename",
                  "/folder/unstage", "/folder/delete-in", "/folder/move", "/folder/clean", "/days/set")

# What the /m/<mid>/... relay passes on to another SlideQueue — nothing else.
RELAY_GET = ("/status", "/queue", "/folder", "/events")

# A command the UI thread has not started within this long is dropped, never run late
# (OnQue Room Control reports "not confirmed" after 3 s).
COMMAND_WAIT_S = 2.5


def dispatch(core, path: str, body: dict, source: str = "remote"):
    """Run one remote-API command (POST path + JSON body) through the core.

    Returns the result dict, or None for an unknown path. Must NOT run on the main thread
    (core.call marshals onto it and waits). Used by the HTTP handler and by fleet sends.
    """
    S = source

    def _int(key, default=None):
        try:
            return int(body.get(key, default))
        except (TypeError, ValueError):
            return None

    if path == "/queue/add":
        fn = body.get("filename")
        u = body.get("url")
        p = body.get("path")
        if fn:
            res = core.call(lambda: core.add_folder_file(fn, source=S), timeout=COMMAND_WAIT_S)
        elif u:
            res = core.call(lambda: core.add(u, source=S), timeout=COMMAND_WAIT_S)       # URL (Google Slides etc.)
        elif p:
            res = core.call(lambda: core.add(p, source=S), timeout=COMMAND_WAIT_S)
        else:
            res = {"ok": False, "error": "filename, url, or path required"}
    elif path == "/queue/remove":
        i = _int("index")
        res = ({"ok": False, "error": "index required"} if i is None
               else core.call(lambda: core.remove(i, source=S), timeout=COMMAND_WAIT_S))
    elif path == "/queue/reorder":
        frm, to = _int("from"), _int("to")
        res = ({"ok": False, "error": "from/to required"} if frm is None or to is None
               else core.call(lambda: core.reorder(frm, to, source=S), timeout=COMMAND_WAIT_S))
    elif path == "/queue/order":                  # OnQue Room Control: the queue in rundown order
        names = body.get("filenames")
        res = core.call(lambda: core.order_queue(names, source=S), timeout=COMMAND_WAIT_S)
    elif path == "/queue/next":
        res = core.call(lambda: core.next(source=S), timeout=COMMAND_WAIT_S)          # advance to next presentation
    elif path == "/deck/arm":
        fn = body.get("filename")                 # by watch-folder file name (wins over index)
        day = body.get("day")                     # 1.10.0: the deck of that name in that day's folder
        if fn:
            res = core.call(lambda: core.arm_file(str(fn), source=S, day=day if isinstance(day, str) else None),
                            timeout=COMMAND_WAIT_S)
        else:
            i = _int("index")
            res = ({"ok": False, "error": "index required"} if i is None
                   else core.call(lambda: core.arm(i, source=S), timeout=COMMAND_WAIT_S))
    elif path == "/deck/disarm":
        res = core.call(lambda: core.disarm(source=S), timeout=COMMAND_WAIT_S)
    elif path == "/deck/reload":
        i = _int("index")
        res = ({"ok": False, "error": "index required"} if i is None
               else core.call(lambda: core.reload_item(i, source=S), timeout=COMMAND_WAIT_S))
    elif path == "/deck/save-view":               # 1.11.0: save the Presenter View of the deck on air
        res = core.call(lambda: core.save_view(source=S), timeout=COMMAND_WAIT_S)
    elif path == "/slide/next":
        res = core.call(lambda: core.slide_next(source=S), timeout=COMMAND_WAIT_S)
    elif path == "/slide/prev":
        res = core.call(lambda: core.slide_prev(source=S), timeout=COMMAND_WAIT_S)
    elif path == "/slide/goto":
        n = _int("n")
        res = ({"ok": False, "error": "n required"} if n is None
               else core.call(lambda: core.slide_goto(n, source=S), timeout=COMMAND_WAIT_S))
    else:
        res = None
    return res


# Characters a Windows file name can't hold. A Hebrew abbreviation's quote mark (ד"ר) becomes the gershayim ״.
WINDOWS_UNSAFE = {ord('"'): "\u05f4", **{ord(c): "_" for c in '?:*<>|'}, **{c: "_" for c in range(32)}}


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "SlideQueue/1.0"


    def log_message(self, fmt, *args):
        pass




    @property
    def core(self):
        return self.server.core

    def _authorised(self, query: dict) -> bool:
        token = self.server.token
        if not token:
            return True
        supplied = self.headers.get("X-SlideQueue-Token")
        if not supplied:
            vals = query.get("token")
            supplied = vals[0] if vals else None
        if supplied and (supplied == token or supplied in getattr(self.server, "extra_tokens", ())):
            return True
        # Room Control mode kept a token-less remote token-less for this PC's own clients (Companion)
        if getattr(self.server, "open_loopback", False):
            host = (self.client_address or ("",))[0]
            return host.startswith("127.") or host in ("::1", "::ffff:127.0.0.1")
        return False

    def _from_another_room(self) -> bool:
        """The caller is a SlideQueue (it says so) and this PC, in Room Control mode, is not in its room."""
        if self.headers.get("X-SlideQueue-From") is None:
            return False
        provider = getattr(self.server, "room", None)
        info = provider() if callable(provider) else None
        if not info or not info.get("enabled"):
            return False
        key = info.get("key") or ""
        return not key or self.headers.get("X-SlideQueue-Room") != key

    def _alone(self) -> bool:
        provider = getattr(self.server, "alone", None)
        return bool(provider()) if callable(provider) else False

    def _handle_alone(self, sender) -> None:
        """POST /machine/alone {"on": true|false}: this machine works alone, or not. From the machine's own
        web remote or Companion only: another SlideQueue is refused, so a main that is half alive cannot
        switch the backup back."""
        body = self._read_json()
        provider = getattr(self.server, "set_alone", None)
        if provider is None:
            self._send_json({"ok": False, "error": "not found"}, status=404)
        elif sender is not None:
            self._send_json({"ok": False, "error": ALONE_OWN_SWITCH}, status=403)
        elif not isinstance(body.get("on"), bool):
            self._send_json({"ok": False, "error": "on: true or false"}, status=400)
        else:
            on = body["on"]
            self._send_json(self.core.call(lambda: provider(on), timeout=COMMAND_WAIT_S))

    def _handle_views(self) -> None:
        """POST /views/put: saved views from another machine (view_sync.ViewSync.take). Behind the same token
        and room checks as every command."""
        import view_sync
        provider = getattr(self.server, "take_views", None)
        try:
            n = int(self.headers.get("Content-Length", 0))
        except (TypeError, ValueError):
            n = 0
        if provider is None or n > view_sync.BODY_MAX:
            self._drain_small_body()
            if provider is None:
                self._send_json({"ok": False, "error": "not found"}, status=404)
            else:
                self._send_json({"ok": False, "error": "too large"}, status=413)
            return
        body = self._read_json()
        res = self.core.call(lambda: provider(body), timeout=COMMAND_WAIT_S)
        self._send_json(res, status=res.pop("_status", 200) if isinstance(res, dict) else 200)

    def _handle_room_set(self, query: dict) -> None:
        """POST /room/set {"key", "name"}: OnQue Room Control says which room this PC is in ("" = none)."""
        provider = getattr(self.server, "set_room", None)
        if provider is None:
            self._drain_small_body()
            self._send_json({"ok": False, "error": "not found"}, status=404)
            return
        if not self._room_control_only(query):
            return
        body = self._read_json()
        key, name = body.get("key"), body.get("name", "")
        if not isinstance(key, str) or not ROOM_KEY.match(key) or not isinstance(name, str):
            self._send_json({"ok": False, "error": "key: up to 64 letters, digits and _ . : -"}, status=400)
            return
        self._send_json(self.core.call(lambda: provider(key, name[:80]), timeout=COMMAND_WAIT_S))

    def _send_json(self, obj: dict, status: int = 200) -> None:
        body = json.dumps(obj).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(body)
        except Exception:
            pass

    def _send_html(self, html: str) -> None:
        body = html.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except Exception:
            pass

    def _read_json(self) -> dict:
        try:
            n = int(self.headers.get("Content-Length", 0))
        except (TypeError, ValueError):
            n = 0
        if n <= 0:
            return {}
        try:
            raw = self.rfile.read(n)
            return json.loads(raw.decode("utf-8")) if raw else {}
        except Exception:
            return {}

    def _handle_upload_to(self, query: dict) -> None:
        """POST /folder/upload-to?dir=<full folder path>&name=<deck> (1.8.9): a deck streamed into a
        folder this PC is NOT necessarily watching, so OnQue Room Control can fill another day's folder
        ahead of time. Today's queue and watch folder are untouched (unless *dir* is the watch folder
        itself: then it is an ordinary upload). Only the Room Control token opens it."""
        if getattr(self.server, "room_files", None) is None:
            self._drain_small_body()
            self._send_json({"ok": False, "error": "not found"}, status=404)
            return
        if not self._room_control_only(query):
            return
        folder = (query.get("dir") or [""])[0]
        if not folder.strip() or not os.path.isabs(folder):
            self._drain_small_body()
            self._send_json({"ok": False, "error": "dir must be a full folder path"}, status=400)
            return
        if not os.path.isdir(folder):
            self._drain_small_body()
            self._send_json({"ok": False, "error": "that folder can't be reached"}, status=404)
            return
        self._handle_upload(query, updir=os.path.abspath(folder))

    def _handle_upload(self, query: dict, updir=None) -> None:
        """Stream a raw file body into the watch folder, atomically. The size-stable
        watcher then ingests it and auto-adds it to the queue. Filename comes from the
        `name` query param; any file is taken (1.9.0), only decks are queued; writes never escape the folder.
        *updir*: another folder to write into (see _handle_upload_to); the answer then names it."""
        named = updir is not None
        if not named:
            provider = getattr(self.server, "upload_dir", None)
            updir = provider() if callable(provider) else provider
        if not updir or not os.path.isdir(updir):
            self._send_json({"ok": False, "error": "no watch folder configured on the host"},
                            status=400)
            return
        raw_name = (query.get("name") or [None])[0]
        if not raw_name:
            self._send_json({"ok": False, "error": "name query param required"}, status=400)
            return
        name = os.path.basename(raw_name.replace("\\", "/"))    # strip any path components, a PC's too on a Mac
        # a phone's or a Mac's name may hold what Windows refuses (ד"ר, "מה חדש?"): ״ for the quote mark, _ else
        name = name.translate(WINDOWS_UNSAFE)
        from playlist import kept_out
        if kept_out(name):                                       # temp, lock and system names
            self._send_json({"ok": False, "error": "a file with that name can't be sent"}, status=400)
            return
        try:
            n = int(self.headers.get("Content-Length", 0))
        except (TypeError, ValueError):
            n = 0
        if n <= 0:
            self._send_json({"ok": False, "error": "empty upload"}, status=400)
            return
        if n > MAX_UPLOAD:
            self._send_json({"ok": False, "error": f"file too large (> {MAX_UPLOAD // (1024 ** 3)} GB)"},
                            status=413)
            return

        # A deck already there under another case or Unicode form (a Mac's NFD) is replaced under its
        # own name rather than duplicated; a new one is stored NFC. The deck on screen is never replaced.
        from room_files import IN_USE, find_in_folder
        existing = find_in_folder(updir, name)
        if existing is not None:
            name = os.path.basename(existing)
            if self._deck_on_screen(existing):
                self.close_connection = True                    # the body is never read
                self._send_json({"ok": False, "error": IN_USE}, status=409)
                return
            if (query.get("ifAbsent") or ["0"])[0] == "1":     # Room Control's sync copies: never replace
                self.close_connection = True
                self._send_json({"ok": False, "error": "exists", "filename": name}, status=409)
                return
        else:
            name = unicodedata.normalize("NFC", name)
        final = os.path.join(updir, name)
        # ignored by the watcher; one per request, so an upload stuck on a half-open link never holds the
        # name a retry needs (cleared when it times out, or later by the watcher)
        tmp = os.path.join(updir, "." + name + "." + uuid.uuid4().hex[:8] + ".uploading")
        try:
            self.connection.settimeout(UPLOAD_IDLE_S)           # a sender gone silent: give up, free the file
        except OSError:
            pass
        try:
            remaining = n
            with open(tmp, "wb") as f:
                while remaining > 0:
                    chunk = self.rfile.read(min(1 << 16, remaining))
                    if not chunk:
                        break
                    f.write(chunk)
                    remaining -= len(chunk)
            if remaining > 0:
                os.remove(tmp)
                self._send_json({"ok": False, "error": "incomplete upload"}, status=400)
                return
            os.replace(tmp, final)                              # atomic: appears full-size at once
        except Exception as exc:                                # noqa: BLE001
            try:
                if os.path.exists(tmp):
                    os.remove(tmp)
            except Exception:
                pass
            self.close_connection = True
            error = "upload stalled" if isinstance(exc, (socket.timeout, TimeoutError)) else f"write failed: {exc}"
            try:
                self._send_json({"ok": False, "error": error}, status=500)
            except OSError:
                pass                                            # the sender is gone
            return
        self._send_json({"ok": True, "filename": name, "size": n, **({"dir": updir} if named else {})})

    def _handle_display(self, path: str, body: dict) -> None:
        """Outputs and presenter view (SlideQueue 1.7): run on the window's thread like any command."""
        provider = getattr(self.server, "display", None)
        if provider is None:
            self._send_json({"ok": False, "error": "not found"}, status=404)
            return
        import display as display_rules

        def run():
            try:
                if path == "/display/refresh":
                    return {"ok": True, "display": provider.refresh_displays()}
                if path == "/ndi/set":
                    enabled = body.get("enabled")
                    if not isinstance(enabled, bool):
                        return {"ok": False, "error": "enabled must be true or false", "_status": 400}
                    # 1.10.2: NDI sends the output screen. "presenter": the presenter screen too, yes or no
                    # (a page from before 1.10.2 names the screen it picked: a named one means yes)
                    presenter = body.get("presenter")
                    res = provider.apply_ndi_config(enabled, presenter is True or (isinstance(presenter, str)
                                                                                 and presenter != ""))
                    return {**res, "display": provider.display_state()}
                labels = [m["label"] for m in (provider.display_state().get("monitors") or [])]
                changes = display_rules.parse_set(body, labels)
                return {"ok": True, "display": provider.set_display(**changes)}
            except ValueError as exc:
                return {"ok": False, "error": str(exc), "_status": 400}

        res = self.core.call(run, timeout=COMMAND_WAIT_S)
        status = res.pop("_status", 200) if isinstance(res, dict) else 200
        self._send_json(res, status=status)

    def _room_control_only(self, query: dict) -> bool:
        """Only the token itself opens this (in Room Control mode, the event's): not Companion's older
        access (an earlier token, or no token from this PC). Answers 403/401 and returns False otherwise."""
        token = self.server.token
        supplied = self.headers.get("X-SlideQueue-Token") or (query.get("token") or [None])[0]
        if token and supplied == token:
            return True
        self._drain_small_body()
        if not token:
            self._send_json({"ok": False, "error": "set a Room Control token first"}, status=403)
        else:
            self._send_json({"ok": False, "error": "unauthorized"}, status=401)
        return False

    def _drain_small_body(self) -> None:
        """Before refusing: read a small body (a JSON command) so the connection closes cleanly and the
        caller reads the answer (Windows resets a socket closed with unread data). A large one (an
        upload) is never read: the connection is closed instead."""
        try:
            n = int(self.headers.get("Content-Length", 0))
        except (TypeError, ValueError):
            n = 0
        if 0 < n <= (1 << 20):
            try:
                self.rfile.read(n)
                return
            except Exception:                               # noqa: BLE001
                pass
        if n > 0:
            self.close_connection = True

    def _handle_room_files(self, method: str, path: str, query: dict) -> None:
        files = getattr(self.server, "room_files", None)
        if files is None:
            self._send_json({"ok": False, "error": "not found"}, status=404)
            return
        if not self._room_control_only(query):
            return
        q = lambda k: (query.get(k) or [""])[0]
        days = getattr(self.server, "days", None)
        if method == "GET":
            if path == "/drives":
                status, res = files.drives()
            elif path == "/browse":
                status, res = files.browse(q("path"))
            elif path == "/days/usage" and days is not None:     # 1.10.0: what each show and day holds
                status, res = days.usage()
            elif path == "/folder/file":                     # ?name= a room file; ?staged= a kept-aside copy-in
                if q("staged"):
                    self._send_file(files.staged_path(q("staged")))
                elif q("dir"):                               # 1.10.0: from a day's folder by its path
                    where = files.named_dir(q("dir"))
                    self._send_file(files.resolve(q("name"), where) if where else None)
                else:
                    self._send_file(files.resolve(q("name")))
                return
            else:
                self._send_json({"ok": False, "error": "not found"}, status=404)
                return
            self._send_json(res, status=status)
            return
        body = self._read_json()
        if path == "/folder/create":
            status, res = files.create_folder(body)
        elif path == "/folder/set":
            status, res = files.set_folder(body)
        elif path == "/folder/delete":
            status, res = files.delete(body)
        elif path == "/folder/delete-in":                    # 1.8.9: from another day's folder
            status, res = files.delete_in(body)
        elif path == "/folder/import":
            status, res = files.start_import(body)
        elif path == "/folder/rename":
            status, res = files.rename(body)
        elif path == "/folder/unstage":
            status, res = files.unstage(body)
        elif path == "/folder/move":                         # 1.10.0: to another day's folder
            status, res = files.move(body)
        elif path == "/folder/clean":                        # 1.10.0: free the space of a day
            status, res = files.clean(body)
        elif path == "/days/set" and days is not None:       # 1.10.0: the show and its day folders
            status, res = days.set_show(body)
        else:
            status, res = 404, {"ok": False, "error": "not found"}
        self._send_json(res, status=status)

    def _send_file(self, path) -> None:
        """Stream a room file in 64 KB chunks (never read whole)."""
        try:
            f = open(path, "rb") if path else None
        except OSError:
            f = None
        if f is None:
            self._send_json({"ok": False, "error": "no such file in the room folder"}, status=404)
            return
        with f:
            size = os.fstat(f.fileno()).st_size
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(size))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                while True:
                    chunk = f.read(1 << 16)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
            except Exception:                               # the caller went away
                self.close_connection = True

    def _deck_on_screen(self, path: str) -> bool:
        res = self.core.call(lambda: {"ok": True, "on": self.core.is_on_screen(path)})
        return bool(res.get("on", True)) if res.get("ok") else True

    def _handle_holding(self, path: str, query: dict) -> None:
        """POST /holding/upload?name=<image name> (raw PNG/JPEG body, up to 20 MB) and /holding/clear.
        Unlike other commands, Companion's older access (an earlier token, or no token from this PC)
        does not open these: only the token itself, which in Room Control mode is the event's."""
        store = getattr(self.server, "holding", None)
        if store is None:
            self._send_json({"ok": False, "error": "not found"}, status=404)
            return
        if not self._room_control_only(query):
            return
        from holding import HoldingError, MAX_BYTES
        if path == "/holding/clear":
            store.clear()
            self.core.call(self.core.publish_state)
            self._send_json({"ok": True, "holding": None})
            return
        try:
            n = int(self.headers.get("Content-Length", 0))
        except (TypeError, ValueError):
            n = 0
        if n <= 0:
            self._send_json({"ok": False, "error": "empty upload"}, status=400)
            return
        if n > MAX_BYTES:
            self.close_connection = True                    # the body is never read
            self._send_json({"ok": False, "error": "The image is larger than 20 MB"}, status=413)
            return
        data = self.rfile.read(n)
        if len(data) < n:
            self._send_json({"ok": False, "error": "incomplete upload"}, status=400)
            return
        try:
            info = store.put(data, (query.get("name") or [""])[0])
        except HoldingError as exc:
            self._send_json({"ok": False, "error": str(exc)}, status=400)
            return
        self.core.call(self.core.publish_state)             # the PC shows it, remotes see it
        self._send_json({"ok": True, "holding": info})

    # ------------------------------------------------------------------
    # GET
    # ------------------------------------------------------------------
    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        query = parse_qs(parsed.query)

        if path == "/":
            self._send_html(REMOTE_HTML)
            return

        if path in ROOM_FILE_GET:
            self._handle_room_files("GET", path, query)
            return

        if not self._authorised(query):
            self._send_json({"ok": False, "error": "unauthorized"}, status=401)
            return

        if path.startswith("/m/"):
            self._relay("GET", path, parsed.query)
            return
        if path == "/machines":
            fleet = self._fleet()
            self._send_json({"ok": True, **(fleet.snapshot() if fleet else
                                            {"self": self.server.identity(), "machines": []})})
            return
        if path == "/events":
            self._serve_events()
            return
        if path == "/status":
            self._send_json(self.core.call(self.core.status))
            return
        if path == "/queue":
            self._send_json(self.core.call(self.core.queue))
            return
        if path == "/folder":
            self._send_json(self.core.call(self.core.folder))
            return
        self._send_json({"ok": False, "error": "not found"}, status=404)

    # ------------------------------------------------------------------
    # POST
    # ------------------------------------------------------------------
    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        query = parse_qs(parsed.query)

        # The background between talks: only the Room Control token opens these (see _handle_holding).
        if path in ("/holding/upload", "/holding/clear"):
            self._handle_holding(path, query)
            return
        if path in ROOM_FILE_POST:
            self._handle_room_files("POST", path, query)
            return
        if path == "/folder/upload-to":                      # 1.8.9: into another day's folder (raw body)
            self._handle_upload_to(query)
            return
        if path == "/room/set":                              # 1.9.1: which room this PC is in
            self._handle_room_set(query)
            return

        if not self._authorised(query):
            self._send_json({"ok": False, "error": "unauthorized"}, status=401)
            return
        if self._from_another_room():                        # another hall's SlideQueue: never
            self._drain_small_body()
            self._send_json({"ok": False, "error": OTHER_ROOM}, status=403)
            return
        sender = self.headers.get("X-SlideQueue-From")       # set: another SlideQueue passes this on
        if path == "/machine/alone":
            self._handle_alone(sender)
            return
        if path == "/views/put":                             # 1.16.0: kept, never applied: also when alone
            self._handle_views()
            return
        if sender is not None and self._alone():
            self._drain_small_body()
            self._send_json({"ok": False, "error": ALONE_REFUSED}, status=403)
            return

        if path.startswith("/m/"):
            if self._alone():                                # working alone: nothing leaves this machine
                from fleet import ALONE_NOT_SENT
                self._drain_small_body()
                self._send_json({"ok": False, "error": ALONE_NOT_SENT}, status=409)
                return
            self._relay("POST", path, parsed.query)
            return

        # File upload streams a RAW binary body (not JSON) — handle before _read_json.
        if path == "/folder/upload":
            self._handle_upload(query)
            return

        body = self._read_json()
        if path == "/machine/new-id":               # OnQue Room Control: "Give this PC a new ID" (a clone)
            provider = getattr(self.server, "new_machine_id", None)
            if provider is None:
                self._send_json({"ok": False, "error": "not found"}, status=404)
            else:
                self._send_json(self.core.call(provider, timeout=COMMAND_WAIT_S))
            return
        if path == "/fleet/send":
            self._fleet_send(body)
            return
        if path in ("/display/set", "/display/refresh", "/ndi/set"):
            self._handle_display(path, body)
            return
        if path == "/days/pick":                             # 1.10.0: another day on screen, never while on air
            days = getattr(self.server, "days", None)
            if days is None:
                self._send_json({"ok": False, "error": "not found"}, status=404)
                return
            res = self.core.call(lambda: days.pick(body.get("day"), source="remote", remote=True),
                                 timeout=COMMAND_WAIT_S)
            self._send_json(res, status=res.pop("_status", 200) if isinstance(res, dict) else 200)
            return
        res = dispatch(self.core, path, body)

        if res is None:
            self._send_json({"ok": False, "error": "not found"}, status=404)
        else:
            self._send_json(res)

    # ------------------------------------------------------------------
    # Other SlideQueues: send to several, relay to one
    # ------------------------------------------------------------------
    def _fleet(self):
        provider = getattr(self.server, "fleet", None)
        return provider() if callable(provider) else None

    def _fleet_send(self, body: dict) -> None:
        """{"targets": ["local", mid, ...], "path": "/slide/next", "body": {...}} → per-target results."""
        fleet = self._fleet()
        targets = [str(t) for t in (body.get("targets") or []) if t]
        path = str(body.get("path") or "")
        inner = body.get("body") if isinstance(body.get("body"), dict) else {}
        if not targets:
            self._send_json({"ok": False, "error": "targets required"}, status=400)
            return
        from fleet import COMMAND_PATHS
        if path not in COMMAND_PATHS:
            self._send_json({"ok": False, "error": f"not a command: {path}"}, status=400)
            return
        if fleet is None:
            if targets != ["local"]:
                self._send_json({"ok": False, "error": "no other machines"}, status=400)
                return
            results = {"local": dispatch(self.core, path, inner)}
        else:
            results = fleet.send(targets, path, inner)
        self._send_json({"ok": all(r.get("ok") for r in results.values()), "results": results})

    def _relay(self, method: str, path: str, raw_query: str) -> None:
        """/m/<mid>/<api path> → the same request on that machine, answer streamed back.

        Only machines this PC knows (found or added) and only remote-API paths are relayed,
        so this is never an open proxy. The other machine's token comes from this PC's
        settings; the browser never needs it."""
        import http.client
        from urllib.parse import parse_qs as _pq, urlencode
        from fleet import COMMAND_PATHS
        _, _, rest = path.partition("/m/")
        mid, _, sub = rest.partition("/")
        sub = "/" + sub
        fleet = self._fleet()
        peer = fleet.peer(mid) if fleet else None
        if peer is None:
            self._send_json({"ok": False, "error": "unknown machine"}, status=404)
            return
        # Save view is passed on to the one machine the page looks at (1.16.0 build 7; before, the page showed
        # the button for that machine and this answered "not found"). It is not in COMMAND_PATHS: a view is
        # never saved on several machines at once, each has its own screens.
        allowed = RELAY_GET if method == "GET" else COMMAND_PATHS + ("/folder/upload", "/display/set",
                                                                      "/display/refresh", "/ndi/set",
                                                                      "/deck/save-view")
        if sub not in allowed:
            self._send_json({"ok": False, "error": "not found"}, status=404)
            return
        q = {k: v for k, v in _pq(raw_query).items() if k != "token"}   # never pass OUR token on
        target = sub + (("?" + urlencode(q, doseq=True)) if q else "")
        headers = {}
        tok = fleet.token()
        if tok:
            headers["X-SlideQueue-Token"] = tok
        if method == "POST":
            headers = fleet.command_headers()            # the token, and who asks (rooms)
        streaming = sub == "/events"
        try:
            conn = http.client.HTTPConnection(peer.host, peer.port,
                                              timeout=40 if streaming else 15)
            if method == "POST":
                try:
                    n = int(self.headers.get("Content-Length", 0))
                except (TypeError, ValueError):
                    n = 0
                if sub == "/folder/upload" and n > MAX_UPLOAD:
                    self._send_json({"ok": False, "error": "file too large"}, status=413)
                    return
                conn.putrequest("POST", target)
                for k, v in headers.items():
                    conn.putheader(k, v)
                conn.putheader("Content-Type", self.headers.get("Content-Type") or "application/json")
                conn.putheader("Content-Length", str(n))
                conn.endheaders()
                remaining = n
                while remaining > 0:                 # stream the body (uploads can be large)
                    chunk = self.rfile.read(min(1 << 16, remaining))
                    if not chunk:
                        break
                    conn.send(chunk)
                    remaining -= len(chunk)
            else:
                conn.request("GET", target, headers=headers)
            resp = conn.getresponse()
        except Exception as exc:                     # noqa: BLE001
            self._send_json({"ok": False, "error": f"{peer.name or peer.host} not reachable ({type(exc).__name__})"},
                            status=502)
            return
        try:
            if not streaming or resp.status != 200:
                data = resp.read()
                if resp.status == 401:
                    self._send_json({"ok": False, "error": "needs token — set it in Settings › Machines"},
                                    status=401)
                    return
                self.send_response(resp.status)
                self.send_header("Content-Type", resp.getheader("Content-Type") or "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()
            while not self.server._stopping.is_set():
                line = resp.fp.readline()
                if not line:
                    break
                self.wfile.write(line)
                if line in (b"\n", b"\r\n"):
                    self.wfile.flush()               # end of one SSE message
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            try:
                conn.close()
            except Exception:
                pass
        if streaming:
            self.close_connection = True

    # ------------------------------------------------------------------
    # SSE stream
    # ------------------------------------------------------------------
    def _serve_events(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.send_header("X-Accel-Buffering", "no")   # disable proxy buffering
        self.end_headers()

        q = self.core.subscribe()
        try:
            while not self.server._stopping.is_set():
                try:
                    event = q.get(timeout=SSE_PING_S)
                except Exception:
                    # idle → heartbeat comment (also detects a dropped client)
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
                    continue
                payload = json.dumps(event).encode("utf-8")
                self.wfile.write(b"data: " + payload + b"\n\n")
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            self.core.unsubscribe(q)


class _Server(ThreadingHTTPServer):
    # On Windows SO_REUSEADDR lets a second program bind a port that is already listening, and new
    # connections then land on either one. Bind exclusively there instead.
    allow_reuse_address = sys.platform != "win32"

    def server_bind(self):
        if sys.platform == "win32" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def handle_error(self, request, client_address):
        # A remote that closes its tab, or a machine that drops off the network, resets the
        # socket mid-read — normal, not worth a traceback.
        import sys
        if isinstance(sys.exc_info()[1], (ConnectionResetError, BrokenPipeError,
                                           ConnectionAbortedError, TimeoutError)):
            return
        super().handle_error(request, client_address)


class RemoteServer:
    """Owns the ThreadingHTTPServer lifecycle."""

    def __init__(self, core, host: str = "127.0.0.1", port: int = 8760,
                 token: str = "", upload_dir=None, fleet=None, identity=None,
                 extra_tokens=(), open_loopback: bool = False, new_machine_id=None,
                 holding=None, display=None, room_files=None, room=None, set_room=None, days=None,
                 alone=None, set_alone=None, views=None) -> None:
        self._views = views                        # callable (body) → result: POST /views/put (view_sync, 1.16.0)
        self._alone = alone                        # callable → this machine works alone (1.16.0)
        self._set_alone = set_alone                # callable (on) → result: POST /machine/alone
        self._days = days                          # day_folders.Days: the show's day folders (1.10.0)
        self._room = room                          # callable → {"enabled", "key"}: Room Control mode + this PC's room
        self._set_room = set_room                  # callable (key, name) → result: POST /room/set
        self._room_files = room_files              # room_files.RoomFiles: OnQue Room Control's file endpoints
        self._new_machine_id = new_machine_id   # callable -> {"ok", "id"}: POST /machine/new-id (a cloned PC)
        self._extra_tokens = tuple(t for t in extra_tokens if t)   # also accepted (room_control.legacy_access)
        self._open_loopback = bool(open_loopback)
        self._holding = holding                    # holding.HoldingStore: the background between talks
        self._display = display                    # main.App: outputs and presenter view
        self._fleet = fleet                 # callable → fleet.Fleet (or None): other SlideQueues
        self._identity = identity or (lambda: {"id": "", "name": ""})
        self._core = core
        self._host = host
        self._port = int(port)
        self._token = token or ""
        self._upload_dir = upload_dir       # callable → watch-folder path (or None)
        self._httpd = None
        self._thread = None

    @property
    def running(self) -> bool:
        return self._httpd is not None

    @property
    def bound_port(self) -> int:
        return self._httpd.server_address[1] if self._httpd else self._port

    @property
    def url(self) -> str:
        # The address for a browser on this computer. 0.0.0.0 ("every address", open to the network) is where
        # the server listens and no place to go: browsers refuse it.
        shown = "localhost" if self._host in ("127.0.0.1", "localhost", "0.0.0.0", "") else self._host
        return f"http://{shown}:{self._port}/"

    def start(self) -> None:
        if self._httpd is not None:
            return
        httpd = _Server((self._host, self._port), _Handler)
        httpd.daemon_threads = True
        httpd.core = self._core
        httpd.token = self._token
        httpd.extra_tokens = self._extra_tokens
        httpd.open_loopback = self._open_loopback
        httpd.holding = self._holding
        httpd.room_files = self._room_files
        httpd.days = self._days
        httpd.display = self._display
        httpd.new_machine_id = self._new_machine_id
        httpd.room = self._room
        httpd.set_room = self._set_room
        httpd.alone = self._alone
        httpd.set_alone = self._set_alone
        httpd.take_views = self._views
        httpd.upload_dir = self._upload_dir
        httpd.fleet = self._fleet
        httpd.identity = self._identity
        httpd._stopping = threading.Event()
        self._httpd = httpd
        self._thread = threading.Thread(target=httpd.serve_forever,
                                        name="remote-http", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        if self._httpd is None:
            return
        try:
            self._httpd._stopping.set()
            self._httpd.shutdown()
            self._httpd.server_close()
        except Exception:
            pass
        self._httpd = None
        self._thread = None
