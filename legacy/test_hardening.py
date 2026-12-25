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
