"""The mail that trials run on: the inbox, the Trash and what the job moved. It's downloaded once and kept in
mail.json, so that trying a changed rule doesn't ask the servers again and sees the same mail as before. When Claude is
unsure about an email for the first time, the servers are asked what came before it."""
import datetime
import hashlib
import json

import imap
import message
import store
import sweep
from imap import INBOX, TRASH
from log import Log
from past import Past
from rules import FILTERED
from store import Trouble

FILE = "mail.json"
VALUES = ("account", "folder", "uid", "size", "key", "flagged", "answered", "deleted", "seen", "sender", "name",
          "subject", "list_id", "to", "direct", "text", "attachments", "cut", "opened", "trouble", "confirms",
          "confirmed", "wrote", "message_id", "thread", "reply_to",
          "automatic", "draft")
TIMES = ("received", "came")


class Mail:
    """The messages of the days before `at`, newest first. `remarks` is what the user should know about them,
    and `complete` says whether each account was read."""

    def __init__(self, messages, at, remarks, complete=True):
        self.messages = sorted(messages, key=lambda found: found.received, reverse=True)
        self.at, self.remarks, self.complete = at, remarks, complete


def download(accounts, days, wanted):
    """The mail as it is now, with the attachments of the messages for which they're `wanted`."""
    at = datetime.datetime.now(datetime.timezone.utc)
    since = at - datetime.timedelta(days=days)
    messages, remarks, complete = [], [], True
    for account in accounts:
        past = Past(account, since)
        try:
            with imap.connect(account) as mailbox:
                for place, folder in places(mailbox).items():
                    for found in with_texts(mailbox, folder, since, wanted, past) if folder else ():
                        found.folder = place
                        messages.append(found)
                if not mailbox.trash:
                    remarks.append(f"{account['name']}: no folder is marked as the Trash, so this is without it.")
        except Trouble as e:
            remarks.append(f"{account['name']}: {e}")
            complete = False
        remarks += past.remarks()
    return Mail(messages, at, remarks, complete)


def places(mailbox):
    """{what a message says it's in: the folder} of where new mail is by now: the inbox, the Trash, whose folder can be
    None, and the folders that the job moved mail to."""
    there = {mailbox.named(folder) for folder in (FILTERED, *Log().folders())} - {None}
    return {INBOX: INBOX, TRASH: mailbox.trash, **{folder: folder for folder in sorted(there)}}


def with_texts(mailbox, folder, since, wanted, past):
    """The messages that a folder got since a time, each once its text was read. The folder is opened once, or a uid
    could be another message's by then. One that has left meanwhile is dropped. One whose text doesn't come has that as
    its `trouble`, so nothing is decided on it, and when the connection breaks, these come before the Trouble."""
    listed = {found.uid: found for found in mailbox.messages(folder, since)}
    missing = {uid: found for uid, found in listed.items() if not found.trouble}
    yield from (found for uid, found in listed.items() if uid not in missing)
    try:
        for uid, raw in mailbox.sent(list(missing)):
            found = missing.pop(uid, None)
            if found:
                if raw is None:
                    found.trouble = "the server didn't send it"
                else:
                    sweep.read(found, raw, wanted, past)
                found.answered = past.answered(found)
                yield found
    except Trouble as e:
        for found in missing.values():
            found.trouble = str(e)
            yield found
        raise


def origin(accounts):
    """What a copy depends on besides the days: the accounts, and the code that made these values of the mail."""
    with open(message.__file__, "rb") as f:
        reader = hashlib.sha256(f.read()).hexdigest()
    return {"accounts": [[account.get(key) for key in ("name", "address", "host", "confirms")] for account in accounts],
            "reader": reader}


def save(mail, accounts, days):
    store.replace(FILE, json.dumps({
        **origin(accounts), "days": days, "at": mail.at.isoformat(), "remarks": mail.remarks,
        "messages": [{**{name: getattr(found, name).isoformat() for name in TIMES},
                      **{name: getattr(found, name) for name in VALUES}}
                     for found in mail.messages]}))


def saved(accounts, days, wanted):
    """The last days of the copy, or None when there is no copy that has them with what is `wanted`: attachments, or
    whether the user wrote to a sender. A message that can't be read has neither, and isn't judged."""
    def lacks(found):
        wants = wanted(found)
        return None in wants or True in wants and not found.opened
    try:
        with open(store.path(FILE), encoding="utf-8") as f:
            copy = json.load(f)
        if copy["days"] < days or any(copy[key] != value for key, value in origin(accounts).items()):
            return None
        at = datetime.datetime.fromisoformat(copy["at"])
        messages = [restored(values) for values in copy["messages"]]
        messages = [found for found in messages if found.received >= at - datetime.timedelta(days=days)]
        if any(lacks(found) for found in messages if not found.trouble):
            return None
        return Mail(messages, at, copy["remarks"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def restored(values):
    found = message.Message.__new__(message.Message)
    vars(found).update({name: values[name] for name in VALUES}, to=[tuple(mailbox) for mailbox in values["to"]],
                       attachments=[message.Attachment(*one) for one in values["attachments"]],
                       **{name: datetime.datetime.fromisoformat(values[name]) for name in TIMES})
    return found
