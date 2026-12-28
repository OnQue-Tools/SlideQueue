"""
test_ndi_runtime.py — SlideQueue does not carry the NDI runtime; it uses the one installed on the PC (1.14.2).

    python legacy/test_ndi_runtime.py

SlideQueue is published under the GNU AGPL 3. NDI's runtime (Processing.NDI.Lib.x64.dll) is closed source,
so from 1.14.2 the installer no longer includes it. NDI output uses the NDI 6 runtime that NDI Tools or
NDI's own runtime installer put on the PC, and says so plainly when there is none.

  T1  The installed runtime is found through NDI_RUNTIME_DIR_V6: in the environment, else in the registry
      value Windows keeps for it (so a runtime installed while SlideQueue runs is found without a restart),
      else in NDI's usual folders. A folder without the runtime file is not a runtime.
  T2  Its folder is put on the DLL search path before the NDI library is loaded.
  T3  No runtime and the library does not load: the reason given is "not installed", not a loader error.
      With a runtime, a load error is reported as it is. A library that loads anyway (running from source,
      where the Python package has its own copy) is available.
  T4  The answer is remembered: "available" for good, "not available" for a few seconds only.
  T5  The build leaves every Processing.NDI.Lib*.dll out of the bundle and its check fails if one is in.
  T6  The NDI page of Settings says where the runtime comes from, and both lines have a Hebrew translation.

No test here loads the real NDI library, reads the real registry or starts a build.
"""
from __future__ import annotations

import os
import sys
import time

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except AttributeError:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, ROOT)

import ndi_output as N                          # noqa: E402

DLL = "Processing.NDI.Lib.x64.dll"
TOOLS = r"C:\Program Files\NDI\NDI 6 Tools\Runtime"
REDIST = r"C:\Program Files\NDI\NDI 6 Runtime\v6"


def _isfile(*folders):
    have = {os.path.join(f, DLL).lower() for f in folders}
    return lambda p: p.lower() in have


def source(name: str) -> str:
    with open(os.path.join(ROOT, name), encoding="utf-8") as fh:
        return fh.read()


# ── T1 ───────────────────────────────────────────────────────────────────────────────────────────────

def test_runtime_is_found_from_the_environment():
    got = N.runtime_dir(env={"NDI_RUNTIME_DIR_V6": TOOLS}, registry=lambda: None, isfile=_isfile(TOOLS))
    assert got == TOOLS, got


def test_a_folder_without_the_runtime_file_is_not_a_runtime():
    got = N.runtime_dir(env={"NDI_RUNTIME_DIR_V6": r"D:\gone"}, registry=lambda: None, isfile=_isfile())
    assert got is None, got


def test_runtime_installed_after_slidequeue_started_is_found_in_the_registry():
    got = N.runtime_dir(env={}, registry=lambda: REDIST, isfile=_isfile(REDIST))
    assert got == REDIST, got


def test_runtime_is_found_in_ndis_usual_folders_as_a_last_resort():
    if os.name != "nt":                         # the folders are joined the way Windows writes a path
        print("   NOT RUN: Windows paths (a Mac's runtime is looked for by ndi_mac.py, see test_ndi_mac.py)")
        return
    got = N.runtime_dir(env={"ProgramFiles": r"C:\Program Files"}, registry=lambda: None, isfile=_isfile(REDIST))
    assert got == REDIST, got


def test_quotes_and_spaces_around_the_folder_are_dropped():
    got = N.runtime_dir(env={"NDI_RUNTIME_DIR_V6": f'  "{TOOLS}"  '}, registry=lambda: None, isfile=_isfile(TOOLS))
    assert got == TOOLS, got


def test_a_registry_that_cannot_be_read_is_no_runtime_not_an_error():
    def broken():
        raise OSError("access denied")
    assert N.runtime_dir(env={}, registry=broken, isfile=_isfile()) is None


# ── T2, T3 ───────────────────────────────────────────────────────────────────────────────────────────

def test_the_runtime_folder_is_on_the_dll_path_before_the_library_loads():
    order = []
    ok, err = N.probe(runtime=TOOLS, add_dir=lambda d: order.append(("dir", d)), load=lambda: order.append(("load",)))
    assert (ok, err) == (True, ""), (ok, err)
    assert order == [("dir", TOOLS), ("load",)], order


def test_no_runtime_and_no_library_says_not_installed():
    def load():
        raise ImportError("DLL load failed while importing ndi_send: The specified module could not be found.")
    added = []
    ok, err = N.probe(runtime=None, add_dir=added.append, load=load)
    assert ok is False and err == N.NO_RUNTIME, (ok, err)
    assert added == [], added


def test_with_a_runtime_a_load_error_is_reported_as_it_is():
    def load():
        raise ImportError("The specified procedure could not be found.")
    ok, err = N.probe(runtime=TOOLS, add_dir=lambda d: None, load=load)
    assert ok is False and "procedure could not be found" in err and err != N.NO_RUNTIME, (ok, err)


def test_a_library_that_loads_without_an_installed_runtime_is_available():
    ok, err = N.probe(runtime=None, add_dir=lambda d: None, load=lambda: None)
    assert (ok, err) == (True, ""), (ok, err)


def test_a_folder_that_cannot_be_added_does_not_stop_the_check():
    def add(_d):
        raise OSError("not a directory")
    ok, err = N.probe(runtime=TOOLS, add_dir=add, load=lambda: None)
    assert (ok, err) == (True, ""), (ok, err)


# ── T4 ───────────────────────────────────────────────────────────────────────────────────────────────

def test_the_answer_is_remembered_yes_for_good_no_for_a_few_seconds():
    calls = []
    now = [100.0]

    def check_no():
        calls.append("no")
        return (False, N.NO_RUNTIME)

    def check_yes():
        calls.append("yes")
        return (True, "")

    N.forget_availability()
    try:
        assert N.available(check=check_no, clock=lambda: now[0]) == (False, N.NO_RUNTIME)
        assert N.available(check=check_no, clock=lambda: now[0]) == (False, N.NO_RUNTIME)
        assert calls == ["no"], calls                         # asked again within the hold: not checked again
        now[0] += N.RECHECK_S + 0.1
        assert N.available(check=check_yes, clock=lambda: now[0]) == (True, "")
        now[0] += 3600
        assert N.available(check=check_no, clock=lambda: now[0]) == (True, "")
        assert calls == ["no", "yes"], calls                  # once available, never checked again
    finally:
        N.forget_availability()


# ── T5 ───────────────────────────────────────────────────────────────────────────────────────────────

def test_the_build_leaves_the_ndi_runtime_out():
    import build_installer as b
    keep = [("cyndilib/wrapper/ndi_send.cp314-win_amd64.pyd", r"C:\v\cyndilib\wrapper\ndi_send.pyd", "EXTENSION"),
            ("cyndilib/wrapper/bin/__init__.py", r"C:\v\cyndilib\wrapper\bin\__init__.py", "DATA"),
            ("numpy/core/thing.dll", r"C:\v\numpy\thing.dll", "BINARY")]
    drop = [("cyndilib/wrapper/bin/Processing.NDI.Lib.x64.dll", r"C:\v\bin\Processing.NDI.Lib.x64.dll", "BINARY"),
            ("Processing.NDI.Lib.x64.dll", r"C:\v\bin\Processing.NDI.Lib.x64.dll", "BINARY"),
            ("cyndilib\\wrapper\\bin\\Processing.NDI.Lib.UWP.x64.dll", r"C:\v\bin\x.dll", "BINARY"),
            ("cyndilib/wrapper/bin/processing.ndi.lib.directshow.x64.DLL", r"C:\v\bin\y.dll", "BINARY"),
            # the SDK's link stubs: not needed to run, and NDI's own binaries all the same
            ("cyndilib/wrapper/lib/Processing.NDI.Lib.x64.lib", r"C:\v\lib\Processing.NDI.Lib.x64.lib", "DATA")]
    assert b.without_ndi_runtime(keep + drop) == keep
    # collect_all() gives (source, destination folder) pairs: the file name is in the source there
    pairs = [(r"C:\v\cyndilib\wrapper\bin\Processing.NDI.Lib.x64.dll", "cyndilib/wrapper/bin"),
             (r"C:\v\cyndilib\wrapper\common.pyd", "cyndilib/wrapper")]
    assert b.without_ndi_runtime(pairs) == pairs[1:]
    spec = source("SlideQueue.spec")
    assert spec.count("without_ndi_runtime(") >= 3, "the spec must filter what it collects and what Analysis finds"
    assert "no NDI runtime (AGPL)" in source("build_installer.py")


def test_the_bundle_check_fails_when_an_ndi_runtime_is_in():
    import build_installer as b
    assert b.ndi_runtime_in([r"C:\d\_internal\cyndilib\wrapper\bin\Processing.NDI.Lib.x64.dll", r"C:\d\a.dll"]) \
        == [r"C:\d\_internal\cyndilib\wrapper\bin\Processing.NDI.Lib.x64.dll"]
    assert b.ndi_runtime_in([r"C:\d\_internal\cyndilib\wrapper\bin\Processing.NDI.Lib.Licenses.txt"]) == []
    assert b.ndi_runtime_in([r"C:\d\_internal\cyndilib\wrapper\lib\Processing.NDI.Lib.UWP.x64.lib"]) != []
    assert b.ndi_runtime_in([r"C:\d\_internal\cyndilib\wrapper\include\Processing.NDI.Lib.h"]) == []


# ── T6 ───────────────────────────────────────────────────────────────────────────────────────────────

def test_the_settings_page_says_where_the_runtime_comes_from():
    import i18n
    ui = source(os.path.join("legacy", "ui.py"))
    assert N.NO_RUNTIME_LINE in i18n.HE and N.RUNTIME_NOTE in i18n.HE, "no Hebrew for the NDI runtime lines"
    assert "NDI Tools" in N.NO_RUNTIME_LINE and "{url}" in N.NO_RUNTIME_LINE
    assert "does not include NDI" in N.RUNTIME_NOTE
    assert N.RUNTIME_URL == "http://ndi.link/NDIRedistV6"          # NDI's own link, from its SDK header
    # 1.16.0: the page takes the three from runtime_texts(), which gives a PC's on a PC and a Mac's on a Mac
    assert "ndi_output.runtime_texts()" in ui
    was, N.MAC = N.MAC, False
    try:
        assert N.runtime_texts() == {"missing": N.NO_RUNTIME_LINE, "note": N.RUNTIME_NOTE, "url": N.RUNTIME_URL}
    finally:
        N.MAC = was


def test_the_error_of_a_start_without_a_runtime_reads_as_a_sentence():
    was, N.MAC = N.MAC, False                   # a PC's sentence; a Mac's is in test_ndi_mac.py
    try:
        assert N.unavailable_text(N.NO_RUNTIME) == N.NO_RUNTIME_LINE.format(url=N.RUNTIME_URL)
        assert N.unavailable_text("ImportError: x") == "NDI unavailable: ImportError: x"
    finally:
        N.MAC = was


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
    print(f"\nNDI-RUNTIME {'PASS' if not failed else 'FAIL'}: {passed}/{passed + failed}", flush=True)
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
