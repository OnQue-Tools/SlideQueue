## OnQue: SlideQueue

Drives SlideQueue through its web remote: arm decks, move slides, see the slide count and which deck is live.

### Setup

1. In SlideQueue settings, under **WEB REMOTE (HTTP)**, tick **Enable web remote**.
   - Companion on the same PC: leave Bind on **This PC only (localhost)**.
   - Companion on another PC: set Bind to **LAN (all interfaces)**.
2. In this connection, enter SlideQueue's address (`127.0.0.1` for the same PC), the port (default `8760`)
   and the **Shared token** if SlideQueue has one.

The connection goes green once SlideQueue answers. It reconnects on its own if SlideQueue restarts.
For several SlideQueue PCs, add one connection per PC.

### Presets

- **Slides**: Slide count (`4 / 20`), Previous slide, Next slide
- **Decks**: Next deck (shows the name of the deck it will arm), Disarm (red while anything is live),
  Live deck name
- **Deck buttons**: Arm deck 1 to 12 (more appear when the queue is longer). Each shows the deck's name,
  turns **red** while it is live and **amber** while it is loading.

Deck numbers are positions in the queue, the same numbers SlideQueue shows: deck 3 is whatever is third
in the queue right now.

### Actions

| Action | Does |
|---|---|
| Next slide / Previous slide | Moves the live deck one slide |
| Go to slide | Jumps the live deck to a slide number |
| Next deck | Arms the next presentation in the queue |
| Arm deck | Arms and goes live with the deck at that queue position |
| Disarm | Clears the output |

If SlideQueue refuses a command (nothing live, a deck still loading, end of the queue), the reason is
written to this connection's log.

### Feedbacks

- **Deck is live** / **Deck is loading** (deck number)
- **Something is live**

### Variables

| Variable | Example |
|---|---|
| `slide_text` | `4 / 20`, `LOADING`, `–` (nothing live), `OFFLINE` (not connected) |
| `slide_current`, `slide_count` | `4`, `20` (blank when nothing is live) |
| `live_deck_number`, `live_deck_name` | `2`, `Keynote` |
| `live_state` | `IDLE`, `LOADING`, `LIVE` |
| `next_deck_name` | the deck **Next deck** will arm (blank when nothing is live) |
| `deck_count` | `3` |
| `deck_1_name` … `deck_12_name` | deck names by queue position |
| `machine_name` | this SlideQueue PC's name |

When the connection drops, the buttons keep the deck names but lose the red/amber highlight and the slide
count shows `OFFLINE`, so nothing on the Stream Deck claims to be live when it can't be checked.
