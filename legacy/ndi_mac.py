"""
ndi_mac.py — NDI output on a Mac (1.16.0). ndi_output.py uses it when SlideQueue runs on macOS.

What is the same as on Windows: two sources, "SlideQueue Audience" (the output screen, with the system audio)
and "SlideQueue Presenter View" (the presenter screen, when asked for); they follow Display Setup; a failure
here never touches playback; SlideQueue does not carry NDI's runtime.

What is a Mac's own:
  * The screen is read with Apple's ScreenCaptureKit. macOS allows that only after Screen Recording is given to
    SlideQueue (System Settings › Privacy & Security › Screen & System Audio Recording), and gives it to a
    program as it starts: after allowing, SlideQueue is quit and opened again. SlideQueue asks for it when NDI
    is switched on, never before. There is no other way to another program's picture on a Mac.
  * ScreenCaptureKit also delivers the system audio, under the same permission.
  * The runtime is one file, libndi.dylib, called directly (ctypes): where NDI_RUNTIME_DIR_V6 points, in
    /usr/local/lib (NDI's own runtime installer), or inside NDI Tools' programs.
  * macOS (15 and later) asks again about once a month whether the program may go on recording the screen.
    Apple gives programs no way around it; MONTHLY_NOTE tells the operator.

Everything that needs macOS is imported inside the functions, so this file loads on Windows for the tests.
"""
from __future__ import annotations

import ctypes
import glob
import os
import threading
import time
from typing import Callable, NamedTuple, Optional

RUNTIME_FILE = "libndi.dylib"
RUNTIME_ENV = "NDI_RUNTIME_DIR_V6"
RUNTIME_URL = "http://ndi.link/NDIRedistV6Apple"   # NDI's own link to the runtime for Mac (NDILIB_REDIST_URL)
USUAL_PLACES = ("/usr/local/lib", "/Library/NDI SDK for Apple/lib/macOS")
TOOLS_GLOB = "/Applications/NDI*.app/Contents/Frameworks/" + RUNTIME_FILE
# Shown by the NDI page of Settings and by a start that fails (English here; i18n has the Hebrew).
NO_RUNTIME_LINE = ("NDI output needs the free NDI runtime, which is not on this Mac. Install NDI Tools for Mac, "
                   "or the runtime alone from {url}, then open Settings again.")
RUNTIME_NOTE = ("SlideQueue does not include NDI. It uses the NDI runtime on this Mac: NDI Tools has it, "
                "and NDI also offers the runtime alone. Both are free.")
NEEDS_SCREEN_RECORDING = ("NDI output needs Screen Recording: System Settings → Privacy & Security → "
                          "Screen & System Audio Recording. Allow SlideQueue there, then quit SlideQueue and "
                          "open it again.")
MONTHLY_NOTE = ("macOS asks again about once a month whether SlideQueue may go on recording the screen. "
                "Start SlideQueue with NDI on before the show, and answer it then.")
SCREEN_RECORDING_PANE = "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture"

TARGET_FPS = 30
MAX_W, MAX_H = 1920, 1080
RETRY_S = 2.0
FIRST_PICTURE_S = 3.0
NO_RUNTIME = "the NDI runtime is not installed"        # the same words as ndi_output.NO_RUNTIME

LogFn = Optional[Callable[[str, str], None]]


# ── the runtime ───────────────────────────────────────────────────────────

def _in_tools() -> list:
    return sorted(glob.glob(TOOLS_GLOB))


def runtime_file(env=None, isfile: Callable[[str], bool] = os.path.isfile,
                 in_apps: Callable[[], list] = _in_tools) -> Optional[str]:
    """The NDI runtime on this Mac (the path of libndi.dylib), or None."""
    env = os.environ if env is None else env
    places = [str(env.get(RUNTIME_ENV) or "").strip().rstrip("/")] + list(USUAL_PLACES)
    for folder in places:
        if folder and isfile(folder + "/" + RUNTIME_FILE):
            return folder + "/" + RUNTIME_FILE
    for path in in_apps():
        if isfile(path):
            return path
    return None


class _SendCreate(ctypes.Structure):
    _fields_ = [("p_ndi_name", ctypes.c_char_p), ("p_groups", ctypes.c_char_p),
                ("clock_video", ctypes.c_bool), ("clock_audio", ctypes.c_bool)]


class VideoFrame(ctypes.Structure):                    # NDIlib_video_frame_v2_t
    _fields_ = [("xres", ctypes.c_int), ("yres", ctypes.c_int), ("FourCC", ctypes.c_int),
                ("frame_rate_N", ctypes.c_int), ("frame_rate_D", ctypes.c_int),
                ("picture_aspect_ratio", ctypes.c_float), ("frame_format_type", ctypes.c_int),
                ("timecode", ctypes.c_int64), ("p_data", ctypes.c_void_p),
                ("line_stride_in_bytes", ctypes.c_int), ("p_metadata", ctypes.c_char_p),
                ("timestamp", ctypes.c_int64)]


class AudioFrame(ctypes.Structure):                    # NDIlib_audio_frame_v2_t: 32-bit float, channel after channel
    _fields_ = [("sample_rate", ctypes.c_int), ("no_channels", ctypes.c_int), ("no_samples", ctypes.c_int),
                ("timecode", ctypes.c_int64), ("p_data", ctypes.c_void_p),
                ("channel_stride_in_bytes", ctypes.c_int), ("p_metadata", ctypes.c_char_p),
                ("timestamp", ctypes.c_int64)]


FOURCC_BGRX = int.from_bytes(b"BGRX", "little")        # what ScreenCaptureKit delivers; the fourth byte is not alpha
PROGRESSIVE = 1                                        # NDIlib_frame_format_type_progressive
SYNTHESIZE = 0x7FFFFFFFFFFFFFFF                        # NDIlib_send_timecode_synthesize

_lib = None
_lib_lock = threading.Lock()


def load(path: str):
    """NDI's library, loaded once and initialised."""
    global _lib
    with _lib_lock:
        if _lib is not None:
            return _lib
        lib = ctypes.CDLL(path)
        lib.NDIlib_initialize.restype = ctypes.c_bool
        lib.NDIlib_version.restype = ctypes.c_char_p
        lib.NDIlib_send_create.restype = ctypes.c_void_p
        lib.NDIlib_send_create.argtypes = [ctypes.c_void_p]
        lib.NDIlib_send_send_video_v2.restype = None
        lib.NDIlib_send_send_video_v2.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        lib.NDIlib_send_send_audio_v2.restype = None
        lib.NDIlib_send_send_audio_v2.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        lib.NDIlib_send_get_no_connections.restype = ctypes.c_int
        lib.NDIlib_send_get_no_connections.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        lib.NDIlib_send_destroy.restype = None
        lib.NDIlib_send_destroy.argtypes = [ctypes.c_void_p]
        if not lib.NDIlib_initialize():
            raise RuntimeError("NDI does not run on this Mac's processor")
        _lib = lib
        return lib


def check(runtime: Callable[[], Optional[str]] = runtime_file, load: Callable[[str], object] = load) -> tuple:
    """Can NDI output run on this Mac? (ok, error). The permission is not part of this: it is asked for when
    NDI is switched on."""
    path = runtime()
    if not path:
        return False, NO_RUNTIME
    try:
        load(path)
        return True, ""
    except Exception as exc:                           # noqa: BLE001
        return False, f"{type(exc).__name__}: {exc}"


class Sender:
    """One NDI source. SlideQueue keeps the pace itself, so NDI's own clocks are off."""

    def __init__(self, name: str, fps: int = TARGET_FPS, lib=None) -> None:
        self._lib = lib or load(runtime_file() or RUNTIME_FILE)
        self._fps = int(fps)
        settings = _SendCreate(name.encode("utf-8"), None, False, False)
        self._inst = self._lib.NDIlib_send_create(ctypes.byref(settings))
        if not self._inst:
            raise RuntimeError(f"NDI could not create the source “{name}”")

    def video(self, data, w: int, h: int, stride: int) -> None:
        """One picture: BGRX, *stride* bytes a row. NDI has taken it when this returns."""
        buf = (ctypes.c_char * len(data)).from_buffer_copy(data) if isinstance(data, bytes) else data
        frame = VideoFrame(int(w), int(h), FOURCC_BGRX, self._fps, 1, 0.0, PROGRESSIVE, SYNTHESIZE,
                           ctypes.cast(buf, ctypes.c_void_p), int(stride), None, 0)
        self._lib.NDIlib_send_send_video_v2(self._inst, ctypes.byref(frame))

    def audio(self, data: bytes, rate: int, channels: int) -> None:
        """Sound: 32-bit float samples, channel after channel (as planar() gives them)."""
        channels = max(1, int(channels))
        samples = len(data) // 4 // channels
        if not samples:
            return
        buf = (ctypes.c_char * len(data)).from_buffer_copy(data)
        frame = AudioFrame(int(rate), channels, samples, SYNTHESIZE, ctypes.cast(buf, ctypes.c_void_p),
                           samples * 4, None, 0)
        self._lib.NDIlib_send_send_audio_v2(self._inst, ctypes.byref(frame))

    def connections(self) -> int:
        return int(self._lib.NDIlib_send_get_no_connections(self._inst, 0))

    def close(self) -> None:
        inst, self._inst = self._inst, None
        if inst:
            self._lib.NDIlib_send_destroy(inst)


# ── the screens, and the permission ───────────────────────────────────────────────

def fit(w: int, h: int, max_w: int = MAX_W, max_h: int = MAX_H) -> tuple:
    """The size a *w*×*h* screen is sent at: at most 1920×1080, its own shape, even numbers, never enlarged."""
    scale = min(1.0, max_w / float(w), max_h / float(h))
    if scale >= 1.0:
        return int(w), int(h)
    return max(2, int(w * scale) // 2 * 2), max(2, int(h * scale) // 2 * 2)


def list_monitors() -> list:
    """The screens that can be sent: [{key, label, width, height, pixel_width, pixel_height, primary,
    device_num, x, y}]. key is macOS's number of the screen; the place and size are in points, as Display Setup
    has them (that is how a screen of Display Setup is matched: ndi_output.match_monitor)."""
    try:
        import Quartz
        err, ids, count = Quartz.CGGetActiveDisplayList(16, None, None)
        if err:
            return []
        main = Quartz.CGMainDisplayID()
        out = []
        for n, did in enumerate(list(ids)[:count], start=1):
            b = Quartz.CGDisplayBounds(did)
            w, h = int(b.size.width), int(b.size.height)
            mode = Quartz.CGDisplayCopyDisplayMode(did)
            pw = int(Quartz.CGDisplayModeGetPixelWidth(mode)) if mode else w
            ph = int(Quartz.CGDisplayModeGetPixelHeight(mode)) if mode else h
            primary = did == main
            out.append({"key": str(int(did)), "label": f"Monitor {n} — {w}×{h}" + ("  (primary)" if primary else ""),
                        "width": w, "height": h, "pixel_width": pw or w, "pixel_height": ph or h,
                        "primary": primary, "device_num": None, "x": int(b.origin.x), "y": int(b.origin.y)})
        return out
    except Exception:                                  # noqa: BLE001
        return []


def screen_recording_allowed() -> bool:
    """Has this program Screen Recording? Asks macOS without showing anything."""
    try:
        import Quartz
        return bool(Quartz.CGPreflightScreenCaptureAccess())
    except Exception:                                  # noqa: BLE001
        return False


_asked = False


def ask_screen_recording() -> bool:
    """Ask macOS for Screen Recording, once a run. The first time macOS shows its own message and lists
    SlideQueue in System Settings; after that it shows nothing. True when it is already given."""
    global _asked
    if _asked:
        return screen_recording_allowed()
    _asked = True
    try:
        import Quartz
        return bool(Quartz.CGRequestScreenCaptureAccess())
    except Exception:                                  # noqa: BLE001
        return False


def open_screen_recording_settings(run=None) -> None:
    import subprocess
    (run or subprocess.run)(["open", SCREEN_RECORDING_PANE], capture_output=True, timeout=10)


# ── reading the screen: ScreenCaptureKit ─────────────────────────────────────────────────

class Frame(NamedTuple):
    data: bytes          # BGRX, top row first
    w: int
    h: int
    stride: int          # bytes a row (ScreenCaptureKit may pad a row)


_BGRA = int.from_bytes(b"BGRA", "big")                 # kCVPixelFormatType_32BGRA
_cf = {}


def _c(name: str):
    """CoreVideo / CoreMedia / CoreFoundation, loaded once with the few calls used here."""
    if not _cf:
        cv = ctypes.CDLL("/System/Library/Frameworks/CoreVideo.framework/CoreVideo")
        cm = ctypes.CDLL("/System/Library/Frameworks/CoreMedia.framework/CoreMedia")
        cfl = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        p, sz = ctypes.c_void_p, ctypes.c_size_t
        for fn, res, args in ((cv.CVPixelBufferLockBaseAddress, ctypes.c_int32, [p, ctypes.c_uint64]),
                              (cv.CVPixelBufferUnlockBaseAddress, ctypes.c_int32, [p, ctypes.c_uint64]),
                              (cv.CVPixelBufferGetBaseAddress, p, [p]),
                              (cv.CVPixelBufferGetBytesPerRow, sz, [p]),
                              (cv.CVPixelBufferGetWidth, sz, [p]),
                              (cv.CVPixelBufferGetHeight, sz, [p]),
                              (cm.CMSampleBufferGetImageBuffer, p, [p]),
                              (cm.CMSampleBufferGetNumSamples, ctypes.c_long, [p]),
                              (cm.CMSampleBufferGetFormatDescription, p, [p]),
                              (cm.CMAudioFormatDescriptionGetStreamBasicDescription, p, [p]),
                              (cm.CMSampleBufferGetAudioBufferListWithRetainedBlockBuffer, ctypes.c_int32,
                               [p, ctypes.POINTER(sz), p, sz, p, p, ctypes.c_uint32, ctypes.POINTER(p)]),
                              (cfl.CFRelease, None, [p])):
            fn.restype, fn.argtypes = res, args
        _cf.update(cv=cv, cm=cm, cf=cfl)
    return _cf[name]


class _ASBD(ctypes.Structure):                         # AudioStreamBasicDescription
    _fields_ = [("mSampleRate", ctypes.c_double), ("mFormatID", ctypes.c_uint32), ("mFormatFlags", ctypes.c_uint32),
                ("mBytesPerPacket", ctypes.c_uint32), ("mFramesPerPacket", ctypes.c_uint32),
                ("mBytesPerFrame", ctypes.c_uint32), ("mChannelsPerFrame", ctypes.c_uint32),
                ("mBitsPerChannel", ctypes.c_uint32), ("mReserved", ctypes.c_uint32)]


class _AudioBuffer(ctypes.Structure):
    _fields_ = [("mNumberChannels", ctypes.c_uint32), ("mDataByteSize", ctypes.c_uint32),
                ("mData", ctypes.c_void_p)]


_MAX_BUFFERS = 8


class _AudioBufferList(ctypes.Structure):
    _fields_ = [("mNumberBuffers", ctypes.c_uint32), ("mBuffers", _AudioBuffer * _MAX_BUFFERS)]


_FLOAT, _NON_INTERLEAVED = 1 << 0, 1 << 5              # kAudioFormatFlagIsFloat, kAudioFormatFlagIsNonInterleaved


def picture_of(sample_ptr: int) -> Optional[Frame]:
    """The picture in a ScreenCaptureKit sample (None when it carries none: the screen did not change)."""
    cv, cm = _c("cv"), _c("cm")
    buf = cm.CMSampleBufferGetImageBuffer(sample_ptr)
    if not buf:
        return None
    if cv.CVPixelBufferLockBaseAddress(buf, 1) != 0:               # 1: read only
        return None
    try:
        base = cv.CVPixelBufferGetBaseAddress(buf)
        stride, w, h = cv.CVPixelBufferGetBytesPerRow(buf), cv.CVPixelBufferGetWidth(buf), cv.CVPixelBufferGetHeight(buf)
        if not base or not stride or not h:
            return None
        return Frame(ctypes.string_at(base, stride * h), int(w), int(h), int(stride))
    finally:
        cv.CVPixelBufferUnlockBaseAddress(buf, 1)


def planar(mixed: bytes, channels: int, samples: int) -> bytes:
    """32-bit float sound that comes sample after sample (L R L R …) put channel after channel, as NDI
    takes it."""
    from array import array
    a = array("f")
    a.frombytes(mixed[:samples * channels * 4])
    return b"".join(a[c::channels].tobytes() for c in range(channels))


def sound_of(sample_ptr: int):
    """The sound in a ScreenCaptureKit sample: (32-bit float samples channel after channel, sample rate,
    channels), or None."""
    cm, cfl = _c("cm"), _c("cf")
    samples = int(cm.CMSampleBufferGetNumSamples(sample_ptr))
    fmt = cm.CMSampleBufferGetFormatDescription(sample_ptr)
    desc_ptr = cm.CMAudioFormatDescriptionGetStreamBasicDescription(fmt) if fmt else None
    if samples <= 0 or not desc_ptr:
        return None
    desc = ctypes.cast(desc_ptr, ctypes.POINTER(_ASBD)).contents
    if not desc.mFormatFlags & _FLOAT or desc.mBitsPerChannel != 32:
        return None                                                # ScreenCaptureKit delivers 32-bit float
    channels = int(desc.mChannelsPerFrame)
    # macOS wants the list's size to be exactly what this sample needs (anything else is error -12737,
    # build Mac, 2026-12-26): asked first, then read.
    abl, block, need = _AudioBufferList(), ctypes.c_void_p(), ctypes.c_size_t(0)
    read = cm.CMSampleBufferGetAudioBufferListWithRetainedBlockBuffer
    if read(sample_ptr, ctypes.byref(need), None, 0, None, None, 0, None) != 0:
        return None
    if not 0 < need.value <= ctypes.sizeof(abl):
        return None
    if read(sample_ptr, None, ctypes.byref(abl), need.value, None, None, 0, ctypes.byref(block)) != 0:
        return None
    try:
        rows = []
        for i in range(min(int(abl.mNumberBuffers), _MAX_BUFFERS)):
            b = abl.mBuffers[i]
            if b.mData and b.mDataByteSize:
                rows.append(ctypes.string_at(b.mData, b.mDataByteSize))
        if not rows:
            return None
        if desc.mFormatFlags & _NON_INTERLEAVED:                   # one buffer a channel
            if any(len(r) < samples * 4 for r in rows):
                return None
            return b"".join(r[:samples * 4] for r in rows), int(desc.mSampleRate), len(rows)
        if len(rows[0]) < samples * channels * 4:                  # one buffer: L R L R …
            return None
        return planar(rows[0], channels, samples), int(desc.mSampleRate), channels
    finally:
        if block:
            cfl.CFRelease(block)


_output_class = None


def _make_output_class():
    """The object ScreenCaptureKit hands its samples to (made once; needs PyObjC)."""
    global _output_class
    if _output_class is not None:
        return _output_class
    import objc
    import ScreenCaptureKit  # noqa: F401  (registers the protocols)
    from Foundation import NSObject

    class SlideQueueNDIStreamOutput(NSObject, protocols=[objc.protocolNamed("SCStreamOutput"),
                                                         objc.protocolNamed("SCStreamDelegate")]):
        def initWithOwner_(self, owner):
            self = objc.super(SlideQueueNDIStreamOutput, self).init()
            if self is not None:
                self._owner = owner
            return self

        def stream_didOutputSampleBuffer_ofType_(self, stream, sample, kind):
            try:
                self._owner._sample(objc.pyobjc_id(sample), int(kind))
            except Exception as exc:                               # noqa: BLE001  never into ScreenCaptureKit
                self._owner._failed(f"{type(exc).__name__}: {exc}")

        def stream_didStopWithError_(self, stream, error):
            self._owner._failed(str(error.localizedDescription()) if error is not None else "the capture stopped")

    _output_class = SlideQueueNDIStreamOutput
    return _output_class


class ScreenCapture:
    """One screen, read with ScreenCaptureKit at the size it is sent at. frame() gives the newest picture since
    the last call (None when the screen did not change); sound, when asked for, goes to
    on_audio(samples, rate, channels) on ScreenCaptureKit's own thread. Needs Screen Recording."""

    def __init__(self, monitor: dict, with_audio: bool = False, fps: int = TARGET_FPS) -> None:
        self.monitor = monitor
        self.with_audio = bool(with_audio)
        self.fps = int(fps)
        self.on_audio: Optional[Callable] = None
        self.error = ""                                # the reading stopped: why
        self.audio_error = ""                          # the picture is read, the system audio is not: why
        self._lock = threading.Lock()
        self._newest: Optional[Frame] = None
        self._stream = None
        self._out = None

    # ScreenCaptureKit's threads
    def _sample(self, sample_ptr: int, kind: int) -> None:
        if kind == 0:                                              # SCStreamOutputTypeScreen
            frame = picture_of(sample_ptr)
            if frame is not None:
                with self._lock:
                    self._newest = frame
        elif kind == 1 and self.on_audio is not None:              # SCStreamOutputTypeAudio
            got = sound_of(sample_ptr)
            if got is not None:
                self.on_audio(*got)

    def _failed(self, why: str) -> None:
        self.error = why

    def start(self, timeout: float = 10.0) -> None:
        import CoreMedia
        import ScreenCaptureKit as SCK
        want = int(self.monitor["key"])
        done, box = threading.Event(), {}

        def listed(content, error):
            box["content"], box["error"] = content, error
            done.set()
        SCK.SCShareableContent.getShareableContentExcludingDesktopWindows_onScreenWindowsOnly_completionHandler_(
            False, False, listed)
        if not done.wait(timeout):
            raise RuntimeError("macOS did not list the screens")
        if box.get("error") is not None or box.get("content") is None:
            raise RuntimeError(f"macOS refused the screen: {_text(box.get('error'))}")
        display = next((d for d in box["content"].displays() if int(d.displayID()) == want), None)
        if display is None:
            raise RuntimeError("the screen is not connected")
        w, h = fit(int(self.monitor.get("pixel_width") or self.monitor["width"]),
                   int(self.monitor.get("pixel_height") or self.monitor["height"]))
        cfg = SCK.SCStreamConfiguration.alloc().init()
        cfg.setWidth_(w)
        cfg.setHeight_(h)
        cfg.setPixelFormat_(_BGRA)
        cfg.setMinimumFrameInterval_(CoreMedia.CMTimeMake(1, self.fps))
        cfg.setShowsCursor_(False)
        cfg.setQueueDepth_(3)
        if self.with_audio:
            cfg.setCapturesAudio_(True)
            cfg.setSampleRate_(48000)
            cfg.setChannelCount_(2)
        content_filter = SCK.SCContentFilter.alloc().initWithDisplay_excludingWindows_(display, [])
        self._out = _make_output_class().alloc().initWithOwner_(self)
        stream = SCK.SCStream.alloc().initWithFilter_configuration_delegate_(content_filter, cfg, self._out)
        ok, err = stream.addStreamOutput_type_sampleHandlerQueue_error_(self._out, 0, None, None)
        if not ok:
            raise RuntimeError(f"macOS refused the picture: {_text(err)}")
        if self.with_audio:
            ok, err = stream.addStreamOutput_type_sampleHandlerQueue_error_(self._out, 1, None, None)
            if not ok:
                self.audio_error = f"no system audio: {_text(err)}"        # the picture is still sent
        started, res = threading.Event(), {}

        def began(error):
            res["error"] = error
            started.set()
        stream.startCaptureWithCompletionHandler_(began)
        if not started.wait(timeout):
            raise RuntimeError("macOS did not start reading the screen")
        if res.get("error") is not None:
            raise RuntimeError(f"macOS refused to read the screen: {_text(res['error'])}")
        self._stream = stream

    def frame(self) -> Optional[Frame]:
        with self._lock:
            frame, self._newest = self._newest, None
        return frame

    def close(self) -> None:
        stream, self._stream = self._stream, None
        self.on_audio = None
        if stream is not None:
            ended = threading.Event()
            try:
                stream.stopCaptureWithCompletionHandler_(lambda error: ended.set())
                ended.wait(3.0)
            except Exception:                                      # noqa: BLE001
                pass


def _text(error) -> str:
    try:
        return str(error.localizedDescription()) if error is not None else "no reason given"
    except Exception:                                              # noqa: BLE001
        return str(error)


def _open_capture(monitor: dict, with_audio: bool) -> ScreenCapture:
    cap = ScreenCapture(monitor, with_audio=with_audio)
    cap.start()
    return cap


# ── one source: a screen read and sent, on its own thread ───────────────────────────────────

class VideoSender:
    """The Mac's side of ndi_output._VideoSender, with the same face: start, stop, status, paused."""

    def __init__(self, ndi_name: str, monitor: dict, *, with_audio: bool = False, log: LogFn = None,
                 capture: Optional[Callable] = None, sender: Optional[Callable] = None,
                 sleep: Callable[[float], None] = time.sleep,
                 clock: Callable[[], float] = time.perf_counter) -> None:
        self.ndi_name = ndi_name
        self.monitor = monitor
        self._with_audio = with_audio
        self._log = log
        self._capture = capture or _open_capture
        self._sender = sender or (lambda name: Sender(name, fps=TARGET_FPS))
        self._sleep, self._clock = sleep, clock
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self.paused = threading.Event()        # set while a presentation opens (NDIOutput.pause)
        self._lock = threading.Lock()          # one sender, two threads (the picture here, the sound from macOS)
        self.state = "off"                     # off | streaming | error
        self.error = ""
        self.fps = 0.0
        self.connections = 0
        self.audio_state = "off"
        self.audio_error = ""

    def start(self) -> None:
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name=f"ndi-{self.ndi_name}", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        t = self._thread
        if t and t.is_alive():
            t.join(timeout=6.0)
        self._thread = None
        self.state = "off"
        self.fps = 0.0

    def status(self) -> dict:
        s = {"name": self.ndi_name, "state": self.state, "fps": round(self.fps, 1), "error": self.error,
             "connections": self.connections}
        if self._with_audio:
            s["audio_state"], s["audio_error"] = self.audio_state, self.audio_error
        return s

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self._run_once()
            except Exception as exc:                               # noqa: BLE001
                self.state = "error"
                self.error = f"{type(exc).__name__}: {exc}"
                if self._log:
                    self._log(f"NDI {self.ndi_name}: {self.error}", "error")
            if not self._stop.is_set():
                self._stop.wait(RETRY_S)
        self.state = "off"

    def _run_once(self) -> None:
        cap = sender = None
        try:
            cap = self._capture(self.monitor, self._with_audio)
            first, t0 = None, self._clock()
            while first is None and not self._stop.is_set() and self._clock() - t0 < FIRST_PICTURE_S:
                first = cap.frame()
                if first is None:
                    self._sleep(0.03)
            if first is None:
                if self._stop.is_set():
                    return
                raise RuntimeError(getattr(cap, "error", "") or "no picture from the screen (unplugged or asleep)")
            sender = self._sender(self.ndi_name)
            if self._with_audio:
                def sound(data, rate, channels, *, _sender=sender):
                    with self._lock:
                        _sender.audio(data, rate, channels)
                    self.audio_state = "streaming"
                cap.on_audio = sound
                self.audio_error = getattr(cap, "audio_error", "") or ""
                if self.audio_error:
                    self.audio_state = "error"         # the picture is sent; the window marks "no audio"
            self.state, self.error = "streaming", ""
            if self._log:
                self._log(f"NDI {self.ndi_name}: streaming {first.w}×{first.h} @ {TARGET_FPS}fps", "info")
            last, fresh = first, first
            period = 1.0 / TARGET_FPS
            next_t = fwin = self._clock()
            fcount = 0
            while not self._stop.is_set():
                # While a presentation opens nothing is sent (receivers hold the last picture); the reading
                # itself goes on, so no new capture starts in the middle of a show.
                if self.paused.is_set():
                    self._sleep(0.05)
                    next_t = self._clock()
                    continue
                last, fresh = fresh or cap.frame() or last, None    # an unchanged screen: the same picture again
                with self._lock:
                    sender.video(last.data, last.w, last.h, last.stride)
                fcount += 1
                now = self._clock()
                if now - fwin >= 1.0:
                    self.fps = fcount / (now - fwin)
                    fcount, fwin = 0, now
                    try:
                        self.connections = int(sender.connections())
                    except Exception:                              # noqa: BLE001
                        pass
                    if getattr(cap, "error", ""):                  # macOS stopped the reading
                        raise RuntimeError(cap.error)
                next_t += period
                dt = next_t - self._clock()
                if dt > 0:
                    self._sleep(dt)
                else:
                    next_t = self._clock()                         # fell behind: start counting again
        finally:
            self.audio_state = "off"
            if cap is not None:
                try:
                    cap.close()
                except Exception:                                  # noqa: BLE001
                    pass
            if sender is not None:
                try:
                    with self._lock:
                        sender.close()
                except Exception:                                  # noqa: BLE001
                    pass
