"""log.jsonl: what was done with each message and why, by the rules or by a command, and what was undone.

A message's first line says who sent it and what was decided, and has the names of its attachments when the sender is
confirmed. Later lines with the same id add to it, and one with a `rule` in it is a new decision. A line that can't be
read is skipped, and one can have keys that this version doesn't know.
"""
import json
import os

import store
from imap import INBOX
from judge import Files
from message import ref
from sweep import BY_COMMAND, FILTER, FLAG, KEEP, NOT_JUDGED, PUT_BACK, SUSPICIOUS, UNDONE, WAITING

FILE = "log.jsonl"
TRIES = 3  # how often a message can fail before it's left as it is
NAMED, LETTERS = 10, 100  # how many attachments are named, and how much of each name
EARLIER = 5  # how many earlier emails Claude is told of before a file is opened
DAYS = 30  # how far back `inbox log`, `inbox status` and the notice on suspicious mail look
DECISION = ("rule", "outcome", "folder", "why", "tries", "until", "down")  # written together, those that are None too


def found_suspicious(line):
    """Whether a line says that Claude found prompt injection in the message, whatever was done with it then."""
    return line.get("outcome") == SUSPICIOUS or bool(line.get("suspect"))


class Entry:
    """A message in the log. `lines` is what happened to it, oldest first, and the attributes have the newest
    values: `at` is the time of the last line, and `folder` where the message was to go. `decided` is the outcome
    of the last decision, whatever became of the message afterwards, and `judged` whether that came with a reason: a
    move that has one was decided by Claude. `moved_at` is when the move was confirmed, or None. `source` is the folder
    it was in, `flag` whether a command set its flag (True) or took it off (False), `list` the list of `inbox apply`
    that it was decided for, `files` a `judge.Files` or None, `looked` what a second look went by or None, and `suspect`
    whether it's suspicious but wasn't moved for that, as when it had a flag. Older lines don't have each of these."""

    def __init__(self):
        self.lines, self.values = [], {}

    def add(self, line):
        # A decision starts anew. Otherwise a message that is moved once more would count as moved before it is.
        anew = dict.fromkeys(
            ("moved", "source", "flag", "list", "files", "looked", "suspect")) if "rule" in line else {}
        values = {**self.values, **anew, **line}
        found = {name: values[name] for name in ("id", "account", "key", "name", "subject", *DECISION)}
        found.update(sender=values["from"], received=store.when(values["received"]), at=store.when(line["at"]),
                     until=store.when(values["until"]) if values["until"] else None, tries=int(values["tries"]),
                     moved=bool(values.get("moved")), source=values.get("source") or INBOX, flag=values.get("flag"),
                     list=values.get("list"), looked=values.get("looked"), suspect=bool(values.get("suspect")),
                     files=Files(*values["files"]) if values.get("files") else None)
        if "rule" in line:
            found.update(decided=line["outcome"], judged=bool(line.get("why")), moved_at=None)
        if line.get("moved"):
            found["moved_at"] = found["at"]
        vars(self).update(found)
        self.values = values
        self.lines.append(line)

    @property
    def moving(self):
        """Whether it was to go to a folder, and it isn't confirmed that it did."""
        return self.outcome in (FILTER, KEEP, SUSPICIOUS, BY_COMMAND) and bool(self.folder) and not self.moved

    @property
    def open(self):
        """Whether the job isn't done with it. What was undone or has gone is closed, whatever came before."""
        return self.outcome == WAITING or self.tries < TRIES and (self.outcome == NOT_JUDGED or self.moving)

    @property
    def given_up(self):
        return self.tries >= TRIES and (self.outcome == NOT_JUDGED or self.moving)

    @property
    def acted(self):
        """What was done with it, if there is something to take back."""
        return ("flagged" if self.outcome == FLAG else "waiting" if self.outcome == WAITING
                else "flag changed" if self.outcome == BY_COMMAND and self.flag is not None
                else "not moved" if self.moving
                else "moved" if self.moved and self.outcome not in (PUT_BACK, UNDONE) else None)

    @property
    def by_command(self):
        """Whether the last thing done with it was the user's word on this one message, also when that was undone."""
        return self.decided == BY_COMMAND

    @property
    def suspicious(self):
        """Whether Claude ever found prompt injection in it. An undo says where it belongs, and not that it's fine."""
        return any(map(found_suspicious, self.lines))

    @property
    def places(self):
        """Where the log has the message: in two folders as long as a move isn't confirmed."""
        if self.moving:
            return self.source, self.folder
        return (self.folder if self.moved and self.outcome not in (PUT_BACK, UNDONE) else self.source,)

    def is_in(self, folder):
        """Whether the log has the message in this folder, whatever the case of its name."""
        return folder.lower() in [place.lower() for place in self.places]


class Log:
    """`entries` by id, in the order in which they came into the log, and how many lines are `unreadable`."""

    def __init__(self):
        self.entries, self.by_key, self.unreadable = {}, {}, 0
        try:
            with open(store.path(FILE), encoding="utf-8", errors="replace") as f:
                for line in f:
                    try:
                        self.take(json.loads(line))
                    except (ValueError, KeyError, TypeError):
                        self.unreadable += 1
        except FileNotFoundError:
            pass

    def take(self, line):
        entry = self.entries.get(line["id"]) or Entry()
        entry.add(line)
        self.entries[entry.id] = self.by_key[entry.account, entry.key] = entry
        return entry

    def of(self, message):
        """The entry of a message, or None. The same message in two accounts has two."""
        return self.by_key.get((message.account, message.key))

    def name(self, message):
        """What a message is called in a command: its number here, or else what `ref` makes of it."""
        entry = self.of(message)
        return str(entry.id) if entry else ref(message)

    def named(self, name):
        """The entry with this number, or with this `ref`, or None."""
        return self.entries.get(name) if isinstance(name, int) else next(
            (entry for entry in self.entries.values() if ref(entry) == name), None)

    def folders(self):
        """The folders that rules moved mail to, whatever they say by now."""
        return sorted({entry.folder for entry in self.entries.values() if entry.folder and not entry.by_command})

    def files_from(self, message):
        """(when it came, its subject, the names of its attachments) of the last emails with some that came from this
        one's address before it, the oldest first. One that was suspicious or whose attachments stayed closed doesn't
        show what this sender usually sends, whatever was done with it since."""
        def odd(line):
            return found_suspicious(line) or line.get("files") and not Files(*line["files"]).given
        return sorted((entry.received, entry.subject, entry.values["attachments"]) for entry in self.entries.values()
                      if entry.sender == message.sender and entry.received < message.received
                      and entry.values.get("attachments") and not any(map(odd, entry.lines)))[-EARLIER:]

    def decide(self, message, **decision):
        """Write down what was decided on a message, unless that is what the log says already. Claude's words on why
        it can't be asked can be others each time, so they don't make a difference. A command is written each time,
        since the message can have been elsewhere in between."""
        entry = self.of(message)
        if entry and not entry.by_command and all(getattr(entry, name) == value for name, value in decision.items()
                         if name != "why" or not entry.down):
            return entry
        first = {} if entry else {
            "account": message.account, "key": message.key, "received": store.written(message.received),
            "from": message.sender, "name": message.name, "subject": message.subject}
        if first and message.confirmed and message.attachments:  # or a stranger could say what someone usually sends
            first["attachments"] = [one.name[:LETTERS] for one in message.attachments[:NAMED]]
        until = decision["until"] and store.written(decision["until"])
        return self.write({"id": entry.id if entry else max(self.entries, default=0) + 1, **first, **decision,
                           "until": until})

    def more(self, entry, **values):
        """Add to what the log has on a message."""
        return self.write({"id": entry.id, **values})

    def write(self, line):
        line = {"id": line.pop("id"), "at": store.written(store.now()), **line}
        store.make_folder()
        with os.fdopen(os.open(store.path(FILE), os.O_RDWR | os.O_APPEND | os.O_CREAT, 0o600), "ab+") as f:
            size = f.seek(0, os.SEEK_END)
            f.seek(max(size - 1, 0))
            torn = f.read(1) not in (b"", b"\n")  # or this line would be lost with the one that was cut off
            f.write(b"\n" * torn + json.dumps(line).encode() + b"\n")
        return self.take(line)
