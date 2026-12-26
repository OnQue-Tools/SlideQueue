# SlideQueue changes

## 1.17.0 (2026-12-26): Save view for PowerPoint on a Mac

On a Mac, **Save view now works for a PowerPoint deck** playing in PowerPoint, as it does for a PDF. Windows is
unchanged.

- **Save view on a PowerPoint deck.** While the deck is on air, its row in the queue (and the web remote)
  offers Save view. It keeps Presenter View as it is at the press: the divider between the current slide and
  the right column, the divider between the next slide and the notes, and the notes size (PowerPoint's 67 to
  333 %). It is kept under the presentation's name, with the same three days' grace as every saved view.
- **The deck gets its view back** each time its show comes up: a second or two after the deck is live, the
  dividers move and the notes size is set. The show does not wait for it.
- **A deck with nothing saved does not inherit the last one's.** PowerPoint for Mac stores nothing of this, but
  it keeps the left divider and the notes size from one show to the next while it stays open. Once one deck in
  the queue has a saved view, every other PowerPoint deck is given the view PowerPoint had when SlideQueue
  first saw it in this run. A queue with no saved view is left to PowerPoint, as before.
- **A view saved on a larger screen** can ask for a place PowerPoint does not take: under a certain width it
  folds the current slide's pane away. SlideQueue then puts that divider back where it was, applies the rest
  and says "The saved view does not fit this screen: PowerPoint took only part of it".
- The dividers are kept as shares of the way they can go, not as pixels. A view saved on a Mac is not used on
  a PC, nor one saved on a PC on a Mac: the two PowerPoints lay Presenter View out differently.
- It goes through Accessibility, which go to slide already needs: no new permission. Without it, Save view and
  the notice say "SlideQueue needs Accessibility".
- **Not yet on a Mac:** Save view for Keynote (also for a PowerPoint file played in Keynote) and for Google
  Slides: "On a Mac, Save view works for PowerPoint and PDF decks".

Run on a Mac (2026-12-26: macOS 27.2, PowerPoint 16.118 in English, one screen of 1512×982): reading and
setting both dividers and the notes size, the folded pane, and the whole path with the real PowerPoint (a view
saved at the press, the next show given PowerPoint's own view, the saved deck given its view back). **Not run:**
a second screen (Presenter View on another screen than the one it was saved on), PowerPoint in another
language (the notes size is read from the number in the names of its two notes buttons; if they carry none,
the dividers are still saved and restored), and an older PowerPoint.

## 1.16.0 (2026-12-26): SlideQueue for Mac (Apple Silicon)

**SlideQueue runs on a Mac**, built from the same code as on Windows. The Mac work of November (then at
1.5.1, tested on macOS 26 with PowerPoint 16.115 and Keynote 16) is merged with 1.15.0 here.

**Run on a Mac** (2026-12-25 and 26: macOS 27.2, PowerPoint 16.118, Keynote, one screen): the window and
Settings; PowerPoint from open to close, with next, previous and go to slide, in the tests and in the built app
through the web remote; Keynote starting cold and playing; the signed build starting. **Not run on a Mac
yet:** a second screen, a real Google Slides show, Keynote's screens being chosen and its go to slide (the test
runner had no Full Disk Access), installing from the `.dmg`, and the rest of the list below, which is what the
code is written to do.

What running it on a Mac found, fixed here:

- **Settings opens.** It raised an error on a Mac each time (it counted on the NDI page, which a Mac has not).
- **Go to slide in PowerPoint goes to that slide.** PowerPoint 16.118 takes no typed characters in its show, so
  only the Return arrived and the show moved one slide on. SlideQueue now presses the digit keys, waits until
  PowerPoint is in front before it does (pressed at once, some keys went to the program that was in front, for
  example the browser the remote is open in), and reads the show back: if it is not on that slide, it presses
  the number once more. Tried with the ABC keyboard layout only.
- **Without Full Disk Access, SlideQueue says so.** macOS 27 accepts the change to Keynote's screens, answers
  that it worked and changes nothing; SlideQueue now reads the setting back and shows its "needs Full Disk
  Access" notice. The show still plays, on Keynote's own choice of screens.
- **The screen pickers show the screen's name** ("…  1512×982  Built-in Retina Display" was cut): on a Mac each
  label sits above its picker. "PowerPoint always uses presenter view on a Mac" has its own line; beside the
  checkbox it squeezed "Refresh screens" down to its icon.
- The empty queue says "Drop PowerPoint, Keynote or PDF files here, or add a link." on a Mac.

What SlideQueue does on a Mac:

- **Keynote files (`.key`)** play in Keynote, on exactly the chosen screens. **PowerPoint files** play in
  PowerPoint (always with presenter view: off, PowerPoint for Mac mirrors every screen) or, with Settings >
  General > "Play PowerPoint files with: Keynote", in Keynote. Go to slide works with both.
- **Google Slides** play full screen in a warm Chrome, Google's speaker window full screen on the Presenter screen.
- **PDFs** cover the whole screen, menu bar included, and have what 1.13.0 to 1.15.0 added: the presenter
  screen with notes, Save view for it, and the fade between pages.
- The queue, web remote, OSC, Companion, Machines, the background between talks and OnQue Room Control are the
  same code as on Windows; `/status` and the network beacon now say `"platform": "mac"` or `"windows"`.
- On a Mac SlideQueue lives in the Dock (no tray): closing the window hides it, a Dock click shows it, ⌘Q quits.
  Ctrl+Shift+N works once Accessibility is on.
- Permissions macOS asks for: Automation (PowerPoint, Keynote, System Events), Accessibility, Full Disk Access
  (Keynote's screens), Local Network. Builds are signed with the same certificate, so they survive updates.

**Not on the Mac yet** (each is hidden there or answers in plain words):

- Save view for PowerPoint, Keynote and Google Slides decks ("On a Mac, Save view works for PDF decks only").
- Decks always opening left to right (PowerPoint for Windows only).
- The clicker working while another program is in front, and Esc clearing a web deck: Settings shows no
  Clicker section on a Mac.
- NDI output: Settings has no NDI page on a Mac.
- The Google sign-in window in Settings.
- Room Control's "import from a drive" list (drives.py lists Windows drive letters).

**One rule for what is a deck.** A `.key` file is a deck on a Mac and a file like any other elsewhere
(`playlist.file_type`): on Windows it is listed in the room folder and never queued, and adding one by hand is
refused with "Keynote files play on a Mac". On a Mac a `….key` package folder counts as one deck.

Build: from the PC, `./mac_dev.sh new-mac <user@address>` and `./mac_dev.sh setup` turn any Apple Silicon Mac
into the build Mac (tools, signing identity, GUI test runner, test deck), then `./mac_dev.sh build` builds, signs
and fetches the `.dmg`. The signing identity is kept on the PC (`~/.onque/mac-signing`, outside the repo) and
handed to each Mac, so a replaced Mac signs as the last one did and people keep the permissions they granted.
`./mac_dev.sh lock` records the package versions of a tested build for the next Mac (`requirements-mac.lock`,
from this build). The tests that drive the real apps run through `SQ Runner.app` on the build Mac, which a
person there allows once: Automation, Accessibility and, for the tests that choose Keynote's screens, Full
Disk Access.
`legacy/test_mac_port.py` fails when the Windows player gains a call the Mac player lacks, or when a module the
app loads would need a Windows-only library on a Mac.

## 1.15.0 (2026-12-25)

- **A PDF can fade from page to page.** Settings > General has a new choice under PDF, "Page change": Cut
  (as before, and the default) or a fade of 0.3, 0.5 or 1 second. It applies to every PDF, takes effect at
  once, also on the PDF on air, and is remembered. The fade is on the audience screen only: the presenter
  screen, the slide number and the remotes change at the press, as before. A press during a fade finishes
  it at once and fades to the next page. NDI carries the fade, since it sends what the screen shows.
  The fade is done by Windows (a second window over the page whose opacity rises), so it stays smooth on a
  3840 x 2160 output. If that window cannot be made, the pages turn as a cut for the rest of that deck.

## 1.14.2 (2026-12-24)

- **The Background page says when the image cannot show.** With an image chosen while the output is the main
  screen, the page now says so in red under the file name, and where to change it (the Output screen picker
  in the main window). Before, it only named the file and nothing appeared. The rule itself is unchanged:
  the background is never shown on the main screen.
- **SlideQueue is now published under the GNU Affero General Public License, version 3.** The text is in
  `LICENSE` and in `files/LICENSE.txt`, so the installer shows it and Settings > About has a Licence button.
  A `README.md` says how to run and build it from source.
- **The installer no longer includes the NDI runtime.** NDI's runtime is closed source, so it cannot be part
  of a program under the AGPL. NDI output now uses the NDI 6 runtime installed on the PC (NDI Tools has it;
  NDI also offers the runtime alone). On a PC without it, the NDI page of Settings says so and has a button
  to NDI's download; everything else works as before. A runtime installed while SlideQueue is running is
  found without a restart. On a PC that already has NDI Tools nothing changes.
- **Windows no longer turn see-through when they change screen.** On a PC whose screens have different display
  scaling (say 150 % and 125 %), a SlideQueue window dragged from one to the other turned see-through while
  it adjusted, which takes seconds with a full queue, and could stay that way: first seen in Settings, then
  in the main window. The main window also flashed see-through a few seconds after every start. Now a window
  stays solid, adjusts once after it has been let go on its new screen (not at every crossing during the
  drag), and one part that fails to adjust no longer stops the rest.

## 1.14.1 (2026-12-24)

Two things found on the first run of 1.14.0.

- **One logo.** The header shows the app's own icon again, the same one as the title bar, the taskbar and
  the installer. 1.14.0 had put a second, different picture there.
- **Add files opens in the folder it was last used in**, also after SlideQueue is closed and opened again.
  If that folder is gone (a USB stick taken out), the dialog opens where Windows puts it.

## 1.14.0 (2026-12-23)

A finished look. The window, Settings, the dialogs, the PDF presenter screen, the web remote and the
installer were gone over as one product. Nothing about how a show is run has changed.

**The window**

- **Dark title bars** on the window, Settings and both dialogs, instead of Windows' white one.
- **Real icons** in place of symbol characters (the grip, play, arrows, remove, refresh, the gear).
- **Calmer rows.** A chip is shown only for an exception: LIVE, LOADING, "updated", "failed", "view saved".
  The IDLE and "folder" chips are gone. The remove button is grey until the pointer is on it. Arm is an
  outlined button.
- **A deck that failed to open keeps a red "failed" mark** on its row until it is armed again, and the
  reason is shown in a red banner across the window, not only in the log line in the corner. An error
  that a background service repeats (NDI retrying) is shown once: after it is closed it stays in the log
  line only, and it never takes the place of a deck's error.
- **The footer:** Start, Next and Disarm look alike; the slide counter sits between the two slide arrows
  and reads "– / –" with nothing on air; "Ctrl+Shift+N" moved into Next's tooltip.
- **An empty queue says what to do:** one sentence and an "Add files…" button. A file that is not a
  presentation is refused with a line in the status bar, not dropped in silence.
- **A slimmer header** with the logo's mark, and the Day picker inside it.
- **The left panels** are each one card; the thick bars between panels are gone; a scrollbar shows only
  when there is something to scroll.
- **One scale** for type (four sizes, no italic), corner radii and control heights. Grey text is lighter
  and readable (at least 4.5:1 on a card).
- **Colour means one thing:** green is "on screen", blue is the next action, amber is busy or needs a
  look, red is removing and errors. The status dot is amber for a refusal ("Arm a deck first") and red
  only for an error, and goes back to Ready by itself.
- **Nothing is cut off:** each screen picker has its own line; a pasted Google Slides address is shown
  as "Google Slides · 1J-z6tgC…" in its row (the address itself is unchanged).

**Settings**

- **Pages down the left side** (General, OnQue Room Control, Background, Google Slides, Watch folder, Web
  remote, Other machines, OSC, NDI, About) and **one Save** for all of them. Save applies only the pages
  that were changed and says which page could not be applied; Close asks before throwing changes away.
  When one Save turns Room Control on or off and also changes the web remote or the machines, Room
  Control's own settings win and Save says which page to check.
- **Plain wording.** "Bind" is "Who can connect" with "This PC only" and "Any device on the network"; the
  notes about the watch folder, the web remote, OSC and NDI are rewritten and no longer cut off.
- A watch folder typed by hand is now saved (before, only Browse set it).
- **About:** the version, the publisher and the website. A "Licence" button appears when
  `files/LICENSE.txt` exists, and "Open-source notices" when the build wrote them.

**The PDF presenter screen** uses the app's colours and typeface. A divider is a hairline with a grab
mark; dragging the mark moves the line and the panes follow on release. A− and A+ are outlined buttons,
and they and the pane titles grow with the screen.

**The web remote:** no text under 11 px (type badges and chips were 9 px), the same readable grey, no
"folder" or IDLE chip, and a "failed" mark on a deck that did not open.

**The installer** names its publisher (OnQue, onque.io), carries the version and copyright in its file
properties, and shows SlideQueue's own pictures. It shows a licence page when `files/LICENSE.txt` exists.
Every build writes `files/open_source_notices.txt` from the packages it bundles.

**Code signing is prepared, not switched on.** With no certificate the build is unsigned, as before. With
one, set `SLIDEQUEUE_SIGN_THUMBPRINT` (a certificate in the Windows store or on a token) or
`SLIDEQUEUE_SIGN_COMMAND` (a cloud signing tool, with `{file}` for the file) before running
`build_installer.py`: SlideQueue.exe, the installer and its uninstaller are then signed, and a signing step
that fails stops the build. The details are at the top of `build_installer.py`.

Checked by the test scripts and by pictures of each screen in English on this PC. Not yet checked: the
installed app on a show, Hebrew by eye on every Settings page, the web remote on a phone, and signing with
a real certificate (the build was run against a stand-in signer only).

## 1.13.0 (2026-12-23)

A presenter screen for PDFs. With Presenter View on and a presenter screen, a PDF used to show only its
current and next page there. It now gets a full presenter screen of SlideQueue's own.

- **On top:** the time of day, "Slide 3 of 20", and a timer that counts up from the moment the deck goes on
  air (Reload starts it again).
- **The current slide large, the next slide beside it.** Each fills its pane and grows when its divider is
  dragged, on any size of presenter screen. After the last slide the next pane says "End of presentation".
- **Notes from the PDF's comments.** The comments on a page (sticky notes, and comments attached to
  highlights and other marks) are that slide's notes, from the top of the page down. Replies to a comment,
  review marks ("Accepted"), stamps and attachments are not notes. A− and A+ change the notes text size. A
  PDF with no comment anywhere has no notes pane and the next slide takes the space.
- **Hebrew and Arabic notes** are right-aligned, a paragraph at a time, and a Latin word or a number inside
  a Hebrew sentence stays in its place.
- **Both dividers can be dragged:** current slide against the right column, next slide against the notes.
  They stop at the ends a saved view can hold.
- **Sticky-note icons are no longer drawn on the slide,** on the output or in the previews, also with one
  screen or with Presenter View off. Highlights and text typed onto the page stay, they are part of the
  slide. The PDF file itself is never changed.
- **Save view on a PDF,** with the same rule as everywhere: it keeps both dividers and the notes text size
  as they are at the press, filed under the file's name, and every later Arm or Reload brings them back.
  What is changed after the press is not kept until Save view is pressed again. Reading the screen takes no
  time and moves nothing.
- With one screen the small floating panel is as before, and there is no Save view.
- A saved PDF view does not switch PowerPoint's default panes on for the rest of the queue. (Going back
  to 1.12.0 after saving one: 1.12.0 reads it as a PowerPoint save and gives PowerPoint decks default panes.)
- **A PDF that cannot be shown says why.** A password-protected PDF fails with a line in the log and leaves
  no black window on the output. A PDF with one page that cannot be read still goes on air. A Disarm that
  lands while a PDF is still opening no longer leaves its windows up.

Comments have to be in the PDF already (Acrobat, Edge, Preview). A PDF exported from PowerPoint or Keynote
does not carry the speaker notes as comments. Checked in a window on this PC with English and Hebrew
comments; not yet run on a real presenter screen from an installed SlideQueue.

## 1.12.0 (2026-12-23)

Save view for Google Slides. With Presenter View on, a Google Slides deck opens Google's speaker notes
window on the presenter screen. Google forgets how that window was set up every time: the divider between
the slide previews and the notes, and the size of the notes text.

- **Save view on a Google Slides deck.** While the deck is on air and its notes window is open, its row in
  the queue (and the web remote) offers Save view. It keeps the divider and the notes text size exactly as
  they are at the press. Nothing moves on either screen, and the mouse is not used.
- **Every later Arm or Reload of that deck brings them back,** a moment after the slide is on the output.
  A deck with nothing saved opens as Google opens it.
- **Save means the moment of the press.** What is changed afterwards is not kept until Save view is pressed
  again.
- **What a view is filed under.** A link file by its file name, like a PowerPoint file; an address pasted
  into the queue by the Google deck itself. The three days after removal apply to both.
- A notes window of another size may not take a saved divider; it is then left part of the way towards it,
  on a place the window does take.
- Disarm, Next or closing SlideQueue during a Save view waits the moment the reading takes.
- PowerPoint is unchanged from 1.11.0. Canva and Claude decks have no notes window in SlideQueue, so they
  have no Save view.

Checked on Google's real notes window in a test Chrome (reading 84 ms, setting about 0.4 s, exact), also with
the steps of going on air: the notes window opened and maximised, the saved view set at once. Not yet run
through SlideQueue's own browser on a presenter screen.

## 1.11.0 (2026-12-22)

Each deck keeps its Presenter View. At rehearsal a speaker's Presenter View is set up by hand in PowerPoint
(the two dividers, the size of the notes text); until now the next speaker inherited it, and it was gone
after a restart.

- **Save view.** While a PowerPoint deck is on air with Presenter View on, its row in the queue (and the web
  remote, next to Disarm) offers Save view. It keeps that deck's two pane sizes and its notes text size.
  The notes text size is counted on the spot: the notes grow to the largest size and come back, about two
  seconds, on the presenter screen only. The pane sizes are taken when that deck comes off air, so a
  divider moved after Save and before the deck goes off is part of what is kept.
- **Every later Arm or Reload of that presentation brings its view back:** the panes before the show
  starts, the notes text about a second after it is on air. A deck with a saved view carries a
  "view saved" tag.
- **By presentation name.** A view belongs to the file's name, whatever folder or day it is in, so an
  updated file of the same name keeps it, and a rename through SlideQueue or Room Control takes it along.
  It stays as long as a presentation of that name is in the queue or the watch folder. Removed, it is kept
  three more days and then deleted; put back within those days, it has its view again.
- **A deck with nothing saved** gets PowerPoint's own view (default panes, default text), so it does not
  inherit the speaker before it. This only happens while the queue holds at least one deck with a saved
  view: a show that never saves a view sees no change at all, and no mouse movement.
- The audience output is not touched. Setting the notes text borrows the mouse and the Ctrl key for a
  moment (PowerPoint offers no other way). While it does, the pointer is held on the notes: a hand that
  moves it finds it put back, and nothing is sent unless the pointer is on the notes at that instant.
  Afterwards the pointer goes back where it was, unless that was the output screen. Nothing in this can
  stop a deck going on air: if a view cannot be loaded the deck plays with the view PowerPoint has.
- Save view is refused, with the reason, while something moves by itself in Presenter View (a video or an
  animation on the slide): the count reads the notes off the screen and cannot be trusted then. Show
  another slide and save again.
- A deck with no notes on any slide saves its pane sizes only. With notes in the deck but none on the
  slide on screen, Save view asks for a slide with notes first.
- Windows and PowerPoint only. The saved views stay on the PC they were saved on.
- The settings file is now written whole or not at all (it is written next to itself and put in place in
  one step), so a save cut short can no longer leave it empty.
- Measured on PowerPoint with Office in Hebrew, where Presenter View is mirrored (notes on the left). An
  Office in a left-to-right language is handled by the same rules but has not been checked on a real PC.

## 1.10.4 (2026-12-22)

Two places where the window did not answer, measured on the real window with 30 decks in the queue.

- **Arm, Next and Start no longer rebuild the whole queue.** "A deck is loading" was part of what every row
  is built from, so each time a deck went on air every row was built twice: about 6 seconds of a window
  that did not answer (11 seconds with 60 decks). Now only the row of that deck is built again and the Arm
  buttons are switched off and on where they stand: under a second (0.9 s; 1.2 s with 60 decks).
- **Resizing the window by its edge.** Every step of a resize laid out and redrew about a thousand widgets,
  0.8 seconds a step. Now the panels and the queue hold still while the edge is dragged and take the new
  size once, when the mouse has been still for 150 ms: a step costs about 0.09 seconds, then 0.6 seconds
  for the one redraw. Only a resize by hand waits; maximising, snapping to a side and the first draw are
  followed at once, as before.
- **The divider** between the panels and the queue moves as a line while it is dragged; the two sides
  follow when it is let go.
- Not changed: opening the window with a full queue still builds every row (about 11 seconds with 30 decks
  on the PC this was measured on).

## 1.10.3 (2026-12-22)

- Every PowerPoint deck is shown left-to-right. A deck carries its own direction, set by whoever made it,
  and a deck made right-to-left reversed the clicker: forward went back. SlideQueue now switches such a deck
  to left-to-right as it opens it, before the show starts. This is the direction of PowerPoint's interface,
  not of the text on the slides, and the file itself is never changed. A deck that is already left-to-right
  is left alone.
- Not changed: on a PC whose Office is in Hebrew, Presenter View is still mirrored (notes on the left). That
  follows Office's display language, not the deck.

## 1.10.2 (2026-12-22)

- NDI sends the screen the presentations play on. Until now the NDI screens were picked on their own in
  Settings, apart from Display Setup, so NDI could send one screen while the decks played on another. The
  pickers are gone: "SlideQueue Audience" is Display Setup's output screen and follows it when it changes;
  "SlideQueue Presenter View" is the presenter screen, sent only when ticked, with Presenter View on and on
  another screen than the output. A screen is told apart by Windows' own display number. An output screen
  that cannot be captured stops the sending rather than sending another screen.
- Still a capture of a physical screen: with no output screen connected there is nothing to send yet.

## 1.10.1 (2026-12-22)

- The window no longer stops answering while a folder of decks is taken in. Every state the core published
  (each deck added, each folder listing, each finished fingerprint) rebuilt every row of the queue: 30 decks
  and 20 other files were 83 whole-queue rebuilds and a minute of a window that did not answer, and the decks
  showed only at the end. Now only the rows that changed are built again: the same folder lists in 3 seconds.
  The fault was there in 1.8.8 too (44 s); other files in the folder (1.9.0) and the other days' folders
  (1.10.0) made it longer.
- Setup removes the old version's program files before it copies the new ones (settings are not touched),
  and will not install while SlideQueue is running, also when it only sits in the tray.

## 1.10.0 (2026-12-22)

**Day folders, a day picker, and a queue that fits a narrow window.** The watch folder no longer has to be
switched every evening: it is the parent, and each show day has its own folder inside it.

- **A show folder with a folder per day.** OnQue Room Control 0.4.0 names the show and its days when a rundown
  loads. SlideQueue makes `<watch folder>\<show>\<date>` (2026-12-21) for each day, on this PC. The watch folder
  itself stays where it is. A new show gets its own folder; an older show's folders stay until they are cleaned
  from Room Control.
- **A day picker at the top of the window.** Picking a day changes the queue on screen and nothing else: the deck
  that is armed or on air stays as it is, and keeps a small badge with its day while another day is showing.
  Arm works from whichever day is on screen.
- **Decks loose in the watch folder keep working.** They show under **Unsorted** in the picker until they are
  moved into a day (from Room Control's Room files). The first time a show arrives on a PC that has loose
  decks, the picker stays on Unsorted so the queue does not empty in front of the operator.
- **Room Control can show a day on this PC** (its *Room PCs follow* tick). SlideQueue refuses while a deck is on
  air and keeps its day.
- **Room Control can move a deck to another day and clean a day's decks** to free space. The deck on screen is
  never deleted. SlideQueue reports how much space each folder takes and how much is free.
- **The queue fits a narrow window.** Arm (Reload on the deck on air) is always on screen. In a narrow list the
  deck's name shortens with an ellipsis first; then columns go, the same ones in every row so the names stay
  in line: the folder tag, the ↑ ↓ arrows (the handle still drags), the number, the type, the state. The
  updated-on-disk and missing warnings stay. The status tags are now as wide as their text; they used to
  reserve a fixed width, which pushed Arm off the row with a long name.
- Without Room Control 0.4.0 nothing changes: no show is named, no day bar shows, and the watch folder works as
  before.

## 1.9.2 (2026-12-21)

**One clicker for several SlideQueues.** The presenter's clicker is plugged into one PC; the other PCs follow.

- Under Machines, tick the PCs that should follow (a room's Backup) and turn on **Buttons and clicker also go to
  the ticked machines** (it used to cover the footer buttons only). From then on every clicker press that
  moves this PC's slide is sent to the ticked SlideQueues as well, whether SlideQueue moved the slide or the
  presentation in front took the key itself.
- Nothing is sent when no deck is on screen on this PC, or while an arrow is typed into one of SlideQueue's
  text boxes. A PC that did not take the press is named on the status line.
- In Room Control mode only the PCs of this PC's own room can be ticked (1.9.1), so a clicker never reaches
  another hall.

## 1.9.1 (2026-12-21)

**Each hall keeps to itself.** With several halls on one network, a SlideQueue in Room Control mode used to list
every other hall's PCs under Machines, and a wrong tick could advance another hall's presentation.

- **OnQue Room Control 0.3.7 tells each PC which room it is in.** The room's name shows next to the ROOM CONTROL
  badge and in Settings › Room Control.
- **A PC in Room Control mode lists only the SlideQueue PCs of its own room** (its Main or Backup). Until Room
  Control has put it in a room it lists none. A SlideQueue outside Room Control mode no longer lists Room
  Control PCs at all.
- **It also refuses a command from a SlideQueue of another room**, even one added by address. OnQue Room
  Control, Companion and this PC's own remote page work as before.
- Every room PC needs 1.9.1 for this: an older SlideQueue still lists, and can drive, the others.
- **The installer sets up Windows Firewall**, so Windows no longer asks at the first start. It also undoes a
  "Cancel" given to that question in the past, which silently blocked SlideQueue.

## 1.9.0 (2026-12-21)

**HTML decks, links as files, and any file in the room folder.** A speaker's deck that arrives as an .html file,
or as a link (Google Slides, Canva, Claude), now goes through the room folder like a PowerPoint.

- **An .html or .htm file is a deck.** It is queued from the room folder and shown full screen in SlideQueue's
  browser, straight from the file. The arrow keys, the clicker and Next / Previous turn its slides.
- **A link file (.url) is a deck.** Drag a link out of a browser into the room folder (Windows makes a .url file),
  or let OnQue Room Control 0.3.6 make one with "Add a link". It shows the web address inside it, and it is a file
  like any other: it has a name, is copied to the Backup, and is cued from the rundown by that name. Only
  http and https addresses are opened.
- **Any other file can be kept in the room folder**: a video, a picture, a spreadsheet. It can be sent, copied in
  from a USB stick, downloaded, renamed and deleted from Room Control and from the web remote, up to 20 GB.
  It is never queued and SlideQueue never tries to show it.
- Office's "~$" lock files, half-finished downloads and Windows' own files are no longer listed.

## 1.8.9 (2026-12-21)

**Another day's folder can be filled ahead of time.** OnQue Room Control 0.3.3 puts tomorrow's decks into
tomorrow's folder on this PC while it stays on today's folder: today's queue and the deck on screen are untouched.

- New for Room Control only (its token): a deck is uploaded into, or removed from, a named folder on this PC.
  Nothing changes for the folder this PC is on, for Companion or for the web remote.

## 1.8.8 (2026-12-20)

**The clicker works when another program is in front.** On a PC that also runs CallTime, a click on CallTime left
it in front and the clicker stopped moving the presentation until someone clicked on it again.

- While a deck is on screen, Page Down / Right and Page Up / Left move the slide whichever program is in front.
  When the presentation is in front it handles the key itself, so a press never counts twice.
- The arrows are ignored for 10 seconds after a letter or digit is typed, so they still work in a text box.
- A Page Down / Page Up clicker now also moves a PDF (the PDF window only knew the arrows).
- Settings › Clicker switches it off.

## 1.8.7 (2026-12-19)

**SlideQueue in Hebrew.** Settings › Language: English or עברית. The choice is kept on the PC and used from the next
start of SlideQueue.

- In Hebrew: the main window, Settings, the Room Control and Google Slides pop-ups, the tray menu and the messages
  on the status line. Sentences read right to left with their punctuation and numbers on the correct side.
- The buttons keep their places; the window is not mirrored.
- English is unchanged. The phone remote, and what SlideQueue reports to Room Control, stay in English.

## 1.8.6 (2026-12-19)

**Hebrew file names on the phone remote.**

- A deck uploaded from a phone or a Mac with a `"` or `?` in its name (ד"ר כהן, מה חדש?) was refused with
  "write failed: [Errno 22]", because Windows doesn't allow those characters. It is now saved with ״ in place of
  the quote mark and _ in place of the others.
- The remote shows a deck name on up to two lines instead of cutting it to one. A one-line cut hid the start of
  a Hebrew title.

## 1.8.5 (2026-12-17)

**Claude presentations never show speaker notes.** Claude remembers its "Speaker notes" tick for each deck. With it
on, the notes took the bottom third of the output, with a message from Claude in the corner.

- SlideQueue switches the notes off before the deck comes on the output, and refuses Claude's notes window.
- Claude's own messages stay off the output.
- On slow internet SlideQueue waits up to 20 s for a Claude deck to start, while it is still off-screen. After 8 s it
  used to put Claude's editor on the output.

Notes for Google Slides and PowerPoint work as before.

## 1.8.4 (2026-12-17)

**Claude presentations open in play mode.** A deck made with Claude's Slides opened in Claude's editor, with the
slide list and toolbar; SlideQueue now starts its slideshow.

- It starts on slide 1, or on the slide the link names (`#slide-5`). Claude itself reopens a deck on the last slide
  it was sent to.
- The first *Next* after opening counts. Claude's page used to lose it.
- "Go to slide" reaches slides above 9, with a short black (0.3 s) on the way. Decks made with the oldest version of
  Claude's Slides stay on their slide instead.
- The screen is black until the first slide is drawn. Claude's page showed for a moment before. The slideshow's own
  control bar is hidden.
- Other Claude pages are shown as they are. Claude Design pages have no slideshow to start.
- Claude's speaker notes are not shown on the presenter screen.

## 1.8.3 (2026-12-16)

- **Disarm in the window's bottom bar**, next to the slide buttons: it clears the output. Until now only the web
  remote, the Machines panel, OSC and Companion had it. With "also to ticked machines" on, it clears them too.
- **Esc clears a web deck** (Google Slides, Canva, Claude) while that deck is the window in use. On a PC with one
  screen, 1.8.2 left no key to get out of a full-screen web deck.

## 1.8.2 (2026-12-16)

**Google Slides, Canva and Claude links fill the output screen.** They opened in an ordinary Chrome window, with
tabs, address bar and taskbar: current Chrome refuses the full-screen request SlideQueue used, and the error was
ignored.

- **Google Slides** open as a slideshow with Presenter view on or off. Without it, the deck used to open in
  Google's editor. With two screens the notes open on the presenter screen and never show on the output; with
  one screen there is only the slide.
- **Next and Previous in Google Slides** went the wrong way when Google's page is in Hebrew. Fixed.
- **Canva** links (edit, view and canva.link) show only the slides. Next, Previous and "go to slide" work. Canva
  video (`/watch`) links open as they are.
- **Claude** pages show the deck without Claude's bar, and Next and Previous reach it.
- A deck loads out of sight and then appears full-screen. A link that asks for an account gives an error that
  says how to share it, instead of a sign-in page on the output.
- Chrome covers the main screen for about a second while SlideQueue starts.

New files: `legacy/web_decks.py`, `legacy/test_web_decks.py`.

## 1.8.1 (2026-12-16)

**Signing in to Google works, and is kept.** Needed only for Google Slides decks that aren't shared with "Anyone
with the link".

- *Settings › Sign in to Google* opens an ordinary Chrome window. Google can refuse a sign-in in the Chrome that
  SlideQueue controls, where the page opened before. Close the window when done; Settings then says whether
  SlideQueue is signed in.
- The sign-in is saved in SlideQueue's own profile folder (`%LOCALAPPDATA%\SlideQueue\ChromeProfile` unless another
  is chosen) and used straight away and after a restart. Before, SlideQueue kept using the throwaway profile it
  had started with, so a sign-in was lost even with a folder chosen.
- With a Google Slides deck on screen, signing in is refused until the screen is cleared.

New files: `legacy/google_signin.py`, `legacy/test_google_signin.py`.

## 1.8.0 (2026-12-15)

**Room files for OnQue Room Control 0.3.** With Room Control mode on, the manager keeps a room's decks the same
on Main and Backup. Everything below needs the Room Control token; Companion's older access can't use it.

- **The room folder, chosen remotely:** list this PC's drives and folders, make a folder, and choose the day's
  room folder (`/drives`, `/browse`, `/folder/create`, `/folder/set`).
- **Decks in and out:** streamed uploads (`/folder/upload`; `?ifAbsent=1` never replaces), downloads
  (`/folder/file`), delete and rename (`/folder/delete`, `/folder/rename`; a renamed deck keeps its place in the
  queue), and copying a deck from this PC's drives, such as a speaker's USB stick, into the room folder
  (`/folder/import`). A copy-in of a new version of the deck on screen is kept aside for the other PC
  (`/folder/unstage`).
- **The folder listing** carries each deck's SHA-256 fingerprint (computed in the background), and says when the
  folder can't be reached or hasn't been read yet, instead of looking empty.
- **The queue in rundown order** (`/queue/order`).
- **Safety:** nothing replaces or deletes the deck on screen. An upload that stalls for 30 s is cut off, and
  leftover temporary files are cleared when the folder is next read.

Also changed for everyone:
- In Room Control mode, choosing another folder replaces the queue with that folder's decks. Decks added by hand
  stay, and the deck on screen stays until it's cleared.
- Choosing the same folder again no longer queues its decks twice.
- An upload over the deck on screen is refused, whoever sends it.
- An upload whose name matches an existing deck except for letter case or accent encoding replaces that deck.

New files: `legacy/room_files.py`, `legacy/test_room_files.py`.

## 1.7.0 (2026-11-26)

**A background image between talks, and display control from the web remote** (for OnQue Room Control 0.2).

- **Background between talks:** an image shown stretched on the output screen whenever nothing is on air, and
  while a deck is still opening (`legacy/holding.py`, `/holding/*`; also *Background between talks* in
  Settings). Never shown when the output is Windows' main screen.
- **Display on the web remote:** output screen, presenter screen, Presenter View, *Refresh screens* and NDI
  output, as in the window's Display Setup (`/display/*`, `/ndi/set`).
- SlideQueue remembers the output screen, presenter screen and Presenter View across restarts.

## 1.6.0 (2026-11-24)

**SlideQueue looks like CallTime's sibling**: an almost black window, dark grey cards with a hairline border,
and see-through buttons with a thin coloured outline instead of solid red ones. The window, Settings, the
smaller dialogs and the web remote all follow the same rules:

- **Green outline = on screen.** The live deck's whole row, Start, Arm / Reload and Go on the web remote.
- **Blue outline = the next action or what is selected.** Next, Add URL, Apply, Close, tick boxes, the machine
  being driven on the web remote.
- **Red only removes or warns.** The ✕ on a row, errors, DISCONNECTED.

Nothing about how SlideQueue works changes. The colours live in `COLORS` / `TONES` (window, `legacy/ui.py`) and
the `:root` block (web remote, `legacy/web_remote.py`); every button, tick box and drop-down in the window is a
`_Button` / `_CheckBox` / `_OptionMenu`. Also: the grey help texts in Settings no longer run off the right edge.
Design note: `docs/superpowers/specs/2026-11-24-calltime-look-design.md`.

## 1.5.1 (2026-11-23)

**Settings shows its Browse… buttons at every Windows display scaling.** The Settings window was 800 px wide
whatever the scaling, while everything in it grows with it: at 125 % the watch folder's Off button was outside
the window, and from 150 % up both Browse… buttons (watch folder, Chrome profile) were too, so a watch folder
could not be chosen. The window now grows with the scaling (never larger than the screen).

New file: `legacy/test_settings_fit.py` (builds the real Settings window at 100 % to 250 %).

## 1.4.2 (2026-11-18)

**The taskbar shows SlideQueue's icon, not a feather.** The window set its icon only for itself and only at 16 px;
the window class icon — which the taskbar and Alt-Tab use — stayed Tk's default feather. SlideQueue now sets its
icon as the class icon too, with sharp large and small sizes. Running from source also finds `files/` now (the
header logo and icons were missing there).

New file: `legacy/test_icons.py` (reads the real window's icons through Windows: class icon, big and small icon).

## 1.4.1 (2026-11-18)

**Nothing is hidden from a first-time user.**

- **The first launch opens maximised**, so everything shows (two columns on a Full HD screen). After that the
  window opens as it was left: maximised, or at its size and position (kept on screen).
- **A folded panel says what's inside** on its title row: Display setup shows the Output and Presenter screens,
  Add says "paste a link, or drop files on the list", Machines says how many are ticked. Nothing starts folded.
- **"More below" bar:** when the panels don't fit their area, a bar at its bottom names what's out of view
  ("more below: Machines (4)"); clicking it scrolls there.

`legacy/test_layout.py` covers the first launch, the remembered window, the folded summaries and the bar.

## 1.4.0 (2026-11-18)

**The deck list stays visible on a Full HD screen.** On a 1080p screen the list was squeezed out: the panels
around it (Display setup, the Add box with its drop zone, and the Machines panel from 1.3.0) left it about 200 px
with no other machines, 30 px with two machines, and nothing with four machines or at 125 % Windows scaling.
Now:

- **Two columns when the window is wide** (1400 px or more, e.g. maximised on Full HD): the panels on the left,
  the deck list on the right at full height. Narrower windows keep one column, panels above the list.
- **Drag the divider** between the panels and the list to give either more room. The list always keeps room for
  at least 4 decks; if the panels don't fit, their area scrolls.
- **Fold any panel** (Display setup, Add, Machines) to its title row with the ▾ / ▸ button.
- The divider position (for each layout) and the folds are remembered between launches.
- The Machines panel now sits with the other panels, and each machine uses two lines so its controls fit the
  narrow column. Files can still be dropped on the deck list.

**New icon** for the app, the window, the tray and the installer.

New file: `legacy/test_layout.py` (builds the real window: two columns when wide, list >= 4 decks with 4
machines in one column, folding, remembered folds and divider, layout follows the width, machine controls fit).

## 1.3.3 (2026-11-17)

**Numbered decks queue in number order.** A deck whose file name starts with a number ("1 Intro",
"02_Talk", "10. Closing") now takes its place by that number, however the decks arrive: uploads from
the web remote that finish in any order, a batch dropped into the watch folder (Windows lists
"10" before "2"), or files dropped on the window. Decks without a number still go to the end, and
the ones already queued keep their order. A new numbered deck never goes in front of the current
deck, so Next still reaches it. The watch folder list on the web remote is in the same order.
(`legacy/playlist.py`, `legacy/watch_folder.py`, `legacy/sq_core.py`)

New file: `legacy/test_number_order.py`.

## 1.3.2 (2026-11-17)

**Web remote: the machine tabs keep their shape.** With a long queue, the strip of machine tabs at
the top of the page was squashed: each tab was shorter than its two lines, and the "LIVE · deck"
line ran over the tab's border. The strip now keeps its full height and the queue list scrolls
instead. (`legacy/web_remote.py`)

## 1.3.1 (2026-11-17)

**The presenter view stays on the Presenter screen.** With PowerPoint, the presenter view opened on
the right screen, then a second later jumped onto the slides display, whatever Presenter screen was
set. SlideQueue told the slideshow and the presenter view apart by their window class, and in this
PowerPoint the presenter view has the slideshow's class, so both were sent to the Output screen.
SlideQueue now asks PowerPoint which window is the slideshow and sends only that one to the Output
screen; PowerPoint's other show window goes to the Presenter screen. Other programs' windows are
never moved.

New file: `legacy/test_presenter_view.py` (pretend windows, no PowerPoint: a presenter view of
either class, another program's window, PowerPoint giving no slideshow handle).

## 1.3.0 (2026-11-07)

**Slide number follows the presentation.** A slide moved in PowerPoint itself (clicker, keyboard,
mouse) or in the PDF window now updates the web remote and the window's footer. PowerPoint is read
four times a second while it is idle; the PDF window reports every page turn. Google Slides still has
no slide counter.

**Control several SlideQueues from one.**

- Every SlideQueue whose web remote is on LAN announces itself (UDP 8761); the others list it under
  Machines. Networks that block that can add a machine by address (Settings > Machines).
- Web remote: a strip across the top shows every machine (live deck, slide n/N, reachable or not).
  Tap one to drive it with the whole page (queue, folder, upload, slides). Tick machines and switch on
  "Send to ticked": the slide, Go, Next and Disarm buttons then go to all of them at once.
- The page relays to the other machines through the SlideQueue that served it, so a phone only needs
  to reach one PC, and the other machines' token stays in that PC's settings.
- Window: a Machines panel (each machine with its own slide, Next, Disarm and Open buttons) and
  "Footer buttons also go to the ticked machines".
- Settings > Machines: this PC's name, find on the network, token for the others, add by address.

**Window:** opens tall enough for its contents on high-DPI screens (the footer or the playlist used
to be cut off), and the footer shows the live slide number.

New files: `legacy/fleet.py` (finding and driving the other machines), `legacy/test_machines.py`
(two SlideQueues in one process: discovery, tokens, relay, local slide moves, sending to several).
