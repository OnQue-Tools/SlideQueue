"""
test_look.py — the finished look of 1.14.0: one theme, drawn icons, calm rows, a real empty state, visible
errors, Settings as pages with one Save, and the same look on the PDF presenter screen and the web remote.

    python legacy/test_look.py

The windows are real Tk windows with a stand-in engine; nothing starts PowerPoint or Chrome.

  K1  Every icon draws: some of it opaque, its corner see-through.
  K2  The dimmest text reaches 4.5:1 on a card and on an input.
  K3  ui.py takes its type sizes and corner radii from the theme and uses no symbol character as an icon.
  K4  The window, Settings and both dialogs have Windows' dark title bar.
  K5  One logo: the header shows the app's own icon, the one in the title bar, the taskbar and the installer.
  M1  A waiting deck's row says nothing about its state or where it came from; the deck on air says LIVE, a
      loading one LOADING; Arm is a button with an outline.
  M2  An empty queue says so and offers Add files.
  M3  With nothing on air the slide counter reads "– / –"; the shortcut is no longer a loose label.
  M4  The status dot: green when ready, amber when busy, red for an error; an error also shows in a banner
      that can be closed; the status goes back to Ready by itself.
  M5  A deck that failed to open carries "failed" in its row until it is armed again.
  M6  A pasted Google Slides address shows as a short name; its full address is still what is renamed.
  M7  With everything in view neither list shows a scrollbar thumb, and the divider is not a grey bar.
  M8  Each screen picker is wide enough for its screen's whole name.
  M9  Add files opens in the folder it was last used in, also after a restart; a folder that is gone, or a
      cancelled dialog, changes nothing.
  C1  The core marks a deck whose open failed with the reason, tells the remotes, and forgets it on the next Arm.
  S1  Settings is pages: a list of them, one page on screen at a time, one Save and no Apply.
  S2  Save applies the pages that changed and leaves the others alone; a page that fails is shown.
  S3  About names the version.
  P1  The PDF presenter screen uses the theme's colours.
  W1  The web remote has no text smaller than 11 px.
  W2  Its grey text is the window's readable grey.
  W3  It keeps chips for exceptions, as the window does: no "folder" chip, no state chip on an idle deck.
  W4  It marks a deck that failed to open.
  I1  The installer names its publisher; with no certificate set up nothing is signed, and with one the
      signing commands are built for the program and for the installer.
  I2  Setup signs itself and its uninstaller with the same certificate, only when one is set up.
  I3  The licence page appears only when files/LICENSE.txt exists; nothing invents one.
  I4  The wizard's pictures are made from the app's own icon.
  I5  The open-source notices are read from the packages that are really installed.
  I6  The program's version resource names the publisher and the copyright.
"""
from __future__ import annotations

import os
import re
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except AttributeError:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(1, ROOT)

import customtkinter as ctk  # noqa: E402
import icons  # noqa: E402
import theme  # noqa: E402
import ui  # noqa: E402
import test_queue_redraw as Q  # noqa: E402
from playlist import DeckState  # noqa: E402
from test_layout import pump  # noqa: E402
from test_settings_fit import SettingsController  # noqa: E402

FAILS: list = []


def check(cond: bool, msg: str) -> None:
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


def source(name: str) -> str:
    path = os.path.join(HERE, name) if os.path.exists(os.path.join(HERE, name)) else os.path.join(ROOT, name)
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def code_only(text: str) -> str:
    """*text* without its comments and docstrings (roughly: enough to look for literals)."""
    text = re.sub(r'"""[\s\S]*?"""', '""', text)
    return "\n".join(line.split("  #")[0] for line in text.splitlines() if not line.lstrip().startswith("#"))


def buttons(w, out: list) -> list:
    for c in w.winfo_children():
        if isinstance(c, ctk.CTkButton):
            out.append(c)
        buttons(c, out)
    return out


def shown(widget) -> list:
    return [x for x in Q.texts(widget) if x.strip()]


def _commands(widget, out: set) -> set:
    out.update(widget._tclCommands or ())
    for child in widget.winfo_children():
        _commands(child, out)
    return out


def shut(window) -> None:
    """Destroy a window (the app's, or one dialog) without a Tcl error: first cancel the timers that would
    call into it. The timer is cancelled in Tcl only; the window deletes its own commands as it goes."""
    names = _commands(window, set())
    tk = window.tk
    for timer in tk.call("after", "info"):
        try:
            script = str(tk.call("after", "info", timer)[0])
        except Exception:                                 # noqa: BLE001
            continue
        if any(name in script for name in names):
            tk.call("after", "cancel", timer)
    window.destroy()


def close(u) -> None:
    shut(u._root)


def new_toplevel(u, fn):
    before = set(u._root.winfo_children())
    fn()
    pump(u)
    made = [w for w in set(u._root.winfo_children()) - before if w.winfo_class() == "Toplevel"]
    return made[0] if made else None


# ── the theme ────────────────────────────────────────────────────────────────────────────────────────────

def k_theme() -> None:
    bad = []
    for name in icons.SHAPES:
        img = icons.image(name, "#ffffff", 48)
        alpha = img.getchannel("A")
        if alpha.getextrema()[1] < 200 or alpha.getpixel((0, 0)) != 0:
            bad.append(name)
    check(not bad and len(icons.SHAPES) >= 18, f"K1. every icon draws ({len(icons.SHAPES)} icons, bad: {bad})")

    on_card = theme.contrast(theme.COLORS["text_muted"], theme.COLORS["bg_card"])
    on_input = theme.contrast(theme.COLORS["text_muted"], theme.COLORS["bg_input"])
    check(on_card >= 4.5 and on_input >= 4.5, f"K2. the dimmest text: {on_card:.2f}:1 on a card, {on_input:.2f}:1 on an input")

    code = code_only(source("ui.py"))
    sizes = sorted(set(re.findall(r"\(FONT, (\d+)", code)))
    radii = sorted(set(re.findall(r"corner_radius=(\d+)", code)) - {"0"})
    marks = sorted(set(re.findall("[⚙🔗⬇↻▶▸▾⠿✕↑↓⟳✓●]", code)))
    check(not sizes and not radii and not marks,
          f"K3. ui.py: type sizes outside the theme {sizes}, radii {radii}, symbol characters {marks}")


def k_title_bars() -> None:
    if sys.platform != "win32":
        check(True, "K4. dark title bars (Windows only)")
        return
    u, pl, core, _built = Q.make(2)
    pump(u)
    dark = {"the window": theme.has_dark_title_bar(u._root)}
    dlg = new_toplevel(u, lambda: u._show_slides_warning("https://docs.google.com/presentation/d/x", lambda _u: None))
    dark["the Google Slides reminder"] = dlg is not None and theme.has_dark_title_bar(dlg)
    if dlg is not None:
        shut(dlg)
    dlg = new_toplevel(u, u.prompt_room_control)
    dark["the Room Control question"] = dlg is not None and theme.has_dark_title_bar(dlg)
    if dlg is not None:
        shut(dlg)
    close(u)
    u = ui.PlaylistUI(Q.Playlist(), SettingsController())
    pump(u, 5)
    dlg = new_toplevel(u, u._open_settings)
    dark["Settings"] = dlg is not None and theme.has_dark_title_bar(dlg)
    close(u)
    check(all(dark.values()), f"K4. dark title bars: {dark}")


# ── the window ───────────────────────────────────────────────────────────────────────────────────────────

def m_rows() -> None:
    u, pl, core, _built = Q.make(4)
    pl.items[1].state = DeckState.LIVE
    pl.items[2].state = DeckState.LOADING
    u.on_core_state({})
    pump(u)
    idle, live, loading = (shown(u._row_widgets[i]) for i in (0, 1, 2))
    arm = u._row_parts[0]["arm"]
    check("IDLE" not in idle and "folder" not in idle and "LIVE" in live and "LOADING" in loading
          and int(arm.cget("border_width")) >= 1,
          f"M1. rows: waiting {idle}, on air {live}, loading {loading}, Arm outline {arm.cget('border_width')}")

    for i in range(len(pl.items) - 1, -1, -1):
        pl.remove(i)
    u.refresh()
    pump(u)
    words = shown(u._scroll)
    check("The queue is empty" in words and "Add files…" in [b.cget("text") for b in buttons(u._scroll, [])],
          f"M2. an empty queue: {words}")

    bg, card = theme.COLORS["bg"], theme.COLORS["bg_card"]
    thumbs = (u._panels_scroll._scrollbar.cget("button_color"), u._scroll._scrollbar.cget("button_color"))
    check(thumbs == (bg, card) and str(u._body.cget("bg")) == bg,
          f"M7. nothing to scroll: thumbs {thumbs} (want {(bg, card)}), divider {u._body.cget('bg')}")

    import tkinter.font as tkfont
    cut = []
    for menu in (u._monitor_menu, u._presenter_monitor_menu):
        label = menu._text_label
        need = tkfont.Font(root=u._root, font=label.cget("font")).measure(label.cget("text"))
        if label.winfo_width() < need:
            cut.append((label.cget("text"), label.winfo_width(), need))
    check(not cut, f"M8. screen names cut off in their pickers: {cut}")

    labels = shown(u._footer_bar)
    check(u._slide_var.get() == "– / –" and "Ctrl+Shift+N" not in labels,
          f"M3. the footer with nothing on air: counter {u._slide_var.get()!r}, labels {labels}")
    close(u)


def m_status() -> None:
    u, pl, core, _built = Q.make(3)

    def dot():
        return u._status_dot_canvas.itemcget(u._status_dot, "fill")

    seen = {"ready": dot()}
    u.set_status("busy: another deck is still loading")
    pump(u)
    seen["busy"], busy_banner = dot(), u._banner.winfo_ismapped()
    u.set_status("file missing: Talk.pptx")
    pump(u)
    seen["error"], error_banner, banner_text = dot(), u._banner.winfo_ismapped(), shown(u._banner)
    u._close_banner()
    pump(u)
    closed = not u._banner.winfo_ismapped()
    u._status_back_to_ready()
    pump(u)
    seen["after"] = dot()
    c = theme.COLORS
    check(seen == {"ready": c["success"], "busy": c["amber"], "error": c["accent"], "after": c["success"]}
          and not busy_banner and error_banner and any("Talk.pptx" in x for x in banner_text) and closed,
          f"M4. the status: {seen}, banner for busy {busy_banner}, for an error {error_banner} {banner_text}, closes {closed}")

    u.on_remote_log({"source": "system", "message": "open failed: the PDF is password-protected", "level": "error"})
    pl.items[1].open_error = "the PDF is password-protected"
    u.on_core_state({})
    pump(u)
    row, banner_text = shown(u._row_widgets[1]), shown(u._banner)
    pl.items[1].open_error = ""
    u.on_core_state({})
    pump(u)
    check("failed" in row and any("password-protected" in x for x in banner_text)
          and "failed" not in shown(u._row_widgets[1]),
          f"M5. a deck that failed to open: its row {row}, the banner {banner_text}")

    url = "https://docs.google.com/presentation/d/1J-z6tgCWKEqFzCXd8p-1z9C0zAtGCrq5hleujvKPf_Y/edit"
    item = pl.add(url)
    u.refresh()
    pump(u)
    row = shown(u._row_widgets[-1])
    name = u._row_parts[-1]["full"]
    check(name.startswith("Google Slides") and len(name) < 40 and url not in row and item.display_name == url,
          f"M6. a pasted Google Slides address shows as {name!r}")
    close(u)


def r_review() -> None:
    """What the review of 1.14.0 found in the window."""
    import playlist
    u, pl, core, _built = Q.make(3)
    c = theme.COLORS

    def dot():
        return u._status_dot_canvas.itemcget(u._status_dot, "fill")

    ndi = {"source": "ndi", "message": "NDI audio: the device changed", "level": "error"}
    u.on_remote_log(ndi)
    pump(u)
    first = u._banner.winfo_ismapped()
    u._dismiss_banner()
    pump(u)
    u.on_remote_log(ndi)                                  # the NDI worker tries again every two seconds
    pump(u)
    again = u._banner.winfo_ismapped()
    u.on_remote_log({"source": "system", "message": "open failed: the PDF is password-protected", "level": "error"})
    u.on_remote_log({"source": "ndi", "message": "NDI Output: the screen is gone", "level": "error"})
    pump(u)
    kept = shown(u._banner)
    check(first and not again and any("password-protected" in x for x in kept),
          f"R1. a repeating NDI error: shown once {first}, back after it was closed {again}; "
          f"it does not replace a deck's error {kept}")

    u._show_banner("open failed: " + "a very long reason, with a path and a code, " * 30)
    pump(u)
    x = u._banner_close
    inside = bool(x.winfo_ismapped()) and x.winfo_x() >= 0 and x.winfo_x() + x.winfo_width() <= u._banner.winfo_width()
    check(inside, f"R2. a long error leaves the banner's close button on screen "
                  f"(button at {x.winfo_x()}, {x.winfo_width()} wide, banner {u._banner.winfo_width()})")
    u._close_banner()
    pump(u)

    u._machines_result({"m1": {"ok": False, "error": "no live deck to drive"}})
    pump(u)
    refusal = (dot(), bool(u._banner.winfo_ismapped()))
    u._machines_result({"m1": {"ok": False, "error": "not reachable"}})
    pump(u)
    fault = (dot(), bool(u._banner.winfo_ismapped()))
    u._close_banner()
    check(refusal == (c["amber"], False) and fault == (c["accent"], True),
          f"R3. another machine's refusal is amber with no banner {refusal}; its fault is red with one {fault}")

    before = len(pl.items)
    u._add_files(["C:/shows/Show.ppsx"])
    pump(u)
    said = u._status_var.get()
    offered = {pattern.lstrip("*") for pattern in ui.ADD_FILE_PATTERNS.split()}
    check(len(pl.items) == before and "Show.ppsx" in said and offered == set(playlist.DECK_TYPES),
          f"R4. a file that is not a deck is refused out loud ({said!r}); the dialog offers only decks ({sorted(offered)})")

    one = pl.add("https://docs.google.com/presentation/d/e/2PACX-1vQmAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA1111/pub")
    two = pl.add("https://docs.google.com/presentation/d/e/2PACX-1vQmAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA2222/pub")
    names = (u._shown_name(one), u._shown_name(two))
    check(names[0] != names[1] and all(n.startswith("Google Slides") for n in names),
          f"R5. two published Google Slides decks can be told apart: {names}")
    close(u)


# ── Settings ─────────────────────────────────────────────────────────────────────────────────────────────

class Recorder(SettingsController):
    """Settings' controller that notes which pages were applied, and can refuse one."""

    def __init__(self):
        super().__init__()
        self.applied: list = []
        self.refuse = ""

    def _apply(self, name):
        self.applied.append(name)
        return {"ok": False, "error": "failed"} if self.refuse == name else {"ok": True}

    def apply_room_control(self, *a):
        return self._apply("room")

    def apply_remote_config(self, *a):
        return self._apply("remote")

    def apply_machines_config(self, *a):
        return self._apply("machines")

    def apply_osc_config(self, *a):
        return self._apply("osc")

    def apply_ndi_config(self, *a):
        return self._apply("ndi")


def s_settings() -> None:
    c = Recorder()
    u = ui.PlaylistUI(Q.Playlist(), c)
    pump(u, 5)
    dlg = new_toplevel(u, u._open_settings)
    st = getattr(dlg, "settings", None)
    if st is None:
        check(False, "S1. Settings is pages (no dlg.settings)")
        close(u)
        return
    texts = [b.cget("text") for b in buttons(dlg, []) if b.winfo_ismapped()]
    mapped = [k for k, page in st["pages"].items() if page.winfo_ismapped()]
    st["show"]("remote")
    pump(u)
    mapped_after = [k for k, page in st["pages"].items() if page.winfo_ismapped()]
    check(len(st["pages"]) >= 8 and mapped == ["general"] and mapped_after == ["remote"]
          and texts.count("Save") == 1 and "Apply" not in texts,
          f"S1. Settings: {len(st['pages'])} pages, on screen first {mapped}, after picking Web remote {mapped_after}, "
          f"Save x{texts.count('Save')}, Apply x{texts.count('Apply')}")

    st["save"]()
    nothing = list(c.applied)
    st["vars"]["osc_port"].set("9999")
    st["save"]()
    one = list(c.applied)
    del c.applied[:]
    c.refuse = "osc"
    st["vars"]["osc_port"].set("9998")
    st["show"]("general")
    st["save"]()
    pump(u)
    failed_page = [k for k, page in st["pages"].items() if page.winfo_ismapped()]
    check(nothing == [] and one == ["osc"] and failed_page == ["osc"],
          f"S2. Save: nothing changed applies {nothing}, one page changed applies {one}, a page that fails is shown {failed_page}")

    # review: a page that could not be applied is not called "not saved" (its values may be stored and its
    # service stopped), and Close says so instead of offering to throw the change away
    from tkinter import messagebox
    note = st["note"]()
    asked = []
    real = (messagebox.askyesnocancel, messagebox.askokcancel)
    messagebox.askyesnocancel = lambda *a, **k: asked.append("save first?") or None
    messagebox.askokcancel = lambda *a, **k: asked.append("could not be applied") or False
    try:
        st["close"]()
        pump(u)
    finally:
        messagebox.askyesnocancel, messagebox.askokcancel = real
    check(note.startswith("Could not apply") and "Not saved" not in note and asked == ["could not be applied"]
          and bool(dlg.winfo_exists()),
          f"S4. a page that failed: the note {note!r}, Close asks {asked}")

    # review: one Save that turns Room Control on and changes the web remote. Room Control takes the web
    # remote's settings over, so the edit there cannot be applied: it must not be dropped in silence.
    c.refuse = ""
    st["save"]()                                          # the OSC page takes now
    del c.applied[:]
    st["vars"]["room_on"].set(True)
    st["vars"]["remote_port"].set("9000")
    st["show"]("general")
    st["save"]()
    pump(u)
    page = [k for k, pg in st["pages"].items() if pg.winfo_ismapped()]
    note = st["note"]()
    check(c.applied == ["room"] and page == ["remote"] and "Saved" in note and "check" in note.lower(),
          f"S5. Room Control and the web remote in one Save: applied {c.applied}, shows {page}, says {note!r}")

    st["show"]("about")
    pump(u)
    import version
    about = shown(st["pages"]["about"])
    check(any(version.__version__ in x for x in about), f"S3. About: {about}")
    if version.BUILD:
        check(any(f"{version.__version__}, build {version.BUILD}" in x for x in about),
              f"S3. About says which build this is: {about}")
    else:                                # the published build (BUILD = 0): the version alone, no build anywhere
        check(f"Version {version.__version__}" in about and not any("build " in x.lower() for x in about[:3]),
              f"S3. About of the published build says the version alone: {about}")

    # S6 (1.16.0): About carries the way to support the tools and where to ask for something. Nothing is
    # opened, and nothing is fetched, until the operator clicks.
    import webbrowser
    import customtkinter

    def about_buttons(widget, out):
        if isinstance(widget, customtkinter.CTkButton):
            out[widget.cget("text")] = widget
        for child in widget.winfo_children():
            about_buttons(child, out)
        return out

    opened = []
    real_open = webbrowser.open
    webbrowser.open = lambda url, *a, **k: opened.append(url) or True
    try:
        st["show"]("general")
        st["show"]("about")
        pump(u)
        found = about_buttons(st["pages"]["about"], {})
        support, ask = found.get("Support these tools"), found.get("Request a feature or report a problem")
        check("Free to use. If it saved your show, help me build the next one." in about
              and "support@onque.io" in about and support is not None and ask is not None,
              f"S6. About: the support line, both links and the address: {about}")
        check(opened == [], f"S6. nothing is opened before a click: {opened}")
        if support is not None and ask is not None:
            support.invoke()
            ask.invoke()
        check(opened == ["https://ko-fi.com/emmanuelferron", "https://github.com/OnQue-Tools/SlideQueue/issues"],
              f"S6. a click opens the page in the browser: {opened}")
    finally:
        webbrowser.open = real_open
    import web_remote
    import pdf_viewer as _pv
    for name, src in (("the web remote", web_remote.PAGE if hasattr(web_remote, "PAGE") else ""),
                      ("the PDF presenter screen", open(_pv.__file__, encoding="utf-8").read())):
        check("ko-fi" not in src.lower(), f"S6. no support link on {name}")
    close(u)


# ── the other screens, and the installer ─────────────────────────────────────────────────────────────────

def p_other_screens() -> None:
    import pdf_viewer
    v, c = pdf_viewer.PDFViewer, theme.COLORS
    got = (v._BG, v._LINE, v._DIM, v._FG, v._BLUE, v._GREEN)
    want = (c["bg"], c["border"], c["text_dim"], c["text"], c["blue"], c["success"])
    check(got == want, f"P1. the PDF presenter screen's colours: {got}")

    css = source("web_remote.py")
    small = sorted({int(n) for n in re.findall(r"font-size:\s*(\d+)px", css) if int(n) < 11})
    check(not small, f"W1. the web remote's smallest text sizes under 11 px: {small}")
    check(f"--muted:{c['text_muted']}" in css, "W2. the web remote's grey text is the window's readable grey")
    check('"tag t-folder"' not in css and 'it.state!=="IDLE"' in css,
          "W3. the web remote keeps chips for exceptions: no 'folder' chip, no state chip on an idle deck")
    check("it.open_error" in css and 'textContent="failed"' in css,
          "W4. the web remote marks a deck that failed to open")


def c_core() -> None:
    from playlist import Playlist
    from sq_core import CommandCore
    import tempfile
    folder = tempfile.mkdtemp(prefix="sq_look_")
    deck = os.path.join(folder, "deck.pdf")
    open(deck, "wb").close()                              # it only has to exist: the stand-in player opens nothing
    pl = Playlist()
    pl.add(deck)
    core = CommandCore(pl, lambda fn: fn(), open_item=lambda it: None, close_current=lambda: None,
                       slide=lambda a, n: None)
    item = pl.items[0]
    core.arm(0)
    core.on_player_event({"type": "open_failed", "error": "the file is password protected"})
    failed = (getattr(item, "open_error", None), item.to_dict(0).get("open_error"), item.state)
    core.arm(0)
    again = getattr(item, "open_error", None)
    check(failed == ("the file is password protected", "the file is password protected", DeckState.IDLE)
          and again == "", f"C1. a failed open marks the deck {failed}; the next Arm clears it {again!r}")

    # review: a failure that arrives late, after another deck was armed, marks the deck that failed
    other = os.path.join(folder, "other.pdf")
    open(other, "wb").close()
    pl.add(other)
    core.on_player_event({"type": "open_done"})
    armed = core.arm(1)
    core.on_player_event({"type": "open_failed", "path": deck, "error": "the first deck failed late"})
    marks = (pl.items[0].open_error, pl.items[1].open_error)
    check(marks == ("the first deck failed late", ""), f"C2. a late failure marks the deck that failed, not the armed one: {marks} (arm: {armed})")


def i_installer() -> None:
    iss = source("installer.iss")
    sys.path.insert(0, ROOT)
    import build_installer as b
    none = b.signing_commands({}, ["a.exe"])
    cert = b.signing_commands({"SLIDEQUEUE_SIGN_THUMBPRINT": "AB12", "SLIDEQUEUE_SIGNTOOL": "signtool.exe"},
                              ["dist/SlideQueue/SlideQueue.exe", "installer_output/Setup.exe"])
    own = b.signing_commands({"SLIDEQUEUE_SIGN_COMMAND": 'mysign --in "{file}"'}, ["a.exe"])
    check("AppPublisher=" in iss and none == [] and len(cert) == 2 and "AB12" in cert[0]
          and cert[0][0] == "signtool.exe" and cert[1][-1].endswith("Setup.exe") and "/tr" in cert[0]
          and own == ['mysign --in "a.exe"'],
          f"I1. the installer: publisher {'AppPublisher=' in iss}, unsigned {none}, with a certificate {cert}, own command {own}")

    # I2. Setup signs itself and its uninstaller with the same certificate, and only when one is set up
    inno_none = b.inno_sign_parameter({})
    inno_cert = b.inno_sign_parameter({"SLIDEQUEUE_SIGN_THUMBPRINT": "AB12", "SLIDEQUEUE_SIGNTOOL": r"C:\Kits\signtool.exe"})
    inno_own = b.inno_sign_parameter({"SLIDEQUEUE_SIGN_COMMAND": 'mysign --in "{file}"'})
    check(inno_none is None and inno_cert.startswith("/Ssq=") and "AB12" in inno_cert and inno_cert.endswith(" $f")
          and '"' not in inno_cert and "$qC:\\Kits\\signtool.exe$q" in inno_cert
          and inno_own == "/Ssq=mysign --in $f" and "SignTool=sq" in iss and "#ifdef Sign" in iss,
          f"I2. Setup's own signing: {inno_none!r}, {inno_cert!r}, {inno_own!r}")

    # I3. the licence page appears only when there is a licence file. Since 1.14.2 the publisher's file is
    #     the GNU AGPL 3 text, the same in files/ (installer, About) and at the top of the source.
    with_licence = b.iscc_defines(licence=True, art=None)
    without = b.iscc_defines(licence=False, art=None)
    shipped = source(os.path.join("files", "LICENSE.txt"))
    check("#ifdef LicenseFile" in iss and "LicenseFile={#LicenseFile}" in iss
          and any(d.startswith("/DLicenseFile=") for d in with_licence)
          and not any(d.startswith("/DLicenseFile=") for d in without)
          and any(d == f"/DAppPublisher={b.PUBLISHER}" for d in without)
          and shipped.lstrip().startswith("GNU AFFERO GENERAL PUBLIC LICENSE")
          and "Version 3, 19 November 2007" in shipped and "END OF TERMS AND CONDITIONS" in shipped
          and shipped == source("LICENSE"),
          f"I3. the licence page: {with_licence}, {without}; the shipped licence is the AGPL 3 text "
          f"({len(shipped)} characters)")

    # I4. the wizard's pictures are made from the app's own icon
    import tempfile
    from PIL import Image
    folder = tempfile.mkdtemp(prefix="sq_art_")
    big, small = b.write_wizard_art(folder)
    sizes = (Image.open(big).size, Image.open(small).size)
    check(big.endswith(".bmp") and small.endswith(".bmp") and sizes == ((328, 628), (110, 110))
          and "WizardImageFile={#WizardImage}" in iss and "WizardSmallImageFile={#WizardSmallImage}" in iss,
          f"I4. the wizard's pictures: {sizes}")

    # I5. the open-source notices are read from the packages that are really installed
    text = b.notices_text(["Pillow", "no-such-package-xyz"])
    import PIL
    check(f"pillow {PIL.__version__}" in text.lower() and "no-such-package-xyz" not in text
          and len(text) - len(b.notices_text([])) > 800,            # review: with Pillow's own licence text
          f"I5. the open-source notices: {len(text)} characters, starts {text[:80]!r}")

    # review: a signing step that fails stops the build without showing the command (it may hold a secret)
    try:
        b.sign(["a.exe"], {"SLIDEQUEUE_SIGN_COMMAND": f'"{sys.executable}" -c "import sys; sys.exit(3)" SECRET123 "{{file}}"'})
        ended = "it did not stop"
    except SystemExit as exc:
        ended = "stopped: " + str(exc)
    except Exception as exc:                              # noqa: BLE001
        ended = f"raised {type(exc).__name__}: {exc}"
    dollar = b.inno_sign_parameter({"SLIDEQUEUE_SIGN_COMMAND": 'mysign -p $NOSUCHVAR_SQ "{file}"'})
    check(ended.startswith("stopped: ") and "SECRET123" not in ended and "a.exe" in ended
          and dollar == "/Ssq=mysign -p $$NOSUCHVAR_SQ $f",
          f"I7. a failed signing: {ended!r}; a $ in the publisher's command for Inno: {dollar!r}")

    # I6. the program's own version resource names the publisher of version.py
    info = b.version_info_text()
    check(f"u'CompanyName', u'{b.PUBLISHER}'" in info and "LegalCopyright" in info and b.VERSION in info,
          "I6. the program's version resource names its publisher and copyright")


def f_one_logo_and_add_folder() -> None:
    import shutil
    import tempfile
    from PIL import Image

    u, _pl, _core, _built = Q.make(2)
    try:
        app_icon = Image.open(os.path.join(ROOT, "files", "slidequeue_icon_256.png")).convert("RGBA")
        header = getattr(u, "_header_icon", None)
        shown_icon = header.cget("dark_image").convert("RGBA") if header else None
        others = sorted(n for n in os.listdir(os.path.join(ROOT, "files"))
                        if n.startswith("slidequeue_mark"))
        check(shown_icon is not None and shown_icon.size == app_icon.size
              and shown_icon.tobytes() == app_icon.tobytes() and not others
              and "slidequeue_mark" not in source("ui.py"),
              f"K5. the header's logo is the app icon: same picture "
              f"{bool(shown_icon) and shown_icon.tobytes() == app_icon.tobytes()}, other marks {others}")

        calls, answers, added = [], [], []
        real = ui.filedialog.askopenfilenames
        ui.filedialog.askopenfilenames = lambda **kw: (calls.append(kw), answers.pop(0))[1]
        u._add_files = lambda paths: added.append(tuple(paths))
        first = tempfile.mkdtemp(prefix="sq_add_a_")
        second = tempfile.mkdtemp(prefix="sq_add_b_")
        try:
            def same(a, b):
                return bool(a) and bool(b) and os.path.normcase(os.path.abspath(a)) == \
                    os.path.normcase(os.path.abspath(b))

            answers.append((os.path.join(first, "one.pptx"), os.path.join(first, "two.pdf")))
            u._browse_files()
            kept = u._controller.config.get("ui_add_folder")
            answers.append((os.path.join(second, "three.pptx"),))
            u._browse_files()
            answers.append("")                              # cancelled
            u._browse_files()
            shutil.rmtree(second)
            answers.append("")
            u._browse_files()
            check(not calls[0].get("initialdir") and same(kept, first)
                  and same(calls[1].get("initialdir"), first) and same(calls[2].get("initialdir"), second)
                  and same(u._controller.config.get("ui_add_folder"), second)
                  and not calls[3].get("initialdir") and len(added) == 4 and len(added[0]) == 2,
                  f"M9. Add files opens where it was last used: asked {[c.get('initialdir') for c in calls]}, "
                  f"kept {kept!r} then {u._controller.config.get('ui_add_folder')!r}")

            # after a restart: a new window with the same stored settings
            stored = dict(u._controller.config, ui_add_folder=first)
        finally:
            ui.filedialog.askopenfilenames = real
            shutil.rmtree(second, ignore_errors=True)
    finally:
        close(u)

    u2, _pl2, _core2, _b2 = Q.make(0)
    calls2 = []
    real = ui.filedialog.askopenfilenames
    try:
        u2._controller.config.update(ui_add_folder=stored["ui_add_folder"])
        ui.filedialog.askopenfilenames = lambda **kw: (calls2.append(kw), "")[1]
        u2._add_files = lambda paths: None
        u2._browse_files()
        check(bool(calls2) and os.path.normcase(str(calls2[0].get("initialdir"))) == os.path.normcase(first),
              f"M9. … and after a restart: asked {[c.get('initialdir') for c in calls2]}")
    finally:
        ui.filedialog.askopenfilenames = real
        close(u2)
        shutil.rmtree(first, ignore_errors=True)


def main() -> int:
    for part in (k_theme, c_core, k_title_bars, m_rows, m_status, r_review, s_settings, p_other_screens,
                 i_installer, f_one_logo_and_add_folder):
        try:
            part()
        except Exception as exc:                          # noqa: BLE001
            check(False, f"{part.__name__}: {type(exc).__name__}: {exc}")
    print(f"\n{'FAILED: ' + str(len(FAILS)) if FAILS else 'all passed'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
