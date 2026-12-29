"""The mail that trials run on: the inbox, the Trash and what the job moved. It's downloaded once and kept in
mail.json, so that trying a changed rule doesn't ask the servers again and sees the same mail as before."""
import datetime
import hashlib
import json

import imap
import message
import store
import sweep
from imap import INBOX, TRASH
from log import Log
from rules import FILTERED
from store import Trouble

FILE = "mail.json"
VALUES = ("account", "folder", "uid", "size", "key", "flagged", "answered", "deleted", "sender", "name", "subject",
          "list_id", "to", "text", "attachments", "cut", "trouble")


class Mail:
    """The messages of the days before `at`, newest first. `remarks` is what the user should know about them,
    and `complete` says whether each account was read."""

    def __init__(self, messages, at, remarks, complete=True):
        self.messages = sorted(messages, key=lambda found: found.received, reverse=True)
        self.at, self.remarks, self.complete = at, remarks, complete


def download(accounts, days):
    at = datetime.datetime.now(datetime.timezone.utc)
    since = at - datetime.timedelta(days=days)
    messages, remarks, complete = [], [], True
    job_folders = [FILTERED, *Log().folders()]
    for account in accounts:
        missing = {}
        try:
            with imap.connect(account) as mailbox:
                there = {mailbox.named(folder) for folder in job_folders} - {None}
                places = {INBOX: INBOX, TRASH: mailbox.trash, **{folder: folder for folder in sorted(there)}}
                for place, folder in places.items():
                    if not folder:
                        continue
                    listed = {found.uid: found for found in mailbox.messages(folder, since)}
                    for found in listed.values():
                        found.folder = place
                    missing = {uid: found for uid, found in listed.items() if not found.trouble}
                    messages += [found for uid, found in listed.items() if uid not in missing]
                    for uid, raw in mailbox.texts(folder, list(missing)):
                        found = missing.pop(uid, None)
                        if found:
                            messages.append(found)
                            if raw is None:
                                found.trouble = "the server didn't send it"
                            else:
                                sweep.read(found, raw)
                    missing = {}  # the server knows nothing of these any more
                if not mailbox.trash:
                    remarks.append(f"{account['name']}: no folder is marked as the Trash, so this is without it.")
        except Trouble as e:
            remarks.append(f"{account['name']}: {e}")
            complete = False
            for found in missing.values():
                found.trouble = str(e)
                messages.append(found)
    return Mail(messages, at, remarks, complete)


def origin(accounts):
    """What a copy depends on besides the days: the accounts, and the code that made these values of the mail."""
    with open(message.__file__, "rb") as f:
        reader = hashlib.sha256(f.read()).hexdigest()
    return {"accounts": [[account[key] for key in ("name", "address", "host")] for account in accounts],
            "reader": reader}


def save(mail, accounts, days):
    store.replace(FILE, json.dumps({
        **origin(accounts), "days": days, "at": mail.at.isoformat(), "remarks": mail.remarks,
        "messages": [{"received": found.received.isoformat(), **{name: getattr(found, name) for name in VALUES}}
                     for found in mail.messages]}))


def saved(accounts, days):
    """The last days of the copy, or None when there is no copy that has them."""
    try:
        with open(store.path(FILE), encoding="utf-8") as f:
            copy = json.load(f)
        if copy["days"] < days or any(copy[key] != value for key, value in origin(accounts).items()):
            return None
        at = datetime.datetime.fromisoformat(copy["at"])
        messages = [restored(values) for values in copy["messages"]]
        return Mail([found for found in messages if found.received >= at - datetime.timedelta(days=days)],
                    at, copy["remarks"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def restored(values):
    found = message.Message.__new__(message.Message)
    vars(found).update({name: values[name] for name in VALUES}, to=[tuple(mailbox) for mailbox in values["to"]],
                       received=datetime.datetime.fromisoformat(values["received"]))
    return found
