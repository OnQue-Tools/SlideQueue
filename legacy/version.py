"""
version.py — SlideQueue's version as the running app reports it (/status "version", the discovery
beacon's "v"). The one version source: build_installer.py reads it for the exe and the installer.
"""
__version__ = "1.16.0"
# The owner, 2026-12-26: work in progress does not use up version numbers. __version__ is the number after the
# last PUBLISHED release (1.15.0), and it stays until that is published, however many builds are tried first.
# BUILD tells those builds apart: one more with every build that is handed over to be tried. It is shown on
# the About page and in /status, and it is the fourth number of the exe, the bundle's CFBundleVersion and part
# of the installer's file name. It never goes back to 1.
# What is published carries the version alone, never a build number. So BUILD = 0 is the build that is
# published, and only that one: About says
# "Version 1.16.0", the files are SlideQueue_Setup_1.16.0.exe and SlideQueue-1.16.0-arm64.dmg, the exe is
# 1.16.0.0 and the bundle's CFBundleVersion is the version, all as 1.15.0 had them. Set it to 0 for the build
# that goes out, and after publishing raise __version__ and start the builds of the next one at 1.
BUILD = 0

# Who makes it (the About page; build_installer.py reads the same names for the installer and the exe).
PUBLISHER = "OnQue"
WEBSITE = "https://onque.io"
# 1.16.0, the About page. Each is opened in the browser when the operator clicks it, and never otherwise:
# SlideQueue itself fetches none of them. The wording beside SUPPORT_URL is the website's support card.
SUPPORT_URL = "https://ko-fi.com/emmanuelferron"
ISSUES_URL = "https://github.com/OnQue-Tools/SlideQueue/issues"
SUPPORT_EMAIL = "support@onque.io"
COPYRIGHT_YEAR = "2026"
