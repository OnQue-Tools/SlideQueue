"""
test_hardening.py — before the first real-hardware test: cloned PCs, one copy at a time, one version.

    python legacy/test_hardening.py

No window, no PowerPoint, no network: the single-instance test uses its own unique names.
"""
from __future__ import annotations

import ast
import builtins
import os
import re
import sys
import threading
import time
import uuid

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except AttributeError:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, ROOT]


# ── H3: a cloned PC with its own computer name gets its own id ──────────────

def test_machine_id_first_launch():
    from machine_id import resolve
    ids = iter(["new1"])
    assert resolve({}, "STAGE-L", lambda: next(ids)) == ("new1", "STAGE-L", True)


def test_machine_id_same_computer_keeps_it():
    from machine_id import resolve
    assert resolve({"id": "abc", "id_host": "STAGE-L"}, "stage-l") == ("abc", "STAGE-L", False)


def test_machine_id_from_before_this_rule_is_replaced_once():
    """PCs imaged from an older version all carry the master's id with no name recorded: each one
    makes its own id on the first run of this version (then keeps it)."""
    from machine_id import resolve
    ids = iter(["fresh"])
    assert resolve({"id": "abc"}, "STAGE-L", lambda: next(ids)) == ("fresh", "STAGE-L", True)


def test_machine_id_renamed_imaged_pc_gets_a_new_one():
    from machine_id import resolve
    mid, host, changed = resolve({"id": "abc", "id_host": "IMAGE-MASTER"}, "HALL-B-MAIN")
    assert mid != "abc" and host == "HALL-B-MAIN" and changed, (mid, host, changed)


def test_app_uses_the_machine_id_rule():
    import main as app_main
    app = app_main.SlideQueueApp.__new__(app_main.SlideQueueApp)
    app._config = {"machines": {"id": "abc", "id_host": "SOME-OTHER-PC"}}
    saved = []
    app._on_config_changed = lambda changes: (app._config.update(changes), saved.append(changes))
    cfg = app.get_machines_config()
    assert cfg["id"] != "abc" and cfg["id_host"].lower() == app_main.socket.gethostname().lower(), cfg
    assert saved, "the new id is saved"


def test_identity_carries_a_per_run_instance():
    """Two PCs sharing an id (clones) are told apart by a tag made fresh at every start; one PC seen
    through two network cards shows the same tag on both."""
    import main as app_main
    app = app_main.SlideQueueApp.__new__(app_main.SlideQueueApp)
    app._config = {"machines": {"id": "abc", "id_host": app_main.socket.gethostname()}}
    app._on_config_changed = lambda changes: app._config.update(changes)
    a, b = app.identity(), app.identity()
    assert re.fullmatch(r"[0-9a-f]{32}", a.get("instance", "")), a
    assert a["instance"] == b["instance"] == app_main.RUN_INSTANCE


def test_beacon_carries_the_instance():
    import json
    from fleet import Fleet
    f = Fleet(identity=lambda: {"id": "x", "name": "PC", "instance": "run1"}, own_port=lambda: 8760,
              own_auth=lambda: False, token_for_others=lambda: "", local_send=lambda p, b: {})
    assert json.loads(f._beacon())["inst"] == "run1"
    f2 = Fleet(identity=lambda: {"id": "x", "name": "PC", "instance": "run1"}, own_port=lambda: None,
               own_auth=lambda: False, token_for_others=lambda: "", local_send=lambda p, b: {})
    assert json.loads(f2._beacon())["inst"] == "run1"


def test_new_machine_id_from_the_app():
    """Settings' "New machine ID" and the manager's "Give this PC a new ID" both end here."""
    import main as app_main
    app = app_main.SlideQueueApp.__new__(app_main.SlideQueueApp)
    app._config = {"machines": {"id": "cloned", "id_host": app_main.socket.gethostname()}}
    saved, published = [], []
    app._on_config_changed = lambda changes: (app._config.update(changes), saved.append(changes))
    app.core = type("C", (), {"publish_state": lambda self: published.append(1)})()
    res = app.new_machine_id()
    assert res["ok"] is True and res["id"] != "cloned" and re.fullmatch(r"[0-9a-f]{32}", res["id"]), res
    assert app.identity()["id"] == res["id"]
    assert saved and published, (saved, published)


def test_new_machine_id_over_the_network_needs_the_token():
    import http.client
    import json
    from remote_server import RemoteServer
    from sq_core import CommandCore
    from playlist import Playlist
    calls = []

    def schedule(fn):
        threading.Thread(target=fn, daemon=True).start()
    core = CommandCore(Playlist(), schedule, open_item=lambda it: None, close_current=lambda: None,
                       slide=lambda a, n: None)
    srv = RemoteServer(core, port=0, token="TOK", new_machine_id=lambda: calls.append(1) or {"ok": True, "id": "fresh"})
    srv.start()
    try:
        def post(token):
            c = http.client.HTTPConnection("127.0.0.1", srv.bound_port, timeout=5)
            c.request("POST", "/machine/new-id", body=b"{}", headers={"Content-Type": "application/json", **({"X-SlideQueue-Token": token} if token else {})})
            r = c.getresponse()
            out = (r.status, json.loads(r.read() or b"{}"))
            c.close()
            return out
        assert post("")[0] == 401 and calls == []
        assert post("TOK") == (200, {"ok": True, "id": "fresh"}) and calls == [1]
    finally:
        srv.stop()


# ── H4: one copy of SlideQueue at a time ─────────────────────────────────────

def test_the_web_remote_opened_on_this_computer_is_never_the_listening_address():
    """Open to the network, the web remote listens on 0.0.0.0, "every address of this computer". That is where
    it listens, not a place a browser can go: "Open" on a machine's row, the tray's "Open web remote" and the
    status line all gave http://0.0.0.0:8760/ and the browser showed an error page (the owner, 2026-12-27)."""
    from remote_server import RemoteServer
    assert RemoteServer(None, host="0.0.0.0", port=8760).url == "http://localhost:8760/"
    assert RemoteServer(None, host="127.0.0.1", port=8761).url == "http://localhost:8761/"
    assert RemoteServer(None, host="192.168.1.20", port=8760).url == "http://192.168.1.20:8760/"


def test_single_instance_second_copy_is_refused_and_shows_the_first():
    import single_instance as si
    name = f"OnQue.SlideQueue.test.{uuid.uuid4().hex}"
    first = si.acquire(name)
    assert first is not None
    shown = threading.Event()
    first.listen(shown.set)
    try:
        assert si.acquire(name) is None, "a second copy got the lock"
        assert si.request_show(name) is True
        assert shown.wait(3.0), "the first copy was not asked to show its window"
    finally:
        first.close()
    again = si.acquire(name)
    assert again is not None, "the lock was not released"
    again.close()
    if si._MAC:                 # the Mac's lock is a file in the settings folder: the test's own is taken away
        os.remove(si._mac_names(name)[0])


def test_single_instance_elevated_first_copy_still_counts_as_running():
    """A first copy started as administrator: the second copy's mutex call is refused (access
    denied). That still means "already running", never a second copy."""
    import single_instance as si
    if not si._WIN:
        return
    real_k32, real_err = si._k32, si._last_error

    class FakeK32:
        def CreateMutexW(self, *a):
            return 0
    try:
        si._k32, si._last_error = FakeK32(), lambda: si.ERROR_ACCESS_DENIED
        assert si.acquire("OnQue.test.denied") is None
    finally:
        si._k32, si._last_error = real_k32, real_err


def test_request_show_lets_the_first_copy_come_to_the_front():
    import single_instance as si
    if not si._WIN:
        return
    calls = []

    class FakeK32:
        def OpenEventW(self, *a):
            calls.append("open"); return 7
        def SetEvent(self, h):
            calls.append("set"); return 1
        def CloseHandle(self, h):
            calls.append("close"); return 1
    fake_user32 = type("U", (), {"AllowSetForegroundWindow": lambda self, pid: calls.append(("allow", pid)) or 1})()
    real = (si._k32, si._user32)
    try:
        si._k32, si._user32 = FakeK32(), fake_user32
        assert si.request_show("OnQue.test.focus") is True
    finally:
        si._k32, si._user32 = real
    assert calls == ["open", ("allow", si.ASFW_ANY), "set", "close"], calls


def test_main_starts_only_one_copy():
    import main as app_main
    calls = []
    orig = (app_main.single_instance.acquire, app_main.single_instance.request_show, app_main.SlideQueueApp)
    try:
        app_main.single_instance.acquire = lambda name: None
        app_main.single_instance.request_show = lambda name: calls.append(("show", name)) or True
        app_main.SlideQueueApp = lambda: calls.append(("app",))
        app_main.main()
    finally:
        app_main.single_instance.acquire, app_main.single_instance.request_show, app_main.SlideQueueApp = orig
    assert calls == [("show", "OnQue.SlideQueue")], calls


# ── H5: one version for the app and the installer ────────────────────────────

def test_version_single_source():
    from version import __version__
    import build_installer
    assert build_installer.VERSION == __version__, (build_installer.VERSION, __version__)
    iss = open(os.path.join(ROOT, "installer.iss"), encoding="utf-8").read()
    m = re.search(r'#define AppVersion "([^"]+)"', iss)
    assert m and m.group(1) == __version__, (m and m.group(1), __version__)


def test_a_test_build_is_told_apart_by_its_build_number_not_by_the_version():
    """The owner, 2026-12-26: work in progress does not use up version numbers; what is published gets the
    number after the last published one. So the version stays, and each build that is handed over to be tried
    has its own build number: in the exe, in Setup's file name and file version, in the Mac bundle and .dmg."""
    import version
    import build_installer
    assert re.fullmatch(r"\d+\.\d+\.\d+", version.__version__), version.__version__
    assert isinstance(version.BUILD, int) and version.BUILD >= 0, version.BUILD      # 0: the published build
    assert build_installer.BUILD == version.BUILD
    v, b = version.__version__, version.BUILD
    info = build_installer.version_info_text()
    parts = ", ".join(v.split("."))
    assert f"filevers=({parts}, {b})" in info and f"prodvers=({parts}, {b})" in info, info[:200]
    # the text people read in the file's properties says "build", so 1.16.0.5 is not taken for a version 1.16.5
    # (the published build, BUILD = 0, shows the version alone: test_what_is_published_shows_the_version_alone)
    if b:
        assert f"u'FileVersion', u'{v}.{b}'" in info and f"u'ProductVersion', u'{v} build {b}'" in info
        assert build_installer.setup_name() == f"SlideQueue_Setup_{v}_build{b}.exe", build_installer.setup_name()
    else:
        assert f"u'FileVersion', u'{v}'" in info and f"u'ProductVersion', u'{v}'" in info
        assert build_installer.setup_name() == f"SlideQueue_Setup_{v}.exe", build_installer.setup_name()
    assert f"/DAppBuild={b}" in build_installer.iscc_defines(False, None)
    iss = open(os.path.join(ROOT, "installer.iss"), encoding="utf-8").read()
    assert "\nAppVersion={#AppVersion}\n" in iss                 # Windows' list of programs: the version alone
    assert "\nVersionInfoVersion={#AppVersion}.{#AppBuild}\n" in iss
    assert '#define SetupName "SlideQueue_Setup_" + AppVersion + "_build" + AppBuild\n' in iss
    assert "\nOutputBaseFilename={#SetupName}\n" in iss


def test_the_mac_build_carries_the_same_build_number():
    import version
    v, b = version.__version__, version.BUILD
    spec = open(os.path.join(ROOT, "SlideQueue-mac.spec"), encoding="utf-8").read()
    assert '"CFBundleShortVersionString": VERSION,' in spec and '"CFBundleVersion": BUNDLE_VERSION,' in spec
    scope = {}
    exec(re.search(r"^with open\(\"legacy/version.py\".*?(?=^\S)", spec, re.S | re.M).group(0),
         {"open": lambda p, **kw: open(os.path.join(ROOT, p), **kw), "re": re}, scope)
    # the published build (BUILD = 0): the bundle's second number is the version, no build in the file's name
    assert scope["VERSION"] == v and scope["BUILD"] == str(b), scope
    assert scope["BUNDLE_VERSION"] == (str(b) if b else v), scope
    import importlib.util
    mod = importlib.util.spec_from_file_location("build_mac_for_test", os.path.join(ROOT, "build_mac.py"))
    build_mac = importlib.util.module_from_spec(mod)
    mod.loader.exec_module(build_mac)
    named = f"SlideQueue-{v}-build{b}-arm64.dmg" if b else f"SlideQueue-{v}-arm64.dmg"
    assert os.path.basename(build_mac.DMG) == named, build_mac.DMG
    sh = open(os.path.join(ROOT, "mac_dev.sh"), encoding="utf-8").read()
    assert "dmg=SlideQueue-$version-build$build-arm64.dmg" in sh


def test_what_is_published_shows_the_version_alone():
    """What is published carries the version alone, never a build number. BUILD = 0 is the published
    build: its files are named and numbered as 1.15.0's were, and no build number shows anywhere."""
    import io
    import version
    import build_installer
    v = version.__version__
    parts = ", ".join(v.split("."))
    assert build_installer.setup_name(0) == f"SlideQueue_Setup_{v}.exe", build_installer.setup_name(0)
    assert build_installer.setup_name(8) == f"SlideQueue_Setup_{v}_build8.exe", build_installer.setup_name(8)
    info = build_installer.version_info_text(0)
    assert f"filevers=({parts}, 0)" in info and f"prodvers=({parts}, 0)" in info, info[:200]
    assert f"u'FileVersion', u'{v}'" in info and f"u'ProductVersion', u'{v}'" in info, info
    assert " build " not in info and "_build" not in info.split("\n", 1)[1], info
    iss = open(os.path.join(ROOT, "installer.iss"), encoding="utf-8").read()
    assert '#if AppBuild == "0"\n  #define SetupName "SlideQueue_Setup_" + AppVersion\n#else\n' in iss
    # the Mac: the bundle's second number is the version itself, the disk image has no build in its name
    spec = open(os.path.join(ROOT, "SlideQueue-mac.spec"), encoding="utf-8").read()
    published = f'__version__ = "{v}"\nBUILD = 0\n'
    scope = {}
    exec(re.search(r"^with open\(\"legacy/version.py\".*?(?=^\S)", spec, re.S | re.M).group(0),
         {"open": lambda p, **kw: io.StringIO(published), "re": re}, scope)
    assert scope["BUNDLE_VERSION"] == v, scope
    import importlib.util
    mod = importlib.util.spec_from_file_location("build_mac_for_test", os.path.join(ROOT, "build_mac.py"))
    build_mac = importlib.util.module_from_spec(mod)
    mod.loader.exec_module(build_mac)
    assert build_mac.dmg_name(v, "0") == f"SlideQueue-{v}-arm64.dmg", build_mac.dmg_name(v, "0")
    assert build_mac.dmg_name(v, "8") == f"SlideQueue-{v}-build8-arm64.dmg", build_mac.dmg_name(v, "8")
    assert build_mac.bundle_version(v, "0") == v and build_mac.bundle_version(v, "8") == "8"
    sh = open(os.path.join(ROOT, "mac_dev.sh"), encoding="utf-8").read()
    assert '[ "$build" = 0 ] && dmg=SlideQueue-$version-arm64.dmg' in sh
    # About, in SlideQueue itself
    import ui
    assert ui.version_line(v, 0) == f"Version {v}", ui.version_line(v, 0)
    assert ui.version_line(v, 8) == f"Version {v}, build 8", ui.version_line(v, 8)


# ── every name used in the files changed for Room Control is defined ─────────

def _undefined_names(path: str) -> list:
    """Names read in a module that are never bound anywhere in it (imports, defs, assignments,
    arguments, loops, with/except targets, comprehensions) and are not builtins. Coarse on purpose:
    it ignores scopes, so it only catches a name defined nowhere, like a missing import."""
    tree = ast.parse(open(path, encoding="utf-8").read(), path)
    bound = set(dir(builtins)) | {"__file__", "__name__", "__doc__"}
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            for a in node.names:
                bound.add((a.asname or a.name).split(".")[0])
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            bound.add(node.name)
        elif isinstance(node, ast.arg):
            bound.add(node.arg)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            bound.add(node.id)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            bound.add(node.name)
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            bound.update(node.names)
        elif isinstance(node, ast.MatchAs) and node.name:
            bound.add(node.name)
    return sorted({f"{n.id} (line {n.lineno})" for n in ast.walk(tree)
                   if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and n.id not in bound})


def test_no_undefined_names_in_changed_files():
    files = ["main.py", "ui.py", "sq_core.py", "remote_server.py", "fleet.py", "room_control.py",
             "serve_headless.py", "machine_id.py", "single_instance.py", "version.py"]
    problems = {f: _undefined_names(os.path.join(HERE, f)) for f in files}
    problems = {f: p for f, p in problems.items() if p}
    assert not problems, problems


# ======================================================================

def main(argv) -> int:
    tests = [(n, f) for n, f in globals().items() if n.startswith("test_") and callable(f)]
    if argv:
        tests = [(n, f) for n, f in tests if n in argv]
    passed = failed = 0
    for name, fn in tests:
        t0 = time.time()
        try:
            fn()
        except Exception as exc:                                   # noqa: BLE001
            failed += 1
            print(f"FAIL {name}: {type(exc).__name__}: {exc}", flush=True)
        else:
            passed += 1
            print(f"ok   {name}  ({time.time() - t0:.1f} s)", flush=True)
    print(f"\nHARDENING {'PASS' if not failed else 'FAIL'}: {passed}/{passed + failed}", flush=True)
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
