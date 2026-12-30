"""Take back what was done last with a message: it returns to where it was, a flag goes or returns, and one that waits
stays.

What was taken back is closed in the log, so the next run leaves it alone.
"""
import collections

import apply
import imap
import store
from log import Log
from rules import SUSPECTS
from run import settle
from store import Trouble
from sweep import FLAG, PUT_BACK, SUSPICIOUS, UNDONE, WAITING
from words import STRANGERS, called, clean_reason, clock, counted, shown

NOTHING = "There is nothing to take back."


def by_id(ids):
    """Exit code 1 when one of them wasn't found or couldn't be taken back."""
    with store.locked(store.seconds("LOCK", 60)):
        log = Log()
        for id in ids:
            if id not in log.entries:
                print(f"The log has no message {id}.")
            elif not log.entries[id].acted:
                print(f"Message {id} has nothing to take back.")
        found = [log.entries[id] for id in dict.fromkeys(ids) if id in log.entries and log.entries[id].acted]
        fine = take_back(log, found, PUT_BACK)
        return 0 if fine and all(id in log.entries for id in ids) else 1


def many(time, of_list, rule, yes):
    """What rules did since a time, whenever the messages were received, or what was done for one list of `inbox apply`.
    What the user had done with one message isn't part of it. Without a `yes` it only says how much that is."""
    def chosen(log):
        return [entry for entry in log.entries.values() if entry.acted and not entry.by_command
                and (entry.list == of_list if of_list else entry.at >= time)
                and (rule is None or (entry.rule or "").casefold() == rule.casefold())]
    if not yes:
        found = chosen(Log())
        if not found:
            print(NOTHING)
            return 0
        numbers = collections.Counter(entry.acted for entry in found)
        suspicious = sum(entry.outcome == SUSPICIOUS and entry.moved for entry in found)
        did = {what: f"{number:,} {what}" for what, number in numbers.items()}
        if suspicious:
            did["moved"] += f', {suspicious:,} of them from "{SUSPECTS}"'
        print(f"This would take back what was done with {counted(len(found), 'message')} ({', '.join(did.values())}), "
              f"from {clock(min(entry.at for entry in found))} to {clock(max(entry.at for entry in found))}. "
              "With --yes it does.")
        return 0
    with store.locked(store.seconds("LOCK", 60)):
        log = Log()
        found = chosen(log)
        if not found:
            print(NOTHING)
            return 0
        apply.forget()  # or an old yes could do again what is taken back here
        return 0 if take_back(log, found, UNDONE) else 1


def take_back(log, entries, outcome):
    """Whether each of them was. What the user had taken back in their mail app before counts as `put back`, however
    it's named here."""
    if not entries:
        return True
    print(STRANGERS)
    accounts, fine = {account["name"]: account for account in store.config()["accounts"]}, True
    for name in dict.fromkeys(entry.account for entry in entries):
        ours = [entry for entry in entries if entry.account == name]
        try:
            if name not in accounts:
                raise Trouble("this account isn't set up any more")
            with imap.connect(accounts[name]) as mailbox:
                for entry in ours:
                    try:
                        said, by_hand = one(mailbox, log, entry)
                        log.more(entry, outcome=PUT_BACK if by_hand else outcome)
                    except Trouble as e:
                        said, fine = f"not taken back: {clean_reason(e)}", False
                    print(f"  {entry.id}  {shown(entry.subject)}  {said}")
        except Trouble as e:
            print(f"{name}: {clean_reason(e)}. So {counted(len(ours), 'message')} there can't be taken back now.")
            fine = False
    return fine


def one(mailbox, log, entry):
    """Take back what was done with one message: (what that was, whether the user had done so before). Raises Trouble
    when it can't be."""
    if entry.outcome == WAITING:
        return "stays in the inbox", False
    before = called(entry.source)
    if entry.outcome == FLAG or entry.flag is not None:
        uid = mailbox.find(entry.source, entry)
        mailbox.open(entry.source, write=True)
        now = uid and mailbox.same(uid, entry)
        if not now:
            raise Trouble(f"it isn't in {before}")
        on = entry.flag is False  # a command took it off
        mailbox.flag(uid, on)
        return "has its flag again" if on else "has no flag any more", now.flagged == on
    if entry.moving:  # it was cut off, so the original can be where it was, marked as deleted
        settle(mailbox, log, entry)
    uid = mailbox.find(entry.folder, entry)
    if uid:
        mailbox.move(uid, entry, entry.folder, entry.source, spare=False)
        return f"is back in {before}", False
    if not mailbox.find(entry.source, entry):
        raise Trouble(f"it is neither in {before} nor in {called(entry.folder)}")
    for copy in mailbox.copies(entry.folder, entry):
        if copy.deleted:  # an undo was cut off before it had removed it
            mailbox.remove(copy.uid, entry, entry.folder)
    return f"is in {before} already", entry.moved
