"""The user's notes on people and orgs, as memory-extended keeps them: their text for Claude, and the addresses in them.
Without that plugin there are none."""
import collections
import glob
import os
import re

from message import ADDRESS

# How memory-extended saves an address, such as "- Email: priya@example.com (work, former)".
SAVED = re.compile(rf"^- Email: *({ADDRESS.pattern})(?: \(([^()\n]*)\))?\s*$", re.I | re.M)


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
        for address, labels in SAVED.findall(text):
            files = found[address.casefold()]
            former = "former" in [label.strip().casefold() for label in labels.split(",")]
            files[file] = former or files.get(file, False)
    return dict(found)
