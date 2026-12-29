"""Find messages, and move or flag those that the user names.

A message is named by its number in the log, or, when the log doesn't have it, by what `message.ref` makes of it. What
is done here is the user's word, so a flag doesn't keep a message from it, and the job leaves the message alone from
then on.
"""
import datetime

import imap
import store
from imap import INBOX
from log import Log
from message import normal, ref
from run import moving, settle
from store import Trouble
from sweep import BY_COMMAND
from words import STRANGERS, called, clean_reason, counted, line, marks, shown


def find(words, days):
    """The messages whose sender or subject has each of the words, newest first. The server isn't asked for the words,
    since iCloud's finds nothing for some that are there. Exit code 1 when an account can't be read."""
    since, wanted = store.now() - datetime.timedelta(days=days), [normal(word) for word in words]
    accounts, found, fine = store.config()["accounts"], [], True
    if not accounts:
        raise Trouble("there are no accounts yet; mail-init <address> adds one")
    for account in accounts:
        try:
            with imap.connect(account) as mailbox:
                for folder in mailbox.mail_folders():
                    found += [message for message in mailbox.messages(folder, since)
                              if not message.deleted and fits(message, wanted)]
        except Trouble as e:
            print(f"{account['name']}: {clean_reason(e)}. So this is without its mail, or some of it.")
            fine = False
    log = Log()
    if found:
        print(f"{STRANGERS}\n")
    for message in sorted(found, key=lambda message: message.received, reverse=True):
        print(line(message, *marks(message), f"in {called(message.folder)}", name=log.name(message)))
    print(f"{counted(len(found), 'message')} in {counted(days, 'day')}, from the inbox, the Trash and your folders.")
    return 0 if fine else 1


def fits(message, wanted):
    said = "\n".join([message.normal_name, message.sender, message.normal_subject])
    return all(word in said for word in wanted)


def move(names, folder):
    def act(mailbox, log, message):
        to = target(mailbox, folder)
        if message.folder == to:
            return f"is in {called(to)} already"
        entry = write(log, message, folder=to)
        with moving(log, entry):
            mailbox.move(message.uid, entry, message.folder, to, spare=False)
        log.more(entry, moved=True)
        return f"is now in {called(to)}, and was in {called(message.folder)}"
    return each(names, act)


def target(mailbox, folder):
    """The server's name for the folder that the user means. A slip would put a message where nobody looks for it, so
    it has to be there."""
    mailbox.can_move()
    name = {"inbox": INBOX, "trash": mailbox.trash}.get(folder.lower()) or mailbox.named(folder)
    if name and name != mailbox.trash:
        mailbox.allow([name])
    if name not in mailbox.mail_folders():
        raise Trouble(f"there is no folder {called(folder)} that mail can be moved to. There are: "
                      + ", ".join(map(called, mailbox.mail_folders())))
    return name


def flag(names, on):
    def act(mailbox, log, message):
        if message.flagged == on:  # without a line in the log, or an undo would take away the user's own flag
            return "has a flag already" if on else "has no flag"
        mailbox.open(message.folder, write=True)
        if not mailbox.same(message.uid, message):
            raise Trouble(f"it has left {called(message.folder)}")
        mailbox.flag(message.uid, on)
        write(log, message, flag=on)
        return "has a flag now" if on else "has no flag any more"
    return each(names, act)


def write(log, message, folder=None, flag=None):
    return log.decide(message, rule=None, outcome=BY_COMMAND, folder=folder, why="", tries=0, until=None, down=False,
                      source=message.folder, flag=flag)


def locate(mailbox, log, name):
    """A message as it is now, or None. When it's in several folders, after an undo that was cut off or because the user
    made a copy, they mean the one that they see. So the inbox comes first, then where the log has it, and the Trash
    last."""
    entry = log.named(name)
    if entry and entry.moving:
        with moving(log, entry):
            settle(mailbox, log, entry)
    places = [mailbox.named(place) for place in entry.places] if entry else []
    folders = sorted(dict.fromkeys([INBOX, *filter(None, places), *mailbox.mail_folders()]),
                     key=lambda folder: folder == mailbox.trash)
    if entry:
        found = (copy for folder in folders for copy in mailbox.copies(folder, entry))
    else:
        day = datetime.datetime.strptime(name[:len("2027-01-09")], "%Y-%m-%d")
        start, end = day.astimezone(), (day + datetime.timedelta(days=1)).astimezone()
        found = (message for folder in folders for message in mailbox.messages(folder, start, end)
                 if ref(message) == name)
    return next((message for message in found if not message.deleted), None)


def each(names, act):
    """Do something with each message that is named, and print what `act` says of it. Exit code 1 when one of them
    wasn't found or it couldn't be done."""
    with store.locked(store.seconds("LOCK", 60)):
        log = Log()
        left = {name: "isn't in the inbox, the Trash or your folders" if isinstance(name, str) or log.named(name)
                else "is no message in the log" for name in names}
        print(STRANGERS)
        for account in store.config()["accounts"]:
            known = {name: log.named(name) for name in left}
            ours = [name for name, entry in known.items()
                    if (entry.account == account["name"] if entry else isinstance(name, str))]
            if not ours:
                continue
            try:
                with imap.connect(account) as mailbox:
                    for name in ours:
                        message = None
                        try:
                            message = locate(mailbox, log, name)
                            if message:
                                said = act(mailbox, log, message)
                                print(f"  {log.name(message)}  {shown(message.subject)}  {said}")
                                del left[name]
                        except Trouble as e:
                            about = f"{shown(message.subject)}  " if message else ""
                            left[name] = f"{about}not done: {clean_reason(e)}"
            except Trouble as e:
                left.update(dict.fromkeys(ours, f"not done: {account['name']}: {clean_reason(e)}"))
        for name, why in left.items():
            print(f"  {name}  {why}")
        return 1 if left else 0
