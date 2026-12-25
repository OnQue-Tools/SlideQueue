"""
test_pv_input.py — the Windows side of a deck's Presenter View (1.11.0): the two pane values in the registry,
where the pointer goes, how a change in the notes is told from a picture, and one Ctrl + wheel notch.

    python legacy/test_pv_input.py

Nothing real is touched: the registry is a stand-in, pictures are made here, and the input and the pointer are
recorders. No test moves the mouse, sends a key or reads the screen.
"""
from __future__ import annotations

import os
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except AttributeError:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))

from PIL import Image  # noqa: E402

import pv_input  # noqa: E402

OFFICE = r"Software\Microsoft\Office"
PV_KEY = OFFICE + r"\16.0\PowerPoint\PresenterView"
SPLIT, NOTES = "PodiumViewSlideAndSplitArea", "PodiumViewPreviewAndNotesArea"


class _Key:
    def __init__(self, path):
        self.path = path

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class Reg:
    """A stand-in for the winreg module: the Office key with its version subkeys, and values by (key, name)."""
    HKEY_CURRENT_USER, KEY_SET_VALUE, KEY_READ, REG_SZ, REG_DWORD = "HKCU", 2, 1, 1, 4

    def __init__(self, values=None, versions=("16.0",)):
        self.values, self.versions, self.writes = dict(values or {}), versions, []

    def _path(self, parent, sub):
        return sub if parent == self.HKEY_CURRENT_USER else parent.path + "\\" + sub

    def _exists(self, path):
        if path == OFFICE:
            return True
        if path.startswith(OFFICE + "\\"):
            return path[len(OFFICE) + 1:].split("\\")[0] in self.versions
        return False

    def OpenKey(self, parent, sub, *a):
        path = self._path(parent, sub)
        if not self._exists(path):
            raise OSError(2, "no such key")
        return _Key(path)

    def CreateKeyEx(self, parent, sub, *a):
        return _Key(self._path(parent, sub))

    def QueryValueEx(self, key, name):
        try:
            return self.values[(key.path, name)], self.REG_SZ
        except KeyError:
            raise OSError(2, "no such value") from None

    def SetValueEx(self, key, name, reserved, typ, value):
        self.writes.append((key.path, name, typ, value))
        self.values[(key.path, name)] = value


def test_read_panes_returns_the_two_strings():
    reg = Reg({(PV_KEY, SPLIT): "0.605634", (PV_KEY, NOTES): "0.441524"})
    assert pv_input.read_panes(reg=reg) == ("0.605634", "0.441524")


def test_read_panes_none_when_office_or_the_values_are_not_there():
    assert pv_input.read_panes(reg=Reg(versions=())) is None
    assert pv_input.read_panes(reg=Reg({(PV_KEY, SPLIT): "0.5"})) is None


def test_write_panes_writes_two_reg_sz_values():
    reg = Reg()
    assert pv_input.write_panes("0.624413", "0.441524", reg=reg) is True
    assert reg.writes == [(PV_KEY, SPLIT, Reg.REG_SZ, "0.624413"), (PV_KEY, NOTES, Reg.REG_SZ, "0.441524")]


def test_write_panes_refuses_a_value_that_is_not_a_fraction():
    reg = Reg()
    assert pv_input.write_panes("1.5", "0.4", reg=reg) is False and reg.writes == []
    assert pv_input.write_panes("abc", "0.4", reg=reg) is False
    assert pv_input.write_panes("0.4", None, reg=reg) is False and reg.writes == []


def test_hebrew_and_arabic_are_right_to_left_english_is_not():
    assert pv_input.is_rtl_lcid(1037) and pv_input.is_rtl_lcid(1025) and not pv_input.is_rtl_lcid(1033)
    assert pv_input.is_rtl_lcid(1065) and not pv_input.is_rtl_lcid(1031)      # Persian; German


def test_office_mirrored_asks_office_for_its_interface_language_and_survives_a_refusal():
    class Settings:
        def __init__(self, lcid):
            self.lcid, self.asked = lcid, []

        def LanguageID(self, which):
            self.asked.append(which)
            return self.lcid
    he = Settings(1037)
    assert pv_input.office_mirrored(type("App", (), {"LanguageSettings": he})()) is True and he.asked == [2]
    assert pv_input.office_mirrored(type("App", (), {"LanguageSettings": Settings(1033)})()) is False
    # It cannot say: None, not "left to right". A wrong guess aims at the current slide's side.
    assert pv_input.office_mirrored(object()) is None


def test_aim_point_is_in_the_lower_outer_corner_of_the_notes_side():
    assert pv_input.aim_point((0, 0, 3840, 2400), mirrored=True) == (154, 2160)
    assert pv_input.aim_point((3840, 0, 1000, 1000), mirrored=False) == (4800, 900)


def test_band_is_the_window_below_the_clock_and_above_the_slide_counter_full_width():
    """Wherever the dividers are the notes are in it, also a note of one line just under the next slide. The
    clock and timer (top) and the slide counter (bottom) change by themselves and are left out."""
    assert pv_input.band((100, 50, 1000, 1000)) == (100, 190, 1100, 990)


def test_differs_sees_a_change_and_not_a_shimmer():
    a = Image.new("L", (200, 100), 30)
    b = a.copy()
    b.paste(200, (10, 10, 60, 40))                       # the notes changed
    assert pv_input.differs(a, b) and not pv_input.differs(a, a.copy())
    faint = a.copy()
    faint.paste(40, (10, 10, 60, 40))
    assert not pv_input.differs(a, faint)                 # compression shimmer is not a change
    assert pv_input.differs(a, Image.new("L", (100, 100), 30))   # another size: the window changed


def test_a_moving_picture_differs_at_every_look():
    """A video does not stay in the pixels it first moved in, so no mask of 'what moves by itself' can hide it:
    every later frame differs from the one before. (Save refuses while that is so, see player.)"""
    frames = []
    for i in range(6):
        f = Image.new("L", (400, 200), 30)
        f.paste(200, (20 + 40 * i, 50, 60 + 40 * i, 90))  # a bright patch travelling across the slide
        frames.append(f)
    assert all(pv_input.differs(frames[i], frames[i + 1]) for i in range(5))


class Pointer:
    """A stand-in mouse pointer. *moves*: where a hand takes it, one entry per look, None = it stays."""

    def __init__(self, at, moves=(), stuck=None):
        self.at, self.moves, self.stuck, self.puts = at, list(moves), stuck, []

    def get(self):
        if self.moves:
            hand = self.moves.pop(0)
            if hand is not None:
                self.at = hand
        return self.at

    def put(self, point):
        self.puts.append(point)
        self.at = self.stuck if self.stuck is not None else point


def run_notch(pointer, under, direction=+1, send=None, point=(500, 500), hwnd=123):
    """The real notch with a stand-in pointer; *under*: point -> the window there. Returns (result, sent, asked)."""
    sent, asked = [], []
    real = pv_input.window_under

    def window_under(p):
        asked.append(p)
        return under(p)
    pv_input.window_under = window_under
    try:
        result = pv_input.notch(hwnd, point, direction, send=send or (lambda k, v: sent.append((k, v))),
                                get=pointer.get, put=pointer.put)
    finally:
        pv_input.window_under = real
    return result, sent, asked


def test_notch_sends_nothing_when_another_window_is_under_the_pointer():
    result, sent, _ = run_notch(Pointer((500, 500)), lambda p: 999)
    assert result is False and sent == []


def test_notch_holds_ctrl_only_around_the_wheel():
    p = Pointer((500, 500))
    result, sent, _ = run_notch(p, lambda q: 123, direction=-1)
    assert result is True and sent == [("key_down", 0x11), ("wheel", -120), ("key_up", 0x11)], sent
    assert p.puts == [], "a pointer that stayed where it was put is not moved again"


def test_notch_releases_ctrl_even_when_the_wheel_raises():
    sent = []

    def send(kind, value):
        sent.append(kind)
        if kind == "wheel":
            raise RuntimeError("boom")
    result, _, _ = run_notch(Pointer((500, 500)), lambda q: 123, send=send)
    assert result is False and sent == ["key_down", "wheel", "key_up"], sent


def test_notch_looks_at_the_window_under_where_the_pointer_really_is():
    """Windows gives the wheel to the window under the pointer, not under the point SlideQueue aimed at."""
    result, sent, asked = run_notch(Pointer((501, 499)), lambda q: 123)
    assert result is True and asked and all(q == (501, 499) for q in asked), asked


def test_notch_puts_the_pointer_back_when_a_hand_moved_it_and_only_then_sends_the_wheel():
    # the operator's hand took the pointer to the output screen between two notches
    p = Pointer((500, 500), moves=[(3000, 400)])
    seen = []

    def send(kind, value):
        seen.append((kind, p.at))
    result, _, asked = run_notch(p, lambda q: 123 if q == (500, 500) else 777, send=send)
    assert result is True and p.puts == [(500, 500)], p.puts
    assert [k for k, _ in seen] == ["key_down", "wheel", "key_up"]
    assert all(at == (500, 500) for _, at in seen), f"input was sent with the pointer elsewhere: {seen}"
    assert (3000, 400) not in asked


def test_notch_checks_again_once_ctrl_is_down_and_sends_no_wheel_to_another_place():
    # the hand moves it after the first look, while Ctrl goes down, and the pointer will not go back
    p = Pointer((500, 500), moves=[None, (3000, 400)], stuck=(3000, 400))
    result, sent, _ = run_notch(p, lambda q: 123 if q == (500, 500) else 777)
    assert result is False and sent == [("key_down", 0x11), ("key_up", 0x11)], sent


def test_notch_sends_nothing_when_the_pointer_will_not_stay_on_the_notes():
    p = Pointer((3000, 400), stuck=(3000, 400))
    result, sent, _ = run_notch(p, lambda q: 123)
    assert result is False and sent == [] and p.puts == [(500, 500)]


def test_describe_windows_names_what_is_there_for_a_refusal_to_carry():
    """Read-only. It must never raise and always be text."""
    assert isinstance(pv_input.describe_windows(), str)   # PowerPoint's windows if it is open, else ""
    rows = [("PodiumParent", True, False, 3840, 2400), ("screenClass", True, False, 3840, 2160),
            ("PPTFrameClass", True, True, 160, 28), ("screenClass", False, False, 100, 100)]
    assert pv_input._describe(rows) == ("PodiumParent 3840x2400, screenClass 3840x2160, "
                                        "PPTFrameClass minimized, screenClass hidden"), pv_input._describe(rows)


def test_physical_pixels_sets_this_threads_dpi_awareness_and_puts_it_back():
    """Window positions, the pointer and pictures of the screen must be in the same units: screen pixels."""
    calls = []

    def set_ctx(value):
        calls.append(value)
        return 111 if value == pv_input.PER_MONITOR_AWARE_V2 else 222
    with pv_input.physical_pixels(set_ctx):
        assert calls == [pv_input.PER_MONITOR_AWARE_V2]
    assert calls == [pv_input.PER_MONITOR_AWARE_V2, 111], calls

    def refuses(value):
        raise OSError("not on this Windows")
    with pv_input.physical_pixels(refuses):      # an older Windows: the block still runs
        ran = True
    assert ran


def test_pointer_goes_back_unless_it_was_on_the_output_screen():
    moves = []
    with pv_input.pointer_at((10, 10), keep_off=(2000, 0, 1920, 1080), get=lambda: (500, 500), put=moves.append):
        pass
    assert moves == [(10, 10), (500, 500)], moves
    moves.clear()
    with pv_input.pointer_at((10, 10), keep_off=(2000, 0, 1920, 1080), get=lambda: (2500, 500), put=moves.append):
        pass
    assert moves == [(10, 10)], moves
    moves.clear()
    try:
        with pv_input.pointer_at((10, 10), keep_off=(2000, 0, 1920, 1080), get=lambda: (500, 500), put=moves.append):
            raise RuntimeError("the work inside failed")
    except RuntimeError:
        pass
    assert moves == [(10, 10), (500, 500)], moves        # put back whatever happened inside


def main() -> int:
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    fails = 0
    for fn in tests:
        try:
            fn()
            print(f"ok   {fn.__name__}")
        except Exception as exc:                          # noqa: BLE001
            fails += 1
            print(f"FAIL {fn.__name__}: {type(exc).__name__}: {exc}")
    print(f"\nPV-INPUT {'PASS' if not fails else 'FAIL'}: {len(tests) - fails}/{len(tests)}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
