# SlideQueue changes

## 1.16.0 (2026-12-28): SlideQueue for Mac, Work alone, saved views to the backup, About links

Everything new since 1.15.0, the last published version. Windows and Mac are built from the same commit and
carry the same number.

**About the number.** The builds that were tried while this was being made were numbered 1.16.0 to 1.19.0;
none of them was published, and this entry replaces their four entries. From now on the version is the number
after the last published one and stays there until it is published. A build that is handed over to be tried
is told apart by its **build number** instead: About says "Version 1.16.0, build 12", `/status` has `"build"`,
and the installers are named `SlideQueue_Setup_1.16.0_build12.exe` and `SlideQueue-1.16.0-build12-arm64.dmg`.
On Windows the build is the fourth number of the program's file version; Windows' list of programs shows
1.16.0.

**What is published carries the version alone.** The build that goes out is built
with build number 0, and then nothing shows a build: About says "Version 1.16.0", the files are
`SlideQueue_Setup_1.16.0.exe` and `SlideQueue-1.16.0-arm64.dmg`, the program's file version is 1.16.0.0 (a
Windows file version always has four numbers) and the Mac bundle's second number is 1.16.0. These are the
names and numbers 1.15.0 had.

For build 5 the program's properties in Windows read "1.16.0.5" twice (file version and product version). From build 8 on the
product version of a build that is tried reads "1.16.0 build 8"; the file version keeps its four numbers.

### Work alone (main and backup)

Each machine has its own switch, **Work alone**, in the window (a tick next to the machines, a "WORKS ALONE"
badge), on its web remote and in Companion (module 2.1.0).

- While it is on, the machine takes no live command from another SlideQueue (next, previous, go to, put on
  screen, clear, queue changes): the other machine is told "this machine works alone: it takes no commands
  from other machines" and shows it against that machine's name. The machine also stops sending its own
  presses to the others.
- Its own window, clicker, web remote, Companion and OSC go on working as before. So does OnQue Room Control:
  it is not another SlideQueue, and its code was not changed.
- Only the machine itself can turn the switch: another machine cannot switch it on or off.
- The switch stays as set after a restart. Turning it off changes nothing on air.
- Losing the other machine never holds up a press: sending to the others happens beside the live action,
  not before it.
- A relayed command is told from a direct one by the sender's id, which SlideQueue has sent since 1.9.1. A
  machine older than that cannot be told apart from a direct command, so it is not refused.
- Tried with two SlideQueues: the main dropping out in the middle of a show and coming back, the backup
  working alone meanwhile.

### Saved views go to the backup

A saved Presenter View is kept in SlideQueue's settings file on that computer, under the deck's file name.
From this version on, a press of Save view also sends that deck's saved values (never the settings file,
never a "save now" command) to the machines ticked in the window.

- The other machine keeps them under the same deck name and uses them the next time that deck goes on air.
  A deck that is on air there is never touched: it gets the view the next time.
- On Windows, PowerPoint's pane sizes are only known when the deck comes off air, so the entry is sent
  again then.
- The log says for each machine whether it was kept and, if not, why: not reachable, an older SlideQueue,
  a view that only the other system can use.
- What crosses between Windows and a Mac: PDF and Google Slides views. PowerPoint's views do not (the two
  PowerPoints measure differently), and Keynote's go from one Mac to another.
- If both machines saved the same deck: the press of Save wins on the machines it reaches. When machines
  meet again later (one was off, or is ticked later) each sends what it has and the newer save is kept.
  A view that was received is never passed on again.
- It works while a machine works alone as well: views are kept, never applied to a live deck.
- The same access rules as every other command (token, own room); what arrives is checked value by value.

### About

"Request a feature or report a problem" opens the project's GitHub issues, with support@onque.io beside it,
and "Support these tools" opens the Ko-fi page. Both open in the browser only when clicked; nothing is shown
on the presenter screen, the output or the web remote, and SlideQueue makes no network call for them. The
version line also says which build it is.

### SlideQueue for Mac (Apple Silicon)

**SlideQueue runs on a Mac**, built from the same code as on Windows.

- **Keynote files (`.key`)** play in Keynote, on exactly the chosen screens. **PowerPoint files** play in
  PowerPoint, with Presenter View or without it, or, with Settings > General > "Play PowerPoint files with:
  Keynote", in Keynote. Go to slide works with both.
- **Google Slides** play full screen in a warm Chrome, Google's speaker window full screen on the Presenter
  screen. **Web pages and link files** (`.html`, `.url`) are shown like any web deck, as on Windows.
- **PDFs** cover the whole screen, menu bar included, and have what 1.13.0 to 1.15.0 added: the presenter
  screen with notes, Save view for it, and the fade between pages.
- The queue, web remote, OSC, Companion, Machines, the background between talks and OnQue Room Control are the
  same code as on Windows; `/status` and the network beacon now say `"platform": "mac"` or `"windows"`.
- On a Mac SlideQueue lives in the Dock (no tray): closing the window hides it, a Dock click shows it, ⌘Q quits.
- Permissions macOS asks for: Automation (PowerPoint, Keynote, System Events), Accessibility, Full Disk Access
  (Keynote's screens and its presenter display), Screen & System Audio Recording (NDI output), Local Network.
  Settings > Permissions says what each is for. Builds are signed with the same certificate, so
  the permissions survive updates.

**One rule for what is a deck.** A `.key` file is a deck on a Mac and a file like any other elsewhere
(`playlist.file_type`): on Windows it is listed in the room folder and never queued, and adding one by hand is
refused with "Keynote files play on a Mac". On a Mac a `….key` package folder counts as one deck.

**How it behaves on a Mac, where a Mac differs.**

- **Go to slide in PowerPoint.** PowerPoint for Mac takes no typed characters in its show, so SlideQueue presses
  the digit keys, waits until PowerPoint is in front before it does, and reads the show back: if it is not on
  that slide, it presses the number once more. Tried with the ABC keyboard layout only.
- **With Presenter View, PowerPoint's show is started with a key** (Option+Return), and a key goes to whatever
  program is in front. The key is pressed only with PowerPoint in front; if another program took the front in
  that moment (for example SlideQueue's own Chrome, just after SlideQueue was started), SlideQueue brings
  PowerPoint in front and tries again. Who is in front is asked in the very step that presses the key, so
  no other program can take the front between the question and the key.
- **PowerPoint without Presenter View.** With Presenter View off in SlideQueue, PowerPoint plays the deck in a
  window, and SlideQueue puts that window on the Output screen and makes it full screen there: the slides
  alone on the Output, no Presenter View, the other screens left as they are. (PowerPoint's own show without
  Presenter View puts the slide on every screen, so SlideQueue does not use that one.) Next, previous, go to
  slide and the clicker work as with Presenter View, with any program in front. When the show ends by itself
  (Esc, or Next after PowerPoint's "end of show" screen), PowerPoint's editor is put back where it was, so it
  does not stay on the Output; when SlideQueue closes the deck, it closes it straight from the show. To know:
  macOS makes a window full screen on one screen alone only while "Displays have separate Spaces" is on
  (System Settings › Desktop & Dock; it is on unless someone switched it off), and a Mac set to keep the menu
  bar in full screen keeps that strip above the slide. If the window cannot be made full screen, SlideQueue
  says "PowerPoint's show is in a window" with the reason, and the show still plays.
- **How long a PowerPoint start takes** (built app, two screens, the test deck, PowerPoint already running;
  from the press until the slide is on the Output screen, then until SlideQueue says LIVE). With Presenter
  View: 1.8 to 3.8 s and 2.5 to 4.6 s for a deck put on air 2 seconds after SlideQueue starts, 1.5 s and 2.1 s
  later in the run, 2.1 s and 2.7 s straight from one deck to another. Without Presenter View: 1.5 to 1.7 s
  and 2.7 s right after the start, 1.3 s and 2.3 s later in the run.
- **A correction.** Until build 6 these notes said that PowerPoint answers macOS's System Events about 5
  seconds late around a show's start, that the first show after SlideQueue starts took 26 seconds before a
  fix and 5 to 12 seconds after it, and that the first show without Presenter View took 4.6 s. All of that
  was measured with a brake of the test's own making: the test asked System Events every 2 seconds whether a
  security dialog was up, that question takes 3 seconds, and System Events answers one question at a time, so
  SlideQueue's own questions waited behind it. Measured again without it (the times above), with SlideQueue
  alone, 246 of 246 questions to System Events were answered in about 0.1 s in the first 50 seconds after its
  start. What stays from that work is sound on its own: the start key is pressed in the step that checks who
  is in front, and SlideQueue waits up to 15 seconds for an answer from System Events, because another
  program can hold System Events up in just this way; an answer that comes late while a deck opens is "not
  yet", not a failed open.
- **Left to right.** As on Windows since 1.10.3, every PowerPoint deck is shown left to right. Measured with
  PowerPoint 16.118: in the show of a deck saved right-to-left the right arrow went back a slide and the left
  arrow forward. SlideQueue switches such a deck to left to right as it opens it, before the show starts; the
  file is never changed, a deck that is already left to right is left alone, and a PowerPoint that refuses
  does not stop the show. Keynote needs nothing: it played the same file with the arrows the usual way round.
- **The clicker with another program in front.** SlideQueue hears the clicker's keys while another program is
  in front, and Esc clears a web deck, as on Windows. macOS asks for Accessibility for this (System Settings ›
  Privacy & Security); Settings › Clicker says so until it is allowed, and no restart is needed afterwards.
  Ctrl+Shift+N works the same way.
- **Keynote with another program in front.** With one screen, Keynote hides its show when another program
  comes in front and then refuses "next" and "previous" (measured: "No window"). SlideQueue then moves the
  deck by slide number instead, so the clicker, the web remote, Companion and OSC still turn the slide; a
  slide's builds are not played one by one in that state. With Keynote in front nothing changes.
- **Without Full Disk Access, SlideQueue says so.** macOS 27 accepts the change to Keynote's screens, answers
  that it worked and changes nothing; SlideQueue reads the setting back and shows its "needs Full Disk Access"
  notice. The show still plays, on Keynote's own choice of screens.
- **Sign in to Google from Settings.** The Chrome window opens on SlideQueue's own profile; closing the
  window ends it (on a Mac closing a window does not end Chrome, so SlideQueue watches for the window and
  then quits that Chrome properly). Not possible while a Google Slides deck is on screen.
- **Import from a drive (OnQue Room Control).** A Mac lists its drives: the startup disk, sticks, other disks
  and network shares under /Volumes, with name, kind and free space. macOS's own volumes and files hidden in
  Finder are not shown.
- A file sent to a Mac with a Windows path in its name keeps only the file name.
- In Settings each screen picker's label sits above its picker on a Mac, so the screen's name is not cut. The
  empty queue says "Drop PowerPoint, Keynote or PDF files here, or add a link."

**NDI output on a Mac.** Settings > NDI output is on a Mac too, with the same two sources as on Windows:
"SlideQueue Audience" (the output screen of Display Setup, with the system audio) and, when asked for,
"SlideQueue Presenter View". They follow Display Setup as on Windows, and the web remote switches them too.

- The screen is read with Apple's ScreenCaptureKit, at up to 1920×1080 in the screen's own shape, 30 pictures
  a second; the same reading delivers the system audio. The pictures go to the NDI runtime that is on the Mac:
  SlideQueue does not carry it, as on Windows. It is looked for where `NDI_RUNTIME_DIR_V6` points, in
  `/usr/local/lib` (where NDI's own runtime installer for Mac puts it) and inside NDI Tools' programs in
  /Applications. Without it the page says so and has a button to NDI's download.
- **It needs Screen Recording** (System Settings > Privacy & Security > Screen & System Audio Recording): macOS
  gives no other way to another program's picture. SlideQueue asks for it when NDI is switched on, never
  before. macOS then shows its own message, once, and lists SlideQueue on that page. Until it is allowed NDI
  does not start and the page says where to allow it; macOS gives this permission to a program as it starts,
  so SlideQueue is quit and opened again after allowing. With NDI left on and the permission missing,
  SlideQueue starts as usual and says so once in the log. Everything else works without it.
- **macOS asks again about once a month.** Since macOS 15, a program that reads the screen without macOS's own
  window picker is asked again roughly every month ("… is requesting to bypass the system private window
  picker and directly access your screen and audio", with "Allow For One Month"). Apple documents no way
  around it for a program like this one: there is an entitlement for remote-desktop programs, given by Apple
  on request, and a setting for managed Macs (`forceBypassScreenCaptureAlert`). Can it come up in the middle
  of a show? Every report that was found ties it to the moment a reading of the screen starts, none to one
  that is already running; Apple says nothing either way, and it cannot be tried here without waiting a
  month. So SlideQueue starts the reading of a screen once, when NDI is switched on or SlideQueue starts, and
  keeps it running through the show: while a deck opens it only stops sending (on Windows the capture itself
  pauses). A new start happens only when the output screen is changed, NDI is switched off and on, or the
  screen drops out. The page says: start SlideQueue with NDI on before the show, and answer the question then.

**Permissions on a Mac.** The rule from now on: when macOS wants a permission for a feature, SlideQueue has
the feature and asks for the permission; it says what access is given and what does not work without it; and
everything that does not need the permission keeps working. Settings > Permissions (on a Mac only) lists the
five that SlideQueue uses. For each: what the access is, what SlideQueue does with it, what does not work
without it, whether it is allowed, and a button to its page in System Settings.

- **Automation**: opening Keynote and PowerPoint decks and driving their shows. Without it those decks do not
  play; PDFs, Google Slides and web decks do.
- **Accessibility**: the clicker and the shortcuts with another program in front, PowerPoint's Presenter View,
  putting a show on the chosen screen. Without it those do not work; the buttons in the window and the web
  remote still move the slides.
- **Full Disk Access**: the screens Keynote plays on and Save view for Keynote, because Keynote's settings are
  behind it. It is the widest of the five, and the page says so. Without it Keynote plays on the screens
  chosen in Keynote itself.
- **Screen & System Audio Recording**: NDI output. Without it NDI does not work.
- **Local Network**: the other SlideQueues, Room Control, and NDI receivers on other computers.

Whether a permission is allowed is read without asking macOS for anything. For Full Disk Access that is done
by trying to open macOS's own list of permissions, never Keynote's files (reading those without the permission
puts a macOS box on the screen). For Automation and Local Network macOS only tells by asking, so the page says
"macOS asks the first time it is needed". The text in macOS's Local Network question now mentions NDI.

### Save view for every deck with a presenter view, on both systems

Windows behaves as in 1.15.0. New: PowerPoint, Keynote and Google Slides on a Mac.

| Deck | Windows | Mac |
|---|---|---|
| PowerPoint | both panes and the notes text size (1.11.0) | both dividers and the notes size (new) |
| Keynote | not played on Windows | the whole presenter display layout (new) |
| Google Slides | the notes window's divider and text size (1.12.0) | the same (new) |
| PDF | the presenter screen's dividers and text size (1.13.0) | the same |
| Canva, Claude and other links | no presenter view, no Save view | the same |

**PowerPoint on a Mac.**

- While the deck is on air, its row in the queue (and the web remote) offers Save view. It keeps Presenter
  View as it is at the press: the divider between the current slide and the right column, the divider between
  the next slide and the notes, and the notes size (PowerPoint's 67 to 333 %). It is kept under the
  presentation's name, with the same three days' grace as every saved view.
- **The deck gets its view back** each time its show comes up: a moment after the deck is live, the dividers
  move and the notes size is set. The show does not wait for it.
- **A deck with nothing saved does not inherit the last one's.** PowerPoint for Mac stores nothing of this, but
  it keeps the left divider and the notes size from one show to the next while it stays open. Once one deck in
  the queue has a saved view, every other PowerPoint deck is given the view PowerPoint had when SlideQueue
  first saw it in this run. A queue with no saved view is left to PowerPoint.
- **A view saved on a larger screen** can ask for a place PowerPoint does not take: under a certain width it
  folds the current slide's pane away. SlideQueue then puts that divider back where it was, applies the rest
  and says "The saved view does not fit this screen: PowerPoint took only part of it".
- The dividers are kept as shares of the way they can go, not as pixels. A view saved on a Mac is not used on
  a PC, nor one saved on a PC on a Mac: the two PowerPoints lay Presenter View out differently.
- It goes through Accessibility, which go to slide already needs. Without it, Save view and the notice say
  "SlideQueue needs Accessibility".

**Keynote on a Mac.**

- Keynote has one presenter display layout for every deck and keeps it in its settings: which items are
  shown (current slide, next slide, notes, clock, timer, ready-to-advance), the notes size and dark notes,
  and the place and size of each item once one was moved in Customize Presenter Display.
- **Save view** on a Keynote deck (a `.key` file, or a PowerPoint file while Settings plays those with
  Keynote) keeps that whole layout under the presentation's name, exactly as Keynote wrote it.
- **The deck gets it back:** SlideQueue writes it into Keynote's settings before the deck's show starts, as
  it does for Keynote's screens.
- **Keynote gets its own layout back** when that deck comes off air, so a deck with nothing saved, and Keynote
  used by hand, find the layout that was there. The same after a Save view: from the press on the layout is
  that deck's, and Keynote gets back the one the show started with. Keynote's own layout waits in a file
  meanwhile (`keynote_own_view.json` in SlideQueue's folder), so it is given back even after a SlideQueue
  that was cut short in the middle of a show.
- It needs what choosing Keynote's screens needs: Full Disk Access. Without it Save view answers "SlideQueue
  needs Full Disk Access for Keynote's presenter display", and the show plays with Keynote's own layout.
- With one screen Keynote shows no presenter display: nothing is read or written, and Save view answers
  "Keynote shows its presenter display on a second screen".
- A PowerPoint file keeps one view per program: the one saved while PowerPoint played it and the one saved
  while Keynote did.

**Google Slides on a Mac.** The same as on Windows since 1.12.0: Save view keeps the divider and the text size
of Google's speaker notes window, and the deck gets them back once the window is up. The page's part is the
same code as on Windows; the Mac's Chrome show hands it the window.

### Fixed on Windows

A copy-in (OnQue Room Control, from a drive) over a deck of the same name failed now and then with "in use:
clear the screen first" although nothing was on screen: SlideQueue was reading that deck for its fingerprint
in that moment, and Windows does not replace an open file. The copy-in now waits up to 4 seconds for it. A
file that stays open (PowerPoint has it open by hand) is still reported as in use.

### Faster on Windows (build 7)

SlideQueue's windows took too long to come up on Windows. Measured on 2026-12-27 on a
PC with a 3840x2400 screen at 150 % and a second screen, with a copy of SlideQueue run from source beside the
installed one (own settings folder, three starts or more for each number).

**The first PowerPoint deck after SlideQueue starts.** Its slide was on the output screen 5.4 to 7.0 s after
Arm and it was LIVE after 9.5 to 10.1 s; every later deck took 0.7 to 1.4 s and 2.6 to 3.5 s. Now the first
deck takes 1.0 to 1.9 s and 2.3 to 4.3 s. Two causes:

- PowerPoint was started only when the first deck was armed. It is now started in the background as soon as
  a PowerPoint deck is in the queue (no window, nothing shown; a PC without PowerPoint just notes it).
- That alone did not help, and this was the larger part: whenever a deck was closed, and before every deck
  was opened, SlideQueue asked PowerPoint to hide its window. PowerPoint refuses ("Hiding the application
  window is not allowed"), and SlideQueue took the refusal for a PowerPoint that had died and let go of it.
  Let go of, a PowerPoint that has shown nothing yet quits (2.5 s), so the first deck started it a second
  time. SlideQueue no longer asks, and keeps hold of PowerPoint from one deck to the next.

Two things that follow from keeping hold of it:

- Closing SlideQueue now quits the PowerPoint it used. Before, PowerPoint stayed open with an empty window
  once a deck had been played. Closing waits up to 4 seconds for that.
- It quits PowerPoint only when nothing else is open in it. There is one PowerPoint per PC, so a
  presentation the operator opened by hand is in the same one; that is left open, and so is PowerPoint.

**SlideQueue's own window.** It appeared about 3 s after the start and was then frozen for 4.2 to 4.7 s:
SlideQueue started without telling Windows that it handles each screen's scaling itself, built the window at
100 %, was switched over a moment later (by the NDI check), and every widget of the window was resized to
150 %. 1.15.0 did the same. Windows is now told before the first window exists, so the window is built once,
at the screen's scaling: it answers 3.5 to 4.4 s after the start instead of 7.1 to 7.9 s. On a screen at
100 % nothing was resized before, so nothing changes there. The window looks the same (compared picture by
picture: 57 of 3.8 million pixels differ), and text given in points (the PDF presenter screen's notes) keeps
its size.

- Found with that: the queue's scrollbar could keep its thumb, a grey bar the height of an empty queue. While
  the window is laid out the list reports once that only part of it is in view and does not report again.
  The resize after every start used to cover this up. A scrollbar that shows its thumb now checks a few times
  a second that it still should.

Not changed: after the slide is on the output screen, SlideQueue takes about 1.5 to 2.4 s more to say LIVE
with Presenter View on (it waits for Presenter View and puts it on its screen), 0.4 to 0.6 s with it off.

Not changed either, measured and left alone: Settings. It opens in 1.3 to 1.4 s the first time and 1.0 to
1.4 s after that (1.15.0: 1.4 to 1.6 s and 0.8 to 1.0 s), a page of it comes up in 0.02 to 0.34 s, and it
closes in about 0.3 s.

### Save view from another machine's web page (build 7)

The web remote changed the Mac's slides but answered "not found" to Save view. The
page was the PC's, looking at the Mac. The PC passes that page's commands on to the other machine, and Save
view was missing from the list of commands it passes on, so the PC itself answered 404. It is passed on now.
It is still never sent to several machines at once: each has its own screens. The fix is in the machine
whose page is used, here the PC; the Mac's own page (build 6) already saved the view.

### Quit on a Mac: SlideQueue came back (build 8)

SlideQueue on a Mac would not quit: after every Quit it came back. The Mac's
log shows it: build 6 was quit at 18:03:07 and a new SlideQueue process was there 0.3 s later, six times in a
row. Reproduced the same evening with build 6 in a scratch home, quit from its own menu: the process that
came back had the arguments `-B -S -I -c from multiprocessing.resource_tracker import main;main(6)`.

The library that drives SlideQueue's browser (undetected_chromedriver) makes a multiprocessing lock. For that,
Python on a Mac starts a small helper of its own (the "resource tracker") by running its program again with
those arguments. In the built app that program is SlideQueue, which did not look at the arguments and started
as SlideQueue. While the app ran, that copy found the one-copy lock taken and left at once (so the helper
never ran at all). At Quit the lock had just been let go of, Python asked for its helper once more to clear
its own lock away, and this time the copy stayed, with its own browser. Every built Mac app since the browser
was added did this; no Mac build was published. Windows has no such helper.

- `main.py` now hands Python's helper starts over before it loads anything else
  (`multiprocessing.freeze_support()`, where the app builder does the helper's work and exits). In the built
  app the helper is now a real helper: it runs beside SlideQueue and ends with it.
- A start of the built program with interpreter arguments (`-c`, `-m`) is never a start of SlideQueue,
  whoever asks: no lock, no window (`legacy/test_mac_quit.py`).

A copy that came back and was then ended with Force Quit left its browser behind (a Chrome window on
SlideQueue's own profile, and its chromedriver): quit that Chrome by hand once.

### SlideQueue asks for macOS permissions ahead of the show (build 9)

Save view for Keynote answered in a rehearsal that SlideQueue needs Full Disk Access, and giving it meant
closing the presentation first. SlideQueue now asks for what it needs ahead of the show.

- **SlideQueue's own pop-up, when the need comes up.** As soon as the queue or the settings need a permission
  that is missing, SlideQueue says so in a window of its own: the permission's name, what SlideQueue uses it
  for, what does not work without it, and one button. Accessibility is looked at as SlideQueue starts (the
  clicker and the shortcuts); Full Disk Access when a Keynote deck comes into the queue (or a PowerPoint file
  that Keynote plays); Screen & System Audio Recording when NDI output is on. Once a run for each, and never
  while a deck is on air: then it waits until the deck is off. "Later" closes it until the next start, "Don't
  ask again" is remembered, and Settings › Permissions has all of them at any time (there too the button
  asks macOS for a permission that is not allowed and has a box). The window looks again every two seconds
  and closes by itself once everything is allowed.
- **The button asks macOS where macOS has a box of its own** (Accessibility, Screen Recording). **Full Disk
  Access has none**: Apple's engineers, "There is no API for Full Disk Access. It must be enabled by the
  user". There the button opens the exact page in System Settings, where SlideQueue is already in the list,
  and the window says that macOS may want SlideQueue quit and opened again, and to do that before the show.
  Automation and Local Network are asked for by macOS itself the first time they are used.
- **Keynote's presenter display without Full Disk Access: no.** Keynote's settings are in its own container.
  The other door macOS has, its "would like to access data from other apps" box, was tried on 2026-11-21 (it
  came up at every read, also after Allow) and gives nothing at all on macOS 27: measured 2026-12-27 on the
  build Mac (27.2), a program without Full Disk Access gets an empty list for Keynote's settings and no box.
- **Fixed with this: Settings › Permissions said "Not allowed" for Full Disk Access on macOS 27 whatever was
  allowed.** SlideQueue told by opening the user's permission list, a file that macOS 27 no longer has. It
  now also tries the Mac's own list in /Library, which is there on every macOS: on 27.2 it opens for a
  program with Full Disk Access and is refused for one without (both measured).
- Not known yet: whether Full Disk Access given while SlideQueue runs works without quitting it. SlideQueue
  reads Keynote's settings with a new helper process each time, so it may; only trying it on a Mac tells.

### Google Slides on a Mac: Next and Previous, Save view, never the editor (build 9)

With build 8 on a Mac a Google Slides deck opened and changed slides, but Save view and Left and Right did
not work. Three faults, each reproduced before it was fixed.

- **Next went back and Previous went forward when Google's page is in Hebrew.** The Mac sent the arrow keys,
  and Google swaps them in a right-to-left page (a page in Hebrew: language "iw", right-to-left). It now sends
  Page Down and Page Up, which Windows has done since 1.9: forward and back in every language. Other web
  pages still get the arrows. Measured on Google's page in Hebrew: Left went forward, Right went back, Page
  Down forward, Page Up back, a slide number and Enter went to that slide.
- **A saved view did not come back: the divider returned to the middle.** Google's speaker notes window puts
  its divider back in the middle once, about 0.2 s after its content appears (16 of 16 openings measured;
  nothing else moves it afterwards, a resize included). SlideQueue set the saved view the moment the window
  was there, so the divider was undone, or stopped half way when Google's move fell between two steps (that
  was read as "the window does not take this place"). The text size was not affected. A view now counts as
  set once it has stayed for 0.6 s; if the window moved it, it is set again (up to three times), and a step
  that did not land is tried once more before it counts as refused. With the code as it was, the divider was
  lost in 10 of 12 openings; with the fix, in 0 of 36 on the PC's Chrome and 0 of 12 on the Mac's Chrome
  (159, hidden, a public test deck with notes, the page in Hebrew). The same code sets the view on Windows:
  the fix is there too. Whether Windows lost views was not measured; its notes window is opened another way
  and is older by the time the view is set. Setting a view takes about 0.7 s longer, after the slide is up.
- **Google's editor on the Output.** On a Mac the deck is opened as Google's editor page, and Presenter view
  is started from Google's Present menu. With Presenter View off nothing started the show, so the Output
  showed the editor (the slide list, the toolbar), and Next and Previous did nothing useful; the same when
  Google's speaker window did not open. Both now open the deck as its slideshow (the "/present" address, as
  Windows does), never the editor.
- Seen once and not explained: SlideQueue's own Chrome on a Mac showed that deck in Google's
  editor on the Output, with no speaker window, 13 minutes after a Save view had worked. The show may have
  ended (past the last slide, or Esc in Chrome: Google then goes back to its editor), or the speaker window
  did not open when the deck was opened again. The third fix covers the second; the first is how Google's
  show ends when it is started from the editor.
- Tried on the Mac's real two screens from the source code (build 10, a test copy under its own name,
  the public test deck): the deck on the Output with Google's notes on the built-in screen,
  Next, and the same with Presenter View off. The built app was tried the same way (a packaged twin of
  build 10, see below). Not tried: a deck that needs a Google sign-in, the clicker.

### Build 9 closed at every start on a Mac; the Mac's menu bar above a Google slide (build 10)

Build 9 closed at every start on a Mac, and with build 8 the Mac's menu bar showed above a Google slide.

- **Build 9 on a Mac closed within a second of every start.** The new permission code in the app's start-up
  read "started hidden at login" nine lines before the line that sets it. It sat in the Mac-only part, so
  the PC's tests never ran it, the Mac's tests never start the whole app, and build 9 was handed over without
  having been started on a Mac, because another copy was open there. The Mac's log shows it: three starts,
  each ended with an error after 0.9 to 1.9 s (and one more that ended at once only because build 8 was
  still open). Windows was not affected. Fixed, with a test that reads the start-up code on any system
  (`test_app_start_order.py`: nothing is read before it is set). And build 10 was started on the Mac before
  it was handed over: from the source code, with its window and hidden as at login, under a one-copy name of
  its own so that it could run beside the other copy; both came up and answered as build 10. Then the packaged
  app: a twin of build 10 built from the same code with only that one-copy name changed, started beside the other
  copy with a scratch home. It answered after 2.0 s as build 10, showed its window, showed the permission
  pop-up when a Keynote deck was added (not clicked), put the Google test deck on the Output at the full
  800 x 600 with the notes on the built-in screen, took Next, and was still running when the test ended it.
  The build 10 file itself was not started there (the other copy holds the real one-copy name).
- **The Mac's menu bar above the slide.** A Mac can be set to keep the menu bar in full screen. Chrome's full
  screen obeys that: "Chrome File Edit View ..." stayed above a Google or web deck on the Output, 30 px of
  it, and the slide sat lower (pictures of the Output taken before and after). PowerPoint, Keynote and PDFs
  cover the bar themselves. SlideQueue's Chrome is now started with that one setting as a launch argument:
  it holds for that Chrome only, nothing is written to the Mac's or to Chrome's settings, and the everyday
  Chrome is as it was. After: the page is the whole Output (800 by 600 of 800 by 600, was 800 by 570), no
  bar, Presenter View on and off.
- Still there, not changed: for the first seconds of a Google deck with Presenter view, Chrome shows its own
  "To exit full screen, press and hold esc" note at the top of the Output (Google's show asks Chrome for
  full screen itself).

### Left and Right in Google Slides; Chrome and the menu bar on the Output after a deck is cleared (build 11)

On build 10, Chrome stayed on the Output of a Mac after a deck was cleared, even with a background chosen,
and Left and Right in Google Slides were still wrong on Windows.

- **Left and Right in Google Slides, Windows and Mac.** Build 9 made SlideQueue's own Next and Previous go
  the right way on a Mac (Windows already had that). What was still wrong is the arrow keys themselves: an
  arrow pressed with the show in front (the keyboard, a clicker that sends arrows) goes straight to Google's
  page, and in a right-to-left page (Hebrew) Google takes Right as back and Left as forward. So the
  presenter's "forward" went back, while the same key went forward whenever another program was in front
  and SlideQueue moved the slide, and to the ticked machines. Measured on Google's page: reversed in the
  slideshow page, in the show inside Google's editor and in the notes window; Page Down / Up are right in
  every language; Google chooses the language itself (`hl=` is ignored) and changing the page's direction
  afterwards changes nothing. Now Right is next and Left is previous, as for every PowerPoint deck: the page
  turns an arrow into the Page key. The arrow is let through unchanged when the page does not take the
  Page key, so a key is never lost; a text box, a left-to-right page and Google's editor keep their arrows.
  Google's notes window needed two more things: it is an empty page when it opens and the show writes its
  own page into it a second later, which wipes key listeners, so the page puts its listener back by itself,
  and the script is also set for whatever page a window loads next. Canva and Claude decks are not touched.
  Tried: on Google's real page in a Chrome with no window (PC), through the Windows and the Mac code path,
  every place, at once and 5 s later; in Chrome on pages of the test's own (`test_google_arrows.py`, 11
  cases); and on the Mac's real screens with real key presses into the show: 1, 2, 3, 4, 3 for Right, Right,
  Right, Left. Not tried: in SlideQueue's own window on Windows, a real clicker, real keys in the notes
  window on the Mac's screens.
- **Chrome's window stayed on the Output after a Google deck was cleared (Mac).** macOS drops a minimize
  that arrives while a window is still leaving full screen, 0.6 s on macOS 27.2. SlideQueue sent it at once:
  the empty Chrome window stayed on the Output, 3 clears of 3 (also with build 8's behaviour, 2 of 2: older
  than build 10). Chrome reports the same window state whatever the window does, so macOS's own window list
  is asked: the minimize is sent again every 0.2 s until no window of SlideQueue's Chrome is on a screen
  (5 s at most). After: gone 5 clears of 5, Presenter View on and off; a clear takes 2.0 s, was 1.3 s.
- **The Mac's menu bar above the background.** With a background chosen, "Chrome File Edit View ..." was
  above the picture after a clear: the background window sat at the ordinary window level and the Mac shows
  its menu bar on every screen (level 24). It is now lifted just above the menu bar (25) each time it
  shows, in its own Space only. A deck still opens above it: the PDF slides are at 1000, Chrome's and
  PowerPoint's shows are full-screen Spaces of their own; all three tried on the real Output, live after
  2.6 s, 0.3 s and 3.4 s. A side effect on a Mac: another program's ordinary window on the Output screen is
  now behind the background between talks.
- Seen and not changed: the PDF slides window has rounded corners on macOS 27 (about 6 px, what is behind
  shows in them); with SlideQueue started hidden, the background is not up until the first change in the
  queue (both older than this build).

### A show that ends by itself; Google Slides slow under the background; "Open" went to 0.0.0.0 (build 12)

On build 11: with a background set, Google Slides took long to appear on a Mac; the background did not
come back when a PowerPoint, PDF or Keynote show ended; and "Open" on another machine's row opened 0.0.0.0.

- **A show that ends by itself (Windows and Mac).** Esc in PowerPoint or Keynote, a click past the last
  slide, Esc in the PDF window on Windows, the deck or the program closed: the show is over in that program
  and SlideQueue was not told. The deck stayed LIVE, and with it the background between talks stayed hidden:
  the Output was left on the desktop. A web deck was the one kind where Esc did clear the deck. Seen on Windows
  and on a Mac: the queue said a PowerPoint deck was LIVE (on the Mac "12 of 12", which is how an
  ended show reads) with no show on any screen. Now the players say "show_ended" and the core clears the
  deck exactly as Disarm does: PowerPoint on Windows when PowerPoint itself says no slide show runs (or is
  gone; a PowerPoint that is only busy with a dialog gives no answer, and then nothing is done), PowerPoint
  and Keynote on a Mac when the program has no show of the deck any more (PowerPoint's "End of slide show"
  screen is still a show), the PDF window when it closes without SlideQueue closing it. Three polls in a row
  must agree (0.75 s). The log says "the show ended (Esc, or past the last slide): output cleared".
  Tried: `test_show_ended.py` (16 cases, one with the real PDF window and Esc as Tk delivers it); on the
  Mac's real screens with a test copy: a Keynote deck live, the show stopped in Keynote,
  IDLE after 1.5 s and the background back over the whole Output. Not tried with a real PowerPoint, on
  either system. What the Windows check relies on was read from a
  running PowerPoint (no show: `SlideShowWindows.Count` is 0). On a Mac a real Esc does not reach the PDF
  slides window at all (the window cannot take the keyboard), so a PDF there ends only through SlideQueue.
  A Disarm through SlideQueue itself brought the
  background back in every run (PDF on the PC; PDF, PowerPoint and Google on the Mac).
- **Google Slides took 24 s to come up under the background (Mac).** Build 11 put the background above the
  Mac's menu bar, so it now covers SlideQueue's Chrome window as well. macOS then reports that window as not
  to be seen, Chrome calls its page hidden, and Google's editor draws no Present menu in a hidden page: two
  tries of 10 s, then the slides without Presenter view. The first deck after a start was spared (3.5 s),
  every later one was not (24 s, 24 s; without a background 3 to 4 s). Three changes. Chrome is started
  with `--disable-backgrounding-occluded-windows`, so a covered window's page stays visible. The Present menu
  is not clicked while the page says it is hidden (a window on its way back from the Dock is, for half a
  second; a click then cost a whole 10 s try, seen 1 start in 4 even with the switch; 3 s at most). And a
  window already put away is left alone: every Arm clears the deck before it once more, which brought the
  minimized window out of the Dock to be minimized again (1.2 s of every start). After, on the real screens
  with the background: 2.1 s, 3.0 s, 2.1 s, Presenter view each time. A plain covering window of another
  program did not reproduce it; the app's own background window, shown at a clear, did.
- **"Open" opened http://0.0.0.0:8760/.** Open to the network, the web remote listens on 0.0.0.0, "every
  address of this computer". That address was also handed to the browser: "Open" on a machine's row, the
  tray's "Open web remote", the status line and Settings. It is where the server listens, not a place to go.
  They now give `http://localhost:8760/`, which is this computer (a set address is given as it is).

### What was run on a Mac, and what was not

Run (2026-12-25 and 26: macOS 27.2, PowerPoint 16.118 in English, Keynote 16.0; the built, signed app through
its web remote, and the tests with the real programs):

- With one screen: the window and Settings; PowerPoint, Keynote, PDF and a web page from open to close with
  next, previous and go to slide; OSC; the clicker with another program in front; Work alone; saved views
  arriving from another machine; the drive list; PowerPoint's Save view and its return; Keynote's presenter
  display layout written and given back (through Keynote's rehearsal).
- With a second screen (800×600): PowerPoint, Keynote and PDF put the slide on the second screen and the
  presenter view on the built-in one; PowerPoint's and the PDF's saved views come back; left to right; a web
  page in full screen on the second screen.
- PowerPoint without Presenter View, with the second screen (build 5, 25 checks): the show alone on the second
  screen, no Presenter View, the screens not mirrored; next, previous and go to slide; the clicker's keys with
  Finder in front; the end of the show (the editor does not stay on the second screen); deck to deck, to a PDF
  and back; a right-to-left deck; Presenter View on again and off again; the Output on the built-in screen.
- How long a PowerPoint start takes (build 6, three fresh starts of the built app with Presenter View and
  three without, nine shows each): the times are under "How it behaves on a Mac".
- NDI (build 6, NDI Tools 6.3.2 on the Mac). Before Screen Recording was given: the NDI runtime loads; a
  source is created and a receiver on the same Mac gets the picture that was sent; a picture and sound are
  read out of buffers of the kind macOS hands over; a screen that macOS refuses comes back as an error with
  macOS's reason; in the built app NDI is offered, switching it on is refused with the sentence that says
  where to allow Screen Recording (also in the log), SlideQueue goes on running, a PDF and a PowerPoint deck
  play, and NDI switches off (8 checks). Settings shows the NDI page and the Permissions page.
- NDI with Screen Recording given, the built app and a receiver on the same Mac (12 checks): "SlideQueue
  Audience" arrives 3 s after NDI is switched on, 800×600 (the second screen), 30.5 pictures a second; with a
  PDF on screen the receiver sees the page; with PowerPoint on screen it still gets 30.8 pictures a second and
  next, previous and go to slide work; the sound arrives at 48000 Hz in 2 channels, in real time; "SlideQueue
  Presenter View" arrives as the built-in screen at 1662×1080 (3024×1964 brought down to 1080 high); after
  NDI is switched off the source is gone. From source, the screen is read at 800×600 with 76 sound buffers in
  1.5 s.

**Not run, NDI:** a receiver on another computer (the receiver was on the same Mac, so the network and macOS's
Local Network question were not part of it); whether the sound a deck plays is heard at the receiver (sound
arrived, nothing was playing); a show of hours; the monthly question.

**Not run:** PowerPoint without Presenter View on a Mac with "Displays have separate Spaces" switched off, or
with the menu bar hidden in full screen (the build Mac keeps it: the slide is 800×570 under a 30-point strip
there); Keynote's Save view on a real second screen (the build had no Full Disk Access); a Google Slides
show (no sign-in and no link to test with: the Mac side is tested with a stand-in browser only); a second
screen of another size than the one a layout was arranged on; PowerPoint in another language (the notes size
is read from the number in the names of its two notes buttons; if they carry none, the dividers are still
saved and restored) and an older PowerPoint; another keyboard layout than ABC; installing from the `.dmg`.

### Building

From the PC, `./mac_dev.sh new-mac <user@address>` and `./mac_dev.sh setup` turn any Apple Silicon Mac into
the build Mac (tools, signing identity, GUI test runner, test decks), then `./mac_dev.sh build` builds, signs
and fetches the `.dmg`. The signing identity is kept on the PC (`~/.onque/mac-signing`, outside the repo) and
handed to each Mac, so a replaced Mac signs as the last one did and people keep the permissions they granted.
`./mac_dev.sh lock` records the package versions of a tested build for the next Mac (`requirements-mac.lock`).
The tests that drive the real apps run through `SQ Runner.app` on the build Mac, which a person there allows
once: Automation, Accessibility, for the tests that choose Keynote's screens Full Disk Access, and for the
test that reads a real screen for NDI Screen Recording.
`legacy/test_mac_port.py` fails when the Windows player gains a call the Mac player lacks, or when a module the
app loads would need a Windows-only library on a Mac.

The version and the build number are both in `legacy/version.py`: `__version__` changes only when a release
is published and the next one begins; `BUILD` goes up by one with every build that is handed over to be tried,
and is set to 0 for the build that is published (after which the next version's builds start at 1 again).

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
