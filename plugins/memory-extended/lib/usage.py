"""How often people and orgs come up and whether it helps, counted from Claude Code's transcripts.

Only times, file names and the words that matched are kept, in usage.json in the store. They stay when
Claude Code deletes a transcript. This follows the format of the transcripts, which can change in any release.
"""
import calendar
import collections
import datetime
import glob
import json
import os
import re
import tempfile
import time

import entries

SAVED = os.path.join(entries.STORE, "usage.json")
DAYS = 90   # that the counts go back, except those by month
ENOUGH = 5  # hints for a word that never helped, or sessions with hints that can't be found
READER = 1  # another number has all transcripts read again; raise it when `read` changes

HEADER = f"in {entries.STORE}/:"
FILES = r"(?:people|orgs)/[^/\n]+?\.md"
HINT = re.compile(rf'^- (".* matched \w+): ({FILES}(?:, {FILES})*|\d+ files, listed by .*)$', re.M)
WORDS = re.compile(r'"(.*?)" matched \w+(?=, "|$)')
FOUND = re.compile(rf"^- ({FILES}): matched name$", re.M)

MONTHS = [name.lower() for name in calendar.month_abbr]
DAY = r"(\d{1,2})(?:st|nd|rd|th)?"
DATE = re.compile(rf"\b(20\d\d)-(\d\d)(?:-(\d\d))?(?!\d)|\b(?:{DAY} )?(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?"
                  r"|May|June?|July?|Aug(?:ust)?|Sept?(?:ember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.? "
                  rf"(?:{DAY},? )?(20\d\d)\b", re.I)


class Uncounted(Exception):
    """Why the usage can't be told."""


def write(path, text):
    """Replace a file with one that only the user can read, also when two pages are made at once."""
    file, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".new-")
    with open(file, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


# Counting

def text_of(content):
    if isinstance(content, str):
        return content
    return "\n".join(block if isinstance(block, str) else block.get("text") or "" for block in content or [])


def day(when):
    """The local day of a time in a transcript."""
    return datetime.datetime.fromisoformat(when[:19] + "+00:00").astimezone().date().isoformat()


def names(text, file):
    """Whether a tool's input names the file: people/{ana-cruz,bo-lund}.md, ana-cruz.md or `people update ana-cruz`."""
    folder, name = file[:-3].split("/")
    if name not in text:
        return False  # the usual case, and much faster
    name = re.escape(name)
    return re.search(rf"\b{folder}/(?:[^\s\"']*[{{,])?{name}(?![\w-])|(?<![\w/-]){name}\.md(?![\w-])"
                     rf"|\b{folder} update \\?[\"']?{name}(?![\w-])", text) is not None


def read(lines):
    """({(time, words, files): files that were used}, {(time, file) searched for by name without a hint},
    {(time, todo) that was added}) in the lines of a transcript.

    A hint for a word with too many files doesn't list them. It is used, as "", by searching for the word."""
    hints, searched, added, commands, known = {}, set(), set(), {}, set()

    def follow(entry):
        when = entry["timestamp"]
        day(when)  # or it isn't a time
        if entry["type"] == "attachment":
            context = text_of(entry["attachment"].get("content"))
            if entry["attachment"]["type"] != "hook_additional_context" or HEADER not in context:
                return
            for words, files in HINT.findall(context):
                files = tuple(re.findall(rf"{FILES}(?=, |$)", files))
                hints[when, tuple(WORDS.findall(words)), files] = set()
                known.update(files)
            return
        blocks = entry["message"]["content"] if entry["type"] in ("assistant", "user") else ""
        for block in blocks if isinstance(blocks, list) else ():
            if block["type"] == "tool_use":
                commands[block["id"]] = block["input"].get("command") or ""
                text = json.dumps(block["input"], ensure_ascii=False).replace("\\n", "\n").replace("\\t", "\t")
                for (_, words, files), used in hints.items():
                    used.update(file for file in files if file not in used and names(text, file))
                    if not files and " find " in text and any(word in text for word in words):
                        used.add("")
                known.update(re.findall(FILES, text))
            elif block["type"] == "tool_result":
                command, text = commands.get(block["tool_use_id"], ""), text_of(block.get("content"))
                if "todos add" in command:  # `todos done` says what it saved too
                    saved = [part for part in text.split(f"Saved {entries.STORE}/")[1:] if "\n- Done: " not in part]
                    added.update((when, part.split("\n")[0]) for part in saved if part.startswith("todos/"))
                hinted = any(not files and any(word in command for word in words) for _, words, files in hints)
                if f"In {entries.STORE}/:" in text and not hinted:
                    searched.update((when, file) for file in FOUND.findall(text) if file not in known)
                known.update(re.findall(FILES, text))

    for line in lines:
        if b"memory-extended/" in line or b'"tool_use"' in line:
            try:
                follow(json.loads(line))
            except (AttributeError, KeyError, TypeError, ValueError):
                pass  # not finished yet, or of another shape, which `usage` notices when it has the hints
    return hints, searched, added


def load():
    try:
        with open(SAVED, encoding="utf-8") as f:
            saved = json.load(f)
        return (saved["read"] if saved["reader"] == READER else {}, {(when, tuple(words), tuple(files)): set(used)
                                for when, words, files, used in saved["hints"]},
                {(when, file) for when, file in saved["searched"]}, {(when, file) for when, file in saved["added"]})
    except FileNotFoundError:
        return {}, {}, set(), set()
    except (OSError, KeyError, TypeError, ValueError) as error:
        raise Uncounted(f"Can't read {SAVED} ({type(error).__name__}: {error}). It is left as it is.")


def count(claude):
    """(hints, searched, added) of all time, after reading the transcripts that are new or have changed."""
    reads, hints, searched, added = load()
    since, start = reads.get(str(claude), 0), time.time()
    for path in glob.iglob(os.path.join(glob.escape(str(claude)), "projects/**/*.jsonl"), recursive=True):
        try:
            if os.path.getmtime(path) < since:
                continue
            with open(path, "rb") as f:
                data = f.read()
        except OSError:
            continue  # deleted meanwhile
        if b"memory-extended/" not in data:
            continue
        new_hints, new_searched, new_added = read(data.split(b"\n"))
        for hint, used in new_hints.items():  # a copy of a session has the same ones
            hints.setdefault(hint, set()).update(used)
        if "/subagents/" not in path:  # what a subagent looks up can have been a hint to the one that started it
            searched |= new_searched
        added |= new_added
    reads[str(claude)] = start

    text = json.dumps({"reader": READER, "read": reads, "searched": sorted(searched), "added": sorted(added),
                       "hints": [[*hint, sorted(used)] for hint, used in sorted(hints.items())]}, ensure_ascii=False)
    write(SAVED, text)
    return hints, searched, added


# What the page shows

def times(number, what="time"):
    return f"{number} {what}{'' if number == 1 else 's'}"


def usage(claude):
    """({file: a line about it}, [(title, summary, text)] about all of them)"""
    hints, searched, added = count(claude)
    last = max((when for when, _, _ in hints), default="")[:10]
    with entries.synced() as db:
        # The index knows of the hints too, but not whether they helped, and only for a month.
        sessions = {session.split("/")[0] for session, in db.execute(
            "SELECT session FROM hint WHERE told = 1 AND kind != 'todo' AND day > ?", (last,))}
        there = {file for file, in db.execute("SELECT file FROM entry")}
        done = {file for file, in db.execute("SELECT file FROM key WHERE kind = 'done'")}
    projects = os.path.join(glob.escape(str(claude)), "projects/*")
    lost = sum(bool(glob.glob(os.path.join(projects, glob.escape(session) + ".jsonl"))) for session in sessions)
    if lost >= ENOUGH:
        raise Uncounted(f"{lost} sessions had hints that can't be found in their transcripts. "
                        "The format of Claude Code's transcripts may have changed.")

    hints = {(day(when), when, words, files): used for (when, words, files), used in hints.items()}
    searched, added = ({(day(when), when, file) for when, file in events} for events in (searched, added))
    months = collections.defaultdict(lambda: [0, 0])
    for (date, *_), used in hints.items():
        months[date[:7]][0] += 1
        months[date[:7]][1] += bool(used)

    today = datetime.date.today()
    since = max((today - datetime.timedelta(days=DAYS)).isoformat(),
                min([date for date, *_ in (*hints, *searched, *added)], default=today.isoformat()))
    hints = {hint: used for hint, used in hints.items() if hint[0] >= since}
    by_file, by_word = collections.defaultdict(list), collections.defaultdict(list)
    for (date, _, words, files), used in hints.items():
        for file in files:
            by_file[file].append((date, file in used))
        for word in {word.lower(): word for word in words}.values():
            by_word[word.lower()].append((word, files, used))

    about = {}
    for file in there:
        found = sorted(by_file[file])
        about[file] = f"No hints since {since}." if not found else (
            f"{times(len(found), 'hint')} since {since}, {sum(used for _, used in found)} used. "
            f"The last was on {found[-1][0]}.")

    idle = []
    for found in sorted(by_word.values(), key=len, reverse=True):
        files = [f"[[{file}]]" for file in sorted({file for _, files, _ in found for file in files} & there)]
        if any(not files for _, files, _ in found):
            files.append(f"more than {entries.MAX_LISTED} files")
        if len(found) >= ENOUGH and files and not any(used for _, _, used in found):
            idle.append(f'- "{found[-1][0]}" {times(len(found))}: {", ".join(files)}')

    looked_up = [f"- {date}: [[{file}]]" for date, _, file in sorted(searched, reverse=True)
                 if date >= since and file in there]

    latest = {file: date for date, _, file in sorted(added) if date >= since}
    waiting = [(today - datetime.date.fromisoformat(date)).days for file, date in latest.items()
               if file in there - done]
    finished = len(latest.keys() & there & done)
    return about, [
        ("Hints", f"{len(hints)} since {since}, {sum(map(bool, hints.values()))} used",
         "\n".join(f"- {month}: {times(all_of_them, 'hint')}, {used} used"
                   for month, (all_of_them, used) in sorted(months.items(), reverse=True))
         + "\n\nA hint is used when Claude opens or changes the file later in the session. "
           "One that isn't used can still have been right."),
        ("Words that never helped", f"{len(idle)} since {since}",
         "\n".join(idle) + f"\n\nWords with {ENOUGH} hints or more, none of them used. An ordinary word among them "
                           "may belong in the list of ordinary words in `lib/entries.py`."),
        ("Looked up without a hint", f"{len(looked_up)} since {since}",
         "\n".join(looked_up) + "\n\nClaude searched for these by name, though no hint had come up in that session."),
        ("Todos saved by Claude", f"{len(latest)} since {since}, {finished} done",
         f"- Done: {finished}\n- Deleted: {len(latest.keys() - there)}\n- Open: {len(waiting)}"
         + (f", the oldest for {times(max(waiting), 'day')}" if waiting else "")
         + "\n\nThese are the todos of every project and scope."),
    ]


def passed(text, written):
    """A date that was still to come when the text was written, in a line without a date that still is."""
    written, today = datetime.date.fromtimestamp(written), datetime.date.today()
    for line in text.split("\n"):
        dates = []
        for match in DATE.finditer(line):
            year, month = match[1] or match[7], match[2] or MONTHS.index(match[5][:3].lower())
            date = match[3] or match[4] or match[6]
            try:
                first = datetime.date(int(year), int(month), int(date or 1))
            except ValueError:
                continue
            last = first if date else first.replace(day=calendar.monthrange(first.year, first.month)[1])
            dates.append((first, last, match[0]))
        if all(last < today for _, last, _ in dates):
            for first, _, shown in dates:
                if first > written:
                    return shown
    return ""
