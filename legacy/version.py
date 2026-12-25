"""
version.py — SlideQueue's version as the running app reports it (/status "version", the discovery
beacon's "v"). The one version source: build_installer.py reads it for the exe and the installer.
"""
__version__ = "1.15.0"

# Who makes it (the About page; build_installer.py reads the same names for the installer and the exe).
PUBLISHER = "OnQue"
WEBSITE = "https://onque.io"
COPYRIGHT_YEAR = "2026"
