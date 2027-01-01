"""The user's notes on people and orgs, as memory-extended keeps them: their text for Claude, the addresses in them,
which of these a mail rule means that names a note, and whose an address may be that isn't in them. Without that plugin
there are none."""
import collections
import glob
import os
import re
import unicodedata

from message import ADDRESS

# How memory-extended saves an address, such as "- Email: priya@example.com (work, former)".
SAVED = re.compile(rf"^- Email: *({ADDRESS.pattern})(?: \(([^()\n]*)\))?\s*$", re.I | re.M)
# What a note is called, its heading included, and which orgs it belongs to, as in "- Org: Lakeside Singers (parent)".
# What it says below its heading for notes is words. This and `compared` have to agree with entries.py of that plugin.
CALLED = re.compile(r"^(?:#|- (?:Name|(Org)):) (.+?)(?: \(([^()\n]*)\))?\s*$", re.I | re.M)
NOTES = re.compile(r"^\s*## Notes\s*$", re.I | re.M)
WORD = re.compile(r"[^\W_]+(?:'[^\W_]+)*")
ENDING = re.compile(r"'s$|(?<=\w\w\w)'(?:d|ll|re|ve)$")  # "Dana's" is "Dana"


def read():
    """{file: text} of each note, such as people/priya-natarajan.md."""
    folder, found = os.path.expanduser("~/.orchestrator/memory-extended"), {}
    for path in sorted(glob.glob(os.path.join(folder, "people", "*.md"))
                       + glob.glob(os.path.join(folder, "orgs", "*.md"))):
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                found[os.path.relpath(path, folder)] = f.read()
        except OSError:
            pass
    return found


def together(notes):
    """The notes as one text, for Claude."""
    return "\n".join(f"{file}:\n{text.strip()}\n" for file, text in notes.items())


def addresses(notes):
    """{address: {file: whether the note marks it as former}} of the addresses that the notes have in a line of their
    own. One that is mentioned in a sentence can be anyone's."""
    found = collections.defaultdict(dict)
    for file, text in notes.items():
        for address, labels in SAVED.findall(above_notes(text)):
            files = found[address.casefold()]
            files[file] = is_former(labels) or files.get(file, False)
    return dict(found)


def above_notes(text):
    return NOTES.split(text, maxsplit=1)[0]


def is_former(labels):
    return "former" in [label.strip().casefold() for label in labels.split(",")]


def compared(name):
    """The name of a person or an org as it is compared: its words, without case, accents and what is between them."""
    name = unicodedata.normalize("NFKD", name.replace("\u2019", "'"))
    name = "".join(c for c in name if unicodedata.category(c)[0] != "M")
    return " ".join(ENDING.sub("", word).lower() for word in WORD.findall(name))


def names_and_orgs(text):
    """(what a note is called, the orgs that it belongs to), as they are compared. Whoever is marked as a former member
    of an org doesn't belong to it."""
    names, orgs, left = set(), set(), set()
    for org, name, labels in CALLED.findall(above_notes(text)):
        (names if not org else left if is_former(labels) else orgs).add(compared(name))
    return names - {""}, orgs - left


def whose(notes, name, address):
    """The notes on whoever has this name, when the address is nowhere in the notes, also not in a sentence. One that is
    there was settled before, as someone's or as not theirs."""
    there = re.compile(rf"(?<![\w.+-]){re.escape(address)}(?![\w-]|\.\w)", re.I)
    if any(there.search(text) for text in notes.values()):
        return []
    return [file for file, text in notes.items() if compared(name) in names_and_orgs(text)[0]]


def has_name(notes, name, address):
    """The notes on whoever has this name, when no note has the address in a line of its own. This is for a warning, so
    one that is only mentioned, as someone else's perhaps, doesn't count as theirs."""
    if address.casefold() in addresses(notes):
        return []
    return [file for file, text in notes.items() if compared(name) in names_and_orgs(text)[0]]


def stands_for(notes, file, own=()):
    """(the addresses that a mail rule means by this note, the members that have none). An address counts unless the
    note that has it calls it former. The members of an org are the notes that belong to it. The user's `own` addresses
    don't count for an org, and neither does the note of a person who has one, the user's: mail to them can be any
    mail."""
    current = collections.defaultdict(list)
    for address, files in addresses(notes).items():
        for note, former in files.items():
            if not former:
                current[note].append(address)
    if not file.startswith("orgs/"):
        return current[file], []
    names = names_and_orgs(notes[file])[0]
    members = [note for note, text in notes.items() if note != file and names & names_and_orgs(text)[1]
               and not (note.startswith("people/") and set(current[note]).intersection(own))]
    current = {note: [address for address in current[note] if address not in own] for note in (file, *members)}
    return list(dict.fromkeys(sum(current.values(), []))), [note for note in members if not current[note]]
