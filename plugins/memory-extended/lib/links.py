"""What rests on a note: mail rules and shared memories that name its file in a line `- Note:`, and mail rules that go
by the addresses in it, which name it in `- From:` or `- To:`.

When the note changes, Claude is told which they are and what changed. It proposes what follows from that, and the user
decides. Another kind of instruction joins with a line in PLACES.
"""
import collections
import difflib
import glob
import os
import re

import entries

HOME = os.path.dirname(entries.STORE)

# What it's called, its files below ~/.orchestrator/, and what to mind when it's changed.
PLACES = (
    ("mail rule", "mail/rules.md",
     "Change a mail rule as the skill mail:manage says. Without that skill, change the value and touch nothing else, "
     "since an error in rules.md stops the sorting. When the old value can still be in use, such as an address, add "
     "a line of the same kind instead of replacing it. A rule whose `From` or `To` names the note goes by the "
     "addresses in it, and for an org also by those of the notes whose `- Org:` line has one of its names. It follows "
     "a change by itself. When a note that a `From` or `To` names is gone, no mail is sorted until the line is changed "
     "or the note is back, so tell the user now. When the org has a new name, its old one has to stay as `- Name:`."),
    ("shared memory", "memory-extended/*.md",
     "The description of a shared memory and its line in MEMORY.md can have the same fact."),
)
ADVICE = ("If the change doesn't matter to it, don't mention it. If it no longer fits, say so in your answer and "
          "suggest the edit, with the day from which it holds when that is still to come. Look for the old value in "
          "the rest of that file too. Make the edit after the user's yes. If they want it later, save a todo.")

MAX_LINE = 200   # characters
MAX_TOLD = 6000  # of the 10,000 that a hook can add, since hints and todos come in the same output
CUT = "… (cut here)"

# In From and To only with the .md, as the plugin mail reads it: "People/Culture" is a sender's name.
LINK = re.compile(r"\s*-\s*(?:Note\s*:|(?:From|To)\s*:(?=.*\.md\b))(.*)", re.I)
# At the start of a path or below the store, so not in the address of a web page.
FILE = re.compile(r"(?:(?<![\w/-])|(?<=memory-extended/))(?:people|orgs)/[\w.-]+", re.I)
HEADING = re.compile(r"##(\s|$)")

Link = collections.namedtuple("Link", "what path lines number notes")  # the number counts from 0


def normal(file):
    """The name of a note's file as it is compared: in lower case, without accents, and ending in .md."""
    file = entries.plain(file).lower().rstrip(".")
    return file if file.endswith(".md") else file + ".md"


def links():
    """Each line that names notes, with the lines of its file."""
    found = []
    for what, files, _ in PLACES:
        for path in sorted(glob.glob(os.path.join(glob.escape(HOME), files))):
            try:
                with open(path, encoding="utf-8", errors="replace") as f:
                    lines = f.read().split("\n")
            except OSError:
                continue
            for number, line in enumerate(lines):
                link = LINK.fullmatch(line)
                notes = {normal(file) for file in FILE.findall(entries.plain(link[1]))} if link else ()
                if notes:
                    found.append(Link(what, path, lines, number, notes))
    return found


def broken(files):
    """[(path, number of the line, line, note)] for each link to a note that isn't among these files."""
    there = set(map(normal, files))
    return [(link.path, link.number + 1, link.lines[link.number], note)
            for link in links() for note in sorted(link.notes - there)]


def section(link):
    """The lines from the heading above the link to the next one. A file without such headings comes whole."""
    headings = [number for number, line in enumerate(link.lines) if HEADING.match(line)]
    start = max((number for number in headings if number <= link.number), default=0)
    end = min((number for number in headings if number > link.number), default=len(link.lines))
    return "\n".join(link.lines[start:end]).strip("\n").split("\n")


def difference(was, now):
    """The lines that went and came. Blank ones and spaces at the end don't count."""
    was, now = ([line.rstrip() for line in text.split("\n") if line.strip()] for text in (was, now))
    found = []
    for what, i, j, k, m in difflib.SequenceMatcher(None, was, now).get_opcodes():
        if what != "equal":
            found += [f"-{line}" for line in was[i:j]] + [f"+{line}" for line in now[k:m]]
    return found


def size(lines):
    return sum(len(line) + 1 for line in lines)


def cut(lines, room):
    """The lines that fit into this many characters."""
    lines = [line if len(line) <= MAX_LINE else line[:MAX_LINE - len(CUT)] + CUT for line in lines]
    if size(lines) <= room:
        return lines
    while lines and size([*lines, CUT]) > room:
        lines.pop()
    return [*lines, CUT]


def told(changed):
    """The lines for Claude about the notes that something rests on, or none. `changed` has the file of each note, the
    text it had, and the one it has now, which is None when the file is gone."""
    changed = [(file, now, difference(was, now or "")) for file, was, now in changed]
    found = links() if any(lines for _, _, lines in changed) else []
    parts, places = [], set()  # a part has a heading and the text below it
    for file, now, lines in changed:
        resting = [link for link in found if normal(file) in link.notes]
        if lines and resting:
            parts.append((f"{file}{', which is gone' if now is None else ''}:", lines))
            parts += [(f"This {link.what} names it ({link.path}, line {link.number + 1}):", section(link))
                      for link in resting]
            places |= {link.what for link in resting}
    if not parts:
        return []

    first = f"Notes changed that something rests on, in {entries.STORE}/:"
    last = [ADVICE, *(advice for what, _, advice in PLACES if what in places)]
    # What is named is named in any case. The texts share the room that is left.
    room = MAX_TOLD - size([first, *(heading for heading, _ in parts), *last])
    lines = [first]
    for number, (heading, text) in enumerate(parts):
        text = cut(text, room // (len(parts) - number))
        room -= size(text)
        lines += [heading, *text]
    return lines + last
