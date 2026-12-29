"""Take back what the job did: messages return to the inbox, flags go, and those that wait stay.

What was taken back is closed in the log, so the next run leaves it alone.
"""
import collections

import imap
import store
from imap import INBOX
from log import Log
from run import settle
from store import Trouble
from sweep import FLAG, PUT_BACK, UNDONE, WAITING
from words import STRANGERS, clean_reason, clock, counted, shown


def acted(entry):
    """What the job did with a message, if there is something to take back."""
    return ("flagged" if entry.outcome == FLAG else "waiting" if entry.outcome == WAITING
            else "not moved" if entry.moving
            else "moved" if entry.moved and entry.outcome not in (PUT_BACK, UNDONE) else None)


def by_id(ids):
    """Exit code 1 when one of them wasn't found or couldn't be taken back."""
    with store.locked(store.seconds("LOCK", 60)):
        log = Log()
        for id in ids:
            if id not in log.entries:
                print(f"The log has no message {id}.")
            elif not acted(log.entries[id]):
                print(f"Message {id} has nothing to take back.")
        found = [log.entries[id] for id in dict.fromkeys(ids) if id in log.entries and acted(log.entries[id])]
        fine = take_back(log, found, PUT_BACK)
        return 0 if fine and all(id in log.entries for id in ids) else 1


def since(time, rule, yes):
    """What the job did since a time, whenever the messages were received. Without a `yes` it only says how much."""
    def chosen(log):
        return [entry for entry in log.entries.values() if acted(entry) and entry.at >= time
                and (rule is None or (entry.rule or "").casefold() == rule.casefold())]
    if not yes:
        found = chosen(Log())
        if not found:
            print("There is nothing to take back.")
            return 0
        numbers = collections.Counter(acted(entry) for entry in found)
        print(f"This would take back what was done with {counted(len(found), 'message')} "
              f"({', '.join(f'{number:,} {what}' for what, number in numbers.items())}), "
              f"from {clock(min(entry.at for entry in found))} to {clock(max(entry.at for entry in found))}. "
              "With --yes it does.")
        return 0
    with store.locked(store.seconds("LOCK", 60)):
        log = Log()
        return 0 if take_back(log, chosen(log), UNDONE) else 1


def take_back(log, entries, outcome):
    """Whether each of them was."""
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
                        said = one(mailbox, log, entry)
                        log.more(entry, outcome=outcome)
                    except Trouble as e:
                        said, fine = f"not taken back: {clean_reason(e)}", False
                    print(f"  {entry.id}  {shown(entry.subject)}  {said}")
        except Trouble as e:
            print(f"{name}: {clean_reason(e)}. So {counted(len(ours), 'message')} there can't be taken back now.")
            fine = False
    return fine


def one(mailbox, log, entry):
    """Take back what was done with one message, and say what that was. Raises Trouble when it can't be."""
    if entry.outcome == WAITING:
        return "stays in the inbox"
    if entry.outcome == FLAG:
        uid = mailbox.find(INBOX, entry)
        mailbox.open(INBOX, write=True)
        if not uid or not mailbox.same(uid, entry):
            raise Trouble("it isn't in the inbox")
        mailbox.flag(uid, False)
        return "has no flag any more"
    if entry.moving:  # a run was cut off, so the original can be in the inbox, marked as deleted
        settle(mailbox, log, entry)
    uid = mailbox.find(entry.folder, entry)
    if uid:
        mailbox.move(uid, entry, entry.folder, INBOX)
        return "is back in the inbox"
    if not mailbox.find(INBOX, entry):
        raise Trouble(f'it is neither in the inbox nor in "{entry.folder}"')
    return "is in the inbox already"
