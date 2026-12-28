"""
ndi_output.py — NDI screen-capture output for SlideQueue.

Which screens (1.10.2): there is nothing to pick. "SlideQueue Audience" is the screen the presentations play
on (Display Setup's output screen) and "SlideQueue Presenter View", if asked for, the presenter screen; both
follow Display Setup (Follower, screens_to_send). Before, the NDI screens were picked on their own and could
differ from the screens in use.

SlideQueue has no compositor: output is PowerPoint / PDF fullscreen on physical
monitors. So "NDI output" is per-monitor DXGI Desktop Duplication (dxcam) published
as NDI senders (cyndilib), plus WASAPI loopback audio on the audience sender.

Design contract (READ THIS before touching)
--------------------------------------------
  * This is a PASSIVE TAP. It never calls into CommandCore / player / the state
    machine. It only reads pixels off monitors and the default audio device.
  * A capture failure (monitor unplugged, dxcam error, audio device gone) MUST
    NOT affect playback. Each pipeline runs on its own thread, catches everything,
    flips its status chip to "error", logs once, and retries every 2 s.
  * Two fixed sender names — NDI prepends the machine hostname automatically
    ("LAPTOP-X (SlideQueue Audience)"); that's expected, we don't fight it.

Threading
---------
  * One capture thread per sender. The audience sender additionally runs a WASAPI
    loopback thread; both threads write to the SAME cyndilib Sender, serialised by
    a per-sender lock (NDI send is not documented thread-safe).
  * The UI polls status() from the main thread — status fields are plain
    attributes updated by the worker threads (atomic enough for read-only display).
"""
from __future__ import annotations

import os
import re
import sys
import threading
import time
from fractions import Fraction
from typing import Callable, Optional

AUDIENCE_NAME = "SlideQueue Audience"
PRESENTER_NAME = "SlideQueue Presenter View"

_TARGET_FPS = 30                     # slides are near-static; 60 fps just doubled the encode cost
_MAX_W, _MAX_H = 1920, 1080          # cap NDI output at 1080p — 4K60 NDI starves the slide render
_RETRY_S = 2.0

LogFn = Optional[Callable[[str, str], None]]  # (message, level)

# 1.16.0: on a Mac the screen is read and sent by ndi_mac.py (ScreenCaptureKit and NDI's libndi.dylib). This
# file keeps what is common: the two sources, which screens they are, the following of Display Setup. The
# Windows capture below is untouched.
MAC = sys.platform == "darwin"


# ======================================================================
# Availability + monitor enumeration (safe to call even if deps missing)
# ======================================================================

# 1.14.2: SlideQueue does not carry NDI's runtime (it is closed source, SlideQueue is under the GNU AGPL 3).
# NDI output uses the NDI 6 runtime that NDI Tools, or NDI's own runtime installer, put on this PC.
RUNTIME_DLL = "Processing.NDI.Lib.x64.dll"
RUNTIME_ENV = "NDI_RUNTIME_DIR_V6"                 # set by NDI's installers (NDILIB_REDIST_FOLDER in its SDK)
RUNTIME_URL = "http://ndi.link/NDIRedistV6"        # NDI's own link to the runtime installer (NDILIB_REDIST_URL)
RECHECK_S = 5.0                                    # how long "not available" is remembered
NO_RUNTIME = "the NDI runtime is not installed"    # available()'s error for it; shown as NO_RUNTIME_LINE
# The two lines below are shown by the NDI page of Settings (English here; i18n has the Hebrew).
NO_RUNTIME_LINE = ("NDI output needs the free NDI runtime, which is not installed on this PC. Install NDI Tools, "
                   "or the runtime alone from {url}, then open Settings again.")
RUNTIME_NOTE = ("SlideQueue does not include NDI. It uses the NDI runtime installed on this PC: NDI Tools has it, "
                "and NDI also offers the runtime alone. Both are free.")


def _registry_runtime() -> Optional[str]:
    """NDI_RUNTIME_DIR_V6 as Windows stores it: right for a runtime installed after SlideQueue started."""
    import winreg
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                        r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment") as key:
        value, _kind = winreg.QueryValueEx(key, RUNTIME_ENV)
    return str(value)


def runtime_dir(env=None, registry: Optional[Callable[[], Optional[str]]] = None,
                isfile: Callable[[str], bool] = os.path.isfile) -> Optional[str]:
    """The folder of the NDI 6 runtime installed on this PC, or None. Only a folder that holds the runtime
    file counts. Looked for in the environment, then the registry, then NDI's usual folders."""
    env = os.environ if env is None else env
    places = [env.get(RUNTIME_ENV)]
    try:
        places.append((registry or _registry_runtime)())
    except Exception:                                   # noqa: BLE001  — no such value, no access, not Windows
        pass
    for base in (env.get("ProgramFiles"), env.get("ProgramW6432")):
        if base:
            places += [os.path.join(base, "NDI", "NDI 6 Runtime", "v6"),
                       os.path.join(base, "NDI", "NDI 6 Tools", "Runtime")]
    for place in places:
        folder = os.path.expandvars(str(place or "").strip().strip('"').strip())
        if folder and isfile(os.path.join(folder, RUNTIME_DLL)):
            return folder
    return None


_dll_dirs: list = []                                   # keeps the added folders alive for the whole run


def _add_dll_dir(folder: str) -> None:
    if hasattr(os, "add_dll_directory") and folder not in [d for d, _h in _dll_dirs]:
        _dll_dirs.append((folder, os.add_dll_directory(folder)))


def _load_ndi() -> None:
    import cyndilib             # noqa: F401


def probe(runtime: Optional[str], add_dir: Callable[[str], None] = _add_dll_dir,
          load: Callable[[], None] = _load_ndi) -> tuple[bool, str]:
    """Can the NDI library be loaded? The installed runtime's folder goes on the DLL search path first.
    Without a runtime, a library that does not load is reported as NO_RUNTIME."""
    if runtime:
        try:
            add_dir(runtime)
        except OSError:
            pass
    try:
        load()
        return True, ""
    except Exception as exc:     # noqa: BLE001
        return (False, NO_RUNTIME) if not runtime else (False, f"{type(exc).__name__}: {exc}")


def _check() -> tuple[bool, str]:
    if MAC:
        import ndi_mac
        return ndi_mac.check()
    try:
        import dxcam            # noqa: F401
        import numpy            # noqa: F401
    except Exception as exc:     # noqa: BLE001
        return False, f"{type(exc).__name__}: {exc}"
    return probe(runtime_dir())


_avail: Optional[tuple] = None                         # (ok, error, when)


def forget_availability() -> None:
    global _avail
    _avail = None


def available(check: Optional[Callable[[], tuple]] = None,
              clock: Callable[[], float] = time.monotonic) -> tuple[bool, str]:
    """Can NDI output run here? Returns (ok, error_string). It is asked on every state update, so the answer
    is remembered: "yes" for the whole run, "no" for RECHECK_S (a runtime may be installed meanwhile)."""
    global _avail
    now = clock()
    if _avail is not None and (_avail[0] or now - _avail[2] < RECHECK_S):
        return _avail[0], _avail[1]
    ok, err = (check or _check)()
    _avail = (bool(ok), err, now)
    return bool(ok), err


def runtime_texts() -> dict:
    """What the NDI page of Settings says about the runtime on this computer: {"missing", "note", "url"}."""
    if MAC:
        import ndi_mac
        return {"missing": ndi_mac.NO_RUNTIME_LINE, "note": ndi_mac.RUNTIME_NOTE, "url": ndi_mac.RUNTIME_URL}
    return {"missing": NO_RUNTIME_LINE, "note": RUNTIME_NOTE, "url": RUNTIME_URL}


def unavailable_text(error: str) -> str:
    """The message for "NDI cannot start": a full sentence when the runtime is not installed."""
    if error == NO_RUNTIME:
        texts = runtime_texts()
        return texts["missing"].format(url=texts["url"])
    return f"NDI unavailable: {error}"


def _mac_permission() -> Optional[str]:
    """A Mac sends a screen only with Screen Recording. None when SlideQueue has it. Otherwise macOS is asked
    (it shows its own message the first time, and lists SlideQueue in System Settings) and the sentence that
    says where to allow it comes back. Called when NDI is switched on, never before."""
    import ndi_mac
    if ndi_mac.screen_recording_allowed():
        return None
    ndi_mac.ask_screen_recording()
    return ndi_mac.NEEDS_SCREEN_RECORDING


def _sender_class():
    if MAC:
        import ndi_mac
        return ndi_mac.VideoSender
    return _VideoSender


def audio_available() -> bool:
    if MAC:
        return True              # ScreenCaptureKit delivers the system audio with the picture
    try:
        import pyaudiowpatch     # noqa: F401
        return True
    except Exception:            # noqa: BLE001
        return False


def list_monitors() -> list[dict]:
    """Enumerate capturable displays via dxcam.

    Returns [{key, label, device_idx, output_idx, width, height, primary, device_num, x, y}], where
    `key` ("d:o") is what capture reopens. device_num is Windows' own number of the screen (DISPLAYn,
    the one monitors.py and PowerPoint use) and x, y its place on the desktop; None when they can't be read.
    On a Mac: ndi_mac.list_monitors (key is macOS's number of the screen, matched by place and size).
    """
    if MAC:
        import ndi_mac
        return ndi_mac.list_monitors()
    try:
        import dxcam
        info = dxcam.output_info()
    except Exception:            # noqa: BLE001
        return []
    places = _output_places(dxcam)
    out: list[dict] = []
    n = 0
    for line in str(info).splitlines():
        m = re.search(
            r"Device\[(\d+)\]\s*Output\[(\d+)\]:\s*Res:\((\d+),\s*(\d+)\).*?Primary:(True|False)",
            line,
        )
        if not m:
            continue
        d, o, w, h = int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4))
        primary = m.group(5) == "True"
        n += 1
        label = f"Monitor {n} — {w}×{h}" + ("  (primary)" if primary else "")
        num, x, y = places.get((d, o), (None, None, None))
        out.append({"key": f"{d}:{o}", "label": label, "device_idx": d,
                    "output_idx": o, "width": w, "height": h, "primary": primary,
                    "device_num": num, "x": x, "y": y})
    return out


def _output_places(dxcam) -> dict:
    """{(device, output): (display number, x, y)} from the capture library's own list of screens."""
    out: dict = {}
    try:
        factory = getattr(dxcam, "__factory")
        for d, outputs in enumerate(factory.outputs):
            for o, output in enumerate(outputs):
                try:
                    m = re.search(r"DISPLAY(\d+)", str(output.devicename), re.IGNORECASE)
                    rect = output.desc.DesktopCoordinates
                    out[(d, o)] = (int(m.group(1)) if m else None, int(rect.left), int(rect.top))
                except Exception:        # noqa: BLE001
                    continue
    except Exception:                    # noqa: BLE001
        pass
    return out


# ======================================================================
# Which screens are sent: the ones Display Setup names (1.10.2). Pure.
# ======================================================================

NO_SCREEN = "The output screen can't be captured for NDI"


def screens_from(monitors) -> list:
    """monitors.MonitorInfo → what match_monitor compares."""
    return [{"label": m.label, "device_num": m.device_num, "x": m.x, "y": m.y,
             "width": m.width, "height": m.height, "primary": bool(m.is_primary)} for m in (monitors or [])]


def match_monitor(ndi_monitors: list, screen: Optional[dict]) -> Optional[dict]:
    """The capture library's entry for *screen*: by Windows' display number; without numbers by its place
    on the desktop; without that by its size, when one screen only has it. None rather than a guess."""
    if not screen:
        return None
    num = screen.get("device_num")
    by_num = [m for m in ndi_monitors if num is not None and m.get("device_num") == num]
    if len(by_num) == 1:
        return by_num[0]
    size = (screen.get("width"), screen.get("height"))
    same = [m for m in ndi_monitors if (m.get("width"), m.get("height")) == size]
    by_place = [m for m in same if m.get("x") is not None
                and (m.get("x"), m.get("y")) == (screen.get("x"), screen.get("y"))]
    if len(by_place) == 1:
        return by_place[0]
    alike = [m for m in same if bool(m.get("primary")) == bool(screen.get("primary"))]
    return alike[0] if len(alike) == 1 else None


def screens_to_send(ndi_monitors: list, screens: list, choice: dict, presenter_too: bool) -> dict:
    """{"audience": key, "presenter": key} ("" = not sent) for Display Setup's *choice*
    ({"output", "presenter", "presenter_view"}, screens by label). The audience source is the output screen.
    The presenter source: only when asked for, with Presenter View on, and on another screen."""
    by_label = {s.get("label"): s for s in (screens or [])}
    choice = choice or {}
    out = by_label.get(choice.get("output"))
    pres = by_label.get(choice.get("presenter"))
    aud = match_monitor(ndi_monitors, out)
    pre = None
    if presenter_too and choice.get("presenter_view") and aud and pres and pres is not out:
        pre = match_monitor(ndi_monitors, pres)
        if pre is not None and pre["key"] == aud["key"]:
            pre = None
    return {"audience": aud["key"] if aud else "", "presenter": pre["key"] if pre else ""}


def normal_config(cfg) -> dict:
    """The NDI settings: {"enabled", "presenter"}. Settings from before 1.10.2 named a screen for each
    source ("audience": "0:1", "presenter": "0:0" or ""): a named presenter screen reads as yes."""
    cfg = cfg if isinstance(cfg, dict) else {}
    return {"enabled": bool(cfg.get("enabled")), "presenter": bool(cfg.get("presenter"))}


def _monitor_from_key(key: str) -> Optional[dict]:
    for m in list_monitors():
        if m["key"] == key:
            return m
    return None


# ======================================================================
# Audio loopback — WASAPI capture of the default output, written to the
# audience Sender. Owns its own thread; shares the sender + lock.
# ======================================================================

class _AudioLoopback:
    def __init__(self, sender, lock: threading.Lock, stop: threading.Event, log: LogFn,
                 expected_rate: int, expected_channels: int):
        self._sender = sender
        self._lock = lock
        self._stop = stop
        self._log = log
        self._expected_rate = expected_rate       # frame is fixed at open — must match
        self._expected_channels = expected_channels
        self._thread: Optional[threading.Thread] = None
        # status (read by UI)
        self.state = "off"       # off | streaming | error
        self.error = ""
        self.rate = 0
        self.channels = 0

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="ndi-audio", daemon=True)
        self._thread.start()

    def join(self, timeout: float = 3.0) -> None:
        t = self._thread
        if t and t.is_alive():
            t.join(timeout=timeout)

    @staticmethod
    def default_format() -> tuple[int, int, int]:
        """(loopback_device_index, sample_rate, channels) for the default output."""
        import pyaudiowpatch as pa
        p = pa.PyAudio()
        try:
            wasapi = p.get_host_api_info_by_type(pa.paWASAPI)
            defout = p.get_device_info_by_index(wasapi["defaultOutputDevice"])
            lb = None
            for d in p.get_loopback_device_info_generator():
                if defout["name"] in d["name"]:
                    lb = d
                    break
            if lb is None:  # fall back to the first loopback endpoint
                for d in p.get_loopback_device_info_generator():
                    lb = d
                    break
            if lb is None:
                raise RuntimeError("no WASAPI loopback device")
            return int(lb["index"]), int(lb["defaultSampleRate"]), int(lb["maxInputChannels"]) or 2
        finally:
            p.terminate()

    def _run(self) -> None:
        import numpy as np
        import pyaudiowpatch as pa
        while not self._stop.is_set():
            p = None
            stream = None
            try:
                dev_index, rate, channels = self.default_format()
                self.rate, self.channels = rate, channels
                # The audience AudioSendFrame is fixed at open time; if the new
                # default device runs at a different rate, pitch would be wrong —
                # refuse rather than emit wrong-pitch audio.
                want_rate = self._expected_rate
                want_ch = self._expected_channels
                if rate != want_rate or channels != want_ch:
                    raise RuntimeError(
                        f"default device is {rate}Hz/{channels}ch, sender is "
                        f"{want_rate}Hz/{want_ch}ch — reconnect to re-init")
                p = pa.PyAudio()
                frames_per_buffer = max(256, rate // 100)   # ~10 ms
                stream = p.open(
                    format=pa.paFloat32, channels=channels, rate=rate, input=True,
                    input_device_index=dev_index, frames_per_buffer=frames_per_buffer)
                self.state = "streaming"
                self.error = ""
                if self._log:
                    self._log(f"NDI audio: loopback {rate}Hz/{channels}ch", "info")
                cur_default = dev_index
                check_t = time.perf_counter()
                while not self._stop.is_set():
                    data = stream.read(frames_per_buffer, exception_on_overflow=False)
                    # interleaved float32 -> planar (channels, samples)
                    a = np.frombuffer(data, dtype=np.float32)
                    if channels > 1:
                        a = a.reshape(-1, channels).T
                    else:
                        a = a.reshape(1, -1)
                    a = np.ascontiguousarray(a, dtype=np.float32)
                    with self._lock:
                        self._sender.write_audio(a)
                    # detect default-device switch ~2x/s and re-init the stream
                    now = time.perf_counter()
                    if now - check_t >= 0.5:
                        check_t = now
                        try:
                            new_default, _, _ = self.default_format()
                            if new_default != cur_default:
                                if self._log:
                                    self._log("NDI audio: default output changed — reopening", "info")
                                break
                        except Exception:  # noqa: BLE001
                            pass
            except Exception as exc:        # noqa: BLE001
                self.state = "error"
                self.error = f"{type(exc).__name__}: {exc}"
                if self._log:
                    self._log(f"NDI audio: {self.error}", "error")
            finally:
                try:
                    if stream is not None:
                        stream.stop_stream(); stream.close()
                except Exception:           # noqa: BLE001
                    pass
                try:
                    if p is not None:
                        p.terminate()
                except Exception:           # noqa: BLE001
                    pass
            if not self._stop.is_set():
                self._stop.wait(_RETRY_S)
        self.state = "off"


# ======================================================================
# Video sender — dxcam capture of one monitor -> NDI. Own thread + retry.
# ======================================================================

class _VideoSender:
    def __init__(self, ndi_name: str, monitor: dict, *, with_audio: bool = False, log: LogFn = None):
        self.ndi_name = ndi_name
        self.monitor = monitor
        self._with_audio = with_audio
        self._log = log
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self.paused = threading.Event()        # set during a presentation open (see NDIOutput.pause)
        self._lock = threading.Lock()          # guards the shared Sender
        self._audio: Optional[_AudioLoopback] = None
        # status (read by UI thread)
        self.state = "off"                     # off | streaming | error
        self.error = ""
        self.fps = 0.0
        self.connections = 0

    # -- lifecycle --
    def start(self) -> None:
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name=f"ndi-{self.ndi_name}", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        t = self._thread
        if t and t.is_alive():
            t.join(timeout=4.0)
        self._thread = None
        self.state = "off"
        self.fps = 0.0

    def status(self) -> dict:
        s = {"name": self.ndi_name, "state": self.state, "fps": round(self.fps, 1),
             "error": self.error, "connections": self.connections}
        if self._with_audio:
            a = self._audio
            s["audio_state"] = a.state if a else "off"
            s["audio_error"] = a.error if a else ""
        return s

    # -- worker --
    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self._run_once()
            except Exception as exc:            # noqa: BLE001
                self.state = "error"
                self.error = f"{type(exc).__name__}: {exc}"
                if self._log:
                    self._log(f"NDI {self.ndi_name}: {self.error}", "error")
            if not self._stop.is_set():
                self._stop.wait(_RETRY_S)       # retry every 2 s
        self.state = "off"

    def _run_once(self) -> None:
        import dxcam
        import numpy as np
        from cyndilib.sender import Sender
        from cyndilib.video_frame import VideoSendFrame
        from cyndilib.wrapper.ndi_structs import FourCC

        cam = None
        sender = None
        audio_frame = None
        try:
            cam = dxcam.create(device_idx=self.monitor["device_idx"],
                               output_idx=self.monitor["output_idx"], output_color="BGRA")
            # Wait for the first frame (a fresh duplication yields None until the
            # first desktop update — nudge it, but bail if the monitor is dead).
            first = None
            t0 = time.perf_counter()
            while first is None and not self._stop.is_set() and time.perf_counter() - t0 < 3.0:
                first = cam.grab()
                if first is None:
                    time.sleep(0.03)
            if first is None:
                raise RuntimeError("no frames from monitor (unplugged or asleep)")
            h, w = int(first.shape[0]), int(first.shape[1])
            # Downscale to <=1080p with a cheap integer stride (nearest-neighbour). Pushing a 4K
            # monitor as 4K60 BGRA is ~2 GB/s + heavy SpeedHQ encode, which starved the presentation
            # render (opens took ~2x longer with NDI on). 1080p is the standard NDI resolution and a
            # stride slice is essentially free. (cv2 is excluded from the build, so no cv2.resize.)
            step = 1
            while (w // step) > _MAX_W or (h // step) > _MAX_H:
                step += 1
            first_ds = first[::step, ::step]
            out_h, out_w = int(first_ds.shape[0]), int(first_ds.shape[1])

            sender = Sender(self.ndi_name)
            vf = VideoSendFrame()
            vf.set_resolution(out_w, out_h)
            vf.set_frame_rate(Fraction(_TARGET_FPS, 1))
            vf.set_fourcc(FourCC.BGRA)          # dxcam BGRA -> NDI BGRA, no conversion
            sender.set_video_frame(vf)

            if self._with_audio and audio_available():
                try:
                    from cyndilib.audio_frame import AudioSendFrame
                    _dev, rate, ch = _AudioLoopback.default_format()
                    audio_frame = AudioSendFrame()
                    audio_frame.sample_rate = rate
                    audio_frame.num_channels = ch
                    audio_frame.set_max_num_samples(rate)   # 1 s headroom
                    sender.set_audio_frame(audio_frame)     # MUST be before open()
                    self._audio_rate, self._audio_channels = rate, ch
                except Exception as exc:        # noqa: BLE001
                    audio_frame = None
                    if self._log:
                        self._log(f"NDI audio: setup failed ({exc}) — video only", "error")

            sender.open()
            with self._lock:
                self._sender = sender
            self.state = "streaming"
            self.error = ""
            if self._log:
                self._log(f"NDI {self.ndi_name}: streaming {out_w}×{out_h} @ {_TARGET_FPS}fps"
                          + (f" (down from {w}×{h})" if step > 1 else ""), "info")

            if self._with_audio and audio_frame is not None:
                self._audio = _AudioLoopback(sender, self._lock, self._stop, self._log,
                                             self._audio_rate, self._audio_channels)
                self._audio.start()

            # ── paced send loop: new frame (downscaled) or repeat last ──
            last_flat = np.ascontiguousarray(first_ds).reshape(-1)
            period = 1.0 / _TARGET_FPS
            next_t = time.perf_counter()
            fcount = 0
            fwin = next_t
            while not self._stop.is_set():
                # Paused during a presentation open: stop polling Desktop Duplication so we don't
                # fight the render for CPU/GIL/memory bandwidth exactly when the slide is loading.
                # Receivers hold the last frame for the ~seconds this lasts.
                if self.paused.is_set():
                    time.sleep(0.05)
                    next_t = time.perf_counter()   # don't burst-catch-up on resume
                    continue
                fr = cam.grab()
                if fr is not None:
                    last_flat = np.ascontiguousarray(fr[::step, ::step]).reshape(-1)
                with self._lock:
                    sender.write_video(last_flat)
                fcount += 1
                now = time.perf_counter()
                if now - fwin >= 1.0:
                    self.fps = fcount / (now - fwin)
                    fcount = 0
                    fwin = now
                    try:
                        self.connections = int(sender.get_num_connections(0))
                    except Exception:           # noqa: BLE001
                        pass
                next_t += period
                dt = next_t - time.perf_counter()
                if dt > 0:
                    time.sleep(dt)
                else:
                    next_t = time.perf_counter()   # fell behind — resync
        finally:
            if self._audio is not None:
                self._audio.join()
                self._audio = None
            self._sender = None
            try:
                if sender is not None:
                    sender.close()
            except Exception:                   # noqa: BLE001
                pass
            try:
                if cam is not None:
                    cam.release()
            except Exception:                   # noqa: BLE001
                pass


# ======================================================================
# Manager — the object the controller owns. start()/stop()/status().
# ======================================================================

class NDIOutput:
    def __init__(self, audience_key: str, presenter_key: str, log: LogFn = None):
        self._log = log
        self._audience = None
        self._presenter = None
        ok, err = available()
        self._available = ok
        self._avail_error = err
        aud = _monitor_from_key(audience_key) if ok else None
        pre = _monitor_from_key(presenter_key) if ok else None
        sender = _sender_class()
        if ok and aud is not None:
            self._audience = sender(AUDIENCE_NAME, aud, with_audio=True, log=log)
        if ok and pre is not None:
            self._presenter = sender(PRESENTER_NAME, pre, with_audio=False, log=log)
        self._audience_missing = ok and aud is None and bool(audience_key)
        self._presenter_missing = ok and pre is None and bool(presenter_key)

    def start(self) -> dict:
        if not self._available:
            return {"ok": False, "error": unavailable_text(self._avail_error)}
        if self._audience is None and self._presenter is None:
            return {"ok": False, "error": "pick at least one monitor to capture"}
        if MAC:
            needs = _mac_permission()
            if needs:
                return {"ok": False, "error": needs}
        if self._audience is not None:
            self._audience.start()
        if self._presenter is not None:
            self._presenter.start()
        return {"ok": True}

    def stop(self) -> None:
        if self._audience is not None:
            self._audience.stop()
        if self._presenter is not None:
            self._presenter.stop()

    def pause(self) -> None:
        """Pause video capture (both senders) — called while a presentation is opening so the
        4K grab burst doesn't slow the render. Idempotent; audio keeps streaming."""
        for s in (self._audience, self._presenter):
            if s is not None:
                s.paused.set()

    def resume(self) -> None:
        for s in (self._audience, self._presenter):
            if s is not None:
                s.paused.clear()

    def status(self) -> dict:
        def _slot(sender, missing):
            if sender is not None:
                return sender.status()
            return {"state": ("error" if missing else "off"),
                    "error": ("monitor not found" if missing else ""), "fps": 0.0}
        return {
            "available": self._available,
            "avail_error": self._avail_error,
            "audience": _slot(self._audience, self._audience_missing),
            "presenter": _slot(self._presenter, self._presenter_missing),
        }


# ======================================================================
# Follower — keeps the senders on the screens Display Setup names (1.10.2).
# ======================================================================

class Follower:
    """Owns the running NDIOutput (``out``; None while nothing is sent).

    start()  NDI was switched on: send the screens of this choice.
    follow() Display Setup changed (or the screens were read again): move to the new screens. Restarts only
             when the screens to send changed. An output screen that can't be captured stops the sending
             (never another screen instead); it starts again by itself when a later follow() finds it.
    stop()   NDI was switched off.
    """

    def __init__(self, make=None, monitors=None, log: LogFn = None):
        self._make = make or (lambda audience, presenter: NDIOutput(audience, presenter, log=log))
        self.monitors = monitors or list_monitors
        self.out = None
        self.keys: Optional[dict] = None
        self.wanted = False
        self._log = log
        self._said = ""                           # the refusal already in the log (Mac)

    def start(self, screens: list, choice: dict, presenter_too: bool) -> dict:
        self._end()
        self.wanted = True
        return self._run(screens_to_send(self.monitors(), screens, choice, presenter_too))

    def follow(self, screens: list, choice: dict, presenter_too: bool) -> bool:
        if not self.wanted:
            return False
        keys = screens_to_send(self.monitors(), screens, choice, presenter_too)
        if keys == self.keys:
            return False
        self._end()
        self._run(keys)
        return True

    def stop(self) -> None:
        self.wanted = False
        self.keys = None
        self._end()

    def _run(self, keys: dict) -> dict:
        self.keys = keys
        if not keys["audience"]:
            return {"ok": False, "error": NO_SCREEN}
        out = self._make(keys["audience"], keys["presenter"])
        res = out.start()
        if not res.get("ok"):
            self.keys = None                      # tried again at the next follow()
            # A Mac that has not given Screen Recording refuses here. With NDI left on, that happens as
            # SlideQueue starts, with no window to show it: it goes to the log, once.
            error = str(res.get("error") or "")
            if MAC and self._log and error and error != self._said:
                self._said = error
                self._log(error, "error")
            return res
        self.out = out
        self._said = ""
        return {"ok": True}

    def _end(self) -> None:
        out, self.out = self.out, None
        if out is not None:
            try:
                out.stop()
            except Exception:                     # noqa: BLE001
                pass
