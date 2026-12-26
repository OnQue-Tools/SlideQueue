"""
test_hebrew_ui.py — SlideQueue's own interface in Hebrew (1.8.7), for the room technicians.

    python legacy/test_hebrew_ui.py              (all tests)
    python legacy/test_hebrew_ui.py test_x ...   (some)

Settings › Language › עברית is saved in config.json and used from the next start. Every visible label goes
through i18n.t(), keyed by its English text. Hebrew comes back wrapped in RLE ... PDF: measured on 2026-12-19,
Tk on Windows draws a Hebrew sentence with Latin words or end punctuation in the wrong order unless it is
embedded right to left (RLM marks around it don't help). In English nothing changes.
"""
from __future__ import annotations

import ast
import os
import re
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except AttributeError:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))

import i18n  # noqa: E402

RLE, PDF = "‫", "‬"
FAILS: list[str] = []


def check(cond: bool, msg: str) -> None:
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


def placeholders(s: str) -> set:
    return set(re.findall(r"\{(\w+)\}", s))


# ---------------------------------------------------------------- the lookup

def test_english_is_unchanged():
    i18n.set_language("en")
    check(i18n.language() == "en", "English is the language after set_language('en')")
    check(i18n.t("Settings") == "Settings", "t('Settings') is 'Settings' in English")
    check(i18n.t("Buttons and clicker also go to {n} ticked machines", n=3) == "Buttons and clicker also go to 3 ticked machines",
          "English placeholders are filled in")
    check(i18n.status_text("playlist is empty") == "playlist is empty", "English status messages are unchanged")


def test_hebrew_is_embedded_right_to_left():
    i18n.set_language("he")
    try:
        got = i18n.t("Settings")
        check(got == RLE + "הגדרות" + PDF, f"t('Settings') in Hebrew is wrapped RLE…PDF (got {got!r})")
        got = i18n.t("Buttons and clicker also go to {n} ticked machines", n=3)
        check(got.startswith(RLE) and got.endswith(PDF) and "3" in got and "Buttons" not in got,
              f"a Hebrew sentence keeps its number (got {got!r})")
        check(i18n.t("no such label, never translated") == "no such label, never translated",
              "a label with no Hebrew falls back to English, unwrapped")
    finally:
        i18n.set_language("en")


def test_symbols_segoe_ui_lacks_stay_outside_the_embedding():
    # Measured 2026-12-19 (GetGlyphIndicesW): Segoe UI has the Hebrew letters, RLE and PDF, but not ⬇ ▾ ▸ ✓ ✕ ● ⟳ ↻
    # ▶ ⠿ ⚙. Tk draws such a symbol in another font, as a separate piece, and the embedding stops there: the
    # drop zone's Hebrew read left to right and its ⬇ showed as a box. At the ends of a line they stay outside.
    got = i18n.embed("▾   עוד למטה: מחשבים")
    check(got == "▾   " + RLE + "עוד למטה: מחשבים" + PDF, f"a leading ▾ stays outside the embedding (got {got!r})")
    got = i18n.embed("עודכן ⟳")
    check(got == RLE + "עודכן" + PDF + " ⟳", f"a trailing ⟳ stays outside (got {got!r})")
    line = "/slidequeue/arm <n>, /slidequeue/disarm, /slidequeue/next,"
    check(i18n.embed(line) == line, "a line with no Hebrew letter is left as it is (the OSC addresses scrambled)")
    middle = [v for v in i18n.HE.values() for line in v.split("\n")
              if any(ch in i18n.OUTSIDE for ch in line.strip("".join(i18n.OUTSIDE) + " "))]
    check(not middle, f"no Hebrew line has such a symbol in the middle ({middle[:3]})")


def test_names_and_links_inside_a_hebrew_message_stay_left_to_right():
    # Found in review (GDI GetCharacterPlacementW): "file missing: 12-00_Keynote.pptx" showed "Keynote.pptx_12-00",
    # a link showed its last slash first. A value that isn't already translated goes in an LRE…PDF embedding.
    LRE = "\u202a"
    i18n.set_language("he")
    try:
        got = i18n.status_text("file missing: 12-00_Keynote.pptx")
        check(LRE + "12-00_Keynote.pptx" + PDF in got, f"a file name is embedded left to right (got {got!r})")
        got = i18n.t("Remote {url}", url="http://192.168.1.20:8760/")
        check(LRE + "http://192.168.1.20:8760/" + PDF in got, f"a link is embedded left to right (got {got!r})")
        got = i18n.t("▾   more below: {names}", names=i18n.t("Machines"))
        check(LRE not in got, f"a value that is already Hebrew is left as it is (got {got!r})")
    finally:
        i18n.set_language("en")


def test_the_activity_line_is_translated():
    i18n.set_language("he")
    try:
        for msg, keep in (("open failed: PowerPoint did not respond", "PowerPoint did not respond"),
                          ("armed deck 2 — 12-00_Keynote.pptx", "12-00_Keynote.pptx"),
                          ("disarmed — output cleared", None), ("slide next", None), ("slide goto 5", "5"),
                          ("updated on disk: a.pptx (click to reload)", "a.pptx"), ("reordered 1 → 3", "3")):
            got = i18n.status_text(msg)
            check(got != msg and got.startswith(RLE) and (keep is None or keep in got), f"activity {msg!r} → {got!r}")
        got = i18n.t("{source}: {message}", source=i18n.t("local"), message=i18n.status_text("slide next"))
        check("local" not in got and "slide" not in got, f"the whole activity line is Hebrew (got {got!r})")
    finally:
        i18n.set_language("en")
    check(i18n.t("{source}: {message}", source="local", message="slide next") == "local: slide next",
          "in English the activity line is as before")


def test_an_unknown_language_stays_english():
    i18n.set_language("xx")
    check(i18n.language() == "en", "an unknown language code means English")
    i18n.set_language(None)
    check(i18n.language() == "en", "no language in the config means English")


def test_every_hebrew_entry_keeps_the_placeholders_of_its_english():
    bad = [k for k, v in i18n.HE.items() if placeholders(k) != placeholders(v)]
    check(not bad, f"Hebrew entries keep their {{placeholders}} ({bad[:3]})")
    empty = [k for k, v in i18n.HE.items() if not v.strip()]
    check(not empty, f"no Hebrew entry is empty ({empty[:3]})")


def test_command_messages_with_a_variable_part_are_translated():
    i18n.set_language("he")
    try:
        for msg, keep in (("playlist is empty", None), ("end of playlist", None),
                          ("no item at index 3", "3"), ("file missing: 12-00_Keynote.pptx", "12-00_Keynote.pptx"),
                          ("not ready: a.pptx is still being copied", "a.pptx"),
                          ("busy: another deck is still loading", None)):
            got = i18n.status_text(msg)
            ok = got != msg and got.startswith(RLE) and (keep is None or keep in got)
            check(ok, f"status {msg!r} → {got!r}")
        check(i18n.status_text("something new from the core") == "something new from the core",
              "an unknown status message is shown as it is")
    finally:
        i18n.set_language("en")


# ---------------------------------------------------------------- every label goes through t()

# Calls whose string arguments are shown to the operator. Keyword text=/placeholder_text=/title= anywhere.
SHOWN_CALLS = {"title", "askyesno", "_section_label", "_note", "_labeled", "_btn", "_chip", "_ndi_picker",
               "set_status", "MenuItem", "notify"}
SHOWN_KWARGS = {"text", "placeholder_text", "title", "value"}
# Shown as they are in every language: symbols, brand and product names, key names.
ALLOWED = {"", "  ", "▾", "▸", "⚙", "✕", "↑", "↓", "›", "‹", "⠿", "▶", "🔗", "SlideQueue", "onque.io",
           "ROOM CONTROL", "OnQue Room Control", "Ctrl+Shift+N", "OSC  (Companion / QLab)", "PPT", "URL", "PDF",
           "???", "FILE", "https://", "Monitor 1", "English", "עברית", "LANGUAGE  ·  שפה",
           "PowerPoint", "Keynote"}


def _name(func) -> str:
    return func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")


def _is_t(node) -> bool:
    return isinstance(node, ast.Call) and _name(node.func) in ("t", "status_text")


def _bare_strings(node) -> list:
    """String literals / f-strings in *node* that are not inside a t() call."""
    out = []
    if _is_t(node):
        return out
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        if re.search(r"[A-Za-z]", node.value) and node.value not in ALLOWED:
            out.append(node.value)
    elif isinstance(node, ast.JoinedStr):
        words = "".join(v.value for v in node.values if isinstance(v, ast.Constant))
        if re.search(r"[A-Za-z]", words):                 # "3 / 12" is not a label
            out.append(ast.unparse(node))
    elif isinstance(node, (ast.IfExp, ast.BinOp, ast.BoolOp)):
        for child in ast.iter_child_nodes(node):
            out += _bare_strings(child)
    return out


def _untranslated(path: str) -> list:
    tree = ast.parse(open(path, encoding="utf-8").read())
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or _is_t(node):
            continue
        args = list(node.args) if _name(node.func) in SHOWN_CALLS else []
        if _name(node.func) == "_chip":
            args = node.args[1:2]
        args += [k.value for k in node.keywords if k.arg in SHOWN_KWARGS]
        for a in args:
            found += [f"{os.path.basename(path)}:{node.lineno} {s!r}" for s in _bare_strings(a)]
    return found


def _t_keys(path: str) -> list:
    tree = ast.parse(open(path, encoding="utf-8").read())
    return [(n.lineno, n.args[0].value) for n in ast.walk(tree)
            if isinstance(n, ast.Call) and _name(n.func) == "t" and n.args
            and isinstance(n.args[0], ast.Constant) and isinstance(n.args[0].value, str)]


def test_every_shown_label_goes_through_t():
    for f in ("ui.py", "tray.py"):
        bad = _untranslated(os.path.join(HERE, f))
        check(not bad, f"{f}: every shown label goes through t() ({len(bad)} not: {bad[:6]})")


def test_every_label_has_hebrew():
    for f in ("ui.py", "tray.py", "main.py"):
        keys = _t_keys(os.path.join(HERE, f))
        missing = [f"{f}:{ln} {k!r}" for ln, k in keys if k not in i18n.HE]
        check(bool(keys) and not missing, f"{f}: all {len(keys)} t() labels have Hebrew ({missing[:6]})")


def test_long_hebrew_texts_carry_their_own_line_breaks():
    # Tk wraps a long label into lines and draws each on its own: only the first would start the embedding.
    long = [k for k, v in i18n.HE.items() if any(len(line) > 82 for line in v.split("\n"))]
    check(not long, f"no Hebrew line is longer than 82 characters ({[k[:40] for k in long[:4]]})")


# ---------------------------------------------------------------- the Language setting and the window in Hebrew

def _settings(u):
    from test_layout import pump
    before = set(u._root.winfo_children())
    u._open_settings()
    pump(u)
    return (set(u._root.winfo_children()) - before).pop()


def _widgets(w, kind, out):
    for c in w.winfo_children():
        if isinstance(c, kind):
            out.append(c)
        _widgets(c, kind, out)
    return out


def test_settings_has_a_language_choice_saved_for_the_next_start():
    import customtkinter as ctk
    import ui
    from playlist import Playlist
    from test_layout import close, pump
    from test_settings_fit import SettingsController
    i18n.set_language("en")
    c = SettingsController()
    u = ui.PlaylistUI(Playlist(), c)
    pump(u, 5)
    try:
        dlg = _settings(u)
        menus = [m for m in _widgets(dlg, ctk.CTkOptionMenu, []) if "עברית" in m.cget("values")]
        check(len(menus) == 1 and menus[0].get() == "English", "Settings has one Language menu, set to English")
        labels = " | ".join(str(l.cget("text")) for l in _widgets(dlg, ctk.CTkLabel, []))
        check("LANGUAGE" in labels and "שפה" in labels, "the Language section is named in both languages")
        if menus:
            menus[0].set("עברית")
            menus[0]._command("עברית")
            pump(u)
            check(c.config.get("language") == "he", f"choosing עברית saves language=he (config {c.config.get('language')!r})")
            labels = " | ".join(str(l.cget("text")) for l in _widgets(dlg, ctk.CTkLabel, []))
            check("Restart SlideQueue" in labels and "הפעילו מחדש" in labels,
                  "a note in both languages says to restart SlideQueue")
            check(i18n.language() == "en", "the running window stays English until the restart")
        dlg.destroy()
        dlg = _settings(u)
        labels = " | ".join(str(l.cget("text")) for l in _widgets(dlg, ctk.CTkLabel, []) if l.winfo_ismapped())
        check("Restart SlideQueue" in labels, "Settings opened again before the restart still says to restart")
        dlg.destroy()
    finally:
        close(u)


def test_main_sets_the_language_from_the_config_before_building_the_window():
    src = open(os.path.join(HERE, "main.py"), encoding="utf-8").read()
    at_lang = src.find('i18n.set_language(self._config.get("language"))')
    at_ui = src.find("self._ui = PlaylistUI(")
    check(0 < at_lang < at_ui, "main.py sets the language from config.json before PlaylistUI is built")


def test_the_window_builds_in_hebrew_and_the_footer_fits():
    import ui
    from test_layout import close, make, settle
    i18n.set_language("he")
    try:
        u, _c = make()
        try:
            settle(u, 910, 780)
            right = u._root.winfo_rootx() + u._root.winfo_width()
            import customtkinter as ctk
            # Since 1.14.0 the two slide buttons are drawn arrows with no text: five buttons, three with a name.
            inside = [(b.cget("text"), bool(b.winfo_ismapped() and b.winfo_rootx() + b.winfo_width() <= right))
                      for b in _widgets(u._footer_bar, ctk.CTkButton, [])]
            named = {text for text, ok in inside if ok}
            missing = [w for w in (i18n.t(x) for x in ("Start", "Next", "Disarm")) if w not in named]
            check(not missing and len(inside) == 5 and all(ok for _text, ok in inside),
                  f"at 910 px the Hebrew footer shows all five buttons inside the window ({missing}, {inside})")
            check(u._status_var.get() == i18n.t("Ready"), "the status line says מוכן")
            check("italic" not in str(u._dz_label.cget("font")),
                  "the drop zone is upright in Hebrew (Segoe UI Italic has no Hebrew letters)")
            u.set_status("playlist is empty")
            check(u._status_var.get() == i18n.t("playlist is empty"), "a command message shows in Hebrew")
            dot = u._status_dot_canvas.itemcget(u._status_dot, "fill")
            u.set_status("Ready")
            check(u._status_dot_canvas.itemcget(u._status_dot, "fill") != dot, "the dot still turns green for Ready")
        finally:
            close(u)
    finally:
        i18n.set_language("en")


def test_settings_and_the_reminder_fit_in_hebrew_at_every_scaling():
    import customtkinter as ctk
    import ui
    from test_layout import close, pump
    from test_settings_fit import cut_off, make as make_settings
    i18n.set_language("he")
    u = make_settings()
    here = ctk.ScalingTracker.get_widget_scaling(u._root) / ui.WIDGET_SCALING
    close(u)
    try:
        for percent in (100, 150, 250):
            ctk.set_widget_scaling(ui.WIDGET_SCALING * (percent / 100.0) / here)
            u = make_settings()
            dlg = _settings(u)
            cut = cut_off(dlg, {i18n.t("Browse…"): 2, i18n.t("Off"): 1, i18n.t("Save"): 1, i18n.t("Close"): 1})
            check(not cut, f"{percent} %: Hebrew Settings shows Browse… ×2, Off, Save and Close inside ({cut})")
            dlg.destroy()
            before = set(u._root.winfo_children())
            u._show_slides_warning("https://docs.google.com/presentation/d/x", lambda url: None)
            pump(u)
            dlg = (set(u._root.winfo_children()) - before).pop()
            cut = cut_off(dlg, {i18n.t("Got it"): 1})
            check(not cut, f"{percent} %: the Hebrew Google Slides reminder shows Got it ({cut})")
            dlg.destroy()
            close(u)
    finally:
        ctk.set_widget_scaling(ui.WIDGET_SCALING)
        i18n.set_language("en")


def main() -> int:
    names = sys.argv[1:] or [n for n in globals() if n.startswith("test_")]
    for n in names:
        print(f"\n== {n}")
        globals()[n]()
    print(f"\n{len(FAILS)} failed" if FAILS else "\nall passed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
