"""What the `people`, `orgs` and `todos` commands share: the files, the index and the hooks.

Each kind has a folder in ~/.orchestrator/memory-extended/, with a small Markdown file per entry.
"""
import argparse
import contextlib
import datetime
import json
import os
import re
import shlex
import shutil
import signal
import sqlite3
import sys
import unicodedata

STORE = os.path.expanduser("~/.orchestrator/memory-extended")
# Without the home directory, so that a path written with ~ counts too.
ANY_HOME = "/.orchestrator/memory-extended"
INDEX = os.path.join(STORE, ".index.sqlite3")

# How the names in a folder match: a "name" by any of its parts, a "title" only as a whole, a "todo" not at all.
FOLDERS = {"people": "name", "orgs": "title", "todos": "todo"}

VERSION = 4       # of the tables and the keys; another number has the index built again
MAX_LISTED = 8    # files in a line of a hint, and lines in a hint
MAX_WORDS = 4     # in a name that is looked for in a text
MAX_STEM = 60     # characters in a file name, without the .md
MAX_FOUND = 50    # files that `find` lists

SCHEMA = """
DROP TABLE IF EXISTS entry;
DROP TABLE IF EXISTS key;
DROP TABLE IF EXISTS hint;
DROP TABLE IF EXISTS shown;
DROP TABLE IF EXISTS changed;
CREATE TABLE entry (file TEXT PRIMARY KEY, mtime INTEGER, size INTEGER, text TEXT);
CREATE TABLE key (kind TEXT, key TEXT, file TEXT, value TEXT, PRIMARY KEY (kind, key, file)) WITHOUT ROWID;
CREATE INDEX key_file ON key (file);
CREATE TABLE hint (session TEXT, kind TEXT, key TEXT, value TEXT, told INTEGER, day TEXT,
                   PRIMARY KEY (session, kind, key)) WITHOUT ROWID;
CREATE TABLE shown (file TEXT PRIMARY KEY, day TEXT);
CREATE TABLE changed (file TEXT PRIMARY KEY, was TEXT, session TEXT)
"""
# In `shown` is the local day on which a todo was last in the user's list. In `changed` is what a note said before
# someone changed it, until the session that did is told what rests on it. Without a session that's any session.

KINDS = ("name", "org", "email", "phone", "handle", "address")
NOTES = "## Notes"
TODO_KINDS = ("scope", "about", "due", "remind", "done")
PACES = '"3 weeks" or "weekly from 3 weeks before, every 3 days from 1 week before, every session from 2 days before"'
LINE = re.compile(r"- (Name|Org|Email|Phone|Handle|Address|Scope|About|Due|Remind|Done): (.+?)"
                  r"(?: \(([^()]*)\))?\s*$", re.I)

# The lookbehinds in EMAIL and FILE keep them linear on a long text without a break.
EMAIL = re.compile(r"(?<![\w.+-])(?<![\w.+-]')[\w.+-]+(?:'[\w.+-]+)*@[\w-]+(?:\.[\w-]+)+")
PHONE = re.compile(r"(?<!\w)[+(]?\d[\d() .-]{5,18}\d(?!\w)")
HANDLE = re.compile(r"@?[^\W_][\w.-]*")
# A number is a street name alone, as in 120 8 Ave, but not among other words, as in "5 at 42 Mill Road".
ADDRESS = re.compile(r"\b(\d{1,5}[a-z]? (?:\d+ |(?:(?!\d+ )[\w'-]+ ){1,3}))(?:street|st|avenue|ave|road|rd"
                     r"|lane|ln|drive|dr|way|court|ct|place|pl|boulevard|blvd)\b", re.I)
WORD = re.compile(r"[^\W\d_](?:[\w'-]*\w)?")
TITLE_WORD = re.compile(r"[^\W_]+(?:'[^\W_]+)*")
ENDING = re.compile(r"'s$|(?<=\w\w\w)'(?:d|ll|re|ve)$")  # as in Priya's and Priya'll, but not in Sa'd
FILE = re.compile(r"(?<![\w-])(?:(?:people|orgs|todos)/)?[\w-]+\.md")

# Names that are also ordinary words. Alone, they count when capitalised, and not in tool results.
ORDINARY = set("""
    april art ash august bank banks base bell best bill bin black block bond book booth branch brook
    brooks brown buck bush call case cash chance chase church clay cook cross day dean dev don drew early
    east english faith field fields fish fisher flint flowers ford forest foster fox frank free french frost
    gale gates gene grace grant gray green guy ha hall hardy head heath hill hook hope house hunt hunter
    jade jan joy judge jun june key keys king kit knight lake lane law light link little lock long lord
    love low lucky major man mar mark marks marsh max may mercy miles mill mills min mint moon moss noble
    north page park parks pat patience peace penny per pierce pike place pool poor pope post potter
    power price prince queen ram ray read reed rice rich ring rivers rock root rose ruby rush sage
    school self sharp short silver singer sky small smart snow song spring star steel still stone storm
    street strong summer sun swift temple trip van walk walker wall walls ward waters way weeks wells
    west white wild will winter wise wolf wood woods word work worth wright young
""".split())
# These start sentences all the time, so alone they don't count at all.
NOT_ALONE = set("an can do he hi him in just my see so to yes you".split())


def fail(message):
    sys.exit(f"{os.path.basename(sys.argv[0])}: {message}")


# Matching

def plain(text):
    """The text without accents, and with straight apostrophes."""
    if text.isascii():
        return text
    text = unicodedata.normalize("NFKD", text.replace("\u2019", "'"))
    text = "".join(c for c in text if unicodedata.category(c)[0] != "M")
    return unicodedata.normalize("NFC", text)  # NFKD also took Korean syllables apart


def runs(text, longest=MAX_WORDS):
    """Each run of 1 to `longest` neighbouring words that ends at a word."""
    words, end = [], 0
    for match in WORD.finditer(text):
        if text[end:match.start()].strip(" ."):
            words = []
        end = match.end()
        word = ENDING.sub("", match[0])
        if len(word) > 1:
            words = (words + [word])[-longest:]
            for n in range(1, len(words) + 1):
                yield words[-n:]


def alone(word, strict):
    """Whether a word can be a whole name, though it may be an ordinary word too."""
    return word.lower() not in NOT_ALONE and (word.lower() if strict else word) not in ORDINARY


def names(text, strict):
    """{key: as written} for the runs of words that could be a name. Tool results are `strict`."""
    found = {}
    for words in runs(text):
        first, last = words[0], words[-1]
        if strict and (first[0].islower() or last[0].islower()):
            continue
        if len(words) == 1 and not alone(first, strict):
            continue
        found.setdefault(" ".join(words).lower(), " ".join(words))
    return found


def title_words(text):
    """[(what comes before it, word, start, end)] for each word or number."""
    found, end = [], 0
    for match in TITLE_WORD.finditer(text):
        word = ENDING.sub("", match[0])
        found.append((text[end:match.start()].strip(), word, match.start(), match.start() + len(word)))
        end = match.end()
    return found


def titles(text, strict, saved):
    """{key: as written} for the saved titles that are in the text, with all of their words."""
    by_key, lengths = {}, {}
    for title in map(title_words, map(plain, saved)):
        key = " ".join(word.lower() for _, word, _, _ in title)
        by_key.setdefault(key, []).append(title)
        lengths.setdefault(title[0][1].lower(), set()).add(len(title))

    def same(here, title):
        """Whether there is nothing else between the words, and the capitals are there when they have to be."""
        return all((n == 0 or before in ("", "-", "_", saved_before))
                   and not (strict and saved_word[0].isupper() and not word[0].isupper())
                   for n, ((before, word, _, _), (saved_before, saved_word, _, _)) in enumerate(zip(here, title)))

    found = {}
    words = title_words(text) if saved else []
    for i, (_, first, start, _) in enumerate(words):
        for length in lengths.get(first.lower(), ()):
            here = words[i:i + length]
            key = " ".join(word.lower() for _, word, _, _ in here)
            if (key not in found and any(same(here, title) for title in by_key.get(key, ()))
                    and (length > 1 or alone(first, strict))):
                found[key] = " ".join(text[start:here[-1][3]].split())
    return found


def handles(text):
    """{key: as written} for each word, except an ordinary one without an @."""
    found = {}
    for match in HANDLE.finditer(text):
        word = match[0].rstrip("._-")
        key = word.lstrip("@").lower()
        if word.startswith("@") or not (key in ORDINARY or key in NOT_ALONE):
            found.setdefault(key, word)
    return found


def last_digits(phone):
    """The last 9 digits, so that a number is the same with its country code and with a 0 instead."""
    return re.sub(r"\D", "", phone)[-9:]


def digits(phone):
    """All that are significant: without the 0 that stands for the country code."""
    return re.sub(r"\D", "", phone).lstrip("0")


def extract(text, strict, saved=()):
    """{kind: {key: as written}} for whatever in the text could be an entry's, and the saved titles in it."""
    text = plain(text)
    rest = EMAIL.sub("\n", text)  # so sam@example.com isn't also the name Sam
    return {
        "name": names(rest, strict),
        "title": titles(rest, strict, saved),
        "email": {match[0].lower(): match[0] for match in EMAIL.finditer(text)},
        "phone": {last_digits(match[0]): match[0] for match in PHONE.finditer(rest)},
        "handle": handles(rest),
        "address": {match[1].strip().lower(): match[0] for match in ADDRESS.finditer(rest)},
    }


def keys(kind, value):
    """The keys of a value, or none when it isn't one of its kind. Values with the same keys are the same."""
    if kind == "scope":  # a project's directory, or a word
        value = unicodedata.normalize("NFC", value)
        if value.startswith("/"):
            return {os.path.normpath(value)}
        return {value.lower()} if re.fullmatch(r"[^\s/(),-][^\s/(),]*", value) and re.search(r"\w", value) else set()
    value = plain(value)
    if kind == "name":
        return {" ".join(words).lower() for words in runs(value, longest=99)}
    if kind in ("title", "org", "todo"):
        return {" ".join(word.lower() for _, word, _, _ in title_words(value))} - {""}
    if kind == "about":
        return {value} if re.fullmatch(r"(people|orgs)/[^/]+\.md", value) else set()
    if kind in ("due", "done"):
        try:
            return {value} if re.fullmatch(r"\d{4}-\d\d-\d\d", value) and datetime.date.fromisoformat(value) else set()
        except ValueError:
            return set()
    if kind == "remind":
        import todos  # here, because it needs this module too
        return {value} if todos.pace(value) else set()
    if kind == "address":
        return {value.lower(), *extract(value, strict=False)["address"]}
    if kind == "phone":
        digits = last_digits(value)
        return {digits} if PHONE.fullmatch(value) and len(digits) >= 7 else set()
    if kind == "handle":
        # A text gives "jdoe" for "jdoe_", but these can be two handles of one entry.
        exact = value.lstrip("@").lower()
        trimmed = exact.strip("._-")
        return {exact, trimmed} if HANDLE.fullmatch(trimmed) else set()
    return {value.lower()} if EMAIL.fullmatch(value) else set()


def whole(kind, value):
    """The key for all of a value. For a name that is its longest run of words."""
    return max(sorted(keys(kind, value)), key=len, default="")


def label_of(kind):
    """What a kind is called in a file and in a hint."""
    return "name" if kind == "title" else kind


# The files. Each is named by its path in the store, such as people/priya-natarajan.md.

def value_line(folder, line):
    """(kind, value, label) of a line such as "- Email: priya@example.com (work)", or None."""
    match = LINE.match(line)
    if not match:
        return None
    kind = FOLDERS[folder] if match[1].lower() == "name" else match[1].lower()
    value = line.partition(": ")[2].rstrip()
    if kind == "todo" or kind == "scope" and value.startswith("/"):
        return kind, value, None  # the brackets in these are their own
    return kind, match[2], match[3]


def parse(file, text):
    """[(line number, kind, value)] for the heading and the value lines, up to the notes."""
    folder = file.split("/")[0]
    found = []
    for number, line in enumerate(text.split("\n")):
        if is_notes(line):
            break
        if line.startswith("# ") and not found:
            line = "- Name: " + line[2:]
        kind, value, _ = value_line(folder, line) or (None,) * 3
        if kind in (FOLDERS[folder], *(TODO_KINDS if folder == "todos" else KINDS)):
            found.append((number, kind, value))
    return found


def is_notes(line):
    return line.strip().lower() == NOTES.lower()


def is_same(kind, a, b):
    """Whether two values in a file are one. This is stricter for phones, because others share their last digits."""
    if kind == "phone":
        a, b = sorted(map(digits, (a, b)), key=len)
        return a == b or len(a) >= 9 and b.endswith(a)
    return keys(kind, a) == keys(kind, b)


def edit(file, text, values, notes):
    """The text with the values, labels and notes it lacks."""
    lines = text.rstrip("\n").split("\n")
    for kind, value, label in values:
        found = parse(file, "\n".join(lines))
        if kind in ("due", "remind", "done"):  # a todo has one of each, and a new date opens it again
            for number in reversed([number for number, k, _ in found if k == kind or kind == "due" and k == "done"]):
                del lines[number]
            found = parse(file, "\n".join(lines))
        heading = [number for number, _, _ in found if lines[number].startswith("# ")]
        same = {number: v for number, k, v in found if k == kind and is_same(k, v, value)}
        longer = kind == "phone" and same and len(digits(value)) > max(len(digits(v)) for v in same.values())
        if same and not label and not longer:
            continue
        # A number can be there twice, with and without its country code.
        labelled = sorted((number for number in same if number not in heading),
                          key=lambda number: digits(same[number]) != digits(value))
        if labelled:  # a second label joins the first, as in "pnat (GitHub, Slack)"
            labels = ", ".join(filter(None, (LINE.match(lines[labelled[0]])[3], label)))
            label = ", ".join(dict.fromkeys(labels.split(", ")))
            if kind == "phone" and not longer:
                value = same[labelled[0]]  # with its country code
        line = f"- {label_of(kind).title()}: {value}" + (f" ({label})" if label else "")
        value_lines = [(number, k) for number, k, _ in found if number not in heading]
        if labelled:
            lines[labelled[0]] = line
        elif value_lines:
            of_kind = [number for number, k in value_lines if k == kind]
            last = of_kind[-1] if of_kind else value_lines[-1][0]
            lines.insert(last + 1, line)
        elif heading:
            lines[heading[0] + 1:heading[0] + 1] = ["", line]
        else:
            lines[:0] = [line, ""]

    if notes and not any(map(is_notes, lines)):
        lines += ["", NOTES]
    for note in notes:
        if f"- {note}" not in lines:
            lines.append(f"- {note}")
    return "\n".join(lines).rstrip("\n") + "\n"


# The index

def connect():
    os.close(os.open(INDEX, os.O_CREAT, 0o600))  # it has the text of the files
    db = sqlite3.connect(INDEX, timeout=5, isolation_level=None)
    if db.execute("PRAGMA user_version").fetchone()[0] != VERSION:
        with db:
            db.execute("BEGIN IMMEDIATE")
            # Another session may have built it while this one waited.
            if db.execute("PRAGMA user_version").fetchone()[0] != VERSION:
                for statement in SCHEMA.split(";"):
                    db.execute(statement)
                db.execute(f"PRAGMA user_version = {VERSION}")
                sync(db)
    return db


@contextlib.contextmanager
def synced():
    """The index, up to date and locked."""
    db = connect()
    with db:
        db.execute("BEGIN IMMEDIATE")
        sync(db)
        yield db


def sync(db, session=None):
    """Index the files that are new, changed or gone, and keep what a note said before. Runs in the caller's
    transaction. Without a session the changes belong to the one that the command runs in."""
    if session is None:
        session = os.environ.get("CLAUDE_CODE_SESSION_ID", "")
    found = {}
    for folder in filter(is_there, FOLDERS):
        with os.scandir(os.path.join(STORE, folder)) as entries:
            for entry in entries:
                # Editors leave files that start with a dot, and so does `save` when it is interrupted.
                if entry.name.endswith(".md") and not entry.name.startswith("."):
                    try:
                        found[f"{folder}/{entry.name}"] = (entry.stat().st_mtime_ns, entry.stat().st_size)
                    except FileNotFoundError:
                        pass
    known = {file: (mtime, size) for file, mtime, size in db.execute("SELECT file, mtime, size FROM entry")}
    for file in known.keys() | found.keys():
        if known.get(file) == found.get(file):
            continue
        if not file.startswith("todos/"):
            # Of several changes the first text stays, and the last session is told. A new note has no text here yet.
            db.execute("INSERT INTO changed SELECT file, text, ? FROM entry WHERE file = ? "
                       "ON CONFLICT (file) DO UPDATE SET session = excluded.session", (session, file))
        db.execute("DELETE FROM entry WHERE file = ?", (file,))
        db.execute("DELETE FROM key WHERE file = ?", (file,))
        if file in found:
            with open(os.path.join(STORE, file), encoding="utf-8", errors="replace") as f:
                text = f.read()
            db.execute("INSERT INTO entry VALUES (?, ?, ?, ?)", (file, *found[file], text))
            db.executemany("INSERT OR IGNORE INTO key VALUES (?, ?, ?, ?)",
                           [(kind, key, file, value) for _, kind, value in parse(file, text)
                            for key in keys(kind, value)])


def having(db, kind, key):
    """The files that have this key."""
    rows = db.execute("SELECT file FROM key WHERE kind = ? AND key = ? ORDER BY file", (kind, key))
    return [file for file, in rows]


def exists(db, file):
    return db.execute("SELECT 1 FROM entry WHERE file = ?", (file,)).fetchone() is not None


def names_inside(key):
    """The shorter names and titles in a longer one, as (kind, key)."""
    words = whole("title", key).split()
    runs_of_words = {" ".join(words[i:j]) for i in range(len(words)) for j in range(i + 1, len(words) + 1)}
    inside = {("name", part) for part in keys("name", key)} | {("title", part) for part in runs_of_words}
    return inside - {("name", key), ("title", key)}


def lookup(db, found):
    """{(kind, key, value): files} for what matches an entry, without a name inside a longer one that does."""
    hits, inside = {}, set()
    for kind, wanted in found.items():
        for key, value in wanted.items():
            files = having(db, kind, key)
            if files:
                hits[kind, key, value] = files
                if kind in FOLDERS.values():
                    inside |= names_inside(key)
    return {query: files for query, files in hits.items() if query[:2] not in inside}


def lines(hits):
    """[(line, queries)]: a line for each set of files, with the queries that matched them. Best first."""
    groups = {}
    for query, files in hits.items():
        groups.setdefault(tuple(files), []).append(query)

    def rank(group):
        queries = group[1]
        return all(kind in FOLDERS.values() for kind, _, _ in queries), -max(len(value) for _, _, value in queries)

    found = []
    for files, queries in sorted(groups.items(), key=rank):
        matched = ", ".join(f'"{value}" matched {label_of(kind)}' for kind, _, value in queries)
        listed = ", ".join(files)
        if len(files) > MAX_LISTED:
            listed = f"{len(files)} files, listed by `people find {shlex.quote(queries[0][2])}`"
        found.append((f"- {matched}: {listed}", queries))
    return found


# The hooks

def texts(event):
    """The text to look for names in, and the text that shows which files Claude has seen."""
    if event["hook_event_name"] == "UserPromptSubmit":
        return event["prompt"], event["prompt"]
    if event["hook_event_name"] == "MessageDisplay":
        return event["delta"], event["delta"]
    results, inputs = [], []
    for call in event["tool_calls"]:
        inputs.append(json.dumps(call["tool_input"], ensure_ascii=False))
        response = call.get("tool_response") or ""
        if isinstance(response, str):
            results.append(response)
        else:
            results += [block["text"] for block in response if isinstance(block, dict) and block.get("text")]
    # Many tools return JSON as text, and the inputs are JSON here, so a line break can be a literal \n.
    text = "\n".join(results).replace("\\n", "\n").replace("\\t", "\t")
    return text, "\n".join([text, *inputs]).replace("\\n", "\n")


def recall():
    """Tell Claude which files a hook's text matches, once per session for each query."""
    import todos  # here, because it needs this module too
    event = json.load(sys.stdin.buffer)
    event_name = event["hook_event_name"]
    session = "/".join(filter(None, (event["session_id"], event.get("agent_id"))))
    db = connect()
    if event_name == "SessionStart":
        with db:
            db.execute("BEGIN IMMEDIATE")
            sync(db, "")
            db.execute("DELETE FROM hint WHERE day < date('now', '-30 days')")
            db.execute("DELETE FROM shown WHERE file NOT IN (SELECT file FROM entry)")
            compacted = event["source"] == "compact"
            if compacted:
                # What still waits stays, because Claude hasn't seen it.
                db.execute("DELETE FROM hint WHERE session = ? AND told", (session,))
            else:
                # A change whose session ended is told with the next message anywhere. Not here, since nobody may be
                # looking yet.
                db.execute("UPDATE changed SET session = ''")
            due, coming, rest = todos.at_start(db)
            output, context, message = {}, [], []
            for when, files in (("due", due), ("coming up", coming)):
                if files:
                    context += [f"Todos of the collaborator that are {when}, in {STORE}/:",
                                *todos.listed(db, files, "due", "remind", "about")]
                    if not compacted:  # the user doesn't get a message then
                        message += [f"Todos that are {when}:", *todos.for_user(db, files)]
            if rest:
                context += [f"Open todos of the collaborator without a date, in {STORE}/:",
                            *todos.listed(db, rest, "due", "remind")]
            message += filter(None, [todos.problem()])
            if message:
                output["systemMessage"] = "\n".join(message)
        if context:
            context.append("Mention one when it fits what they are doing. `todos done <file>` marks it as done.")
            output["hookSpecificOutput"] = {"hookEventName": event_name, "additionalContext": "\n".join(context)}
        if output:
            print(json.dumps(output))
        return

    text, seen = texts(event)
    if ANY_HOME in seen:  # Claude may just have edited a file
        with db:
            db.execute("BEGIN IMMEDIATE")
            sync(db, event["session_id"])
    saved = [title for title, in db.execute("SELECT DISTINCT value FROM key WHERE kind = 'title'")]
    found = extract(text, event_name == "PostToolBatch", saved)
    # MessageDisplay can't pass anything to Claude, so its matches wait for the next hook that can.
    delivers = event_name != "MessageDisplay"
    told = set(db.execute("SELECT kind, key FROM hint WHERE session = ? AND told", (session,)))
    waiting = []
    if delivers:
        waiting = db.execute("SELECT kind, key, value FROM hint WHERE session = ? AND NOT told",
                             (session,)).fetchall()
    for kind, key, value in waiting:
        found[kind].setdefault(key, value)
    hits = {query: files for query, files in lookup(db, found).items() if query[:2] not in told}
    # A subagent can't ask the user, so what changed waits for the main conversation.
    mine = "FROM changed LEFT JOIN entry USING (file) WHERE session IN (?, '')"
    tells = delivers and not event.get("agent_id") and db.execute(f"SELECT 1 {mine}", (session,)).fetchone()
    if not hits and not waiting and not tells:
        return  # the usual case, without taking the write lock

    named = set(FILE.findall(seen)) if ANY_HOME in seen else set()

    def shown(file):
        return file in named or os.path.basename(file) in named

    new = {}
    for query, files in hits.items():
        rest = [file for file in files if not shown(file)]
        if rest:
            new[query] = rest
    hints = lines(new) if delivers else []
    # Text that is only displayed can name a file, but can't bring up the todos about it.
    seen_itself = [query for query in hits if query not in new and delivers]
    rows = [(*query, 1) for _, queries in hints[:MAX_LISTED] for query in queries]
    rows += [(*query, 2) for query in seen_itself] + [(*query, 0) for query in new if not delivers]
    open_todos = []
    if delivers:
        about = {file for files in hits.values() if len(files) <= MAX_LISTED for file in files}
        open_todos = [todo for todo in todos.about(db, about)
                      if ("todo", todo) not in told and not shown(todo)]
        rows += [("todo", todo, "", 1) for todo in open_todos[:todos.MAX_SHOWN]]
    changed = []
    with db:
        db.execute("BEGIN IMMEDIATE")
        # Those read above and no others: Claude's text may have added more meanwhile.
        db.executemany("DELETE FROM hint WHERE session = ? AND kind = ? AND key = ? AND NOT told",
                       [(session, kind, key) for kind, key, _ in waiting])
        db.executemany("INSERT INTO hint VALUES (?, ?, ?, ?, ?, date('now')) "
                       "ON CONFLICT (session, kind, key) DO UPDATE SET told = max(told, excluded.told)",
                       [(session, *row) for row in rows])
        if tells:
            changed = db.execute(f"SELECT file, was, text {mine} ORDER BY file", (session,)).fetchall()
            db.execute("DELETE FROM changed WHERE session IN (?, '')", (session,))
    context = []
    if hints:
        context = [f"Text here matched notes on people and orgs, in {STORE}/:"]
        context += [line for line, _ in hints[:MAX_LISTED]]
        if len(hints) > MAX_LISTED:
            context.append(f"- and {len(hints) - MAX_LISTED} more matches")
    if open_todos:
        context.append("The collaborator has open todos about them:" if hints else
                       f"The collaborator has open todos about someone or something mentioned here, in {STORE}/:")
        context += todos.listed(db, open_todos, "due", "about")
    if changed:
        try:
            import links  # here, because most hooks end without it
            context += links.told(changed)
        except Exception as error:  # whatever it is, the hints and todos still come
            context.append(f"A note changed, and what rests on it can't be told ({type(error).__name__}: {error}).")
    if context:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": event_name,
                                                 "additionalContext": "\n".join(context)}}))


# The commands

def is_there(folder):
    return os.path.isdir(os.path.join(STORE, folder))


def checked(folder, kind, text):
    """(kind, value, label) for a value given on the command line."""
    called = {"phone": "phone number", "org": "org's name", "due": "date, as in 2027-03-01",
              "remind": f"length or pace, as in {PACES}"}.get(kind, kind)
    # A project's directory may have two spaces in a row.
    line = value_line(folder, f"- {kind}: " + (text if text.startswith("/") else " ".join(text.split())))
    if kind == "name":
        kind = FOLDERS[folder]
        called = "todo" if kind == "todo" else called
    if not line or not keys(kind, line[1]):
        fail(f'"{text}" doesn\'t look like {"an" if called[0] in "aeo" else "a"} {called}')
    return line


def already_saved(db, folder, values):
    """{(kind, key, value): files} of which others in the folder have the same whole name, email or handle."""
    hits = {}
    if folder == "todos":  # the same words can be another todo elsewhere
        import todos  # here, because it needs this module too
        scopes = todos.covered(todos.project()) | todos.keys(value for kind, value, _ in values if kind == "scope")
    for kind, value, _ in values:
        if kind not in (FOLDERS[folder], "email", "handle"):
            continue  # people share an org, a phone or an address
        key = whole(kind, value)
        files = [file for file in having(db, kind, key) if file.startswith(f"{folder}/")
                 and not db.execute("SELECT 1 FROM key WHERE file = ? AND kind = 'done'", (file,)).fetchone()]
        if kind == "todo":
            files = [file for file in files if any(file in having(db, "scope", scope) for scope in scopes)]
        if kind == "name":  # "Sam Lee" is a part of "Sam Lee Jones" but isn't the same name
            files = [file for file in files if any(
                k == "name" and keys(k, v) == keys("name", value) for _, k, v in parse(file, stored_text(db, file)))]
        if files:
            hits[kind, key, value] = files
    return hits


def stored_text(db, file):
    return db.execute("SELECT text FROM entry WHERE file = ?", (file,)).fetchone()[0]


def unused_file(folder, name):
    stem = re.sub(r"[^\w]+", "-", plain(name).lower()).strip("-")
    if len(stem) > MAX_STEM:
        stem = stem[:MAX_STEM + 1].rpartition("-")[0] or stem[:MAX_STEM]
    file, n = f"{folder}/{stem}.md", 2
    while os.path.exists(os.path.join(STORE, file)):
        file, n = f"{folder}/{stem}-{n}.md", n + 1
    return file


def read_file(db, folder, entry):
    """(file, text) for a file name, with or without .md, or a path. It has to be in the folder."""
    path, name = os.path.split(entry)
    file = f"{folder}/{name}" + ("" if name.endswith(".md") else ".md")
    if (path not in ("", folder) and os.path.realpath(path) != os.path.realpath(os.path.join(STORE, folder))
            or not db.execute("SELECT 1 FROM entry WHERE file = ?", (file,)).fetchone()):
        fail(f"no such file: {entry}")
    try:
        with open(os.path.join(STORE, file), encoding="utf-8") as f:
            return file, f.read()
    except UnicodeDecodeError:
        fail(f"{file} isn't UTF-8")


def save(folder, args):
    """`add` and `update`. Returns the file."""
    values = [checked(folder, kind, text) for kind in (TODO_KINDS if folder == "todos" else KINDS)
              for text in getattr(args, kind, [])]
    notes = [" ".join(note.split()) for note in args.note]
    if args.command == "add":
        name = checked(folder, "name", args.entry)
        os.makedirs(os.path.join(STORE, folder), mode=0o700, exist_ok=True)
    elif not is_there(folder):
        fail(f"no such file: {args.entry}")

    db = connect()
    with db:
        # Held until the end, so two sessions can't add the same entry or undo each other's update.
        db.execute("BEGIN IMMEDIATE")
        sync(db)
        if args.command == "add":
            hits = already_saved(db, folder, [name, *values])
            if hits and not args.new:
                fail("\n".join([
                    f"already saved, in {STORE}/:",
                    *(line for line, _ in lines(hits)),
                    f"Use `{folder} update <file>` if this is the same one, or add --new if it isn't.",
                ]))
            file, text = unused_file(folder, name[1]), f"# {' '.join(args.entry.split())}\n"
        else:
            file, text = read_file(db, folder, args.entry)
        text = edit(file, text, values, notes)
        path = os.path.join(STORE, file)
        target = os.path.realpath(path)  # the file can be a link
        tmp = os.path.join(os.path.dirname(target), f".{os.path.basename(target)}.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
        if os.path.exists(target):
            shutil.copymode(target, tmp)
        os.replace(tmp, target)
        sync(db)
    print(f"Saved {path}\n\n{text}", end="")
    return file


def find(text, everything=False):
    """Print what has the text as a name or contact detail, what belongs to such an org, and what has its words."""
    words = text.split()
    # Without a folder nothing is saved, and connecting would fail.
    if not words or not any(map(is_there, FOLDERS)):
        print("nothing matches")
        return
    with synced() as db:
        pass

    found = {}
    for kind in ("name", "title", "email", "phone", "handle", "address"):
        wanted = keys(kind, text)
        if kind == "name":  # all of it, when it is one name and not "Natarajan, Priya"
            name = whole(kind, text)
            wanted = {name} if keys(kind, name) == wanted else set()
        for key in wanted:
            for file in having(db, kind, key):
                found.setdefault(file, f"matched {label_of(kind)}")
    # An org may be called by another of its names there, or have no file of its own.
    orgs = keys("org", text).union(*(keys(kind, value) for file in found if file.startswith("orgs/")
                                     for _, kind, value in parse(file, stored_text(db, file)) if kind == "title"))
    for org in sorted(orgs):
        for file in having(db, "org", org):
            entry = stored_text(db, file)
            line = next(n for n, kind, value in parse(file, entry) if kind == "org" and org in keys(kind, value))
            found.setdefault(file, entry.split("\n")[line][2:].strip())
    for file in [file for file, what in found.items() if what.startswith("matched")]:
        for todo in having(db, "about", file):
            found.setdefault(todo, "")
    problem = None
    try:
        # Filled each time, so that the index, and with it the hooks, works without the extension.
        db.execute("CREATE VIRTUAL TABLE temp.word USING fts5 "
                   "(file UNINDEXED, text, tokenize = 'porter unicode61 remove_diacritics 2')")
        db.execute("INSERT INTO temp.word SELECT file, text FROM entry WHERE file NOT LIKE 'todos/%'")
        # Without the paths of projects, which would match a search for "github", for example.
        rows = []
        for file, entry in db.execute("SELECT file, text FROM entry WHERE file LIKE 'todos/%'"):
            paths = {number for number, kind, value in parse(file, entry) if kind == "scope" and value[0] == "/"}
            rows.append((file, "\n".join(line for number, line in enumerate(entry.split("\n")) if number not in paths)))
        with db:
            db.execute("BEGIN")  # one transaction, which is faster
            db.executemany("INSERT INTO temp.word VALUES (?, ?)", rows)
        query = " ".join('"' + word.replace('"', '""') + '"' for word in words)
        for file, excerpt in db.execute("SELECT file, snippet(word, 1, '', '', '…', 16) FROM temp.word "
                                        "WHERE word MATCH ? ORDER BY rank, file", (query,)):
            found.setdefault(file, " ".join(excerpt.split()))
    except sqlite3.OperationalError as error:
        problem = f"only whole names and contact details were searched ({error})"

    import todos  # here, because it needs this module too
    here = list(found) if everything else todos.in_scope(db, found)
    elsewhere = len(found) - len(here)
    found = {file: todos.described(db, file, "due", "about", "done") if file.startswith("todos/") else found[file]
             for file in here}
    if found:
        print(f"In {STORE}/:")
        for file, what in list(found.items())[:MAX_FOUND]:
            print(f"- {file}: {what}")
        if len(found) > MAX_FOUND:
            print(f"- and {len(found) - MAX_FOUND} more")
    else:
        print("nothing matches" + (" all of these words" if len(words) > 1 else ""))
    if elsewhere:
        print("\n".join(filter(None, [f"{elsewhere} in other scopes, see `todos find --all`", todos.problem()])))
    if problem:
        print(problem)


def arguments(description):
    parser = argparse.ArgumentParser(description=description,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    add = commands.add_parser("add", help="save a new entry")
    add.add_argument("entry", metavar="name", help="the full name")
    update = commands.add_parser("update", help="add to an entry, or label what it has")
    update.add_argument("entry", metavar="file", help="the file name, with or without .md, or its path")
    for command in (add, update):
        for kind in KINDS:
            command.add_argument(f"--{kind}", action="append", default=[], metavar="VALUE",
                                 help=("the org it belongs to; " if kind == "org" else "")
                                 + '"<value>" or "<value> (<label>)"; can be repeated')
        command.add_argument("--note", action="append", default=[],
                             help="one line for the notes; can be repeated")
    add.add_argument("--new", action="store_true",
                     help="save it although another has the same name, email or handle")
    search = commands.add_parser("find", help="search the people, orgs and todos, notes included")
    search.add_argument("words", nargs="+")
    return parser.parse_args()


def main(folder, description):
    def run():
        if sys.argv[1:] == ["recall"]:  # what the hooks run; first, because they run often
            recall()
            return
        args = arguments(description)
        if args.command == "find":
            find(" ".join(args.words))
        else:
            save(folder, args)

    guarded(run)


def guarded(run):
    """Run a command, with a short message for what can go wrong."""
    signal.signal(signal.SIGPIPE, signal.SIG_DFL)  # stop quietly when piped into head
    try:
        run()
    except sqlite3.DatabaseError as error:
        if type(error) is not sqlite3.DatabaseError:
            fail(error)  # a subclass, for a locked index for example
        os.remove(INDEX)
        fail("the index was damaged and has been deleted; it's built again on the next use")
    except OSError as error:
        fail(error)
