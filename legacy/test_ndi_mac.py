"""
test_ndi_mac.py — NDI output on a Mac (1.16.0).

    python legacy/test_ndi_mac.py
    ./mac_dev.sh gui '$PY legacy/test_ndi_mac.py'        (the tests with the real NDI runtime and the real screen)

On a Mac the screen is read with Apple's ScreenCaptureKit, which macOS allows once Screen Recording is given to
SlideQueue, and sent with the NDI runtime that is on the Mac (SlideQueue does not carry it, as on Windows).

  M1  The runtime is one file, libndi.dylib: looked for where NDI_RUNTIME_DIR_V6 points, in NDI's usual place,
      then inside NDI Tools' own programs. No file is "not installed", said in a sentence for a Mac.
  M2  The picture is sent at most 1920×1080, in the screen's own shape, never enlarged.
  M3  The frames handed to NDI have the layout its library expects.
  M4  The send loop: the first picture opens the sender; a screen that did not change is sent again; while a
      deck opens nothing is sent; the system audio goes to the audience source only; a screen that gives no
      picture is an error that is tried again, never a crash.
  M5  Screen Recording is asked for when NDI is switched on, not before. Without it nothing is sent and the
      answer says where to allow it. On Windows nothing of this runs.
  M6  (Mac) The real runtime loads, a source is created and takes frames; a receiver on the same Mac gets the
      picture that was sent.
  M7  (Mac) A picture and sound are read out of buffers of the kind ScreenCaptureKit hands over (made here, so
      no permission is needed); a screen macOS refuses is an error with macOS's reason.
  M8  (Mac, GUI session, Screen Recording given) The real screen is read: a picture of the asked size arrives.

M1 to M5 use stand-ins and run anywhere.
"""
from __future__ import annotations

import ctypes
import os
import sys
import threading
import time

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except AttributeError:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

import ndi_mac as M                             # noqa: E402
import ndi_output as N                          # noqa: E402
from testkit import mac_gui_only, mac_only, run_tests  # noqa: E402

TOOLS = "/Applications/NDI Scan Converter.app/Contents/Frameworks/libndi.dylib"


def _only(*paths):
    return lambda p: p in paths


# ── M1: the runtime ─────────────────────────────────────────────────────

def test_the_runtime_is_found_where_the_environment_points():
    got = M.runtime_file(env={"NDI_RUNTIME_DIR_V6": "/opt/ndi/"}, isfile=_only("/opt/ndi/libndi.dylib"),
                         in_apps=lambda: [])
    assert got == "/opt/ndi/libndi.dylib", got


def test_the_runtime_is_found_in_ndis_usual_place():
    got = M.runtime_file(env={}, isfile=_only("/usr/local/lib/libndi.dylib"), in_apps=lambda: [TOOLS])
    assert got == "/usr/local/lib/libndi.dylib", got            # the installed runtime comes before NDI Tools' copy


def test_the_runtime_is_found_inside_ndi_tools():
    got = M.runtime_file(env={}, isfile=_only(TOOLS), in_apps=lambda: [TOOLS])
    assert got == TOOLS, got


def test_no_file_is_no_runtime():
    assert M.runtime_file(env={"NDI_RUNTIME_DIR_V6": "/opt/ndi"}, isfile=lambda p: False, in_apps=lambda: []) is None


def test_without_a_runtime_the_reason_is_not_installed():
    assert M.check(runtime=lambda: None, load=lambda p: None) == (False, N.NO_RUNTIME)


def test_a_runtime_that_does_not_load_is_reported_as_it_is():
    def load(path):
        raise OSError("mach-o file, but is an incompatible architecture")
    ok, err = M.check(runtime=lambda: TOOLS, load=load)
    assert not ok and err.startswith("OSError: mach-o file"), err


def test_a_runtime_that_loads_is_available():
    seen = []
    assert M.check(runtime=lambda: TOOLS, load=seen.append) == (True, "") and seen == [TOOLS]


def test_the_sentences_are_for_a_mac_on_a_mac_and_for_a_pc_on_a_pc():
    was = N.MAC
    try:
        N.MAC = True
        mac = N.unavailable_text(N.NO_RUNTIME)
        assert "this Mac" in mac and "PC" not in mac and M.RUNTIME_URL in mac, mac
        assert N.runtime_texts()["url"] == M.RUNTIME_URL and "this Mac" in N.runtime_texts()["note"]
        N.MAC = False
        pc = N.unavailable_text(N.NO_RUNTIME)
        assert "this PC" in pc and N.RUNTIME_URL in pc, pc
        assert N.runtime_texts() == {"missing": N.NO_RUNTIME_LINE, "note": N.RUNTIME_NOTE, "url": N.RUNTIME_URL}
    finally:
        N.MAC = was


def test_the_mac_sentences_have_a_hebrew_translation():
    import i18n
    for line in (M.NO_RUNTIME_LINE, M.RUNTIME_NOTE, M.NEEDS_SCREEN_RECORDING, M.MONTHLY_NOTE):
        assert line in i18n.HE, line


# ── M2: the size ─────────────────────────────────────────────────────────

def test_the_picture_is_at_most_1080p_in_the_screens_own_shape():
    assert M.fit(1920, 1080) == (1920, 1080)
    assert M.fit(800, 600) == (800, 600)                        # never enlarged
    assert M.fit(3840, 2160) == (1920, 1080)
    w, h = M.fit(3024, 1964)                                    # a MacBook's built-in screen
    assert h == 1080 and w % 2 == 0 and abs(w / h - 3024 / 1964) < 0.005, (w, h)
    w, h = M.fit(5120, 1440)                                    # very wide: the width decides
    assert w == 1920 and h % 2 == 0 and abs(w / h - 5120 / 1440) < 0.01, (w, h)


# ── M3: what NDI's library is handed ─────────────────────────────────────

class FakeLib:
    """Stands in for libndi: remembers what it was called with."""

    def __init__(self):
        self.calls = []
        self.frames = []
        self.sound = []

    def NDIlib_send_create(self, settings):
        s = settings.contents if hasattr(settings, "contents") else settings._obj
        self.calls.append(("create", s.p_ndi_name, bool(s.clock_video), bool(s.clock_audio)))
        return 0xBEEF

    def NDIlib_send_send_video_v2(self, inst, frame):
        f = frame._obj
        size = f.line_stride_in_bytes * f.yres
        self.frames.append((inst, f.xres, f.yres, f.FourCC, f.frame_rate_N, f.frame_rate_D,
                            f.frame_format_type, f.line_stride_in_bytes, ctypes.string_at(f.p_data, size)))

    def NDIlib_send_send_audio_v2(self, inst, frame):
        f = frame._obj
        self.sound.append((inst, f.sample_rate, f.no_channels, f.no_samples, f.channel_stride_in_bytes,
                           ctypes.string_at(f.p_data, f.channel_stride_in_bytes * f.no_channels)))

    def NDIlib_send_get_no_connections(self, inst, timeout):
        return 2

    def NDIlib_send_destroy(self, inst):
        self.calls.append(("destroy", inst))


def test_the_frames_have_the_layout_ndis_library_expects():
    assert ctypes.sizeof(M.VideoFrame) == 72 and ctypes.sizeof(M.AudioFrame) == 56
    assert M.VideoFrame.p_data.offset == 40 and M.VideoFrame.line_stride_in_bytes.offset == 48
    assert M.AudioFrame.p_data.offset == 24 and M.AudioFrame.channel_stride_in_bytes.offset == 32
    assert M.FOURCC_BGRX == int.from_bytes(b"BGRX", "little")


def test_a_picture_goes_to_ndi_as_it_was_read():
    lib = FakeLib()
    s = M.Sender("SlideQueue Audience", fps=30, lib=lib)
    assert lib.calls == [("create", b"SlideQueue Audience", False, False)]     # SlideQueue keeps the pace itself
    pixels = bytes(range(48))                                   # 2 rows of 24 bytes: 4 pixels and 8 bytes of padding
    s.video(pixels, 4, 2, 24)
    inst, w, h, fourcc, n, d, kind, stride, data = lib.frames[0]
    assert (inst, w, h, n, d, stride) == (0xBEEF, 4, 2, 30, 1, 24)
    assert fourcc == M.FOURCC_BGRX and kind == 1 and data == pixels            # progressive, whole frames
    assert s.connections() == 2
    s.close()
    s.close()                                                   # twice is harmless
    assert lib.calls[-1] == ("destroy", 0xBEEF) and lib.calls.count(("destroy", 0xBEEF)) == 1


def test_sound_goes_to_ndi_channel_after_channel():
    from array import array
    lib = FakeLib()
    s = M.Sender("SlideQueue Audience", lib=lib)
    left, right = array("f", [0, 1, 2, 3]).tobytes(), array("f", [0, -1, -2, -3]).tobytes()
    s.audio(left + right, 48000, 2)
    inst, rate, channels, samples, stride, data = lib.sound[0]
    assert (rate, channels, samples, stride) == (48000, 2, 4, 16)
    assert data == left + right


def test_sound_that_comes_sample_after_sample_is_put_channel_after_channel():
    from array import array
    mixed = array("f", [1, -1, 2, -2, 3, -3]).tobytes()          # L R L R L R
    assert M.planar(mixed, 2, 3) == array("f", [1, 2, 3, -1, -2, -3]).tobytes()
    assert M.planar(mixed + b"\0" * 8, 2, 3) == array("f", [1, 2, 3, -1, -2, -3]).tobytes()   # no more than asked


# ── M4: the send loop ──────────────────────────────────────────────────────

class FakeCapture:
    def __init__(self, frames, owner=None, stop_after=None):
        self.frames = list(frames)
        self.asked = 0
        self.closed = False
        self.on_audio = None
        self.owner, self.stop_after = owner, stop_after

    def frame(self):
        self.asked += 1
        if self.stop_after is not None and self.asked >= self.stop_after:
            self.owner._stop.set()
        return self.frames.pop(0) if self.frames else None

    def close(self):
        self.closed = True


class FakeSender:
    def __init__(self, name):
        self.name, self.sent, self.sound, self.closed = name, [], [], False

    def video(self, data, w, h, stride):
        self.sent.append((data, w, h, stride))

    def audio(self, data, rate, channels):
        self.sound.append((data, rate, channels))

    def connections(self):
        return 1

    def close(self):
        self.closed = True


def FRAME(tag, w=4, h=2):
    return M.Frame(bytes([tag]) * (w * 4 * h), w, h, w * 4)


def looping(frames, *, stop_after, with_audio=False, paused_until=None):
    """A sender on stand-ins that runs its loop once and stops after *stop_after* looks at the screen."""
    made = {}
    logs = []

    def capture(monitor, with_audio):
        made["capture"] = FakeCapture(frames, owner=vs, stop_after=stop_after)
        made["asked"] = (monitor, with_audio)
        return made["capture"]

    def sender(name):
        made["sender"] = FakeSender(name)
        return made["sender"]
    vs = M.VideoSender("SlideQueue Audience", {"key": "3", "width": 800, "height": 600}, with_audio=with_audio,
                       log=lambda m, level: logs.append((level, m)), capture=capture, sender=sender,
                       sleep=lambda s: None)
    return vs, made, logs


def test_the_first_picture_opens_the_source_and_an_unchanged_screen_is_sent_again():
    vs, made, logs = looping([FRAME(1), None, FRAME(2)], stop_after=4)
    vs._run_once()
    sent = [f[0][0] for f in made["sender"].sent]
    assert sent[:3] == [1, 1, 2], sent                           # the screen did not change: the same picture again
    assert made["sender"].sent[0][1:] == (4, 2, 16)
    assert made["capture"].closed and made["sender"].closed
    assert made["asked"] == ({"key": "3", "width": 800, "height": 600}, False)
    assert any("streaming 4×2" in m for _l, m in logs), logs


def test_while_a_deck_opens_nothing_is_sent():
    vs, made, logs = looping([FRAME(1), FRAME(2), FRAME(3)], stop_after=5)
    sent_while_paused = []

    def sleep(seconds):
        if vs.paused.is_set():
            sent_while_paused.append((len(made["sender"].sent), made["capture"].closed))
            if len(sent_while_paused) == 3:
                vs.paused.clear()                                # the deck is open: sending goes on
    vs._sleep = sleep
    vs.paused.set()
    vs._run_once()
    # nothing sent, and the reading of the screen is not ended: no new start in the middle of a show
    assert sent_while_paused == [(0, False)] * 3, sent_while_paused
    assert len(made["sender"].sent) >= 1


def test_the_system_audio_goes_to_the_audience_source_only():
    vs, made, logs = looping([FRAME(1)], stop_after=3, with_audio=True)
    vs._run_once()
    assert made["asked"][1] is True
    made_cb = made["capture"].on_audio
    assert callable(made_cb)
    vs2, made2, _ = looping([FRAME(1)], stop_after=3, with_audio=False)
    vs2._run_once()
    assert made2["asked"][1] is False and made2["capture"].on_audio is None


def test_sound_that_arrives_is_passed_on_and_shown_as_streaming():
    made, shown = {}, []

    class Cap(FakeCapture):
        def frame(self):
            got = super().frame()
            if self.asked == 2 and self.on_audio:
                self.on_audio(b"two channels", 48000, 2)         # ScreenCaptureKit's thread, in the real thing
                shown.append(vs.status()["audio_state"])
            return got

    def capture(monitor, with_audio):
        made["capture"] = Cap([FRAME(1)], owner=vs, stop_after=4)
        return made["capture"]

    def sender(name):
        made["sender"] = FakeSender(name)
        return made["sender"]
    vs = M.VideoSender("SlideQueue Audience", {"key": "1"}, with_audio=True, capture=capture, sender=sender,
                       sleep=lambda s: None)
    vs._run_once()
    assert made["sender"].sound == [(b"two channels", 48000, 2)]
    assert shown == ["streaming"] and vs.status()["audio_state"] == "off"      # off again once the source is closed


def test_a_mac_that_gives_the_picture_but_not_the_sound_is_marked_no_audio():
    made, shown = {}, []

    class Cap(FakeCapture):
        audio_error = "no system audio: refused"

        def frame(self):
            got = super().frame()
            if self.asked == 2:
                shown.append(dict(vs.status()))
            return got

    def capture(monitor, with_audio):
        made["capture"] = Cap([FRAME(1)], owner=vs, stop_after=3)
        return made["capture"]
    vs = M.VideoSender("SlideQueue Audience", {"key": "1"}, with_audio=True, capture=capture, sender=FakeSender,
                       sleep=lambda s: None)
    vs._run_once()
    assert shown[0]["state"] == "streaming" and shown[0]["audio_state"] == "error", shown   # the window's mark
    assert shown[0]["audio_error"] == "no system audio: refused"


def test_a_screen_that_gives_no_picture_is_an_error_not_a_crash():
    def capture(monitor, with_audio):
        return FakeCapture([], owner=None)
    clock = iter(range(0, 100))
    vs = M.VideoSender("SlideQueue Audience", {"key": "9"}, capture=capture, sender=FakeSender,
                       sleep=lambda s: None, clock=lambda: float(next(clock)))
    try:
        vs._run_once()
    except RuntimeError as exc:
        assert "no picture" in str(exc), exc
    else:
        raise AssertionError("no picture, and no error")


def test_the_worker_reports_an_error_and_tries_again():
    tries = []

    def capture(monitor, with_audio):
        tries.append(1)
        if len(tries) >= 2:
            vs._stop.set()
        raise RuntimeError("the screen is gone")
    logs = []
    vs = M.VideoSender("SlideQueue Audience", {"key": "9"}, capture=capture, sender=FakeSender,
                       log=lambda m, level: logs.append((level, m)), sleep=lambda s: None)
    vs._stop.wait = lambda seconds=None: vs._stop.is_set()       # no real 2 s between the tries
    vs._run()
    assert len(tries) == 2 and vs.state == "off"
    assert ("error", "NDI SlideQueue Audience: RuntimeError: the screen is gone") in logs, logs


def test_status_has_what_the_window_shows():
    vs, made, logs = looping([FRAME(1)], stop_after=2, with_audio=True)
    st = vs.status()
    assert st["name"] == "SlideQueue Audience" and st["state"] == "off" and st["fps"] == 0.0
    assert st["audio_state"] == "off" and "connections" in st and "error" in st


# ── M5: Screen Recording is asked for when NDI is switched on ──────────────────────

def _output(allowed, monitors, was_asked):
    """An NDIOutput as on a Mac, with stand-ins for the permission, the screens and the senders."""
    started = []

    class Stub:
        def __init__(self, name, monitor, with_audio=False, log=None):
            self.name = name
            self.paused = threading.Event()

        def start(self):
            started.append(self.name)

        def stop(self):
            pass

        def status(self):
            return {"state": "streaming"}
    keep = (N.MAC, N.available, N.list_monitors, M.screen_recording_allowed, M.ask_screen_recording, M.VideoSender)
    N.MAC = True
    N.available = lambda *a, **k: (True, "")
    N.list_monitors = lambda: monitors
    M.screen_recording_allowed = lambda: allowed
    M.ask_screen_recording = lambda: was_asked.append(1) or False
    M.VideoSender = Stub
    try:
        out = N.NDIOutput("3", "")
        return out.start(), started
    finally:
        N.MAC, N.available, N.list_monitors, M.screen_recording_allowed, M.ask_screen_recording, M.VideoSender = keep


SCREENS = [{"key": "3", "label": "Monitor 1", "width": 800, "height": 600, "primary": False, "x": -800, "y": 0}]


def test_without_screen_recording_nothing_is_sent_and_macos_is_asked():
    asked = []
    res, started = _output(False, SCREENS, asked)
    assert res == {"ok": False, "error": M.NEEDS_SCREEN_RECORDING}, res
    assert started == [] and asked == [1]
    assert "Screen & System Audio Recording" in M.NEEDS_SCREEN_RECORDING
    assert "open it again" in M.NEEDS_SCREEN_RECORDING            # macOS gives it to a program only as it starts


def test_with_screen_recording_the_source_starts_and_macos_is_not_asked():
    asked = []
    res, started = _output(True, SCREENS, asked)
    assert res == {"ok": True} and started == [N.AUDIENCE_NAME] and asked == []


def test_making_the_output_asks_for_nothing():
    """Settings and the window build an NDIOutput's state without NDI being switched on: no prompt then."""
    asked = []
    keep = (N.MAC, N.available, N.list_monitors, M.ask_screen_recording, M.screen_recording_allowed)
    N.MAC, N.available, N.list_monitors = True, (lambda *a, **k: (True, "")), (lambda: SCREENS)
    M.ask_screen_recording = lambda: asked.append(1) or False
    M.screen_recording_allowed = lambda: asked.append("looked") or False
    try:
        N.NDIOutput("3", "").status()
    finally:
        N.MAC, N.available, N.list_monitors, M.ask_screen_recording, M.screen_recording_allowed = keep
    assert asked == []


def test_on_windows_the_permission_is_never_looked_at():
    asked = []
    keep = (N.MAC, N.available, N.list_monitors, M.ask_screen_recording, M.screen_recording_allowed)
    N.MAC, N.available, N.list_monitors = False, (lambda *a, **k: (True, "")), (lambda: [])
    M.ask_screen_recording = lambda: asked.append(1) or False
    M.screen_recording_allowed = lambda: asked.append("looked") or False
    try:
        res = N.NDIOutput("", "").start()
    finally:
        N.MAC, N.available, N.list_monitors, M.ask_screen_recording, M.screen_recording_allowed = keep
    assert asked == [] and res == {"ok": False, "error": "pick at least one monitor to capture"}, res


class _Refused:
    def start(self):
        return {"ok": False, "error": M.NEEDS_SCREEN_RECORDING}

    def stop(self):
        pass


def _follower(mac: bool):
    """NDI was on when SlideQueue started, and the Mac refuses the screen: what the log gets."""
    logs = []
    keep = N.MAC
    N.MAC = mac
    try:
        f = N.Follower(make=lambda audience, presenter: _Refused(), monitors=lambda: SCREENS,
                       log=lambda m, level: logs.append((level, m)))
        screens = [dict(SCREENS[0])]
        choice = {"output": "Monitor 1", "presenter": "", "presenter_view": False}
        res = f.start(screens, choice, False)
        f.follow(screens, choice, False)                         # Display Setup is read again: tried again
        f.follow(screens, choice, False)
    finally:
        N.MAC = keep
    return res, logs


def test_ndi_left_on_without_the_permission_is_said_once_in_the_log():
    res, logs = _follower(mac=True)
    assert res == {"ok": False, "error": M.NEEDS_SCREEN_RECORDING}
    assert logs == [("error", M.NEEDS_SCREEN_RECORDING)], logs    # at the start of SlideQueue no window shows it


def test_on_windows_the_follower_logs_as_before():
    res, logs = _follower(mac=False)
    assert res["ok"] is False and logs == [], logs


# ── M6: the real runtime (Mac) ─────────────────────────────────────────────────

class _Source(ctypes.Structure):                                # NDIlib_source_t
    _fields_ = [("p_ndi_name", ctypes.c_char_p), ("p_url_address", ctypes.c_char_p)]


class _FindCreate(ctypes.Structure):
    _fields_ = [("show_local_sources", ctypes.c_bool), ("p_groups", ctypes.c_char_p),
                ("p_extra_ips", ctypes.c_char_p)]


class _RecvCreate(ctypes.Structure):                            # NDIlib_recv_create_v3_t
    _fields_ = [("source_to_connect_to", _Source), ("color_format", ctypes.c_int), ("bandwidth", ctypes.c_int),
                ("allow_video_fields", ctypes.c_bool), ("p_ndi_recv_name", ctypes.c_char_p)]


def _receive_one(lib, name: str, seconds: float):
    """A receiver on this Mac: finds the source whose name ends with (*name*) and takes one picture from it.
    (width, height, the first bytes as BGRX) or None."""
    p = ctypes.c_void_p
    lib.NDIlib_find_create_v2.restype, lib.NDIlib_find_create_v2.argtypes = p, [p]
    lib.NDIlib_find_wait_for_sources.restype, lib.NDIlib_find_wait_for_sources.argtypes = ctypes.c_bool, [p, ctypes.c_uint32]
    lib.NDIlib_find_get_current_sources.restype = ctypes.POINTER(_Source)
    lib.NDIlib_find_get_current_sources.argtypes = [p, ctypes.POINTER(ctypes.c_uint32)]
    lib.NDIlib_find_destroy.restype, lib.NDIlib_find_destroy.argtypes = None, [p]
    lib.NDIlib_recv_create_v3.restype, lib.NDIlib_recv_create_v3.argtypes = p, [p]
    lib.NDIlib_recv_capture_v2.restype, lib.NDIlib_recv_capture_v2.argtypes = ctypes.c_int, [p, p, p, p, ctypes.c_uint32]
    lib.NDIlib_recv_free_video_v2.restype, lib.NDIlib_recv_free_video_v2.argtypes = None, [p, p]
    lib.NDIlib_recv_destroy.restype, lib.NDIlib_recv_destroy.argtypes = None, [p]
    find = lib.NDIlib_find_create_v2(ctypes.byref(_FindCreate(True, None, None)))
    recv = None
    end = time.monotonic() + seconds
    try:
        source = None
        while source is None and time.monotonic() < end:
            lib.NDIlib_find_wait_for_sources(find, 1000)
            count = ctypes.c_uint32(0)
            found = lib.NDIlib_find_get_current_sources(find, ctypes.byref(count))
            for i in range(count.value):
                if (found[i].p_ndi_name or b"").decode("utf-8", "replace").endswith(f"({name})"):
                    source = _Source(found[i].p_ndi_name, found[i].p_url_address)
        if source is None:
            return None
        recv = lib.NDIlib_recv_create_v3(ctypes.byref(_RecvCreate(source, 0, 100, True, b"SlideQueue test receiver")))
        frame = M.VideoFrame()
        while time.monotonic() < end:
            if lib.NDIlib_recv_capture_v2(recv, ctypes.byref(frame), None, None, 1000) == 1:      # a picture
                got = (frame.xres, frame.yres, ctypes.string_at(frame.p_data, 16))
                lib.NDIlib_recv_free_video_v2(recv, ctypes.byref(frame))
                return got
        return None
    finally:
        if recv:
            lib.NDIlib_recv_destroy(recv)
        lib.NDIlib_find_destroy(find)


@mac_only
def test_real_screens_are_listed_with_their_place():
    mons = M.list_monitors()
    print("   screens for NDI:", mons)
    assert mons and all(m["key"] and m["width"] > 0 and m["height"] > 0 for m in mons)
    assert sum(1 for m in mons if m["primary"]) == 1
    from monitors import list_monitors
    for screen in N.screens_from(list_monitors()):
        assert N.match_monitor(mons, screen) is not None, screen     # every screen of Display Setup is found


@mac_only
def test_real_runtime_loads_and_a_receiver_gets_the_picture_that_was_sent():
    path = M.runtime_file()
    assert path, "no NDI runtime on this Mac (NDI Tools has it)"
    lib = M.load(path)
    print("   NDI runtime:", path, "|", lib.NDIlib_version().decode())
    name = "SlideQueue test %d" % os.getpid()
    sender = M.Sender(name, fps=30)
    w, h = 64, 36
    pixels = bytes([10, 200, 30, 255]) * (w * h)                 # one colour: blue 10, green 200, red 30
    stop = threading.Event()

    def feed():
        while not stop.is_set():
            sender.video(pixels, w, h, w * 4)
            time.sleep(1 / 30)
    threading.Thread(target=feed, daemon=True).start()
    try:
        got = _receive_one(lib, name, seconds=20)
        print("   received:", got and (got[0], got[1], tuple(got[2][:4])), "| receivers connected:",
              sender.connections())
        assert got is not None, "the source was not found or sent no picture (Local Network not allowed?)"
        gw, gh, data = got
        assert (gw, gh) == (w, h), (gw, gh)
        blue, green, red = data[0], data[1], data[2]             # NDI compresses: near, not equal
        assert abs(blue - 10) <= 12 and abs(green - 200) <= 12 and abs(red - 30) <= 12, tuple(data[:4])
    finally:
        stop.set()
        time.sleep(0.1)
        sender.close()


# ── M7: macOS's own buffers, made here (Mac; no permission needed) ───────────────────────

@mac_only
def test_real_picture_is_read_out_of_a_sample_as_macos_hands_it_over():
    import objc
    import CoreMedia
    import Quartz
    err, pixels = Quartz.CVPixelBufferCreate(None, 8, 4, int.from_bytes(b"BGRA", "big"), None, None)
    assert err == 0
    cv = M._c("cv")
    Quartz.CVPixelBufferLockBaseAddress(pixels, 0)
    stride = cv.CVPixelBufferGetBytesPerRow(objc.pyobjc_id(pixels))
    row = bytes([10, 200, 30, 255]) * (stride // 4)
    ctypes.memmove(cv.CVPixelBufferGetBaseAddress(objc.pyobjc_id(pixels)), row * 4, stride * 4)
    Quartz.CVPixelBufferUnlockBaseAddress(pixels, 0)
    err, fmt = CoreMedia.CMVideoFormatDescriptionCreateForImageBuffer(None, pixels, None)
    assert err == 0
    timing = CoreMedia.CMSampleTimingInfo()
    timing.duration = CoreMedia.CMTimeMake(1, 30)
    timing.presentationTimeStamp = CoreMedia.CMTimeMake(0, 30)
    timing.decodeTimeStamp = CoreMedia.kCMTimeInvalid
    err, sample = CoreMedia.CMSampleBufferCreateReadyWithImageBuffer(None, pixels, fmt, timing, None)
    assert err == 0
    frame = M.picture_of(objc.pyobjc_id(sample))
    print("   picture:", frame.w, "×", frame.h, "stride", frame.stride, "(macOS pads a row)")
    assert (frame.w, frame.h) == (8, 4) and frame.stride >= 32 and len(frame.data) == frame.stride * 4
    assert tuple(frame.data[:4]) == (10, 200, 30, 255) and frame.data[frame.stride:frame.stride + 4] == row[:4]


class _CMTime(ctypes.Structure):
    _fields_ = [("value", ctypes.c_int64), ("timescale", ctypes.c_int32), ("flags", ctypes.c_uint32),
                ("epoch", ctypes.c_int64)]


def _sound_sample(data: bytes, channels: int, samples: int, one_buffer_a_channel: bool) -> int:
    """A CMSampleBuffer of 32-bit float sound, as ScreenCaptureKit delivers it. Its address."""
    cm = M._c("cm")
    p = ctypes.c_void_p
    frame_bytes = 4 if one_buffer_a_channel else 4 * channels
    flags = 1 | 8 | (32 if one_buffer_a_channel else 0)         # float, packed, (not interleaved)
    desc = M._ASBD(48000.0, int.from_bytes(b"lpcm", "big"), flags, frame_bytes, 1, frame_bytes, channels, 32, 0)
    fmt, block, sample = p(), p(), p()
    cm.CMAudioFormatDescriptionCreate.restype = ctypes.c_int32
    cm.CMAudioFormatDescriptionCreate.argtypes = [p, p, ctypes.c_size_t, p, ctypes.c_size_t, p, p, ctypes.POINTER(p)]
    assert cm.CMAudioFormatDescriptionCreate(None, ctypes.byref(desc), 0, None, 0, None, None, ctypes.byref(fmt)) == 0
    cm.CMBlockBufferCreateWithMemoryBlock.restype = ctypes.c_int32
    cm.CMBlockBufferCreateWithMemoryBlock.argtypes = [p, p, ctypes.c_size_t, p, p, ctypes.c_size_t, ctypes.c_size_t,
                                                      ctypes.c_uint32, ctypes.POINTER(p)]
    assert cm.CMBlockBufferCreateWithMemoryBlock(None, None, len(data), None, None, 0, len(data), 1,
                                                 ctypes.byref(block)) == 0
    cm.CMBlockBufferReplaceDataBytes.restype = ctypes.c_int32
    cm.CMBlockBufferReplaceDataBytes.argtypes = [ctypes.c_char_p, p, ctypes.c_size_t, ctypes.c_size_t]
    assert cm.CMBlockBufferReplaceDataBytes(data, block, 0, len(data)) == 0
    make = cm.CMAudioSampleBufferCreateReadyWithPacketDescriptions
    make.restype = ctypes.c_int32
    make.argtypes = [p, p, p, ctypes.c_long, _CMTime, p, ctypes.POINTER(p)]
    assert make(None, block, fmt, samples, _CMTime(0, 48000, 1, 0), None, ctypes.byref(sample)) == 0
    return sample.value


@mac_only
def test_real_sound_is_read_out_of_a_sample_with_a_buffer_a_channel():
    from array import array
    left, right = array("f", [0.25, 0.5, 0.75]).tobytes(), array("f", [-0.25, -0.5, -0.75]).tobytes()
    got = M.sound_of(_sound_sample(left + right, 2, 3, one_buffer_a_channel=True))
    assert got == (left + right, 48000, 2), got


@mac_only
def test_real_sound_is_read_out_of_a_sample_that_mixes_the_channels():
    from array import array
    mixed = array("f", [0.25, -0.25, 0.5, -0.5, 0.75, -0.75]).tobytes()
    got = M.sound_of(_sound_sample(mixed, 2, 3, one_buffer_a_channel=False))
    assert got == (array("f", [0.25, 0.5, 0.75, -0.25, -0.5, -0.75]).tobytes(), 48000, 2), got


@mac_gui_only
def test_real_screen_that_macos_refuses_is_an_error_with_its_reason():
    if M.screen_recording_allowed():
        print("   NOT RUN: Screen Recording is given, so nothing is refused")
        return
    cap = M.ScreenCapture(M.list_monitors()[0])
    try:
        cap.start(timeout=10)
    except RuntimeError as exc:
        print("   refused:", exc)
        assert "macOS" in str(exc), exc
    else:
        cap.close()
        raise AssertionError("the screen was read without Screen Recording")
    finally:
        cap.close()


# ── M8: the real screen (Mac, GUI session, Screen Recording given) ───────────────────────

@mac_gui_only
def test_real_screen_is_read_when_screen_recording_is_given():
    if not M.screen_recording_allowed():
        print("   NOT RUN: Screen Recording is not given to this test runner (System Settings › Privacy & "
              "Security › Screen & System Audio Recording)")
        return
    mons = M.list_monitors()
    target = next((m for m in mons if not m["primary"]), mons[0])
    sound = []
    cap = M.ScreenCapture(target, with_audio=True)
    cap.on_audio = lambda data, rate, channels: sound.append((len(data), rate, channels))
    cap.start()
    try:
        frame, end = None, time.monotonic() + 5
        while frame is None and time.monotonic() < end:
            frame = cap.frame()
            time.sleep(0.05)
        assert frame is not None, "no picture from the screen in 5 s"
        want = M.fit(target["pixel_width"], target["pixel_height"])
        print("   read from", target["label"], ":", frame.w, "×", frame.h, "stride", frame.stride,
              "| first pixel:", tuple(frame.data[:4]))
        assert (frame.w, frame.h) == want and frame.stride >= frame.w * 4, (frame.w, frame.h, want)
        assert len(frame.data) >= frame.stride * frame.h
        time.sleep(1.5)
        print("   audio buffers in 1.5 s:", len(sound), sound[:1])
    finally:
        cap.close()


if __name__ == "__main__":
    sys.exit(run_tests(globals(), sys.argv[1:], "NDI-MAC"))
