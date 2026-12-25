"""
test_installer_upgrade.py — installing over an older SlideQueue (1.10.1).

    python legacy/test_installer_upgrade.py

Before 1.10.1 the setup copied the new program files over the old ones and removed nothing: a PC that had
been through several versions kept hundreds of files of libraries no longer shipped. And it installed
while SlideQueue was still running in the tray.

  A. The shipped script (installer.iss):
     1. names the running app's own lock, so Setup will not install (or uninstall) while SlideQueue runs;
     2. removes the old program files ({app}\\_internal) before it copies the new ones;
     3. removes nothing else: no settings folder, nothing outside the program folder.
  B. A probe setup, compiled from that same script with only its identity, its payload and its lock's name
     changed (it writes into a temp folder and nowhere else: no registry, no shortcuts, no firewall):
     4. over an "old install", the files the new version no longer ships are gone, the new ones are there,
        and a file kept next to the program is still there;
     5. while the app's lock is held, Setup refuses: it ends with an error and the old install is untouched.

Part B needs Inno Setup 6 (the build machine has it); without it part B is skipped and says so.
"""
from __future__ import annotations

import ctypes
import os
import re
import shutil
import subprocess
import sys
import tempfile

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except AttributeError:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import single_instance  # noqa: E402

FAILS: list = []
ISCC = [p for p in (r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe", r"C:\Program Files\Inno Setup 6\ISCC.exe")
        if os.path.exists(p)]
PROBE_ID = "{{7E0B8C55-51D2-4B8A-9C0E-6C1A5D3F9B21}"


def check(cond: bool, msg: str) -> None:
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


def sections(iss: str) -> dict:
    out, name = {}, ""
    for line in iss.splitlines():
        m = re.match(r"\s*\[(\w+)\]\s*$", line)
        if m:
            name = m.group(1)
            out.setdefault(name, [])
        elif name and line.strip() and not line.lstrip().startswith(";"):
            out[name].append(line.strip())
    return out


def setup_value(sec: dict, key: str):
    for line in sec.get("Setup", []):
        k, _, v = line.partition("=")
        if k.strip().lower() == key.lower():
            return v.strip()
    return None


def app_lock() -> str:
    src = open(os.path.join(HERE, "main.py"), encoding="utf-8").read()
    name = re.search(r'^INSTANCE_NAME\s*=\s*"([^"]+)"', src, re.M).group(1)
    return single_instance._names(name)[0]


def probe_script(iss: str, payload: str, out_dir: str, lock: str) -> str:
    """The shipped script with another identity, a tiny payload and another lock name. What is under test
    ([InstallDelete], AppMutex, the [Files] flags) stays as shipped."""
    keep, skip = [], False
    for line in iss.splitlines():
        m = re.match(r"\s*\[(\w+)\]\s*$", line)
        if m:
            skip = m.group(1) in ("Icons", "Run", "UninstallRun", "Tasks")
        if skip:
            continue
        k = line.partition("=")[0].strip().lower()
        if k == "appid":
            line = "AppId=" + PROBE_ID
        elif k == "appname":
            line = "AppName=SlideQueue upgrade probe"
        elif k == "outputdir":
            line = "OutputDir=" + out_dir
        elif k == "outputbasefilename":
            line = "OutputBaseFilename=probe"
        elif k in ("setupiconfile", "uninstalldisplayicon", "compression", "solidcompression"):
            continue
        elif k == "appmutex":
            line = "AppMutex=" + lock
        elif line.strip().lower().startswith("source:"):
            line = re.sub(r'Source:\s*"[^"]*"', lambda _m: f'Source: "{payload}\\*"', line)
        keep.append(line)
        if line.strip() == "[Setup]":
            keep += ["PrivilegesRequired=lowest", "Uninstallable=no", "CreateUninstallRegKey=no",
                     "DisableProgramGroupPage=yes", "Compression=none"]
    return "\n".join(keep) + "\n"


def write(path: str, data: bytes) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def old_install(target: str) -> None:
    shutil.rmtree(target, ignore_errors=True)
    write(os.path.join(target, "SlideQueue.exe"), b"old exe")
    write(os.path.join(target, "_internal", "base_library.zip"), b"old library")
    write(os.path.join(target, "_internal", "selenium", "devtools", "v85", "stale.py"), b"no longer shipped")
    write(os.path.join(target, "_internal", "customtkinter-5.2.2.dist-info", "METADATA"), b"old version's")
    write(os.path.join(target, "kept by the operator.txt"), b"mine")


def tree(root: str) -> dict:
    out = {}
    for base, _dirs, files in os.walk(root):
        for name in files:
            p = os.path.join(base, name)
            out[os.path.relpath(p, root).replace("\\", "/")] = open(p, "rb").read()
    return out


def run_setup(exe: str, target: str, log: str) -> int:
    return subprocess.call([exe, "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-",
                            f"/DIR={target}", f"/LOG={log}"], timeout=180)


def main() -> int:
    iss = open(os.path.join(ROOT, "installer.iss"), encoding="utf-8").read()
    sec = sections(iss)

    # A
    lock = app_lock()
    check(setup_value(sec, "AppMutex") == lock,
          f"the script names the running app's lock ({setup_value(sec, 'AppMutex')!r}, the app holds {lock!r})")
    deletes = sec.get("InstallDelete", [])
    check(any(re.search(r'Type:\s*filesandordirs;\s*Name:\s*"\{app\}\\_internal"', d) for d in deletes),
          f"the old program files ({{app}}\\_internal) are removed before the new ones are copied ({deletes})")
    check(all(re.search(r'Name:\s*"\{app\}\\_internal', d) for d in deletes) and "userappdata" not in iss.lower()
          and "localappdata" not in iss.lower(),
          "nothing else is removed: no settings folder, nothing outside the program's own files")

    # B
    if not ISCC:
        print("SKIP part B: Inno Setup 6 is not on this PC")
        print("\nall passed" if not FAILS else f"\n{len(FAILS)} FAILED")
        return 1 if FAILS else 0
    work = tempfile.mkdtemp(prefix="sq-setup-probe-")
    try:
        payload = os.path.join(work, "payload")
        write(os.path.join(payload, "SlideQueue.exe"), b"new exe")
        write(os.path.join(payload, "_internal", "base_library.zip"), b"new library")
        write(os.path.join(payload, "_internal", "customtkinter-6.0.0.dist-info", "METADATA"), b"new version's")
        probe_lock = f"Local\\OnQue.SlideQueue.probe-{os.getpid()}.lock"
        script = os.path.join(work, "probe.iss")
        with open(script, "w", encoding="utf-8") as f:
            f.write(probe_script(iss, payload, os.path.join(work, "out"), probe_lock))
        built = subprocess.run([ISCC[0], "/Q", script], capture_output=True, text=True, timeout=300)
        exe = os.path.join(work, "out", "probe.exe")
        check(built.returncode == 0 and os.path.exists(exe),
              f"the script compiles ({(built.stdout + built.stderr).strip()[-300:]})")
        if not os.path.exists(exe):
            raise SystemExit(1)
        target = os.path.join(work, "Program Files", "SlideQueue")

        # 4
        old_install(target)
        rc = run_setup(exe, target, os.path.join(work, "install.log"))
        now = tree(target)
        check(rc == 0, f"Setup installs over the old version (exit {rc})")
        stale = sorted(k for k in now if "selenium" in k or "5.2.2" in k)
        check(not stale, f"the files the new version does not ship are gone ({stale})")
        check(now.get("SlideQueue.exe") == b"new exe" and now.get("_internal/base_library.zip") == b"new library"
              and now.get("_internal/customtkinter-6.0.0.dist-info/METADATA") == b"new version's",
              "the new program files are there")
        check(now.get("kept by the operator.txt") == b"mine", "a file kept next to the program is still there")

        # 5
        old_install(target)
        before = tree(target)
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
        k32.CreateMutexW.restype = ctypes.c_void_p
        held = k32.CreateMutexW(None, False, probe_lock)
        try:
            rc = run_setup(exe, target, os.path.join(work, "refused.log"))
        finally:
            k32.CloseHandle(ctypes.c_void_p(held))
        check(rc != 0, f"while the app's lock is held Setup refuses (exit {rc})")
        check(tree(target) == before, "and the old install is untouched")
        log = ""
        try:
            log = open(os.path.join(work, "refused.log"), encoding="utf-8", errors="replace").read()
        except OSError:
            pass
        check("running" in log.lower(), "Setup's log says the app is running")
    finally:
        shutil.rmtree(work, ignore_errors=True)

    print("\nall passed" if not FAILS else f"\n{len(FAILS)} FAILED")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
