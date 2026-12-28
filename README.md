# SlideQueue

Presentation playlist and switcher for live shows, for Windows and Mac. Queue PowerPoint, PDF, and Google Slides: one live at a time, on the output you choose.

Free and open source, no account required. Part of the [OnQue](https://onque.io) free tools.

## Download

Current version: **1.16.0**

- **Windows:** [slidequeue-setup-win-1.16.0.exe](https://github.com/OnQue-Tools/SlideQueue/releases/download/v1.16.0/slidequeue-setup-win-1.16.0.exe)
- **macOS** (Apple silicon, macOS 26 or newer): [slidequeue-mac-arm64-1.16.0.dmg](https://github.com/OnQue-Tools/SlideQueue/releases/download/v1.16.0/slidequeue-mac-arm64-1.16.0.dmg)

The Mac version is new in 1.16.0. It is signed but not notarised by Apple, so macOS blocks it the first
time. Open it once, then go to **System Settings > Privacy & Security**, scroll down to Security and click
**Open Anyway**. What it does on a Mac, what is not there yet and what has been tried is in
[CHANGES.md](CHANGES.md).

On a Mac, SlideQueue asks for the macOS permissions its features need, ahead of the show, and says what each
one is for: Accessibility (the clicker and the shortcuts), Automation (PowerPoint and Keynote), Full Disk
Access (Keynote's screens and Save view), Screen Recording (NDI output) and Local Network. Without one, the
feature that needs it does not work and the rest does.

All versions are on the [Releases page](https://github.com/OnQue-Tools/SlideQueue/releases).

## What it does

- Ordered queue: arm any item to go live instantly
- Drives PowerPoint, PDF and Google Slides on the monitor you choose, with global hotkeys
- Touch web remote with live slide numbers, from any phone or browser on your network
- Control several SlideQueue machines from one remote, one at a time or all at once
- A presenter screen for PDF with notes
- Save presenter view: a PowerPoint, PDF or Google Slides deck reopens with the presenter layout you saved
  (on a Mac: Keynote too), from SlideQueue, its web remote or a Stream Deck button
- On a Mac: Keynote files too, in Keynote

## Stream Deck control (Bitfocus Companion)

SlideQueue has a module for [Bitfocus Companion](https://bitfocus.io/companion): next and previous slide,
go to a slide, next deck, one arm button per deck, disarm, the slide count on a button, a button that
saves the presenter view of the deck on air (the same as **Save view**, without opening SlideQueue), and a
**Work alone** button for a show on a main and a backup machine.

Download [`onque-slidequeue-2.1.0.tgz`](https://github.com/OnQue-Tools/SlideQueue/raw/main/companion/onque-slidequeue-2.1.0.tgz),
then in Companion open **Modules**, click **Import module package** and pick the file. The full steps are
in [companion/README.md](companion/README.md). It needs Companion 4.3 or newer.

## Help and contact

More about the tools: <https://onque.io/#free-tools>

Contact: <support@onque.io>

This repository holds the source and, under Releases, the installers. What changed in each version is in [CHANGES.md](CHANGES.md).

## Run from source

Windows 10 or 11 and Python 3.14. PowerPoint is needed for PowerPoint decks, Google Chrome for web decks.

```
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python legacy\main.py
```

On a Mac (Apple silicon, macOS 26 or newer) with Python 3.14. PowerPoint or Keynote is needed for their decks,
Google Chrome for web decks.

```
python3 -m venv .venv
.venv/bin/pip install -r requirements-mac.txt
.venv/bin/python legacy/main.py
```

## Build the installer

Needs [Inno Setup 6](https://jrsoftware.org/isinfo.php) and PyInstaller (`pip install pyinstaller`).

```
.venv\Scripts\python build_installer.py
```

The installer is written to `installer_output\`. Code signing is optional and described at the top of
`build_installer.py`.

On a Mac, `python build_mac.py` builds `dist/SlideQueue.app` and its `.dmg`. It signs with an identity named
"OnQue Mac Build" from a build keychain, which `mac/make_signing_identity.sh` makes; `mac_dev.sh` runs the
whole Mac build from a PC over SSH. Both are described at the top of those files.

## Tests

The tests are plain scripts, one per area. None of them starts PowerPoint or Chrome.

```
.venv\Scripts\python legacy\test_holding.py
```

## Licence

Copyright © 2026 OnQue

SlideQueue is free software: you can redistribute it and/or modify it under the terms of the GNU Affero
General Public License, version 3, as published by the Free Software Foundation. It is distributed in the
hope that it will be useful, but WITHOUT ANY WARRANTY; without even the implied warranty of MERCHANTABILITY
or FITNESS FOR A PARTICULAR PURPOSE. The full text is in [LICENSE](LICENSE).

The Companion module in `companion-module-slidequeue` is under the MIT licence, as its `package.json` says.

## Third-party software

SlideQueue uses, among others, [PyMuPDF](https://pymupdf.io) (GNU AGPL 3.0) and
[undetected-chromedriver](https://github.com/ultrafunkamsterdam/undetected-chromedriver) (GNU GPL 3.0).

SlideQueue does not include NDI. NDI output uses the NDI runtime installed on the PC: NDI Tools has it, and
NDI also offers the runtime alone (<http://ndi.link/NDIRedistV6>). Both are free. Without it everything else
works and the NDI page of Settings says what to install. NDI® is a registered trademark of Vizrt NDI AB.
More about NDI: <https://ndi.video>.

Every build writes the complete list, with each package's licence text, to `files\open_source_notices.txt`.
In the app it is under Settings > About > Open-source notices.
