"""
test_pdf_presenter.py — the presenter screen of a PDF (1.13.0): the notes taken from the PDF's comments, the
sticky-note icons kept off the slide, the time and the timer, the dividers and the text size, and what Save
view reads from it.

    python legacy/test_pdf_presenter.py

The PDFs are made in a temp folder. The windows are real Tk windows, placed off every screen.

  N1  A page's notes are its comments, from the top of the page down; text typed onto the page is not a note.
  N2  A sticky note's icon is not drawn on the slide; a highlight and typed text still are; the file on disk
      is not changed.
  N3  The timer's text, and which notes are right-to-left.
  N4  Two screens: the panel shows the time, the slide number, the timer and this page's notes; turning the
      page turns the notes; after the last page the next pane says so.
  N5  A PDF with no comment anywhere has no notes pane.
  N6  A saved view is taken up, and read back as it is on screen; A+ and A- move the text along its ladder;
      values a screen cannot take are held inside limits.
  N7  One screen: the small panel as before, and nothing for Save view to read.
  N8  Closing while the clock runs leaves nothing ticking on a destroyed window.
  P1  Through the player: a PDF goes on air with its saved view; Save view answers with what is on the screen
      at the press; with one screen it answers with a reason.
  F1  On a large presenter screen each slide fills its pane, as opened and after a divider makes it larger
      (found in the field: the pictures stopped growing at 1280 x 720).
"""
from __future__ import annotations

import hashlib
import os
import shutil
import sys
import tempfile
import tkinter as tk

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except AttributeError:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))

import warnings  # noqa: E402
warnings.simplefilter("ignore")
import fitz  # noqa: E402
import pdf_viewer  # noqa: E402
from pdf_viewer import PDFViewer  # noqa: E402

TMP = tempfile.mkdtemp(prefix="sq_pdfview_")
OUT = (-6000, -4000, 800, 450)                # the "output screen": off every real screen
PRES = (-4500, -4000, 1600, 900)              # the "presenter screen"


def make_pdf(name, comments=True, pages=3):
    """A deck: page 1 has a sticky note low on the page, a highlight comment above it, and typed text; page 2
    has a Hebrew sticky note; page 3 has none."""
    doc = fitz.open()
    for i in range(pages):
        page = doc.new_page(width=960, height=540)
        page.insert_text((80, 120), f"Slide {i + 1}", fontsize=40)
        if not comments:
            continue
        if i == 0:
            page.add_text_annot((700, 300), "Second: then pause.")
            h = page.add_highlight_annot(fitz.Rect(80, 80, 320, 130))
            h.set_info(content="First: say the number slowly.")
            h.update()
            page.add_freetext_annot(fitz.Rect(80, 400, 520, 440), "Typed on the page")
            e = page.add_text_annot((100, 500), "   ")            # an empty comment
            e.update()
        elif i == 1:
            page.add_text_annot((700, 60), "ערב טוב לכולם")
    path = os.path.join(TMP, name)
    doc.save(path)
    doc.close()
    return path


_root = None


def root():
    global _root
    if _root is None:
        _root = tk.Tk()
        _root.withdraw()
    return _root


def viewer(path, two_screens=True, view=None, pages=None, pres=None):
    pres = (pres or PRES) if two_screens else OUT
    turned = [] if pages is None else pages
    v = PDFViewer(root(), path, screen_x=OUT[0], screen_y=OUT[1], screen_w=OUT[2], screen_h=OUT[3],
                  presenter_view=True, all_monitors=[], presenter_x=pres[0], presenter_y=pres[1],
                  presenter_w=pres[2], presenter_h=pres[3], on_page=lambda c, n: turned.append((c, n)), view=view)
    v.open()
    root().update()
    return v


def test_n1_a_pages_notes_are_its_comments_from_the_top_down():
    doc = fitz.open(make_pdf("n1.pdf"))
    assert pdf_viewer.page_notes(doc[0]) == "First: say the number slowly.\n\nSecond: then pause.", repr(pdf_viewer.page_notes(doc[0]))
    assert pdf_viewer.page_notes(doc[1]) == "ערב טוב לכולם"
    assert pdf_viewer.page_notes(doc[2]) == ""
    doc.close()


def test_n2_a_sticky_notes_icon_is_not_drawn_but_the_rest_is():
    path = make_pdf("n2.pdf")
    before = hashlib.sha256(open(path, "rb").read()).hexdigest()
    doc = fitz.open(path)
    page = doc[0]
    full = page.get_pixmap(dpi=60).samples
    bare = page.get_pixmap(dpi=60, annots=False).samples
    notes = pdf_viewer.page_notes(page)
    pdf_viewer.hide_sticky_notes(page)
    shown = doc[0].get_pixmap(dpi=60).samples
    assert shown != full, "the sticky note is still drawn"
    assert shown != bare, "the highlight and the typed text went with it"
    assert pdf_viewer.page_notes(doc[0]) == notes, "a hidden note lost its text"
    # exactly the sticky notes: hide them by hand on a fresh copy and compare
    ref = fitz.open(path)
    ref_page = ref[0]
    for an in list(ref_page.annots()):
        if an.type[1] == "Text":
            ref_page.delete_annot(an)
    assert shown == ref_page.get_pixmap(dpi=60).samples, "more, or less, than the sticky notes was hidden"
    ref.close()
    doc.close()
    v = viewer(path)
    v.next_page()
    v.close()
    assert hashlib.sha256(open(path, "rb").read()).hexdigest() == before, "the PDF on disk was changed"


def test_n3_the_timers_text_and_right_to_left_notes():
    f = pdf_viewer.fmt_elapsed
    assert (f(0), f(59.9), f(60), f(3599), f(3600), f(3661), f(-5)) == ("00:00", "00:59", "01:00", "59:59", "1:00:00", "1:01:01", "00:00")
    assert pdf_viewer.is_rtl("ערב טוב") and pdf_viewer.is_rtl("  3. שלום (hello)") and pdf_viewer.is_rtl("مرحبا")
    assert not pdf_viewer.is_rtl("Hello") and not pdf_viewer.is_rtl("") and not pdf_viewer.is_rtl("123 — ...")
    assert not pdf_viewer.is_rtl("Say hello, then שלום")       # goes by the first letter, as a text editor does


def test_n4_the_panel_shows_time_number_timer_and_this_pages_notes():
    v = viewer(make_pdf("n4.pdf"))
    try:
        s = v.presenter_texts()
        assert len(s["clock"]) == 8 and s["clock"][2] == ":" and s["counter"] == "Slide 1 of 3", s
        assert s["timer"] in ("00:00", "00:01") and s["next"] == "", s
        assert v.notes_text() == "First: say the number slowly.\n\nSecond: then pause."
        assert v.notes_justify() == "left"
        v.next_page()
        assert v.presenter_texts()["counter"] == "Slide 2 of 3" and v.notes_text() == "ערב טוב לכולם"
        assert v.notes_justify() == "right"
        v.next_page()
        s = v.presenter_texts()
        assert v.notes_text() == "" and s["counter"] == "Slide 3 of 3" and s["next"] == "End of presentation", s
        v.prev_page()
        assert v.notes_text() == "ערב טוב לכולם" and v.presenter_texts()["next"] == ""
    finally:
        v.close()


def test_n5_a_pdf_with_no_comment_anywhere_has_no_notes_pane():
    v = viewer(make_pdf("n5.pdf", comments=False))
    try:
        assert v.has_notes_pane() is False and v.notes_text() == ""
        st = v.presenter_view_state()
        assert st is not None and "notes" not in st and "text" not in st and 0.2 < st["split"] < 0.9, st
    finally:
        v.close()
    v = viewer(make_pdf("n5b.pdf"))
    try:
        assert v.has_notes_pane() is True
    finally:
        v.close()


def test_n6_a_saved_view_is_taken_up_and_read_back():
    v = viewer(make_pdf("n6.pdf"))
    try:
        st = v.presenter_view_state()
        d = pdf_viewer.DEFAULT_VIEW
        assert abs(st["split"] - d["split"]) < 0.01 and abs(st["notes"] - d["notes"]) < 0.01 and st["text"] == d["text"], st
    finally:
        v.close()
    v = viewer(make_pdf("n6.pdf"), view={"split": 0.5, "notes": 0.3, "text": 28})
    try:
        st = v.presenter_view_state()
        assert abs(st["split"] - 0.5) < 0.01 and abs(st["notes"] - 0.3) < 0.01 and st["text"] == 28, st
        sizes = pdf_viewer.TEXT_SIZES
        v.notes_bigger()
        assert v.presenter_view_state()["text"] == sizes[sizes.index(28) + 1] == v.notes_font_size()
        for _ in range(40):
            v.notes_bigger()
        assert v.presenter_view_state()["text"] == sizes[-1]
        for _ in range(40):
            v.notes_smaller()
        assert v.presenter_view_state()["text"] == sizes[0]
        v.set_split(0.4)                                           # as a drag of the divider does
        v.set_notes_share(0.6)
        st = v.presenter_view_state()
        assert abs(st["split"] - 0.4) < 0.01 and abs(st["notes"] - 0.6) < 0.01, st
    finally:
        v.close()
    v = viewer(make_pdf("n6.pdf"), view={"split": 0.999, "notes": 0.0001, "text": 500})
    try:
        st = v.presenter_view_state()
        assert 0.2 <= st["split"] <= 0.85 and 0.15 <= st["notes"] <= 0.85 and st["text"] == pdf_viewer.TEXT_SIZES[-1], st
    finally:
        v.close()
    v = viewer(make_pdf("n6.pdf"), view={"split": "wide", "text": None})          # nonsense: the defaults
    try:
        st = v.presenter_view_state()
        assert abs(st["split"] - pdf_viewer.DEFAULT_VIEW["split"]) < 0.01 and st["text"] == pdf_viewer.DEFAULT_VIEW["text"], st
    finally:
        v.close()


def test_n7_one_screen_keeps_the_small_panel_and_has_nothing_to_save():
    v = viewer(make_pdf("n7.pdf"), two_screens=False)
    try:
        assert v.presenter_view_state() is None
        assert v.presenter_texts()["counter"] == "Slide 1 of 3"
    finally:
        v.close()


def test_n8_closing_leaves_nothing_ticking():
    errors = []
    root().report_callback_exception = lambda *a: errors.append(a)
    v = viewer(make_pdf("n8.pdf"))
    v.close()
    import time
    until = time.monotonic() + 1.3
    while time.monotonic() < until:
        root().update()
        time.sleep(0.02)
    assert not errors, errors
    assert v.presenter_view_state() is None and v.notes_text() == ""


def test_p1_through_the_player():
    import player
    import types
    names = ("_root_ref", "_emit", "_pdf_viewer", "_current_type", "_pptx_presenter_view", "_all_monitors",
             "_pptx_monitor_x", "_pptx_monitor_y", "_pptx_monitor_w", "_pptx_monitor_h",
             "_notes_monitor_x", "_notes_monitor_y", "_notes_monitor_w", "_notes_monitor_h")
    keep = {n: getattr(player, n) for n in names}
    events = []
    try:
        player._root_ref, player._pptx_presenter_view, player._all_monitors = root(), True, []
        player._emit = lambda kind, **kw: events.append(dict(kw, type=kind))
        (player._pptx_monitor_x, player._pptx_monitor_y, player._pptx_monitor_w, player._pptx_monitor_h) = OUT
        for two_screens in (True, False):
            pres = PRES if two_screens else OUT
            (player._notes_monitor_x, player._notes_monitor_y, player._notes_monitor_w, player._notes_monitor_h) = pres
            del events[:]
            item = types.SimpleNamespace(item_type="pdf", path_or_url=make_pdf("p1.pdf"))
            player.open_item(item, view={"split": 0.5, "notes": 0.3, "text": 28})
            root().update()
            assert "open_done" in [e["type"] for e in events], events
            assert player.notes_open() is two_screens
            if two_screens:
                player._pdf_viewer.notes_bigger()               # changed after the deck came on: Save reads now
            player.save_view("p1.pdf")
            (e,) = [x for x in events if x["type"] == "view_saved"]
            if two_screens:
                assert e["error"] == "" and e["name"] == "p1.pdf" and e["text"] is None, e
                assert abs(e["pdf"]["split"] - 0.5) < 0.01 and abs(e["pdf"]["notes"] - 0.3) < 0.01, e
                assert e["pdf"]["text"] == 32, e
            else:
                assert e["pdf"] is None and "presenter screen is not open" in e["error"], e
            player._pdf_viewer.close()
            assert player.notes_open() is False
    finally:
        try:
            if player._pdf_viewer is not None:
                player._pdf_viewer.close()
        except Exception:                                   # noqa: BLE001
            pass
        for n, v in keep.items():
            setattr(player, n, v)


# ── after the review of 1.13.0 ───────────────────────────────────────────────────────────────────────────
def toplevels():
    return [w for w in root().winfo_children() if isinstance(w, tk.Toplevel)]


def with_player(fn):
    """Run fn(player, events) with the player pointed at the two off-screen "screens", and put it back."""
    import player
    names = ("_root_ref", "_emit", "_pdf_viewer", "_current_type", "_pptx_presenter_view", "_all_monitors",
             "_pptx_monitor_x", "_pptx_monitor_y", "_pptx_monitor_w", "_pptx_monitor_h",
             "_notes_monitor_x", "_notes_monitor_y", "_notes_monitor_w", "_notes_monitor_h")
    keep = {n: getattr(player, n) for n in names}
    events = []
    try:
        player._root_ref, player._pptx_presenter_view, player._all_monitors = root(), True, []
        player._emit = lambda kind, **kw: events.append(dict(kw, type=kind))
        (player._pptx_monitor_x, player._pptx_monitor_y, player._pptx_monitor_w, player._pptx_monitor_h) = OUT
        (player._notes_monitor_x, player._notes_monitor_y, player._notes_monitor_w, player._notes_monitor_h) = PRES
        return fn(player, events)
    finally:
        try:
            if player._pdf_viewer is not None:
                player._pdf_viewer.close()
        except Exception:                                   # noqa: BLE001
            pass
        for n, v in keep.items():
            setattr(player, n, v)


def pdf_item(path):
    import types
    return types.SimpleNamespace(item_type="pdf", path_or_url=path)


def test_r1_a_pdf_with_a_page_that_cannot_be_read_still_goes_on_air():
    """Review finding 1: reading every page's comments up front must not stop a deck with one bad page."""
    doc = fitz.open()
    for i in range(4):
        page = doc.new_page(width=960, height=540)
        page.insert_text((80, 120), f"Slide {i + 1}", fontsize=40)
        if i == 0:
            page.add_text_annot((700, 60), "Note on the first slide")
    pages_xref = int(doc.xref_get_key(doc.pdf_catalog(), "Pages")[1].split()[0])
    refs = [r.strip() + " R" for r in doc.xref_get_key(pages_xref, "Kids")[1].strip("[]").split("R") if r.strip()]
    refs[2] = "null"                                        # page 3 of 4 is not a page
    doc.xref_set_key(pages_xref, "Kids", "[" + " ".join(refs) + "]")
    path = os.path.join(TMP, "r1.pdf")
    doc.save(path)
    doc.close()

    def run(player, events):
        player.open_item(pdf_item(path))
        root().update()
        kinds = [e["type"] for e in events]
        assert "open_done" in kinds and "open_failed" not in kinds, events
        v = player._pdf_viewer
        assert v.page_count == 4 and v.notes_text() == "Note on the first slide"
        assert v.presenter_texts()["counter"] == "Slide 1 of 4"
    with_player(run)


def test_r2_a_password_protected_pdf_fails_to_open_and_says_so():
    doc = fitz.open()
    doc.new_page(width=960, height=540).insert_text((80, 120), "Secret", fontsize=40)
    path = os.path.join(TMP, "r2.pdf")
    doc.save(path, encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="open", owner_pw="own")
    doc.close()
    before = len(toplevels())

    def run(player, events):
        player.open_item(pdf_item(path))                    # must not raise
        root().update()
        failed = [e for e in events if e["type"] == "open_failed"]
        assert len(failed) == 1 and "password" in failed[0]["error"].lower(), events
        assert "open_done" not in [e["type"] for e in events]
        assert len(toplevels()) == before, "a window was left up for a PDF that did not open"
        assert player.notes_open() is False
    with_player(run)


def test_r3_a_close_that_lands_while_the_pdf_is_opening_leaves_no_window():
    """Review finding 2: Disarm (queued on the main loop) runs inside open()'s update()."""
    path = make_pdf("r3.pdf")
    before = len(toplevels())

    def run(player, events):
        root().after(0, player.close_pdf)
        player.open_item(pdf_item(path))                    # must not raise
        root().update()
        assert len(toplevels()) == before, f"{len(toplevels()) - before} window(s) left up after the close"
        assert player.notes_open() is False
        assert "open_done" not in [e["type"] for e in events], events
    with_player(run)


def test_r4_right_to_left_notes_are_decided_and_laid_out_a_paragraph_at_a_time():
    """Review finding 3: an English comment above a Hebrew one; a Hebrew sentence with a Latin word in it;
    a Hebrew paragraph longer than the pane. Every right-to-left display line is its own embedding."""
    hebrew = "להציג את SlideQueue ללקוח."
    long_one = " ".join(["ערב טוב לכולם ותודה שבאתם."] * 12)
    doc = fitz.open()
    page = doc.new_page(width=960, height=540)
    page.add_text_annot((700, 40), "Start in English.")
    page.add_text_annot((700, 200), hebrew)
    page.add_text_annot((700, 400), long_one)
    path = os.path.join(TMP, "r4.pdf")
    doc.save(path)
    doc.close()
    v = viewer(path)
    try:
        assert v.notes_text() == f"Start in English.\n\n{hebrew}\n\n{long_one}", "the notes text carries marks"
        lines = v.notes_display()
        assert lines[0] == ("Start in English.", "left"), lines[0]
        assert ("\u202b" + hebrew + "\u202c", "right") in lines, lines[:4]
        rtl = [text for text, side in lines if side == "right"]
        assert all(t.startswith("\u202b") and t.endswith("\u202c") for t in rtl)
        wrapped = [t for t in rtl if t.strip("\u202b\u202c") != hebrew]
        assert len(wrapped) > 1, "the long paragraph was left as one line"
        assert " ".join(t.strip("\u202b\u202c") for t in wrapped) == long_one
        many = len(wrapped)
        for _ in range(4):
            v.notes_bigger()
        root().update()
        again = [t for t, side in v.notes_display() if side == "right"]     # the short one may break now too
        assert len(again) > many + 1, "bigger text did not lay the paragraphs out again"
        assert all(t.startswith("\u202b") and t.endswith("\u202c") for t in again)
        assert " ".join(t.strip("\u202b\u202c") for t in again) == f"{hebrew} {long_one}"
        room = v._notes_box.winfo_width() - 2 * v._NOTES_PAD
        assert all(v._notes_font.measure(t) <= room for t in again), "a line is wider than the pane"
    finally:
        v.close()


def drag(pane, sash_xy, to_xy):
    """Drag a divider with the mouse events Tk's own bindings act on."""
    pane.event_generate("<ButtonPress-1>", x=sash_xy[0], y=sash_xy[1])
    pane.event_generate("<B1-Motion>", x=to_xy[0], y=to_xy[1])
    pane.event_generate("<ButtonRelease-1>", x=to_xy[0], y=to_xy[1])
    root().update()


def test_r5_a_divider_cannot_be_dragged_past_what_save_keeps():
    """Review finding 4: what Save keeps is what is on the screen at the press, also at the ends."""
    v = viewer(make_pdf("r5.pdf"))
    try:
        body, right = v._body, v._right
        for target in (0.03, 0.97):
            x = body.sash_coord(0)[0] + 2
            drag(body, (x, 200), (int(target * body.winfo_width()), 200))
            shown = body.sash_coord(0)[0] / body.winfo_width()
            assert 0.2 - 0.002 <= shown <= 0.85 + 0.002, f"dragged to {target}: the divider is at {shown:.3f}"
            assert abs(v.presenter_view_state()["split"] - shown) < 0.002, (v.presenter_view_state(), shown)
        for target in (0.03, 0.97):
            y = right.sash_coord(0)[1] + 2
            drag(right, (50, y), (50, int(target * right.winfo_height())))
            shown = right.sash_coord(0)[1] / right.winfo_height()
            assert 0.15 - 0.002 <= shown <= 0.85 + 0.002, f"dragged to {target}: the divider is at {shown:.3f}"
            assert abs(v.presenter_view_state()["notes"] - shown) < 0.002, (v.presenter_view_state(), shown)
    finally:
        v.close()


def test_r6_replies_review_marks_stamps_and_attachments_are_not_notes():
    """Review finding 5."""
    doc = fitz.open()
    page = doc.new_page(width=960, height=540)
    note = page.add_text_annot((700, 60), "The real note")
    reply = page.add_text_annot((700, 60), "Reply from Dana: agreed")
    doc.xref_set_key(reply.xref, "IRT", f"{note.xref} 0 R")
    state = page.add_text_annot((700, 60), "Accepted set by Manu")
    doc.xref_set_key(state.xref, "IRT", f"{note.xref} 0 R")
    doc.xref_set_key(state.xref, "State", "(Accepted)")
    page.add_stamp_annot(fitz.Rect(400, 400, 520, 440), stamp=0)
    page.add_file_annot((50, 500), b"hello", "a.txt", desc="attached file description")
    path = os.path.join(TMP, "r6.pdf")
    doc.save(path)
    doc.close()
    doc = fitz.open(path)
    assert pdf_viewer.page_notes(doc[0]) == "The real note", repr(pdf_viewer.page_notes(doc[0]))
    doc.close()


def test_f1_on_a_large_presenter_screen_each_slide_fills_its_pane():
    """Found in the field on a 3072 x 1728 presenter screen: the slides did not enlarge."""
    v = viewer(make_pdf("f1.pdf"), pres=(-4500, -4000, 3072, 1728))

    def fills(current):
        root().update()
        canvas = v._presenter_cur_canvas if current else v._presenter_nxt_canvas
        photo = v._presenter_cur_photo if current else v._presenter_nxt_photo
        return max(photo.width() / canvas.winfo_width(), photo.height() / canvas.winfo_height())

    try:
        assert fills(True) > 0.97, f"as opened, the current slide fills {fills(True):.2f} of its pane"
        v.set_split(0.85)
        assert fills(True) > 0.97, f"enlarged, the current slide fills {fills(True):.2f} of its pane"
        v.set_split(0.2)
        v.set_notes_share(0.85)
        assert fills(False) > 0.97, f"enlarged, the next slide fills {fills(False):.2f} of its pane"
    finally:
        v.close()


# ── 1.14.0: the same look as the app ────────────────────────────────────────────────────────────────────

def test_g1_the_presenter_screen_wears_the_apps_colours():
    import theme
    c = theme.COLORS
    got = (PDFViewer._BG, PDFViewer._LINE, PDFViewer._DIM, PDFViewer._FG, PDFViewer._BLUE, PDFViewer._GREEN)
    assert got == (c["bg"], c["border"], c["text_dim"], c["text"], c["blue"], c["success"]), got


def test_g2_a_divider_is_a_thin_line_with_a_grab_mark_on_it():
    import theme
    v = viewer(make_pdf("g2.pdf"))
    try:
        root().update()
        bg = theme.COLORS["bg"]
        assert str(v._body.cget("bg")) == bg and str(v._right.cget("bg")) == bg, "a divider is no longer a grey band"
        assert len(v._grips) == 2, f"one grab mark for each divider ({len(v._grips)})"
        for grip in v._grips:
            paned, line, mark = grip["paned"], grip["line"], grip["mark"]
            assert line.winfo_ismapped() and mark.winfo_ismapped(), "the line and its grab mark are on screen"
            x, y = paned.sash_coord(0)
            thick = int(paned.cget("sashwidth"))
            if grip["across"]:                            # the divider between the two columns
                at = line.winfo_rootx() - paned.winfo_rootx()
                assert x <= at < x + thick and line.winfo_width() <= 3 < thick, (x, at, line.winfo_width())
                assert line.winfo_height() >= paned.winfo_height() - 2 and mark.winfo_height() >= 24
            else:                                         # the one between the next slide and the notes
                at = line.winfo_rooty() - paned.winfo_rooty()
                assert y <= at < y + thick and line.winfo_height() <= 3 < thick, (y, at, line.winfo_height())
                assert line.winfo_width() >= paned.winfo_width() - 2 and mark.winfo_width() >= 24
    finally:
        v.close()


def test_g3_dragging_the_grab_mark_moves_its_divider_and_the_line_follows():
    v = viewer(make_pdf("g3.pdf"))
    try:
        root().update()
        before = v.presenter_view_state()
        for grip, (dx, dy) in zip(v._grips, ((-240, 0), (0, 120))):
            mark = grip["mark"]
            x0, y0 = mark.winfo_rootx() + 1, mark.winfo_rooty() + 1
            mark.event_generate("<Button-1>", rootx=x0, rooty=y0)
            mark.event_generate("<B1-Motion>", rootx=x0 + dx, rooty=y0 + dy)
            mark.event_generate("<ButtonRelease-1>", rootx=x0 + dx, rooty=y0 + dy)
            root().update()
        after = v.presenter_view_state()
        assert after["split"] < before["split"] - 0.05, f"the column divider moved left ({before} -> {after})"
        assert after["notes"] > before["notes"] + 0.05, f"the notes divider moved down ({before} -> {after})"
        grip = v._grips[0]
        at = grip["line"].winfo_rootx() - grip["paned"].winfo_rootx()
        x = grip["paned"].sash_coord(0)[0]
        assert x <= at < x + int(grip["paned"].cget("sashwidth")), f"the line followed its divider ({x}, {at})"
    finally:
        v.close()


def test_g4_the_text_size_buttons_and_pane_titles_grow_with_the_screen():
    def sizes(pres):
        v = viewer(make_pdf("g4.pdf"), pres=pres)
        try:
            root().update()
            import tkinter.font as tkfont
            return [abs(int(tkfont.Font(root=root(), font=b.cget("font")).actual("size"))) for b in v._text_buttons]
        finally:
            v.close()
    small, large = sizes((-4500, -4000, 1600, 900)), sizes((-4500, -4000, 3072, 1728))
    assert len(small) == 2 and min(small) >= 12, f"A+ and A- on a 900-line screen: {small}"
    assert min(large) >= 20 and min(large) > max(small), f"they grow on a 1728-line screen: {small} -> {large}"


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
    try:
        if _root is not None:
            _root.destroy()
    except Exception:                                     # noqa: BLE001
        pass
    shutil.rmtree(TMP, ignore_errors=True)
    print(f"\nPDF-PRESENTER {'PASS' if not fails else 'FAIL'}: {len(tests) - fails}/{len(tests)}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
