"""
test_google_arrows.py — the script that makes Right the next key in Google's slideshow (web_decks._ARROWS),
run in a real Chrome that shows no window, on pages of its own (a web server of the test on this PC, under the
paths Google's pages have: no network, no Google).

    python legacy/test_google_arrows.py

Measured on Google's page, 2026-12-27 (Chrome 159, the page in Hebrew): Right goes back a slide and Left
forward, in the slideshow page, in the show inside the editor and in the notes window; Page Down / Up are
the same in every language; Google marks a key it acted on as handled. The script turns an arrow into the
Page key and lets the arrow through only when the page did not take the Page key, so a key is never lost.
The page here behaves like that: it notes every key it sees ("*" = made by a script) and takes the Page keys.
"""
from __future__ import annotations

import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

from selenium.webdriver.common.action_chains import ActionChains  # noqa: E402
from selenium.webdriver.common.keys import Keys  # noqa: E402

import web_decks  # noqa: E402
from testkit import run_tests  # noqa: E402

PAGE = """<html dir="%s"><body><input id="box"><p id="text">slide</p>%s<script>
window.seen = []; window.takes = true;
addEventListener('keydown', e => {
  seen.push(e.key + (e.isTrusted ? '' : '*'));
  if (window.takes && (e.key === 'PageDown' || e.key === 'PageUp')) e.preventDefault();
});
</script></body></html>"""
SHOW = "/presentation/d/1abc_D-x/present"          # Google's slideshow page and its notes window
EDITOR = "/presentation/d/1abc_D-x/edit"           # Google's editor: the show runs in a frame of it
FRAME = '<iframe class="punch-present-iframe" src="/show-frame?dir=rtl" style="width:600px;height:300px"></iframe>'
_driver = _server = None


def server() -> str:
    """A web server of the test's own, on this PC only: the script looks at the page's path."""
    global _server
    if _server is None:
        import http.server
        import threading
        import urllib.parse

        class Pages(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                url = urllib.parse.urlparse(self.path)
                q = urllib.parse.parse_qs(url.query)
                body = (PAGE % (q.get("dir", ["rtl"])[0], FRAME if "frame" in q else "")).encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass
        _server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Pages)
        threading.Thread(target=_server.serve_forever, daemon=True).start()
    return "http://127.0.0.1:%d" % _server.server_address[1]


def chrome():
    global _driver
    if _driver is None:
        from selenium import webdriver
        opts = webdriver.ChromeOptions()
        opts.add_argument("--headless=new")
        opts.add_argument("--user-data-dir=" + tempfile.mkdtemp(prefix="sq-arrows-"))
        _driver = webdriver.Chrome(options=opts)
    return _driver


def page(direction="rtl", install=True, path=SHOW, extra=""):
    d = chrome()
    d.get(server() + path + "?dir=" + direction + extra)
    if install:
        assert d.execute_script(web_decks._ARROWS) == "on"
    return d


def press(d, *keys, focus="text"):
    d.execute_script("window.seen = []; document.activeElement.blur(); if (arguments[0] === 'box') document.getElementById('box').focus();", focus)
    chain = ActionChains(d)
    for k in keys:
        chain = chain.send_keys(k)
    chain.perform()
    return d.execute_script("return window.seen")


def in_frame(d, *keys):
    """Keys with the keyboard in the frame the browser stands in (as it is in Google's show)."""
    d.execute_script("const t = document.getElementById('text'); t.tabIndex = 0; t.focus(); window.seen = [];")
    chain = ActionChains(d)
    for k in keys:
        chain = chain.send_keys(k)
    chain.perform()
    return d.execute_script("return window.seen")


def test_right_is_next_and_left_is_previous_in_a_right_to_left_page():
    d = page("rtl")
    assert press(d, Keys.RIGHT) == ["PageDown*"]
    assert press(d, Keys.LEFT) == ["PageUp*"]
    assert press(d, Keys.RIGHT, Keys.RIGHT, Keys.LEFT) == ["PageDown*", "PageDown*", "PageUp*"]


def test_without_the_script_the_page_gets_the_arrows():
    d = page("rtl", install=False)
    assert press(d, Keys.RIGHT, Keys.LEFT) == ["ArrowRight", "ArrowLeft"]


def test_a_left_to_right_page_is_left_alone():
    d = page("ltr")
    assert press(d, Keys.RIGHT, Keys.LEFT) == ["ArrowRight", "ArrowLeft"]


def test_an_arrow_the_page_does_not_take_as_a_page_key_still_arrives():
    d = page("rtl")
    d.execute_script("window.takes = false")              # a Google that no longer acts on a scripted key
    assert press(d, Keys.RIGHT) == ["PageDown*", "ArrowRight"]


def test_other_keys_and_keys_with_a_modifier_are_left_alone():
    d = page("rtl")
    assert press(d, Keys.DOWN, Keys.SPACE, Keys.PAGE_DOWN, "3") == ["ArrowDown", " ", "PageDown", "3"]
    d.execute_script("window.seen = []")
    ActionChains(d).key_down(Keys.SHIFT).send_keys(Keys.RIGHT).key_up(Keys.SHIFT).perform()
    assert d.execute_script("return window.seen") == ["Shift", "ArrowRight"]


def test_an_arrow_in_a_text_box_moves_the_caret():
    d = page("rtl")
    assert press(d, Keys.RIGHT, focus="box") == ["ArrowRight"]


def test_set_twice_it_acts_once():
    d = page("rtl")
    assert d.execute_script(web_decks._ARROWS) == "had"
    assert press(d, Keys.RIGHT) == ["PageDown*"]


def test_googles_editor_keeps_its_arrows_and_the_show_in_its_frame_gets_the_page_keys():
    d = page("rtl", path=EDITOR, extra="&frame=1")
    assert press(d, Keys.RIGHT, Keys.LEFT) == ["ArrowRight", "ArrowLeft"]        # the editor's own page
    d.switch_to.frame(d.find_element("css selector", "iframe.punch-present-iframe"))
    try:
        assert d.execute_script(web_decks._ARROWS) == "on"
        assert in_frame(d, Keys.RIGHT, Keys.LEFT) == ["PageDown*", "PageUp*"]
    finally:
        d.switch_to.default_content()


def test_set_for_later_it_is_in_the_page_a_window_loads_next():
    # Google's notes window is an empty page first; what is set there is gone when its own page loads.
    d = chrome()
    d.get("about:blank")
    ident = d.execute_cdp_cmd("Page.addScriptToEvaluateOnNewDocument", {"source": web_decks._ARROWS_LATER})
    try:
        d.get(server() + SHOW + "?dir=rtl")
        assert press(d, Keys.RIGHT, Keys.LEFT) == ["PageDown*", "PageUp*"]
        d.get(server() + EDITOR + "?dir=rtl&frame=1")                  # every frame of the page as well
        d.switch_to.frame(d.find_element("css selector", "iframe.punch-present-iframe"))
        assert in_frame(d, Keys.RIGHT) == ["PageDown*"]
        d.switch_to.default_content()
    finally:
        d.execute_cdp_cmd("Page.removeScriptToEvaluateOnNewDocument", ident)


def test_it_comes_back_in_a_window_whose_page_is_written_over_in_place():
    # Google's notes window: an empty page that the show then writes its own page into. The window stays the
    # same, its key listeners are wiped (measured: the arrows were reversed there again a second later).
    d = page("rtl", install=False)
    main = d.current_window_handle
    d.execute_script("window.pop = window.open('about:blank', 'notes', 'width=500,height=400');")
    notes = [h for h in d.window_handles if h != main][0]
    try:
        d.switch_to.window(notes)
        assert d.execute_script(web_decks._ARROWS) == "on"          # set while the page is still empty
        d.switch_to.window(main)
        d.execute_script("const w = window.pop; w.document.open(); w.document.write(arguments[0]); w.document.close();",
                         PAGE % ("rtl", ""))
        d.switch_to.window(notes)
        import time
        time.sleep(0.8)
        assert d.execute_script("return location.pathname") == SHOW
        assert press(d, Keys.RIGHT, Keys.LEFT) == ["PageDown*", "PageUp*"]
    finally:
        d.switch_to.window(notes)
        d.close()
        d.switch_to.window(main)


def test_zz_close_the_browser():
    global _driver, _server
    if _driver is not None:
        _driver.quit()
        _driver = None
    if _server is not None:
        _server.shutdown()
        _server = None


if __name__ == "__main__":
    if sys.platform == "darwin":
        print("skip: the page script is the same on every system; it is tried in Chrome on the PC")
        sys.exit(0)
    try:
        code = run_tests(globals(), sys.argv[1:], "GOOGLE-ARROWS")
    finally:
        test_zz_close_the_browser()
    sys.exit(code)
