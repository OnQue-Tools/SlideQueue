"""
i18n.py — SlideQueue's own words in English or Hebrew (1.8.7).

The language is chosen in Settings › Language and saved in config.json; main.py calls set_language() before the
window is built, so a change shows from the next start. English is the default and t() gives English back unchanged.

Every visible label goes through t(), keyed by its English text. A label with no Hebrew entry stays English.

Hebrew comes back with each line inside an RLE ... PDF embedding. Measured on 2026-12-19 with customtkinter on
Windows: Tk draws a line as a left-to-right paragraph, so a Hebrew sentence with a Latin word, a number or end
punctuation reads in the wrong order; plain RLM marks around it don't help, the embedding does. Tk draws each line
on its own, so long Hebrew texts carry their own line breaks (each line embedded) instead of relying on wraplength.

PLAIN labels stay unembedded. It held the short buttons whose text ended in an arrow; since 1.14.0 the arrows are
drawn icons (icons.py), so it is empty.
"""
from __future__ import annotations

import re

RLE, PDF, LRE = "\u202b", "\u202c", "\u202a"
LANGUAGES = {"en": "English", "he": "עברית"}
_lang = "en"


def set_language(code) -> None:
    global _lang
    _lang = code if code in LANGUAGES else "en"


def language() -> str:
    return _lang


# Not in Segoe UI (GetGlyphIndicesW, 2026-12-19): Tk draws these in another font, as a separate piece of the line,
# and an embedding stops there (the drop zone read left to right, its ⬇ a box). At the ends of a line they stay
# outside the embedding; test_hebrew_ui checks none sits in the middle of a Hebrew line.
OUTSIDE = set("⬇▾▸✓✕●⟳↻▶⠿⚙")
HEBREW = re.compile("[\u0590-\u05ff]")


def embed(text: str) -> str:
    """Each line of *text* in its own right-to-left embedding, symbols and spaces at its ends left outside."""
    out = []
    for line in text.split("\n"):
        core = line.strip("".join(OUTSIDE) + " ")
        if not HEBREW.search(core):                     # Latin only (the OSC addresses): embedded, it scrambles
            out.append(line)
            continue
        i = line.index(core)
        out.append(line[:i] + RLE + core + PDF + line[i + len(core):])
    return "\n".join(out)


def t(text: str, **fmt) -> str:
    """The label in the current language; {placeholders} filled from *fmt*."""
    he = HE.get(text) if _lang == "he" else None
    if he is None:
        return text.format(**fmt) if fmt else text
    # A value that isn't already translated (a file name, a link, a number, an English error) keeps its own
    # left-to-right order: found in review, "12-00_Keynote.pptx" showed as "Keynote.pptx_12-00" without this.
    fmt = {k: (v if RLE in str(v) else LRE + str(v) + PDF) for k, v in fmt.items()}
    out = he.format(**fmt) if fmt else he
    return out if text in PLAIN else embed(out)


# Command messages with a variable part (sq_core / main.py), matched when shown on the status line. The remote API
# keeps sending the English.
_PATTERNS = [(re.compile(rx), key) for rx, key in (
    (r"^no item at index (?P<index>\d+)$", "no item at index {index}"),
    (r"^unsupported item type for '(?P<name>.*)'$", "unsupported item type for '{name}'"),
    (r"^file missing: (?P<name>.+)$", "file missing: {name}"),
    (r"^cannot add (?P<names>.+): not a presentation file$", "cannot add {names}: not a presentation file"),
    (r"^not ready: (?P<name>.+) is still being copied$", "not ready: {name} is still being copied"),
    (r"^no such file in watch folder: (?P<name>.+)$", "no such file in watch folder: {name}"),
    (r"^no such file: (?P<name>.+)$", "no such file: {name}"),
    (r"^not an address: (?P<name>.+)$", "not an address: {name}"),
    (r"^Room Control: (?P<error>.+)$", "Room Control: {error}"),
    (r"^NDI output needs the free NDI runtime, which is not installed on this PC\. Install NDI Tools, "
     r"or the runtime alone from (?P<url>\S+), then open Settings again\.$",
     "NDI output needs the free NDI runtime, which is not installed on this PC. Install NDI Tools, "
     "or the runtime alone from {url}, then open Settings again."),
    # the activity line (sq_core.log)
    (r"^renamed (?P<old>.+) → (?P<new>.+)$", "renamed {old} → {new}"),
    (r"^deleted (?P<name>.+)$", "deleted {name}"),
    (r"^room folder: (?P<folder>.+) \((?P<n>\d+) decks from the old folder left the queue\)$",
     "room folder: {folder} ({n} decks from the old folder left the queue)"),
    (r"^room folder: (?P<folder>.+)$", "room folder: {folder}"),
    (r"^armed deck (?P<n>\d+) — (?P<name>.+)$", "armed deck {n} — {name}"),
    (r"^slide goto (?P<n>\d+)$", "slide goto {n}"),
    (r"^added (?P<name>.+)$", "added {name}"),
    (r"^removed (?P<name>.+)$", "removed {name}"),
    (r"^reordered (?P<a>\d+) → (?P<b>\d+)$", "reordered {a} → {b}"),
    (r"^reloaded (?P<name>.+)$", "reloaded {name}"),
    (r"^open failed: (?P<error>.+)$", "open failed: {error}"),
    (r"^updated on disk: (?P<name>.+) \(click to reload\)$", "updated on disk: {name} (click to reload)"),
)]


def status_text(text: str) -> str:
    """A status-line message in the current language; an unknown one is shown as it is."""
    if _lang != "he" or not text:
        return text
    if text in HE:
        return t(text)
    for rx, key in _PATTERNS:
        m = rx.match(text)
        if m:
            parts = {k: (status_text(v) if k == "error" else v) for k, v in m.groupdict().items()}
            return t(key, **parts)
    return text


PLAIN: set = set()

HE = {
    # ── main window ──
    "DISPLAY SETUP": "הגדרת מסכים",
    "ADD TO PLAYLIST": "הוספה לרשימה",
    "MACHINES": "מחשבים",
    "MACHINES  •  {n}": "מחשבים  •  {n}",
    "PLAYLIST": "רשימת מצגות",
    # the day on screen (day folders, 1.10.0)
    "Day": "יום",
    "Unsorted": "לא ממוין",
    "{weekday} {d} {month}": "{weekday} {d} {month}",
    "Mon": "יום ב׳", "Tue": "יום ג׳", "Wed": "יום ד׳", "Thu": "יום ה׳", "Fri": "יום ו׳", "Sat": "שבת",
    "Sun": "יום א׳",
    "Jan": "בינואר", "Feb": "בפברואר", "Mar": "במרץ", "Apr": "באפריל", "May": "במאי", "Jun": "ביוני",
    "Jul": "ביולי", "Aug": "באוגוסט", "Sep": "בספטמבר", "Oct": "באוקטובר", "Nov": "בנובמבר",
    "Dec": "בדצמבר",
    "{show}   •   Unsorted: 1 loose deck": "{show}   •   לא ממוין: מצגת אחת מחוץ לתיקיות הימים",
    "{show}   •   Unsorted: {n} loose decks": "{show}   •   לא ממוין: {n} מצגות מחוץ לתיקיות הימים",
    "PLAYLIST   •   {n} items": "רשימת מצגות   •   {n} פריטים",
    "PLAYLIST   •   1 item": "רשימת מצגות   •   פריט אחד",
    "Output screen": "מסך יציאה (קהל)",
    "Presenter screen": "מסך המרצה",
    "Presenter View": "תצוגת מציג",
    "Refresh screens": "רענן מסכים",
    "·  Output: {output}  ·  Presenter: {presenter}": "·  יציאה: {output}  ·  מרצה: {presenter}",
    "·  paste a link, or drop files on the list": "·  הדביקו קישור, או גררו קבצים לרשימה",
    "·  {n} ticked": "·  {n} מסומנים",
    "·  none ticked": "·  אף מחשב לא מסומן",
    "More below: {names}": "עוד למטה: {names}",
    "More below": "עוד למטה",
    "Display setup": "הגדרת מסכים",
    "Add": "הוספה",
    "Machines": "מחשבים",
    "Audience": "קהל",
    "Presenter": "מרצה",
    " · no audio": " · אין שמע",
    "NDI {name}: error": "NDI {name}: שגיאה",
    "NDI {name} {fps} fps": "NDI {name} {fps} fps",
    "Room Control: on": "Room Control: פעיל",
    "Remote {url}": "שלט רחוק {url}",
    "OSC on": "OSC פעיל",
    "Watching folder": "עוקב אחרי תיקייה",
    "Buttons and clicker also go to {n} ticked machines": "הכפתורים והקליקר נשלחים גם ל-{n} המחשבים המסומנים",
    "Buttons and clicker also go to 1 ticked machine": "הכפתורים והקליקר נשלחים גם למחשב המסומן",
    "Buttons and clicker also go to the ticked machines": "הכפתורים והקליקר נשלחים גם למחשבים המסומנים",
    "Work alone": "לעבוד לבד",
    "Other machines can't control this one, and it doesn't control them. For a main and a backup "
    "that must each be able to carry the show. Its own window, clicker, web remote and Companion "
    "go on working.":
        "מחשבים אחרים לא שולטים במחשב הזה, והוא לא שולט בהם.\n"
        "למחשב ראשי ולגיבוי, שכל אחד מהם צריך להריץ את המופע לבד.\n"
        "החלון, הקליקר, השלט הרחוק ו-Companion של המחשב הזה ממשיכים לעבוד.",
    "WORKS ALONE": "עובד לבד",
    "works alone": "עובד לבד",
    "Other machines can't control this one, and it doesn't control them":
        "מחשבים אחרים לא שולטים במחשב הזה, והוא לא שולט בהם",
    "This machine works alone: nothing is sent to other machines":
        "המחשב הזה עובד לבד: שום דבר לא נשלח למחשבים אחרים",
    "this machine works alone: nothing is sent to other machines":
        "המחשב הזה עובד לבד: שום דבר לא נשלח למחשבים אחרים",
    "this machine works alone: it takes no commands from other machines":
        "המחשב הזה עובד לבד: הוא לא מקבל פקודות ממחשבים אחרים",
    "Open": "פתח",
    "Disarm": "הורד מהמסך",
    "Save view": "שמור תצוגה",
    "Next": "הבא",
    "Next deck (Ctrl+Shift+N)": "המצגת הבאה (Ctrl+Shift+N)",
    "Previous slide": "השקף הקודם",
    "Next slide": "השקף הבא",
    "needs a token (Settings › Machines)": "צריך טוקן (הגדרות › מחשבים)",
    "connecting": "מתחבר",
    "online": "מחובר",
    "offline": "לא מחובר",
    "needs token": "צריך טוקן",
    "idle": "ממתין",
    "IDLE": "ממתין",
    "LOADING": "נטען",
    "LIVE": "באוויר",
    "Add a web link (Google Slides, or any URL):": "הוספת קישור (Google Slides או כל כתובת אינטרנט):",
    "https://…  paste a Google Slides or web link": "הדביקו כאן קישור ל-Google Slides או לאתר",
    "Add link": "הוסף קישור",
    "Paste a link to Google Slides or any web page": "הדביקו קישור ל-Google Slides או לכל דף אינטרנט",
    "Drop PowerPoint or PDF files here": "גררו לכאן קובצי PowerPoint או PDF",
    "or click to choose files": "או לחצו לבחירת קבצים",
    "Add files": "הוספת קבצים",
    "Add files…": "הוסף קבצים…",
    "Presentations": "מצגות",
    "All files": "כל הקבצים",
    "The queue is empty": "הרשימה ריקה",
    "Drop PowerPoint or PDF files here, or add a link.": "גררו לכאן קובצי PowerPoint או PDF, או הוסיפו קישור.",

    # ── settings: the pages, Save, About (1.14.0) ──
    "General": "כללי",
    "Room Control": "Room Control",
    "Background": "רקע",
    "Watch folder": "תיקייה במעקב",
    "Web remote": "שלט רחוק בדפדפן",
    "Machines: the other SlideQueues": "מחשבים: מחשבי SlideQueue האחרים",
    "NDI output": "יציאת NDI",
    "About": "אודות",
    "STARTUP": "הפעלה",
    "Save": "שמור",
    "Saved": "נשמר",
    "Nothing to save": "אין מה לשמור",
    "Could not apply: see {page}": "לא ניתן להחיל: ראו {page}",
    "Saved. {page} was changed by another page: check it": "נשמר. {page} שונה על ידי עמוד אחר: בדקו אותו",
    "{page} could not be applied, and may be switched off until it is. Close anyway?":
        "לא ניתן היה להחיל את {page}, וייתכן שהוא כבוי עד שיוחל. לסגור בכל זאת?",
    "cannot add {names}: not a presentation file": "לא ניתן להוסיף את {names}: זה לא קובץ מצגת",
    "Save the changes before closing?": "לשמור את השינויים לפני הסגירה?",
    "Folder not found": "התיקייה לא נמצאה",
    "Who can connect": "מי יכול להתחבר",
    "This PC only": "המחשב הזה בלבד",
    "Any device on the network": "כל מכשיר ברשת",
    "Version {version}": "גרסה {version}",
    "Version {version}, build {build}": "גרסה {version}, בנייה {build}",
    "The presentation playlist for live events.": "רשימת המצגות לאירועים חיים.",
    "© {year} {publisher}": "© {year} {publisher}",
    "Licence": "רישיון",
    "Request a feature or report a problem": "לבקש תכונה או לדווח על בעיה",
    "Not working yet: macOS has not allowed SlideQueue to hear keys in other programs. "
    "Allow it in System Settings › Privacy & Security › Accessibility. "
    "No restart is needed.":
        "עדיין לא פעיל: macOS לא אישר ל־SlideQueue לקלוט מקשים בתוכנות אחרות.\n"
        "יש לאשר ב־System Settings › Privacy & Security › Accessibility.\n"
        "אין צורך בהפעלה מחדש.",
    "Free to use. If it saved your show, help me build the next one.":
        "חינם לשימוש. אם זה הציל לך את המופע, אפשר לעזור לי לבנות את הכלי הבא.",
    "Support these tools": "לתמוך בכלים האלה",
    "Open-source notices": "רכיבי קוד פתוח",
    "New PowerPoint and PDF files in this folder join the queue once they have finished copying. Replacing a "
    "file that is in the queue offers a reload; deleting it marks the deck as missing. SlideQueue never removes "
    "a deck for you.":
        "קובצי PowerPoint ו-PDF חדשים בתיקייה נכנסים לרשימה כשההעתקה שלהם מסתיימת.\n"
        "קובץ שהוחלף מציע טעינה מחדש; קובץ שנמחק מסומן כחסר.\n"
        "SlideQueue לא מסיר מצגת מהרשימה בעצמו.",
    "The web remote needs nothing installed on the device that controls: only a browser at the address above. "
    "Without a token, anyone who can reach this PC on the network can control SlideQueue. Keep it on “This PC "
    "only” when the operator sits at this PC; for other devices, choose “Any device on the network” and set a "
    "shared token.":
        "השלט הרחוק לא דורש התקנה במכשיר השולט: רק דפדפן בכתובת שלמעלה.\n"
        "בלי טוקן, כל מי שמגיע למחשב הזה ברשת יכול לשלוט ב-SlideQueue.\n"
        "השאירו “המחשב הזה בלבד” כשהמפעיל יושב ליד המחשב הזה;\n"
        "למכשירים אחרים בחרו “כל מכשיר ברשת” וקבעו טוקן משותף.",
    "Addresses: /slidequeue/arm <n>, /slidequeue/disarm, /slidequeue/next, /slidequeue/prev, /slidequeue/goto "
    "<n>, /slidequeue/queue/next. Deck numbers start at 1. A command is refused in the same cases as in this "
    "window, for example while a deck is loading.":
        "כתובות:\n"
        "/slidequeue/arm <n>, /slidequeue/disarm, /slidequeue/next,\n"
        "/slidequeue/prev, /slidequeue/goto <n>, /slidequeue/queue/next\n"
        "מספרי המצגות מתחילים ב-1. פקודה נדחית באותם מקרים כמו בחלון הזה,\n"
        "למשל בזמן שמצגת נטענת.",
    "Sends the screen the presentations play on as the NDI source “SlideQueue Audience”, with the system audio. "
    "It follows Display Setup: change the output screen there and NDI goes with it. NDI adds this PC’s name "
    "automatically. Sending never interrupts playback; if the screen drops out, the NDI mark in the main window "
    "turns red and SlideQueue tries again. Receive it in NDI Studio Monitor or OBS on the same network.":
        "משדר את המסך שעליו מוצגות המצגות כמקור NDI:\n"
        "“SlideQueue Audience”, עם צליל המחשב.\n"
        "הוא עוקב אחרי הגדרות התצוגה: מחליפים שם את מסך היציאה, ו-NDI עובר איתו.\n"
        "NDI מוסיף את שם המחשב לבד. השידור לא מפריע להצגה;\n"
        "אם המסך נופל, סימן ה-NDI בחלון הראשי נהיה אדום ו-SlideQueue מנסה שוב.\n"
        "קולטים אותו ב-NDI Studio Monitor או ב-OBS באותה רשת.",
    "The tray icon is not available on this PC, so closing the window quits SlideQueue.":
        "סמל המגש לא זמין במחשב הזה, ולכן סגירת החלון סוגרת את SlideQueue.",
    "Start": "התחל",
    "Move up": "הזז למעלה",
    "Move down": "הזז למטה",
    "Ready": "מוכן",
    "folder": "תיקייה",
    "view saved": "תצוגה שמורה",
    "updated": "עודכן",
    "missing": "חסר",
    "Arm": "הצג",
    "Reload": "טען מחדש",

    # ── status line: command messages ──
    "rejected": "נדחה",
    "failed": "נכשל",
    "timeout waiting for UI thread": "החלון לא הגיב בזמן",
    "busy: another deck is still loading": "רגע: מצגת אחרת עדיין נטענת",
    "busy: deck is loading": "רגע: המצגת נטענת",
    "no item at index {index}": "אין מצגת במקום {index}",
    "unsupported item type for '{name}'": "סוג קובץ לא נתמך: {name}",
    "file missing: {name}": "הקובץ חסר: {name}",
    "filename required": "חסר שם קובץ",
    "not ready: {name} is still being copied": "עוד לא מוכן: {name} עדיין מועתק",
    "no such file: {name}": "אין קובץ כזה: {name}",
    "no such file in watch folder: {name}": "אין קובץ כזה בתיקייה: {name}",
    "playlist is empty": "הרשימה ריקה",
    "end of playlist": "סוף הרשימה",
    "no live deck to drive": "אין מצגת על המסך",
    "empty path": "נתיב ריק",
    "cannot remove the live deck — disarm it first": "אי אפשר להסיר את המצגת שעל המסך — הורידו אותה קודם",
    "index out of range": "מקום מחוץ לרשימה",
    "cannot reorder the live deck": "אי אפשר להזיז את המצגת שעל המסך",
    "nothing to reload": "אין מה לטעון מחדש",
    "not an address: {name}": "זו לא כתובת: {name}",
    "Room Control: {error}": "Room Control: {error}",
    "the web remote did not start": "השלט הרחוק לא עלה",
    "Enter the Room Control token": "הזינו את הטוקן של Room Control",

    # ── the activity line ──
    "{source}: {message}": "{source}: {message}",
    "local": "כאן",
    "clicker": "קליקר",
    "remote": "מרחוק",
    "hotkey": "קיצור מקלדת",
    "system": "מערכת",
    "queue put in rundown order": "הרשימה סודרה לפי סדר התוכנית",
    "renamed {old} → {new}": "שם הקובץ שונה: {old} ← {new}",
    "deleted {name}": "נמחק: {name}",
    "room folder: {folder} ({n} decks from the old folder left the queue)":
        "תיקיית החדר: {folder} ({n} מצגות מהתיקייה הקודמת יצאו מהרשימה)",
    "room folder: {folder}": "תיקיית החדר: {folder}",
    "armed deck {n} — {name}": "מצגת {n} על המסך — {name}",
    "disarmed — output cleared": "הורד מהמסך — מסך היציאה ריק",
    "disarm (nothing live)": "הורד מהמסך (לא היה כלום באוויר)",
    "next: end of playlist": "הבא: סוף הרשימה",
    "slide next": "שקף הבא",
    "slide prev": "שקף קודם",
    "slide goto {n}": "מעבר לשקף {n}",
    "added {name}": "נוסף: {name}",
    "removed {name}": "הוסר: {name}",
    "reordered {a} → {b}": "הוזז ממקום {a} למקום {b}",
    "reloaded {name}": "נטען מחדש: {name}",
    "open failed: {error}": "הפתיחה נכשלה: {error}",
    "updated on disk: {name} (click to reload)": "עודכן בדיסק: {name} (לחצו על התווית לטעינה מחדש)",

    # ── Settings ──
    "Settings": "הגדרות",
    "Restart SlideQueue to use the new language.": "הפעילו מחדש את SlideQueue כדי לעבור לשפה החדשה.",
    "CLICKER": "קליקר",
    "Page change": "מעבר בין עמודים",
    "Cut": "חיתוך",
    "Fade, 0.3 seconds": "פייד, 0.3 שניות",
    "Fade, 0.5 seconds": "פייד, 0.5 שניות",
    "Fade, 1 second": "פייד, שנייה אחת",
    "How a PDF goes from one page to the next on the audience screen. The presenter screen always changes at once.":
        "איך PDF עובר מעמוד לעמוד במסך הקהל. מסך המרצה מתחלף תמיד מיד.",
    "Clicker works when another program is in front": "הקליקר עובד גם כשתוכנה אחרת נמצאת בחזית",
    "While a deck is on screen, Page Up / Page Down and the left / right arrows move the slide even when another "
    "program, such as CallTime, is in front. The arrows are ignored for 10 seconds after typing.":
        "כשמצגת על המסך, Page Up / Page Down והחצים ימינה / שמאלה מעבירים שקף\n"
        "גם כשתוכנה אחרת, כמו CallTime, נמצאת בחזית.\n"
        "החצים לא פעילים במשך 10 שניות אחרי הקלדה.",
    "Room Control mode": "מצב Room Control",
    "Room Control token": "טוקן Room Control",
    "On — OnQue Room Control can drive this PC": "פעיל — OnQue Room Control יכול לשלוט במחשב הזה",
    "Room: {room}. This PC lists and obeys only the SlideQueue PCs of that room.":
        "חדר: {room}. המחשב הזה מציג ומקבל פקודות רק ממחשבי SlideQueue של אותו חדר.",
    "No room yet. This PC lists no other SlideQueue PC until OnQue Room Control puts it in a room.":
        "עדיין אין חדר. המחשב הזה לא מציג מחשבי SlideQueue אחרים\n"
        "עד ש-OnQue Room Control משייך אותו לחדר.",
    "ROOM CONTROL  •  {room}": "ROOM CONTROL  •  {room}",
    "this PC takes commands only from its own room's PCs and from Room Control":
        "המחשב הזה מקבל פקודות רק ממחשבי החדר שלו ומ-Room Control",
    "Room Control mode is off": "מצב Room Control כבוי",
    "Off": "כבוי",
    "Off — the previous web remote settings are back": "כבוי — הגדרות השלט הרחוק הקודמות חזרו",
    "Lets OnQue Room Control drive this PC over the network. Uses the web remote on the LAN, port {port}, "
    "with this token.":
        "מאפשר ל-OnQue Room Control לשלוט במחשב הזה דרך הרשת.\n"
        "משתמש בשלט הרחוק ברשת המקומית, פורט {port}, עם הטוקן הזה.",
    "Background set": "נקבע רקע",
    "None: the output screen shows the desktop between talks": "אין: מסך היציאה מציג את שולחן העבודה בין הרצאות",
    "Background between talks": "רקע בין הרצאות",
    "Not shown now: the output is the main screen. Choose another Output screen in the main window.":
        "לא מוצג כעת: מסך היציאה הוא המסך הראשי. בחרו מסך יציאה אחר בחלון הראשי.",
    "Images": "תמונות",
    "Choose image…": "בחר תמונה…",
    "Remove": "הסר",
    "Shown full-screen on the output screen, stretched to fit, whenever no deck is live. OnQue Room Control can "
    "set it too. Not shown while the output is the main screen.":
        "מוצג על כל מסך היציאה, מתוח לגודל המסך, כשאין מצגת באוויר.\n"
        "גם OnQue Room Control יכול לקבוע אותו. לא מוצג כשמסך היציאה הוא המסך הראשי.",
    "Chrome profile": "פרופיל Chrome",
    "Select Chrome profile folder": "בחירת תיקיית פרופיל Chrome",
    "Browse…": "עיון…",
    "Sign in in the Chrome window, then close that window.": "התחברו בחלון Chrome, ואז סגרו אותו.",
    "Sign in to Google": "התחבר ל-Google",
    "Choose a folder of its own, not your everyday Chrome profile.":
        "בחרו תיקייה נפרדת, לא את פרופיל Chrome הרגיל שלכם.",
    "Google Chrome isn't installed on this PC.": "Google Chrome לא מותקן במחשב הזה.",
    "Google Chrome isn't installed on this Mac.": "Google Chrome לא מותקן ב־Mac הזה.",
    "Signed in to Google.": "מחובר ל-Google.",
    "Not signed in to Google yet. Press the button to try again.":
        "עדיין לא מחובר ל-Google.\nלחצו על הכפתור כדי לנסות שוב.",
    "Only for Slides decks that aren't shared with \"Anyone with the link\". Leave the folder empty to use "
    "SlideQueue's own; don't choose your everyday Chrome profile.":
        "רק למצגות Slides שלא משותפות עם \"כל מי שיש לו את הקישור\".\n"
        "השאירו את התיקייה ריקה כדי להשתמש בפרופיל של SlideQueue;\n"
        "אל תבחרו את פרופיל Chrome הרגיל שלכם.",
    "Folder": "תיקייה",
    "Watching": "במעקב",
    "Select watch folder": "בחירת תיקייה למעקב",
    "Set by Room Control mode": "נקבע על ידי מצב Room Control",
    "Enable web remote": "הפעל שלט רחוק",
    "Port": "פורט",
    "Shared token": "טוקן משותף",
    "Running — open {url}": "פועל — פתחו את {url}",
    "Stopped": "מופסק",
    "This PC's name": "שם המחשב הזה",
    "Blank uses the computer name ({name}).": "ריק = שם המחשב ב-Windows ({name}).",
    "Find other SlideQueues on the network": "מצא מחשבי SlideQueue אחרים ברשת",
    "Token for the others": "טוקן לאחרים",
    "Add by address": "הוסף לפי כתובת",
    "Saved — this PC shows as “{name}”": "נשמר — המחשב הזה מופיע בשם “{name}”",
    "Each SlideQueue whose web remote is on LAN announces itself, so the others list it under Machines (here "
    "and in the web remote). Add one by address (one per line, e.g. 192.168.1.20 or stage-left:8760) where the "
    "network blocks that. If the others use a token, enter it above; blank uses this PC's own shared token.":
        "כל SlideQueue שהשלט הרחוק שלו ברשת המקומית מכריז על עצמו,\n"
        "והאחרים מציגים אותו תחת מחשבים (כאן ובשלט הרחוק).\n"
        "אם הרשת חוסמת את זה, הוסיפו לפי כתובת, אחת בכל שורה,\n"
        "למשל 192.168.1.20 או stage-left:8760.\n"
        "אם האחרים משתמשים בטוקן, הזינו אותו למעלה; ריק = הטוקן המשותף של המחשב הזה.",
    "New machine ID": "מזהה מחשב חדש",
    "Give this PC a new machine ID?\n\nUse this on a PC cloned from another one (both report the same ID). OnQue "
    "Room Control and the other SlideQueues will see it as a new PC.":
        "לתת למחשב הזה מזהה חדש?\n\n"
        "השתמשו בזה במחשב ששוכפל ממחשב אחר (שניהם מדווחים אותו מזהה).\n"
        "OnQue Room Control ומחשבי SlideQueue האחרים יראו אותו כמחשב חדש.",
    "New machine ID: {id}…": "מזהה מחשב חדש: {id}…",
    "Only for a PC cloned from another one's disk image: both then report the same machine ID.":
        "רק למחשב ששוכפל מתמונת דיסק של מחשב אחר: אז שניהם מדווחים אותו מזהה.",
    "Enable OSC (UDP)": "הפעל OSC (UDP)",
    "Listening": "מאזין",
    "(off)": "(כבוי)",
    "Enable NDI output": "הפעל יציאת NDI",
    "Also send the presenter screen (“SlideQueue Presenter View”)":
        "שלח גם את מסך המרצה (“SlideQueue Presenter View”)",
    "NDI sends the output screen: {screen}": "NDI משדר את מסך היציאה: {screen}",
    "The output screen can't be captured for NDI": "אי אפשר לשדר את מסך היציאה ב-NDI",
    "Streaming — appears in NDI as “SlideQueue Audience / Presenter View”":
        "משדר — מופיע ב-NDI בשם “SlideQueue Audience / Presenter View”",
    "NDI unavailable: {error}": "NDI לא זמין: {error}",
    "NDI output needs the free NDI runtime, which is not installed on this PC. Install NDI Tools, "
    "or the runtime alone from {url}, then open Settings again.":
        "יציאת NDI צריכה את רכיב ההרצה החינמי של NDI, והוא לא מותקן במחשב הזה.\n"
        "התקינו את NDI Tools, או רק את רכיב ההרצה מהכתובת {url}, ואז פתחו שוב את ההגדרות.",
    "SlideQueue does not include NDI. It uses the NDI runtime installed on this PC: NDI Tools has it, "
    "and NDI also offers the runtime alone. Both are free.":
        "SlideQueue לא כולל את NDI. הוא משתמש ברכיב ההרצה של NDI שמותקן במחשב הזה:\n"
        "הוא מגיע עם NDI Tools, ו-NDI מציעה גם את רכיב ההרצה לבד. שניהם בחינם.",
    "Get the NDI runtime": "הורדת רכיב ההרצה של NDI",
    "Start SlideQueue at Windows login (minimised to tray)": "הפעל את SlideQueue בכניסה ל-Windows (ממוזער למגש)",
    "SlideQueue lives in the system tray: closing this window hides it there and keeps serving the web remote. "
    "Right-click the tray icon to open the remote, show the window, or quit.":
        "SlideQueue נשאר במגש המערכת: סגירת החלון מסתירה אותו שם, והשלט הרחוק ממשיך לעבוד.\n"
        "לחיצה ימנית על הסמל במגש פותחת את השלט, מציגה את החלון או יוצאת.",
    # macOS (1.16.0)
    "PLAYBACK ON THIS MAC": "הצגה ב-Mac הזה",
    # NDI on a Mac (ndi_mac.py)
    "NDI output needs the free NDI runtime, which is not on this Mac. Install NDI Tools for Mac, "
    "or the runtime alone from {url}, then open Settings again.":
        "יציאת NDI צריכה את רכיב ההרצה החינמי של NDI, והוא לא נמצא ב-Mac הזה.\n"
        "התקינו את NDI Tools ל-Mac, או רק את רכיב ההרצה מהכתובת {url},\n"
        "ואז פתחו שוב את ההגדרות.",
    "SlideQueue does not include NDI. It uses the NDI runtime on this Mac: NDI Tools has it, "
    "and NDI also offers the runtime alone. Both are free.":
        "SlideQueue לא כולל את NDI. הוא משתמש ברכיב ההרצה של NDI שנמצא ב-Mac הזה:\n"
        "הוא מגיע עם NDI Tools, ו-NDI מציעה גם את רכיב ההרצה לבד. שניהם בחינם.",
    "NDI output needs Screen Recording: System Settings → Privacy & Security → "
    "Screen & System Audio Recording. Allow SlideQueue there, then quit SlideQueue and "
    "open it again.":
        "יציאת NDI צריכה הרשאת הקלטת מסך:\n"
        "System Settings → Privacy & Security → Screen & System Audio Recording\n"
        "אשרו שם את SlideQueue, ואז צאו מ-SlideQueue ופתחו אותו שוב.",
    "macOS asks again about once a month whether SlideQueue may go on recording the screen. "
    "Start SlideQueue with NDI on before the show, and answer it then.":
        "macOS שואל שוב בערך פעם בחודש אם SlideQueue רשאי להמשיך להקליט את המסך.\n"
        "הפעילו את SlideQueue עם NDI לפני המופע, וענו אז.",
    "Screen Recording: allowed": "הקלטת מסך: מאושר",
    "Screen Recording settings": "הגדרות הקלטת מסך",
    "Screen Recording: not allowed yet. macOS asks when NDI is switched on.":
        "הקלטת מסך: עדיין לא מאושר. macOS שואל כשמפעילים את NDI.",
    "Sends the screen the presentations play on as the NDI source “SlideQueue Audience”, with the system audio. "
    "It follows Display Setup: change the output screen there and NDI goes with it. NDI adds this Mac’s name "
    "automatically. Sending never interrupts playback; if the screen drops out, the NDI mark in the main window "
    "turns red and SlideQueue tries again. Receive it in NDI Video Monitor or OBS on the same network.":
        "משדר את המסך שעליו מוצגות המצגות כמקור NDI:\n"
        "“SlideQueue Audience”, עם צליל המחשב.\n"
        "הוא עוקב אחרי הגדרות התצוגה: מחליפים שם את מסך היציאה, ו-NDI עובר איתו.\n"
        "NDI מוסיף את שם ה-Mac לבד. השידור לא מפריע להצגה;\n"
        "אם המסך מתנתק, סימן ה-NDI בחלון הראשי נהיה אדום ו-SlideQueue מנסה שוב.\n"
        "קולטים אותו ב-NDI Video Monitor או ב-OBS באותה רשת.",
    # Settings › Permissions on a Mac (mac_permissions.py)
    "Permissions": "הרשאות",
    "macOS asks before a program may do certain things. These are the permissions SlideQueue uses on a Mac, "
    "what each one gives it, and what does not work without it. Everything else keeps working.":
        "macOS שואל לפני שתוכנה רשאית לעשות דברים מסוימים.\n"
        "אלה ההרשאות ש-SlideQueue משתמש בהן ב-Mac, מה כל אחת נותנת לו, ומה לא עובד בלעדיה.\n"
        "כל השאר ממשיך לעבוד.",
    "SlideQueue uses it for: {what}": "SlideQueue משתמש בה בשביל: {what}",
    "Without it: {what}": "בלעדיה: {what}",
    "Open in System Settings": "פתיחה ב-System Settings",
    "macOS permissions": "הרשאות macOS",
    "With the decks in the queue and the settings as they are, SlideQueue needs these permissions on this "
    "Mac. Better now than in the middle of a show.":
        "עם המצגות שבתור וההגדרות כפי שהן, SlideQueue צריך את ההרשאות האלה ב-Mac הזה.\n"
        "עדיף עכשיו מאשר באמצע מופע.",
    "Ask macOS": "לבקש מ-macOS",
    "Later": "אחר כך",
    "Don't ask again": "לא לשאול שוב",
    "macOS has no pop-up of its own for Full Disk Access. The button opens its page in System "
    "Settings: switch SlideQueue on in the list there. macOS may then say that SlideQueue has to be "
    "quit and opened again; do that before the show, quitting closes the deck that is playing.":
        "ל-macOS אין חלון משלו עבור Full Disk Access.\n"
        "הכפתור פותח את העמוד שלה ב-System Settings: הפעילו שם את SlideQueue ברשימה.\n"
        "ייתכן ש-macOS יאמר שצריך לצאת מ-SlideQueue ולפתוח אותו שוב;\n"
        "עשו זאת לפני המופע, יציאה סוגרת את המצגת שמוצגת.",
    "macOS gives Screen & System Audio Recording and Full Disk Access to a program as it starts: "
    "after allowing one of them, quit SlideQueue and open it again.":
        "macOS נותן את Screen & System Audio Recording ואת Full Disk Access\n"
        "לתוכנה כשהיא נפתחת:\n"
        "אחרי שמאשרים אחת מהן, צאו מ-SlideQueue ופתחו אותו שוב.",
    "Allowed": "מאושר",
    "Not allowed": "לא מאושר",
    "macOS asks the first time it is needed": "macOS שואל בפעם הראשונה שצריך אותה",
    "Lets SlideQueue give commands to another program. macOS asks once for each program: Keynote, "
    "PowerPoint and System Events.":
        "מאפשרת ל-SlideQueue לתת פקודות לתוכנה אחרת.\n"
        "macOS שואל פעם אחת לכל תוכנה: Keynote, PowerPoint ו-System Events.",
    "Opening a deck in Keynote or PowerPoint, starting its show, moving the slide and closing it.":
        "פתיחת מצגת ב-Keynote או ב-PowerPoint, התחלת ההצגה, מעבר בין שקפים וסגירה.",
    "Keynote and PowerPoint decks do not play. PDFs, Google Slides and web decks do.":
        "מצגות Keynote ו-PowerPoint לא מוצגות. קובצי PDF, Google Slides ומצגות רשת כן.",
    "Lets SlideQueue hear the keys pressed in other programs, press keys in them, and read and move "
    "their windows.":
        "מאפשרת ל-SlideQueue לשמוע מקשים שנלחצים בתוכנות אחרות, ללחוץ בהן על מקשים,\n"
        "ולקרוא ולהזיז את החלונות שלהן.",
    "The clicker and the keyboard shortcuts while another program is in front; PowerPoint's Presenter "
    "View (starting it, swapping the screens, Save view); putting a show on the screen chosen in Display "
    "Setup.":
        "הקליקר וקיצורי המקלדת כשתוכנה אחרת נמצאת בחזית;\n"
        "תצוגת המציג של PowerPoint (הפעלה, החלפת מסכים, שמירת תצוגה);\n"
        "העברת ההצגה למסך שנבחר בהגדרת המסכים.",
    "The clicker and the shortcuts work only while SlideQueue's window is in front, PowerPoint does "
    "not start with Presenter View, and a show may stay on the wrong screen. The buttons in the "
    "window and the web remote still move the slides.":
        "הקליקר והקיצורים עובדים רק כשהחלון של SlideQueue בחזית,\n"
        "PowerPoint לא נפתח עם תצוגת המציג, וההצגה עלולה להישאר במסך הלא נכון.\n"
        "הכפתורים בחלון והשלט הרחוק עדיין מעבירים שקפים.",
    "Lets SlideQueue read the files other programs keep for themselves, anywhere on this Mac. It is "
    "the widest of these permissions. SlideQueue uses it for Keynote's settings only.":
        "מאפשרת ל-SlideQueue לקרוא קבצים שתוכנות אחרות שומרות לעצמן, בכל מקום ב-Mac הזה.\n"
        "זו ההרשאה הרחבה ביותר כאן. SlideQueue משתמש בה רק בשביל ההגדרות של Keynote.",
    "Keynote keeps its settings where macOS lets no other program in. SlideQueue sets two of them: the "
    "screens Keynote plays on, and the layout of its presenter display (Save view).":
        "Keynote שומר את ההגדרות שלו במקום ש-macOS לא נותן לתוכנות אחרות להיכנס אליו.\n"
        "SlideQueue קובע שתיים מהן: המסכים ש-Keynote מציג בהם,\n"
        "ומבנה תצוגת המציג שלו (שמירת תצוגה).",
    "Keynote plays on the screens chosen in Keynote itself, and Save view does not work for Keynote. "
    "Everything else works.":
        "Keynote מציג במסכים שנבחרו ב-Keynote עצמו, ושמירת תצוגה לא עובדת ל-Keynote.\n"
        "כל השאר עובד.",
    "Lets SlideQueue read what is shown on the screens and the sound this Mac plays.":
        "מאפשרת ל-SlideQueue לקרוא את מה שמוצג במסכים ואת הצליל שה-Mac משמיע.",
    "NDI output: the output screen, and the presenter screen when asked for, are sent as NDI sources "
    "with the system audio. Nothing is recorded or kept.":
        "יציאת NDI: מסך היציאה, ומסך המציג אם ביקשו, נשלחים כמקורות NDI עם צליל המחשב.\n"
        "שום דבר לא מוקלט ולא נשמר.",
    "NDI output does not work. Everything else works.": "יציאת NDI לא עובדת. כל השאר עובד.",
    "Lets SlideQueue find and talk to other devices on the network this Mac is on.":
        "מאפשרת ל-SlideQueue למצוא מכשירים אחרים ברשת של ה-Mac הזה ולתקשר איתם.",
    "Finding and controlling the other SlideQueues (Machines), OnQue Room Control, and NDI sources "
    "being found by receivers on other computers.":
        "מציאת ה-SlideQueue האחרים ושליטה בהם (מחשבים), OnQue Room Control,\n"
        "ומציאת מקורות ה-NDI על ידי מקלטים במחשבים אחרים.",
    "The other SlideQueues and Room Control are not reached from this Mac, and NDI sources may not "
    "show up on other computers. Playing decks on this Mac works.":
        "אין קשר מה-Mac הזה ל-SlideQueue האחרים ול-Room Control,\n"
        "ומקורות NDI עלולים לא להופיע במחשבים אחרים. הצגת מצגות ב-Mac הזה עובדת.",
    "Play PowerPoint files with": "הצגת קובצי PowerPoint באמצעות",
    "Keynote files always play in Keynote. PowerPoint picks its own screens: for exact screens "
    "with PowerPoint files, choose Keynote here, or make the presenter screen the main screen "
    "in System Settings \u2192 Displays.":
        "קובצי Keynote מוצגים תמיד ב-Keynote. PowerPoint בוחר את המסכים בעצמו:\n"
        "למסכים מדויקים עם קובצי PowerPoint בחרו כאן Keynote, או הגדירו את מסך המציג\n"
        "כמסך הראשי ב-System Settings, תחת Displays.",
    "Start SlideQueue at Mac login (window hidden)": "הפעל את SlideQueue בכניסה ל-Mac (החלון מוסתר)",
    "On a Mac, SlideQueue lives in the Dock: closing this window hides it and keeps serving "
    "the web remote. Click the Dock icon to show it again; quit from the SlideQueue menu.":
        "ב-Mac, SlideQueue נשאר ב-Dock: סגירת החלון מסתירה אותו, והשלט הרחוק ממשיך לעבוד.\n"
        "לחיצה על הסמל ב-Dock מציגה אותו שוב; יציאה דרך התפריט של SlideQueue.",
    "Drop PowerPoint, Keynote or PDF files here": "גררו לכאן קובצי PowerPoint, Keynote או PDF",
    "Drop PowerPoint, Keynote or PDF files here, or add a link.":
        "גררו לכאן קובצי PowerPoint, Keynote או PDF, או הוסיפו קישור.",
    "REMINDERS": "תזכורות",
    "Reminder reset": "התזכורת אופסה",
    "Reset Google Slides reminder": "אפס את תזכורת Google Slides",
    "Close": "סגור",

    # ── Room Control question ──
    "Will OnQue Room Control drive this PC from the network?": "האם OnQue Room Control ישלוט במחשב הזה דרך הרשת?",
    "Turn on puts the web remote on the LAN (port {port}) with the token shown in OnQue Room Control, and lets "
    "it find this PC. You can change this later in Settings › Room Control.":
        "הפעלה פותחת את השלט הרחוק ברשת המקומית (פורט {port}) עם הטוקן\n"
        "שמוצג ב-OnQue Room Control, ומאפשרת לו למצוא את המחשב הזה.\n"
        "אפשר לשנות את זה אחר כך בהגדרות › Room Control.",
    "Turn on": "הפעל",
    "Not now": "לא עכשיו",

    # ── Google Slides reminder ──
    "Google Slides — Permission required": "Google Slides — נדרשת הרשאה",
    "Make sure the link is accessible": "ודאו שאפשר לפתוח את הקישור",
    "SlideQueue can only display slides it has permission to view.\nChoose one of the options below.":
        "SlideQueue יכול להציג רק מצגות שיש לו הרשאה לצפות בהן.\nבחרו אחת מהאפשרויות למטה.",
    "Recommended": "מומלץ",
    "Make the slide public": "פתחו את המצגת לכולם",
    "In Google Slides → Share\n→ General access\n→ \"Anyone with the link\" → Viewer":
        "ב-Google Slides ← שיתוף\n← גישה כללית\n← \"כל מי שיש לו את הקישור\" ← צפייה",
    "Sign into a Google account": "התחברו לחשבון Google",
    "Open Settings → \"Sign in to Google\"\nand use an account that has\naccess to the slide.":
        "פתחו הגדרות ← \"התחבר ל-Google\"\nוהשתמשו בחשבון שיש לו\nגישה למצגת.",
    "Don't show this again": "אל תציג שוב",
    "Got it": "הבנתי",

    # ── tray ──
    "Show window": "הצג חלון",
    "Open web remote  ({url})": "פתח שלט רחוק  ({url})",
    "Web remote is off": "השלט הרחוק כבוי",
    "Start at Windows login": "הפעל בכניסה ל-Windows",
    "Quit SlideQueue": "צא מ-SlideQueue",
    "SlideQueue is still running in the tray. Right-click the tray icon to reopen or quit.":
        "SlideQueue עדיין פועל במגש.\nלחיצה ימנית על הסמל פותחת אותו שוב או יוצאת.",
}
