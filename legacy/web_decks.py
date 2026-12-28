"""
web_decks.py — how a Google Slides, Canva or Claude link is shown, and how its slides are turned.

Works on the automated Chrome that player.py owns. Measured with Chrome 158 on 2026-12-16 and 17; see
test_web_decks.py for what was found.
"""
from __future__ import annotations

import http.client
import re
import time
from urllib.parse import urlsplit

_GOOGLE = re.compile(r"^(https?://docs\.google\.com/presentation/(?:u/\d+/)?d/(?!e/)[^/?#]+)")
_CANVA = re.compile(r"^(?:https?://)?(?:www\.)?canva\.com(/design/[^/?#]+/[^/?#]+)/(?:edit|view)\b")

# The largest frame, if it takes up most of the page.
_DECK_FRAME = """
const area = f => { const r = f.getBoundingClientRect(); return r.width * r.height; };
const f = [...document.querySelectorAll('iframe')].sort((a, b) => area(b) - area(a))[0];
return f && area(f) > innerWidth * innerHeight * 0.4 ? f : null;"""

_FILL = """
const f = arguments[0];
for (const [k, v] of Object.entries({position: 'fixed', inset: '0', width: '100vw', height: '100vh',
    opacity: '1', transition: 'none', 'max-width': 'none', 'max-height': 'none', margin: '0', border: '0', 'border-radius': '0',
    'z-index': '2147483647'})) f.style.setProperty(k, v, 'important');
f.style.setProperty('background', '#000', 'important');     // the frame is drawn 0.3 s after the window is on a screen
document.addEventListener('visibilitychange', function shown() {
    if (document.visibilityState !== 'visible') return;
    document.removeEventListener('visibilitychange', shown);
    setTimeout(() => f.style.removeProperty('background'), 1500);       // a deck may rely on the page's own colour
});
f.inert = false;        // Claude ends this only 0.6 s after the window is on a screen; until then keys are lost
f.focus();"""

_DARKEN = "arguments[0].style.filter = arguments[1] ? 'brightness(0)' : '';"

_FIRST_SLIDE = "document.body.dispatchEvent(new KeyboardEvent('keydown', {key: 'Home', bubbles: true}));"

_PRESENTING = "return !!document.querySelector('[role=dialog][data-appifact-content]');"

# Runs inside the frame until it answers "on" (the show runs) or "other" (not a deck made with Claude's Slides).
# The Present button is known by its shortcut, which is the same in every language. On older decks it has none, and
# opens a menu: "Present", "Present with speaker notes". The page must believe the browser has no full screen of
# its own: otherwise it spends the first slide key on asking for it once more.
# Speaker notes must never show: the page may open them with the show, in a window of their own, or under the slide
# when that window is refused. The notes button in the show's bar is pressed while they are on.
_PRESENT = """
if (location.href === 'about:blank' || document.readyState === 'loading') return 'wait';
const about = document.querySelector('meta[name="README"]');
if (!about || !about.content.startsWith('Appifact type: Slides')) return 'other';
if (document.querySelector('[role=dialog][data-appifact-content]')) {
    const notes = document.querySelector('[data-present-pager] button[aria-pressed="true"]');
    if (!notes) return 'on';
    notes.click();
    return 'wait';
}
const item = document.querySelector('[role=menuitem]');
const b = item || document.querySelector('button[aria-keyshortcuts$="+Enter"], button[aria-label="Present"]');
const last = window.slideQueuePressed || {at: 0};
if (b && (Date.now() - last.at > 2000 || (item && !last.item))) {
    window.slideQueuePressed = {at: Date.now(), item: !!item};
    for (const k of ['fullscreenEnabled', 'webkitFullscreenEnabled'])
        Object.defineProperty(document, k, {value: false, configurable: true});
    if (!window.slideQueueOpen) {
        window.slideQueueOpen = window.open;
        window.open = (url, name, ...more) =>
            String(name).startsWith('appifact-popup') ? null : window.slideQueueOpen(url, name, ...more);
    }
    const slideOnly = document.createElement('style');          // no control bar, and no messages from Claude
    slideOnly.textContent = '[data-present-pager], [data-cds="Toast"] {visibility: hidden !important}';
    document.head.append(slideOnly);
    b.click();
}
return 'wait';"""


def link_in_file(path: str) -> str | None:
    """The web address in a link file (.url: "[InternetShortcut]" and a "URL=" line; or just the address,
    typed by hand). None when it can't be read or isn't an http(s) address: a link file never opens a
    file on this PC or anything else."""
    try:
        with open(path, "rb") as f:
            raw = f.read(64 * 1024)
    except OSError:
        return None
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = raw.decode("utf-16", errors="replace")
    else:
        text = raw.decode("utf-8-sig", errors="replace")
    for line in text.splitlines():
        line = line.strip()
        key, sep, value = line.partition("=")
        if sep and key.strip().lower() == "url":
            line = value.strip()
        if line.lower().startswith(("http://", "https://")) and " " not in line:
            return line
    return None


def address(url: str) -> str:
    """The address that shows only the slides. Links it doesn't know come back unchanged."""
    m = _GOOGLE.match(url)
    if m:
        return m.group(1) + "/present"
    m = _CANVA.match(url)
    if m:
        return f"https://www.canva.com{m.group(1)}/view?embed"
    return url


def follow(url: str) -> str:
    """Where a canva.link address leads, so the browser needn't load Canva's whole editor first (18 s)."""
    parts = urlsplit(url)
    if parts.hostname != "canva.link":
        return url
    try:
        link = http.client.HTTPSConnection("canva.link", timeout=5)
        try:
            link.request("HEAD", parts.path)
            return link.getresponse().getheader("Location") or url
        finally:
            link.close()
    except Exception as exc:
        print(f"[web_decks] {url}: {exc}")
        return url


def is_google(url: str) -> bool:
    return bool(_GOOGLE.match(url))


def deck_id(url: str) -> str | None:
    """The id of the Google Slides deck at that address, None for any other address."""
    m = _GOOGLE.match(url or "")
    return m.group(1).rsplit("/", 1)[-1] if m else None


def _is_claude(url: str) -> bool:
    host = urlsplit(url).hostname or ""
    return host in ("claude.ai", "claude.site") or host.endswith(".claude.site")


def account_needed(driver) -> str | None:
    """What to tell the operator when the link led to a sign-in page instead of a deck, else None."""
    url = driver.current_url
    parts = urlsplit(url)
    if parts.hostname == "accounts.google.com":
        return ("This Google Slides deck asks for an account: share it as \"Anyone with the link\", "
                "or use Settings > Sign in to Google on this PC")
    if (parts.hostname or "").endswith("canva.com") and parts.path.startswith("/login"):
        return "This Canva deck asks for an account: share it as \"Anyone with the link\""
    if _is_claude(url) and (parts.path.startswith("/login") or driver.title.startswith("Sign in")):
        return "This Claude page asks for an account: share it as \"Anyone with the link\""
    return None


def place(driver, rect: tuple, state: str = "normal") -> None:
    """Put the browser's current window at `rect` (x, y, width, height), then "maximized" or "fullscreen".

    Over DevTools: Selenium's fullscreen_window() fails on Chrome 158. Raises if Chrome refuses.
    """
    window = driver.execute_cdp_cmd("Browser.getWindowForTarget", {})["windowId"]
    x, y, w, h = (int(v) for v in rect)
    steps = [{"windowState": "normal"}, {"left": x, "top": y, "width": w, "height": h}]
    if state != "normal":
        steps.append({"windowState": state})
    for bounds in steps:                     # Chrome takes a position only in the normal state
        driver.execute_cdp_cmd("Browser.setWindowBounds", {"windowId": window, "bounds": bounds})


def open_notes(driver, rect: tuple) -> bool:
    """Open Google's notes window and fill the presenter screen with it. Returns whether it opened.

    The slideshow must be on a screen (a hidden page may not open windows), so it goes to the presenter
    screen for this: the notes then never appear in front of the audience.
    """
    main = driver.current_window_handle
    place(driver, rect)
    for _ in range(2):
        driver.find_element("tag name", "body").send_keys("s")
        until = time.monotonic() + 3
        while time.monotonic() < until:
            notes = [h for h in driver.window_handles if h != main]
            if notes:
                try:
                    driver.switch_to.window(notes[0])
                    place(driver, rect, "maximized")
                finally:
                    driver.switch_to.window(main)
                return True
            time.sleep(0.05)
    return False


# ── Google's notes window: its divider and its text size (1.12.0) ───────────────────────────────────
# Measured on Chrome 159 on 2026-12-23 (the page in Hebrew, notes on the left). The class names are the same in
# every language. The text size is `transform: scale(s)` on the zoomable box, s = 1.15^n for n presses from the
# default. The divider takes a target inside its limits (the notes side between about 36% and 78% of the window)
# to within a pixel; a target outside them lands somewhere unrelated (300 asked, 588 got). Both stay across
# slides. Google keeps neither: a reopened notes window is at the default. Scripted mouse events are enough:
# no real pointer, no keys.
ZOOM_STEP = 1.15

_NOTES_STATE = """
const z = document.querySelector('.punch-viewer-speakernotes-text-body-zoomable');
const s = document.querySelector('.punch-viewer-speakernotes-text-body-scrollable');
const g = document.querySelector('.punch-viewer-speakernotes-dragger');
if (!z || !s || !g || !innerWidth) return null;
const m = /scale\\(([\\d.]+)\\)/.exec(z.getAttribute('style') || '');
const r = g.getBoundingClientRect(), n = s.getBoundingClientRect();
const x = r.x + r.width / 2;
return {scale: m ? +m[1] : 1, x: x, width: innerWidth, notesLeft: n.x + n.width / 2 < x};"""

_NOTES_PRESS = """
const icon = document.querySelector('.punch-viewer-speakernotes-zoom-' + arguments[0]);
const b = icon && (icon.closest('.jfk-button') || icon);
if (!b) return false;
for (const t of ['mousedown', 'mouseup'])
    b.dispatchEvent(new MouseEvent(t, {bubbles: true, cancelable: true, view: window, button: 0}));
return true;"""

_NOTES_DRAG = """
const g = document.querySelector('.punch-viewer-speakernotes-dragger');
if (!g) return false;
const r = g.getBoundingClientRect(), x0 = r.x + r.width / 2, y = r.y + r.height / 2, x1 = arguments[0];
const ev = (t, el, x) => el.dispatchEvent(new MouseEvent(t, {bubbles: true, cancelable: true, view: window,
    button: 0, buttons: t === 'mouseup' ? 0 : 1, clientX: x, clientY: y, screenX: x, screenY: y}));
ev('mousedown', g, x0);
ev('mousemove', document, x0 + (x1 > x0 ? 3 : -3));       // the page starts a drag on the first move
ev('mousemove', document, x1);
ev('mouseup', document, x1);
return true;"""

_SPLIT_STEPS = 4            # the divider goes to a saved place in this many steps, each one checked
_MAX_PRESSES = 40
_SETTLE_S = 1.5             # how long a notes window may take to hold still (it has just been maximised)
# Google's notes window puts its divider back in the middle once, a moment after its content shows: 0.12 to
# 0.15 s measured (Chrome 159, 2026-12-27, 4 of 4 openings; a divider set later stays, also across a resize).
# A view set at once was undone, or stopped half way when the move fell between two steps. So a view counts as
# set once it has stayed for _HOLD_S, and it is set again when the window moved it.
_HOLD_S = 0.6
_STEP_AGAIN_S = 0.2         # a step that did not land is tried once more after this, before it counts as refused
_MAX_AGAIN = 3              # how often a view the window moved is set again


def _in_notes(driver, fn, wait: float = 0.0):
    """fn(state) with the driver on Google's notes window, None when there is none within *wait* seconds.
    The driver is back on the slide show's window afterwards, whatever happened: slide keys go there."""
    main = driver.current_window_handle
    try:
        until = time.monotonic() + wait
        while True:
            for handle in driver.window_handles:
                if handle == main:
                    continue
                driver.switch_to.window(handle)
                state = driver.execute_script(_NOTES_STATE)
                if state is not None:
                    return fn(state)
            if time.monotonic() >= until:
                return None
            time.sleep(0.1)
    finally:
        driver.switch_to.window(main)


def _presses(state: dict) -> int:
    import math
    return round(math.log(max(float(state["scale"]), 1e-6)) / math.log(ZOOM_STEP))


def _share(state: dict) -> float:
    part = float(state["x"]) / float(state["width"])
    return part if state["notesLeft"] else 1.0 - part


def read_notes_view(driver) -> dict | None:
    """The view of Google's notes window as it is now: {"zoom": presses from the default, "split": the notes
    side's share of the window width}. None when no notes window is open."""
    return _in_notes(driver, lambda s: {"zoom": _presses(s), "split": round(_share(s), 4)})


def apply_notes_view(driver, view: dict, wait: float = 3.0) -> bool:
    """Set Google's notes window to a saved view ({"zoom"?, "split"?}). True when every part asked for was
    reached; False when there is no notes window, or the window would not take the saved divider (it is then
    left on the last place on the way that it did take)."""
    def look(state: dict) -> dict:
        return driver.execute_script(_NOTES_STATE) or state

    def put(state: dict):
        """Set the text size and the divider from *state*. Gives (every part reached, where the divider was
        put, the window width that was for): the place it was put, not the place a look finds it at, because
        the window may have moved it between the drag and the look."""
        ok, at = True, None
        zoom = view.get("zoom")
        if zoom is not None:
            for _ in range(2):                           # once more if a press was lost
                off = int(zoom) - _presses(state)
                if not off:
                    break
                for _ in range(min(abs(off), _MAX_PRESSES)):
                    driver.execute_script(_NOTES_PRESS, "plus" if off > 0 else "minus")
                state = look(state)
            ok = _presses(state) == int(zoom)
        share = view.get("split")
        if share is not None:
            width, start = float(state["width"]), float(state["x"])
            target = float(share) * width if state["notesLeft"] else (1.0 - float(share)) * width
            near = max(2.0, width * 0.004)
            good = at = start
            if abs(target - start) > near:
                for k in range(1, _SPLIT_STEPS + 1):
                    aim = start + (target - start) * k / _SPLIT_STEPS
                    driver.execute_script(_NOTES_DRAG, aim)
                    now = look(state)
                    if abs(float(now["x"]) - aim) > near:
                        # Not where it was put: the window's own move, or a place it does not take. Once
                        # more after a moment tells them apart.
                        time.sleep(_STEP_AGAIN_S)
                        driver.execute_script(_NOTES_DRAG, aim)
                        now = look(state)
                    if abs(float(now["x"]) - aim) > near:        # outside what the window takes
                        driver.execute_script(_NOTES_DRAG, good)
                        ok = False
                        break
                    good = at = aim
                else:
                    # The divider lands a fraction of a pixel past where it is put (0.8 px measured): put it
                    # once more, that much short, so a view saved again without a change does not creep.
                    past = float(now["x"]) - target
                    if 0.2 < abs(past) <= near:
                        driver.execute_script(_NOTES_DRAG, target - past)
        return ok, at, float(state["width"])

    def setting(state: dict) -> bool:
        # The window has just been maximised: wait until two looks agree on its width and its divider, or
        # the divider would be aimed by the size the window is passing through.
        until = time.monotonic() + _SETTLE_S
        while True:
            time.sleep(0.05)
            again = look(state)
            still = (again["width"], again["x"]) == (state["width"], state["x"])
            state = again
            if still or time.monotonic() >= until:
                break
        ok, at, width = put(state)
        # It counts once it has stayed (see _HOLD_S): the window may still move it, then it is set again.
        zoom = view.get("zoom")
        again, until = 0, time.monotonic() + _HOLD_S
        while time.monotonic() < until:
            time.sleep(0.05)
            state = look(state)
            stayed = at is None or (float(state["width"]) == width
                                    and abs(float(state["x"]) - at) <= max(2.0, width * 0.004))
            if stayed and (zoom is None or not ok or _presses(state) == int(zoom)):
                continue
            if again >= _MAX_AGAIN:
                return False
            again += 1
            ok, at, width = put(state)
            until = time.monotonic() + _HOLD_S
        return ok

    return bool(_in_notes(driver, setting, wait))


def fill_with_deck(driver, wait: float = 8) -> bool:
    """Claude shows a deck in a frame under its own bar: make the frame cover the page. False: no such frame."""
    if not _is_claude(driver.current_url):
        return False
    until = time.monotonic() + wait
    while time.monotonic() < until:
        frame = driver.execute_script(_DECK_FRAME)
        if frame is not None:
            driver.execute_script(_FILL, frame)
            return True
        time.sleep(0.2)
    return False


def _in_deck(driver, script: str):
    """Run `script` inside Claude's deck frame. None when there is no such frame, or it is being replaced."""
    from selenium.common.exceptions import WebDriverException
    frame = driver.execute_script(_DECK_FRAME)
    if frame is None:
        return None
    try:
        driver.switch_to.frame(frame)
        return driver.execute_script(script)
    except WebDriverException as exc:
        print(f"[web_decks] Claude's frame: {exc}")
        return None
    finally:
        driver.switch_to.default_content()


def present(driver, from_the_start: bool = False, wait: float = 20) -> None:
    """A deck made with Claude's Slides opens in its editor: start its slideshow. Other decks are left alone.

    It starts on the slide the editor is on, which can be one from an earlier show, or on the first slide.
    The wait is long for slow internet: the deck is still off-screen, and giving up would show the editor.
    """
    until = time.monotonic() + wait
    while time.monotonic() < until:
        said = _in_deck(driver, _PRESENT)
        if said == "on" and from_the_start:
            _in_deck(driver, _FIRST_SLIDE)
        if said in ("on", "other"):
            return
        time.sleep(0.05)
    print("[web_decks] Claude's deck didn't start presenting")


def _present_from(driver, frame, n: int) -> None:
    """Go to slide n of a running Claude show by its address: the only way past slide 9.

    That leaves the show, so it is started again, on a black screen: the audience must not see the editor.
    """
    driver.execute_script(_DARKEN, frame, True)
    try:
        driver.execute_script("location.hash = arguments[0]", f"slide-{n}")
        until = time.monotonic() + 0.5       # the oldest decks don't follow the address, and stay where they are
        while time.monotonic() < until and _in_deck(driver, _PRESENTING):
            time.sleep(0.02)
        present(driver, wait=3)
    finally:
        driver.execute_script(_DARKEN, frame, False)


# ── Google's arrow keys: right is next in every language (1.16.0) ──────────────────────────────────────────
# Measured on Google's page on 2026-12-27 (Chrome 159, the page in Hebrew): Right goes back a slide and Left
# forward, in the slideshow page, in the show inside the editor and in the notes window. An arrow pressed with
# the show in front (a keyboard, a clicker that sends arrows) goes straight to that page, so the presenter's
# "forward" went back, while SlideQueue's own Next (Page Down) went forward. Page Down / Up are the same in
# every language, and Google marks a key it acted on as handled, also one made by a script. Changing the
# page's direction after it has loaded changes nothing, and Google chooses the language itself (hl= is
# ignored). So the page turns an arrow into the Page key itself, and lets the arrow through only when the
# page did not take the Page key: a key is never lost. A text box keeps its arrows; so does a left-to-right
# page, where Google's arrows are already right; so does Google's editor (the script acts in a slideshow page
# and in the show's frame only, by the page's own address).
# Google's notes window is an empty page when it opens, and the show writes its own page into it a second
# later: the window stays the same, but its key listeners are wiped (measured: the arrows were reversed there
# again). So the page puts its listener back four times a second (the same listener is never there twice),
# and the script is also set for every page each window loads from now on (DevTools; it reaches the frames).
_SHOW_FRAME = "return document.querySelector('iframe.punch-present-iframe');"
_ARROWS_FN = r"""(function () {
  if (window.__sqArrows) return 'had';
  const show = () => {
    try {
      return /^\/presentation\/(u\/\d+\/)?d\/[^\/]+\/present$/.test(location.pathname)
        || !!(window.frameElement && window.frameElement.classList.contains('punch-present-iframe'));
    } catch (_) { return false; }
  };
  const key = window.__sqArrows = e => {
    if (!e.isTrusted || e.ctrlKey || e.altKey || e.metaKey || e.shiftKey) return;
    const to = e.key === 'ArrowRight' ? ['PageDown', 34] : e.key === 'ArrowLeft' ? ['PageUp', 33] : null;
    if (!to || !show() || !document.body || getComputedStyle(document.body).direction !== 'rtl') return;
    const t = e.target;
    if (t && /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName || '')) return;
    const ev = new KeyboardEvent('keydown', {key: to[0], code: to[0], bubbles: true, cancelable: true});
    Object.defineProperty(ev, 'keyCode', {get: () => to[1]});
    Object.defineProperty(ev, 'which', {get: () => to[1]});
    (t || document.body).dispatchEvent(ev);
    if (ev.defaultPrevented) { e.stopImmediatePropagation(); e.preventDefault(); }
  };
  const listen = () => addEventListener('keydown', key, true);
  listen();
  setInterval(listen, 250);
  return 'on';
})()"""
_ARROWS = "return " + _ARROWS_FN + ";"       # in a page that is there
_ARROWS_LATER = _ARROWS_FN + ";"             # for every page a window loads from now on


def right_is_next(driver) -> int:
    """Make Right the next key and Left the previous one in the Google show this browser has open: in each
    of its windows (the deck's, Google's notes window), the page that is there, the show's frame, and every
    page the window loads from now on. Nothing for a deck that is not Google's. Returns the number of
    windows. The browser stands on the window it stood on."""
    here = driver.current_window_handle
    if not is_google(driver.current_url):
        return 0
    known = getattr(driver, "_sq_right_is_next", None)
    if known is None:
        known = set()
        try:
            driver._sq_right_is_next = known
        except Exception:
            pass
    done = 0
    try:
        for handle in driver.window_handles:
            driver.switch_to.window(handle)
            if handle not in known:
                driver.execute_cdp_cmd("Page.addScriptToEvaluateOnNewDocument", {"source": _ARROWS_LATER})
                known.add(handle)
            driver.execute_script(_ARROWS)
            frame = driver.execute_script(_SHOW_FRAME)
            if frame is not None:
                driver.switch_to.frame(frame)
                try:
                    driver.execute_script(_ARROWS)
                finally:
                    driver.switch_to.default_content()
            done += 1
    finally:
        driver.switch_to.window(here)
    return done


def turn(driver, action: str, n: int = 0) -> None:
    """Next, previous, or go to slide n."""
    from selenium.webdriver.common.keys import Keys
    url = driver.current_url
    if action == "goto" and _CANVA.match(url):
        driver.execute_script("location.hash = arguments[0]", int(n))
        return
    # Google swaps the arrow keys when its page is right-to-left (Hebrew); Page Down / Up stay put.
    forward, back = (Keys.PAGE_DOWN, Keys.PAGE_UP) if is_google(url) else (Keys.RIGHT, Keys.LEFT)
    frame = driver.execute_script(_DECK_FRAME) if _is_claude(url) else None
    if action == "goto" and int(n) > 9 and frame is not None and _in_deck(driver, _PRESENTING):
        _present_from(driver, frame, int(n))
        return
    if frame is not None:
        driver.switch_to.frame(frame)        # keys sent to the page don't reach the deck in the frame
    try:
        body = driver.find_element("tag name", "body")
        if action == "next":
            body.send_keys(forward)
        elif action == "prev":
            body.send_keys(back)
        elif action == "goto":
            body.send_keys(str(int(n)))
            body.send_keys(Keys.ENTER)
    finally:
        if frame is not None:
            driver.switch_to.default_content()
