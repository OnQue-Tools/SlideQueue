#!/usr/bin/env python3
"""
build_mac.py — SlideQueue.app and its .dmg, on the build Mac (Apple Silicon).

    python build_mac.py                 on the Mac, or from the PC:  ./mac_dev.sh build

Output:
    dist/SlideQueue.app                        signed with the self-made identity "OnQue Mac Build"
    dist/SlideQueue-<version>-build<n>-arm64.dmg   the disk image (app + an Applications link) of a build that
                                               is tried; the published build (BUILD = 0 in version.py) is
                                               dist/SlideQueue-<version>-arm64.dmg

`./mac_dev.sh setup` puts the identity on the Mac from the copy kept on the PC (mac/make_signing_identity.sh).
Signing every build with the same certificate, on whichever Mac builds, is what keeps the permissions people
grant SlideQueue (Automation, Accessibility, Full Disk Access, Local Network) across updates: macOS ties them to
the signature's designated requirement, which names this certificate.
"""
import glob
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(HERE, "legacy", "version.py"), encoding="utf-8") as _f:
    _TEXT = _f.read()
    VERSION = re.search(r'__version__\s*=\s*"([^"]+)"', _TEXT).group(1)
    BUILD = re.search(r'^BUILD\s*=\s*(\d+)', _TEXT, re.M).group(1)      # which build of it (version.py says why)


def dmg_name(version: str, build: str) -> str:
    """The disk image's name: with the build number for a build that is tried, the version alone for the
    published build ("0"), as 1.15.0's was."""
    return f"SlideQueue-{version}-arm64.dmg" if build == "0" else f"SlideQueue-{version}-build{build}-arm64.dmg"


def bundle_version(version: str, build: str) -> str:
    """CFBundleVersion as SlideQueue-mac.spec writes it: the build number, or the version for the published build."""
    return version if build == "0" else build


APP = os.path.join(HERE, "dist", "SlideQueue.app")
DMG = os.path.join(HERE, "dist", dmg_name(VERSION, BUILD))
IDENTITY = "OnQue Mac Build"
KEYS = os.path.expanduser("~/onque-build/keys")
KEYCHAIN = os.path.join(KEYS, "onque-build.keychain-db")
BUNDLE_ID = "io.onque.slidequeue"


def run(cmd, **kw):
    print(">", " ".join(cmd), flush=True)
    subprocess.check_call(cmd, **kw)


def out(cmd) -> str:
    return subprocess.run(cmd, capture_output=True, text=True).stdout + subprocess.run(
        cmd, capture_output=True, text=True).stderr


def verify_bundle():
    res = os.path.join(APP, "Contents")
    checks = {
        "executable": os.path.isfile(os.path.join(res, "MacOS", "SlideQueue")),
        "icon (.icns)": bool(glob.glob(os.path.join(res, "Resources", "*.icns"))),
        "customtkinter theme JSON": bool(glob.glob(os.path.join(res, "**", "customtkinter", "assets", "themes",
                                                                "*.json"), recursive=True)),
        "tkdnd": bool(glob.glob(os.path.join(res, "**", "tkdnd*", "**", "*"), recursive=True)),
        "pymupdf": bool(glob.glob(os.path.join(res, "**", "*mupdf*"), recursive=True)),
        "app files/": bool(glob.glob(os.path.join(res, "**", "files", "slidequeue_icon_256.png"), recursive=True)),
    }
    print("\n-- bundle verification --------------------------------")
    for name, ok in checks.items():
        print(f"  {name:26}: {'ok' if ok else 'MISSING'}")
    missing = [n for n, ok in checks.items() if not ok]
    if missing:
        raise SystemExit(f"bundle problems: {missing}")
    plist = out(["/usr/libexec/PlistBuddy", "-c", "Print :CFBundleIdentifier", "-c",
                 "Print :CFBundleShortVersionString", "-c", "Print :CFBundleVersion",
                 os.path.join(res, "Info.plist")]).split()
    expected = [BUNDLE_ID, VERSION, bundle_version(VERSION, BUILD)]
    if plist[:3] != expected:
        raise SystemExit(f"Info.plist says {plist[:3]}, expected {expected}")


def sign():
    if not os.path.isfile(KEYCHAIN):
        raise SystemExit("no signing keychain on this Mac: ./mac_dev.sh setup from the PC "
                         "(or mac/make_signing_identity.sh here, for a Mac that builds on its own)")
    with open(os.path.join(KEYS, "keychain-pass"), encoding="utf-8") as f:
        password = f.read().strip()
    subprocess.check_call(["security", "unlock-keychain", "-p", password, KEYCHAIN])
    run(["codesign", "--force", "--deep", "--sign", IDENTITY, "--keychain", KEYCHAIN, APP])
    run(["codesign", "--verify", "--deep", "--strict", APP])
    dr = out(["codesign", "-d", "-r-", APP])
    print(dr.strip().splitlines()[-1])
    # A self-made certificate signs as its own root: the requirement names it, so it holds from build to build
    if f'identifier "{BUNDLE_ID}"' not in dr or not re.search(r"certificate (root|leaf) = H\"[0-9a-f]{40}\"", dr):
        raise SystemExit("the signature's designated requirement doesn't name the certificate")


def make_dmg():
    stage = tempfile.mkdtemp(prefix="sq-dmg-")
    try:
        run(["ditto", APP, os.path.join(stage, "SlideQueue.app")])
        os.symlink("/Applications", os.path.join(stage, "Applications"))
        if os.path.exists(DMG):
            os.remove(DMG)
        run(["hdiutil", "create", "-volname", "SlideQueue", "-srcfolder", stage, "-ov", "-format", "UDZO", DMG])
    finally:
        shutil.rmtree(stage, ignore_errors=True)


def main():
    if sys.platform != "darwin":
        raise SystemExit("build_mac.py runs on the build Mac")
    run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "SlideQueue-mac.spec"], cwd=HERE)
    verify_bundle()
    sign()
    make_dmg()
    size = os.path.getsize(DMG) / (1024 * 1024)
    print("\n====================================================")
    print(f"  App     : {APP}")
    print(f"  Disk    : {DMG} ({size:.1f} MB)")
    print(f"  Version : {VERSION} ({'the published build' if BUILD == '0' else 'build ' + BUILD})")
    print("====================================================")


if __name__ == "__main__":
    main()
