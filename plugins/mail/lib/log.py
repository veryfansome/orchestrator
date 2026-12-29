"""log.jsonl: what the job did with each message and why, and what was undone.

A message's first line says who sent it and what was decided. Later lines with the same id add to it. A line that
can't be read is skipped, and one can have keys that this version doesn't know.
"""
import json
import os

import store
from sweep import FILTER, KEEP, NOT_JUDGED, WAITING

FILE = "log.jsonl"
TRIES = 3  # how often a message can fail before it's left as it is
DECISION = ("rule", "outcome", "folder", "why", "tries", "until", "down")  # written together, those that are None too


class Entry:
    """A message in the log. `lines` is what happened to it, oldest first, and the attributes have the newest
    values: `at` is the time of the last line, and `folder` where the message was to go. `decided` is the outcome
    of the last decision, whatever became of the message afterwards."""

    def __init__(self):
        self.lines, self.values = [], {}

    def add(self, line):
        values = {**self.values, **line}
        found = {name: values[name] for name in ("id", "account", "key", "name", "subject", *DECISION)}
        found.update(sender=values["from"], received=store.when(values["received"]), at=store.when(line["at"]),
                     until=store.when(values["until"]) if values["until"] else None, tries=int(values["tries"]),
                     moved=bool(values.get("moved")))
        if "rule" in line:
            found["decided"] = line["outcome"]
        vars(self).update(found)
        self.values = values
        self.lines.append(line)

    @property
    def moving(self):
        """Whether it was to go to a folder, and it isn't confirmed that it did."""
        return self.outcome in (FILTER, KEEP) and bool(self.folder) and not self.moved

    @property
    def open(self):
        """Whether the job isn't done with it. What was undone or has gone is closed, whatever came before."""
        return self.outcome == WAITING or self.tries < TRIES and (self.outcome == NOT_JUDGED or self.moving)

    @property
    def given_up(self):
        return self.tries >= TRIES and (self.outcome == NOT_JUDGED or self.moving)


class Log:
    """`entries` by id, in the order in which the job met them, and how many lines are `unreadable`."""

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

    def folders(self):
        """The folders that mail went to, whatever the rules say by now."""
        return sorted({entry.folder for entry in self.entries.values() if entry.folder})

    def decide(self, message, **decision):
        """Write down what was decided on a message, unless that is what the log says already. Claude's words on why
        it can't be asked can be others each time, so they don't make a difference."""
        entry = self.of(message)
        if entry and all(getattr(entry, name) == value for name, value in decision.items()
                         if name != "why" or not entry.down):
            return entry
        first = {} if entry else {
            "account": message.account, "key": message.key, "received": store.written(message.received),
            "from": message.sender, "name": message.name, "subject": message.subject}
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
