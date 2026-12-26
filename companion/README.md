# SlideQueue module for Bitfocus Companion

Control SlideQueue from a Stream Deck with [Bitfocus Companion](https://bitfocus.io/companion): next and
previous slide, go to a slide, next deck, one arm button per deck (named, red while live), disarm, the
slide count on a button, and a button that saves the presenter view of the deck on air.

- **File:** [`onque-slidequeue-2.1.0.tgz`](https://github.com/OnQue-Tools/SlideQueue/raw/main/companion/onque-slidequeue-2.1.0.tgz) (module 2.1.0)
- **For:** SlideQueue 1.17.0 (Windows and Mac) and Companion 4.3 or newer
- **SHA-256:** `98e1602a9be46555e8721955e2bdba2d1eb6acc12f4ebc9fe037acbbf1e46d32`

## Import it in Companion

1. Download `onque-slidequeue-2.1.0.tgz`. Leave it as it is, do not unpack it.
2. In Companion, open **Modules**, click **Import module package** and pick the file.
3. Open **Connections** and add **OnQue SlideQueue**. Enter SlideQueue's address (`127.0.0.1` when
   Companion runs on the same PC), the port (`8760`) and the Shared token if SlideQueue has one.

In SlideQueue, open **Settings**, go to **Web remote** and tick **Enable web remote**. For Companion on
another PC, also choose **Any device on the network** there.

The connection turns green once SlideQueue answers. Ready-made buttons are under **Presets**, and the
connection's help page in Companion lists every action, feedback and variable.

If you imported the earlier module by hand (`slidequeue` 1.0.1) or module 2.0.0, this one replaces it:
connections, buttons and variables carry over.

## The Save presenter view button

New in module 2.1.0. It does what **Save view** does in SlideQueue, without going back to its window:
arrange the presenter view of the deck on air the way the speaker wants it (the size of the panes, the
size of the notes text), then press the button. SlideQueue keeps that view with the deck and opens it
that way the next time the deck is armed. Only what is on screen at the moment of the press is saved.

The ready-made button is under **Presets**, **Presenter view**. It reads `SAVE VIEW` and shows the deck
on air: dark with `–` when there is nothing to save, blue `NOT SAVED`, green `SAVED`, and red `FAILED`
for a few seconds when SlideQueue refused or could not save (the reason is in the connection's log).

SlideQueue decides which decks have a view to save, the same as for its own Save view button. The
button needs SlideQueue 1.11.0 or newer.

## Source

The module's source and licence (MIT) are at
[OnQue-Tools/companion-module-onque-slidequeue](https://github.com/OnQue-Tools/companion-module-onque-slidequeue).
