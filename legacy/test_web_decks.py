"""
test_web_decks.py — Google Slides, Canva and Claude links fill the output screen, and Next goes forward.

    python legacy/test_web_decks.py

Reported (2026-12-16): a Google Slides deck opened in an ordinary Chrome window, with tabs, address bar and
taskbar. Measured with Chrome 158:
  - Selenium's fullscreen_window() always fails ("failed to change window state to 'fullscreen'"), and the
    error was swallowed. The same request over DevTools (Browser.setWindowBounds) works.
  - without Presenter view the deck opened in Google's editor, not as a slideshow.
  - Google's slideshow is right-to-left here: Right goes back and Left goes forward, so Next went the wrong
    way. Page Down / Page Up are the same in every language.
  - Google opens its notes window (the "s" key) only from a visible page.
  - a Claude page holds the deck in a frame under a title bar; keys sent to the page never reach the deck.

Reported (2026-12-17): a Claude presentation opened, but not in play mode. Measured on a public deck:
  - a deck made with Claude's Slides opens in its editor; its Present button starts the show in 0.1 s, also
    while the window is off-screen. An ordinary click is refused there, a click from inside the page is not.
  - 7 of 11 public decks were made with an older page, where Present opens a menu and its first item starts
    the show. A running show is the same dialog in both.
  - while presenting, the first slide key is spent on asking for full screen again, unless the page believes
    the browser has none.
  - Claude keeps the frame inert until 0.6 s after the window is on a screen: no focus, and a key is lost.
  - its number keys reach slides 1-9 only. The address (#slide-12) reaches any slide, but leaves the show.
    The deck then opens on that slide the next time, even in a new browser.
  - for 0.3 s after the window comes on a screen the frame isn't drawn yet, and Claude's page shows through:
    it keeps the frame transparent (opacity 0.001) until then.
  - the show's own control bar is over the first slide for 2 s.
  - with "Speaker notes" ticked once for a deck, every later show of it opens a notes window, or puts the notes
    in the bottom third of the screen when it can't, with a message in the corner. On one kind of page the notes
    come whenever the deck has any. The button in the show's bar is pressed while they are on.
  - 1 opening in 110 ended in the editor: the deck wasn't ready after 8 s.

No real Chrome is started: undetected_chromedriver is a fake that behaves as measured.
"""
from __future__ import annotations

import os
import sys
import types

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except AttributeError:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

from selenium.webdriver.common.keys import Keys  # noqa: E402

results = []
emitted = []
OUTPUT, NOTES = (0, 0, 1920, 1080), (1920, 0, 1600, 900)


def check(name, cond, detail=""):
    results.append((name, bool(cond)))
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f"   ({detail})" if detail and not cond else ""), flush=True)


class Options:
    def __init__(self): self.arguments = []
    def add_argument(self, a): self.arguments.append(a)


class Http:
    """canva.link answers with the deck's real address (or not at all)."""
    answer = None

    def __init__(self, host, timeout=None): assert host == "canva.link" and timeout
    def request(self, method, path, **_k): assert (method, path) == ("HEAD", "/abc")
    def close(self): pass

    def getresponse(self):
        if Http.answer is None:
            raise OSError("no network")
        return types.SimpleNamespace(getheader=lambda name: Http.answer if name == "Location" else None)


class Window:
    def __init__(self):
        self.rect, self.state = (50, 50, 900, 700), "normal"


class Deck:
    """A 15-slide deck made with Claude's Slides, as measured. Its page needs a moment before each change."""
    button = True
    menu = False                            # an older deck: Present opens a menu
    remembered = 1
    notes_wanted = False                    # "Speaker notes" was ticked, or the page always shows them
    loads_in = 0                            # seconds until there is a Present button

    def __init__(self, url):
        _, _, n = url.partition("#slide-")
        self.slide, self.presenting, self.dark, self.editor_seen = int(n or Deck.remembered), False, False, False
        self.focused = self.bar_hidden = False
        self.full_screen = True             # what the page believes about the browser
        self.eats_a_key = False
        self.notes, self.notes_windows, self.message_hidden = "off", 0, False
        self.ready_at = Clock.now + Deck.loads_in
        self.soon = [lambda: None] * 2      # what happens at the next looks at the page

    def run(self, script):
        if self.soon:
            self.soon.pop(0)()
        if "'Home'" in script and self.presenting:
            self.slide = 1
        if "Present" not in script:
            return self.presenting
        if self.presenting:
            if self.notes != "off" and '[aria-pressed="true"]' in script:
                self.notes = "off"
                return "wait"
            return "on"
        if Clock.now < self.ready_at or self.menu and "menuitem" not in script:
            return "wait"
        if self.button and not self.soon:
            self.bar_hidden = "[data-present-pager]" in script
            self.full_screen = "fullscreenEnabled" not in script
            self.message_hidden = '[data-cds="Toast"]' in script
            if self.notes_wanted:
                self.notes = "panel" if "appifact-popup" in script else "window"
                self.notes_windows += self.notes == "window"
            self.soon = [lambda: None, self._start]
        return "wait"

    def _start(self):
        self.presenting, self.eats_a_key = True, self.full_screen

    def _leave(self):
        self.presenting = False

    def go(self, where):
        self.slide = Deck.remembered = min(15, int(where.removeprefix("slide-")))
        self.soon = [lambda: None, self._leave]

    def key(self, k):
        if not self.focused:
            self.focused = True
        elif self.eats_a_key:
            self.eats_a_key = False
        elif k == Keys.RIGHT:
            self.slide = min(15, self.slide + 1)
        elif k == Keys.LEFT:
            self.slide = max(1, self.slide - 1)
        elif k in tuple("123456789"):
            self.slide = int(k)


class Driver:
    """Chrome as measured. `shown` lists what was on the output screen, in order."""
    last = None
    redirects = {}
    notes_open = True
    refuse = False

    def __init__(self, options=None, **_k):
        Driver.last = self
        self.options, self.loaded = options, []
        self.windows = {"main": Window()}
        self.current_window_handle = "main"
        self.current_url, self.in_frame, self.keys, self.shown, self.scripts = "", False, [], [], []
        self.ran = []                       # (window, "frame" or "page", script) of every script
        self.later = []                     # (window, script) set for every page that window loads from now on
        self.filled, self.title, self.alive = False, "A deck", True
        self.covered = self.page_seen = False
        self.deck = None                    # a deck made with Claude's Slides, while one is open
        self.switch_to = types.SimpleNamespace(window=self._window, frame=self._frame, default_content=self._out)

    def _window(self, handle):
        self.current_window_handle, self.in_frame = handle, False

    def _frame(self, frame):
        assert frame == "FRAME"
        self.in_frame = True

    def _out(self):
        self.in_frame = False

    @property
    def window_handles(self):
        return list(self.windows)

    def _where(self, w):
        for name, (x, y, ww, hh) in (("output", OUTPUT), ("notes", NOTES)):
            if x <= w.rect[0] < x + ww and y <= w.rect[1] < y + hh:
                return name
        return "parked"

    def _note(self):
        w = self.windows[self.current_window_handle]
        if self._where(w) == "output":
            self.shown.append((self.current_window_handle, self.current_url, w.state))
            if self.deck and not self.deck.presenting and not self.deck.dark:
                self.deck.editor_seen = True
            if self.filled and not self.covered:
                self.page_seen = True

    def get(self, url):
        self.loaded.append(url)
        self.current_url = self.redirects.get(url, url)
        if self.current_url.endswith("/present"):
            self.current_url += "?slide=id.p1"                  # as Google does
        self.title = "Sign in – Claude" if "private" in url else "A deck"
        self.filled = self.covered = False
        self.deck = Deck(url) if "claude.ai/artifact/" in url else None
        self._note()

    def quit(self):
        self.alive = False                  # its windows are gone

    def execute_cdp_cmd(self, cmd, args):
        if cmd == "Network.getAllCookies":
            return {"cookies": []}
        w = self.windows[self.current_window_handle]
        if cmd == "Page.addScriptToEvaluateOnNewDocument":
            self.later.append((self.current_window_handle, args["source"]))
            return {"identifier": str(len(self.later))}
        if cmd == "Browser.getWindowForTarget":
            return {"windowId": self.current_window_handle, "bounds": {"windowState": w.state}}
        assert cmd == "Browser.setWindowBounds", cmd
        w, b = self.windows[args["windowId"]], args["bounds"]
        if "windowState" in b:
            assert "left" not in b, "Chrome refuses a state together with a position"
            if self.refuse and b["windowState"] == "fullscreen":
                raise RuntimeError("refused")
            w.state = b["windowState"]
        else:
            assert w.state == "normal", "Chrome moves only a normal window"
            w.rect = (b["left"], b["top"], b["width"], b["height"])
        self._note()
        return {}

    def set_window_position(self, x, y):
        w = self.windows[self.current_window_handle]
        w.rect, w.state = (x, y) + w.rect[2:], "normal"
        self._note()

    def set_window_size(self, ww, h):
        w = self.windows[self.current_window_handle]
        w.rect, w.state = w.rect[:2] + (ww, h), "normal"
        self._note()

    def maximize_window(self):
        self.windows[self.current_window_handle].state = "maximized"
        self._note()

    def fullscreen_window(self):
        raise RuntimeError("failed to change window state to 'fullscreen', current state is 'normal'")

    def execute_script(self, script, *args):
        self.scripts.append((script, args))
        self.ran.append((self.current_window_handle, "frame" if self.in_frame else "page", script))
        if self.in_frame:
            answer = self.deck.run(script) if self.deck else "other"
            self._note()
            return answer
        if self.deck and "brightness" in script:
            self.deck.dark = args[1]
            self._note()
        elif "location.hash" in script:
            self.current_url = self.current_url.split("#")[0] + f"#{args[0]}"
            if self.deck:
                self.deck.go(str(args[0]))
        elif args and args[0] == "FRAME":
            self.filled = True
            self.covered = self.covered or ("'background', '#000'" in script and "opacity: '1'" in script)
            if self.deck and "inert = false" in script and "focus()" in script:
                self.deck.focused = True
        elif "iframe" in script:
            return "FRAME" if "claude.ai" in self.current_url and "/share/" not in self.current_url else None

    def find_element(self, _by, _what):
        def send_keys(*keys):
            self.keys.append(("frame" if self.in_frame else "page", "".join(keys)))
            if self.in_frame and self.deck:
                self.deck.key("".join(keys))
            w = self.windows["main"]
            if keys == ("s",) and "/present" in self.current_url and self.notes_open and self._where(w) != "parked":
                n = self.windows["notes"] = Window()
                n.rect = (w.rect[0] + 10, w.rect[1] + 10, 900, 700)      # a popup opens beside its page
                if self._where(n) == "output":
                    self.shown.append(("notes", "", n.state))
        return types.SimpleNamespace(send_keys=send_keys)


sys.modules["undetected_chromedriver"] = types.SimpleNamespace(
    ChromeOptions=Options, Chrome=Driver, find_chrome_executable=lambda: r"C:\Chrome\chrome.exe")

import http.client  # noqa: E402
http.client.HTTPSConnection = Http
import player  # noqa: E402
import web_decks  # noqa: E402


class Clock:
    """Waiting takes no real time."""
    now = 0.0

    def monotonic(self):
        Clock.now += 0.001
        return Clock.now

    def sleep(self, s): Clock.now += s


web_decks.time = Clock()
player._emit = lambda event, **k: emitted.append((event, k))
player._focus_slides_window = lambda *a, **k: None


def show(url, presenter=False, notes=NOTES, warm=True):
    """Open `url` the way the app does, and return the browser."""
    player._shutdown_url()
    emitted.clear()
    player._pptx_presenter_view = presenter
    for k, o, n in zip("xywh", OUTPUT, notes):
        setattr(player, f"_pptx_monitor_{k}", o)
        setattr(player, f"_notes_monitor_{k}", n)
    if warm:
        player.warm_up_slides_browser()
        Driver.last.shown.clear()
    player._open_url(url)
    return Driver.last


def full(d):
    w = d.windows["main"]
    return w.state == "fullscreen" and d._where(w) == "output" and d.current_window_handle == "main"


def said():
    return emitted[-1][0] if emitted else None


G = "https://docs.google.com/presentation/d/1abc_D-x"
C = "https://www.canva.com/design/DAGabc/tok-EN_1"

# ── Google Slides ─────────────────────────────────────────────────────────────
d = show(G + "/edit?usp=sharing#slide=id.p1")
check("1. a Google deck opens as a slideshow, full-screen on the output screen",
      d.current_url == G + "/present?slide=id.p1" and full(d) and said() == "open_done", f"{d.current_url} {vars(d.windows['main'])}")
check("2. the audience never sees it loading in a window with tabs",
      d.shown and all(u == G + "/present?slide=id.p1" for _w, u, _s in d.shown), str(d.shown))
check("2b. Chrome runs as a kiosk: no \"To exit full screen, press and hold Esc\" over the first slide",
      "--kiosk" in d.options.arguments, str(d.options.arguments))
d = show(G + "/edit", warm=False)
check("3. the same when the browser wasn't running yet", full(d) and said() == "open_done", str(vars(d.windows["main"])))

d = show(G + "/edit", presenter=True)
n = d.windows.get("notes")
check("4a. Presenter view, two screens: the slide is full-screen on the output", full(d), str(vars(d.windows["main"])))
check("4b. the notes fill the presenter screen", n and d._where(n) == "notes" and n.state == "maximized", str(n and vars(n)))
check("4c. the notes never show on the output screen", not any(w == "notes" for w, _u, _s in d.shown), str(d.shown))

Driver.notes_open = False
d = show(G + "/edit", presenter=True)
check("5. the notes window doesn't open: the slide is still full-screen", full(d) and said() == "open_done",
      str(vars(d.windows["main"])))
Driver.notes_open = True
d = show(G + "/edit", presenter=True, notes=OUTPUT)
check("6. Presenter view with one screen: the slide, and no notes over it", full(d) and len(d.windows) == 1, str(d.windows))
d = show("https://docs.google.com/presentation/d/e/2PACX-1v/pub?start=false&loop=false")
check("7. a deck published to the web keeps its address", d.current_url.endswith("/d/e/2PACX-1v/pub?start=false&loop=false")
      and full(d), d.current_url)

# ── Canva, Claude, any page ───────────────────────────────────────────────────
for label, url in (("a. edit link", C + "/edit?utm_content=x"), ("b. view link", C + "/view?utm_content=x&utm_source=y")):
    d = show(url)
    check(f"8{label}: Canva shows only the slide, full-screen", d.current_url == C + "/view?embed" and full(d), d.current_url)
Driver.redirects = {"https://canva.link/abc": C + "/edit"}
d = show("https://canva.link/abc")
check("8c. a short canva.link address: the same", d.current_url == C + "/view?embed" and full(d), d.current_url)
Http.answer = C + "/edit?utm_content=x"
d = show("https://canva.link/abc")
check("8f. ... without loading Canva's editor first (18 s)", d.loaded == ["about:blank", C + "/view?embed"] and full(d),
      str(d.loaded))
Driver.redirects = {"https://bit.ly/abc": G + "/edit?usp=sharing"}
d = show("https://bit.ly/abc")
check("8e. a short link to a Google deck: the slideshow, not the editor", "/present" in d.current_url and full(d), d.current_url)
d = show(C + "/watch")
check("8d. a Canva video link is left alone", d.current_url == C + "/watch" and full(d), d.current_url)
d = show("https://claude.ai/public/artifacts/123")
check("9. a Claude page: the deck fills the screen, without Claude's bar", d.filled and full(d) and not d.in_frame, str(d.scripts))
S = "https://claude.ai/artifact/XcDeck"
for label, warm in (("", True), (", browser not running yet", False)):
    d = show(S, warm=warm)
    check(f"9b. a deck made with Claude's Slides opens in play mode{label}", d.deck.presenting and d.filled and full(d)
          and said() == "open_done" and not d.in_frame, str(vars(d.deck)))
    check(f"9c. ... and the audience never sees its editor{label}", not d.deck.editor_seen)
    check(f"9g. ... nor Claude's page before the first slide is drawn{label}", not d.page_seen)
    check(f"9i. ... nor the show's control bar over the slide{label}", d.deck.bar_hidden)
Deck.menu = True
d = show(S)
check("9h. an older deck, where Present is in a menu: the same", d.deck.presenting and full(d) and not d.deck.editor_seen,
      str(vars(d.deck)))
Deck.menu = False
Deck.remembered = 12
d = show(S)
check("9e. it starts on slide 1, not where it was left the last time", d.deck.slide == 1, str(vars(d.deck)))
d = show(S + "#slide-5")
check("9f. ... unless the link names a slide", d.deck.slide == 5 and d.deck.presenting, str(vars(d.deck)))
Deck.remembered = 1
for label, menu in (("", False), (", older deck", True)):
    Deck.notes_wanted, Deck.menu = True, menu
    d = show(S, presenter=True)
    check(f"9j. speaker notes are switched on for this deck: it opens without them{label}", d.deck.notes == "off"
          and d.deck.presenting and full(d) and not d.deck.editor_seen, str(vars(d.deck)))
    check(f"9k. ... and no notes window opens on any screen{label}", not d.deck.notes_windows and len(d.windows) == 1)
    check(f"9l. ... and no message from Claude over the slide{label}", d.deck.message_hidden)
Deck.notes_wanted = Deck.menu = False
Deck.loads_in = 15
d = show(S)
check("9m. slow internet, the deck is ready after 15 s: still in play mode, and no editor", d.deck.presenting and full(d)
      and not d.deck.editor_seen, str(vars(d.deck)))
Deck.loads_in = 0
t = Clock.now
d = show("https://claude.ai/share/123")
check("9d. a Claude page without a deck is shown as it is, after one wait", full(d) and said() == "open_done"
      and Clock.now - t < 9, f"{Clock.now - t:.1f} s")
d = show("https://example.com/x?a=1#b")
check("10. any other page: full-screen, address unchanged", d.current_url == "https://example.com/x?a=1#b" and full(d)
      and not d.filled, d.current_url)

# ── Next / Previous / go to ───────────────────────────────────────────────────


def press(url, action, n=0):
    d = show(url)
    d.keys.clear()
    player._url_slide(action, n)
    return d


d = press(G + "/edit", "next")
check("11a. Google, Next: Page Down, which goes forward in Hebrew too", d.keys == [("page", Keys.PAGE_DOWN)], repr(d.keys))
d = press(G + "/edit", "prev")
check("11b. Google, Previous: Page Up", d.keys == [("page", Keys.PAGE_UP)], repr(d.keys))
d = press(G + "/edit", "goto", 12)
check("11c. Google, go to slide 12", "".join(k for _w, k in d.keys) == "12" + Keys.ENTER, repr(d.keys))
d = press(C + "/view", "next")
check("12a. Canva, Next", d.keys == [("page", Keys.RIGHT)], repr(d.keys))
d = press(C + "/view", "goto", 7)
check("12b. Canva, go to slide 7", d.current_url.endswith("#7"), d.current_url)
d = press("https://claude.ai/public/artifacts/123", "next")
check("13. Claude, Next reaches the deck inside the frame", d.keys == [("frame", Keys.RIGHT)] and not d.in_frame, repr(d.keys))

d = press(S, "next")
check("13b. Claude Slides: the first Next after opening turns the slide", d.deck.slide == 2, str(vars(d.deck)))
d = press(S, "goto", 7)
check("13c. ... go to slide 7", d.deck.slide == 7 and d.deck.presenting, str(vars(d.deck)))
d = press(S, "goto", 12)
check("13d. ... go to slide 12, still in play mode", d.deck.slide == 12 and d.deck.presenting and not d.deck.dark
      and not d.in_frame, str(vars(d.deck)))
check("13e. ... without showing the editor on the way", not d.deck.editor_seen)
player._url_slide("next", 0)
check("13f. ... and Next goes on from there", d.deck.slide == 13, str(vars(d.deck)))
d = press(S, "goto", 40)
check("13g. ... past the end: the last slide, still in play mode", d.deck.slide == 15 and d.deck.presenting
      and not d.deck.dark and not d.deck.editor_seen, str(vars(d.deck)))
Deck.notes_wanted = True
d = press(S, "goto", 12)
check("13h. ... speaker notes are switched on for this deck: none after go to slide 12 either", d.deck.slide == 12
      and d.deck.notes == "off" and not d.deck.notes_windows and d.deck.presenting, str(vars(d.deck)))
Deck.notes_wanted = False

# ── what can go wrong ─────────────────────────────────────────────────────────
for label, url, to in (("a. Google", G + "/edit", "https://accounts.google.com/v3/signin/identifier?x"),
                       ("b. Canva", C + "/view", "https://www.canva.com/login/?redirect=x"),
                       ("c. Claude", "https://claude.ai/code/artifact/private", None)):
    Driver.redirects = {G + "/present": to, C + "/view?embed": to} if to else {}
    d = show(url)
    check(f"14{label} asks for an account: an error that says so, and no sign-in page on the output",
          said() == "open_failed" and "anyone with the link" in emitted[-1][1]["error"].lower() and not d.shown,
          f"{emitted} {d.shown}")
Driver.redirects = {}
Deck.button = False
d = show(S)
check("14d. Claude's Present button is missing: the deck is shown as it is, rather than nothing", full(d) and d.filled
      and said() == "open_done" and not d.in_frame, f"{emitted} {vars(d.deck)}")
Deck.button = True
Driver.refuse = True
d = show(G + "/edit")
check("15. Chrome refuses full-screen: an error, not a plain window on the output", said() == "open_failed"
      and not d.alive, f"{emitted} {vars(d.windows['main'])}")
Driver.refuse = False
d = show(G + "/edit")
player._close_url()
check("16. clearing the screen takes the window off it", d._where(d.windows["main"]) == "parked"
      and d.current_url == "about:blank", str(vars(d.windows["main"])))
player._url_slide("next", 0)
check("17. Next with nothing on screen does nothing", not any(k == Keys.PAGE_DOWN for _w, k in d.keys), repr(d.keys))

# ── Esc ends a web deck, as it ends PowerPoint and PDF (Chrome itself ignores it in kiosk mode) ────────────
import main as app  # noqa: E402
import win32gui  # noqa: E402
import win32process  # noqa: E402

front = {"pid": 0}
win32gui.GetForegroundWindow = lambda: 1
win32process.GetWindowThreadProcessId = lambda _h: (0, front["pid"])


def esc(pid):
    """Press Esc with a window of process `pid` in front; returns what the app did."""
    did = []
    front["pid"] = pid
    root = types.SimpleNamespace(after=lambda _ms, f: f())
    me = types.SimpleNamespace(core=types.SimpleNamespace(disarm=lambda source: did.append(source)),
                               _ui=types.SimpleNamespace(get_root=lambda: root))
    app.SlideQueueApp._on_escape(me) if hasattr(app.SlideQueueApp, "_on_escape") else None
    return did


# ── the arrow keys themselves: right is next in every language (1.16.0 build 11) ─────────────────────────────
# Left and Right in Google Slides were still wrong on Windows (2026-12-27). SlideQueue's own Next is
# Page Down (11a), but an arrow pressed with the show in front goes straight to Google's page, and in a
# right-to-left page (Hebrew) Google takes Right as back. Measured on Google's page: a script in the page
# turns the two arrows into Page Down / Up, in the slideshow and in the notes window.

def arrows(d):
    return [(win, where) for win, where, script in d.ran if script == web_decks._ARROWS]


d = show(G + "/edit")
check("19a. Google: right is next in the slideshow page", arrows(d) == [("main", "page")], repr(arrows(d)))
d = show(G + "/edit", presenter=True)
check("19c. ... and in Google's notes window", arrows(d) == [("main", "page"), ("notes", "page")], repr(arrows(d)))
check("19d. ... the deck's own window is the current one afterwards", d.current_window_handle == "main")
# Google's notes window is an empty page when it opens and loads its own a moment later (measured): what was
# set in the empty page is gone then, so the script is also set for every page each window loads from now on.
check("19h. ... and for the page each window loads next", d.later == [("main", web_decks._ARROWS_LATER), ("notes", web_decks._ARROWS_LATER)],
      repr([w for w, _s in d.later]))
before = Driver.last
player._open_url(G + "/edit")
check("19i. the next deck in the same browser: the deck's window is not set a second time",
      Driver.last is before and [w for w, _s in before.later].count("main") == 1, repr([w for w, _s in before.later]))
d = show("https://www.canva.com/design/DAF/abc/view")
check("19e. Canva: its keys are left alone", arrows(d) == [], repr(arrows(d)))
d = show("https://claude.ai/public/artifacts/0e6f8a51")
check("19f. Claude: its keys are left alone", arrows(d) == [], repr(arrows(d)))
real = web_decks.right_is_next
web_decks.right_is_next = lambda driver: (_ for _ in ()).throw(RuntimeError("the page refused the script"))
d = show(G + "/edit")
check("19g. a page that refuses the script: the deck is on the output all the same", full(d) and said() == "open_done", said())
web_decks.right_is_next = real

d = show(G + "/edit")
d.browser_pid = 4242
check("18a. Esc with the deck in front clears the screen", esc(4242) == ["hotkey"])
check("18b. Esc in any other program does nothing", esc(99) == [])
player._close_url()
check("18c. Esc with no web deck on screen does nothing", esc(4242) == [])

print()
ok = all(v for _, v in results)
print(f"WEB-DECKS {'PASS' if ok else 'FAIL'}: {sum(v for _, v in results)}/{len(results)}", flush=True)
sys.stdout.flush()
os._exit(0 if ok else 1)
