# SlideQueue module for Bitfocus Companion

Control SlideQueue from a Stream Deck with [Bitfocus Companion](https://bitfocus.io/companion): next and
previous slide, go to a slide, next deck, one arm button per deck (named, red while live), disarm, and
the slide count on a button.

- **File:** [`onque-slidequeue-2.0.0.tgz`](https://github.com/OnQue-Tools/SlideQueue/raw/main/companion/onque-slidequeue-2.0.0.tgz) (module 2.0.0)
- **For:** SlideQueue 1.17.0 (Windows and Mac) and Companion 4.3 or newer
- **SHA-256:** `e87dc092712da4e92a93566edb261fb0b047ccedd3fa9752f87ef34d22e9aed6`

## Import it in Companion

1. Download `onque-slidequeue-2.0.0.tgz`. Leave it as it is, do not unpack it.
2. In Companion, open **Modules**, click **Import module package** and pick the file.
3. Open **Connections** and add **OnQue SlideQueue**. Enter SlideQueue's address (`127.0.0.1` when
   Companion runs on the same PC), the port (`8760`) and the Shared token if SlideQueue has one.

In SlideQueue, open **Settings**, go to **Web remote** and tick **Enable web remote**. For Companion on
another PC, also choose **Any device on the network** there.

The connection turns green once SlideQueue answers. Ready-made buttons are under **Presets**, and the
connection's help page in Companion lists every action, feedback and variable.

If you imported the earlier module by hand (`slidequeue` 1.0.1), this one replaces it: connections,
buttons and variables carry over.

## Source

The module's source and licence (MIT) are at
[OnQue-Tools/companion-module-onque-slidequeue](https://github.com/OnQue-Tools/companion-module-onque-slidequeue).
