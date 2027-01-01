"""One run of the job: decide on the mail that came since the last one, act on it, and write down what was done.

A run can end at any point. The next one finds what is open in the log, and goes on from there.
"""
import contextlib
import datetime
import os
import sys
import threading
import traceback

import imap
import judge
import notes
import outbox
import rules
import store
import sweep
from imap import INBOX
from log import DAYS, Log
from past import Past
from store import Trouble
from sweep import FLAG, GONE, KEEP, NOT_JUDGED, SUSPICIOUS, UNDONE, UNSURE, WAITING
from words import clean_reason, counted

DAY = datetime.timedelta(days=1)
SLACK = datetime.timedelta(minutes=10)  # for a server whose clock isn't ours
PAUSE = datetime.timedelta(hours=1)  # after a refused password, or the tries could look like an attack
ENOUGH = 3  # days on which the user wrote to an address, until they're asked whose it is


def run():
    """Exit code 1 when an account couldn't be checked."""
    outbox.tidy()
    with contextlib.suppress(store.Busy), store.locked(0):
        store.private_file("job.err", os.O_TRUNC).close()  # so it has what the last run printed
        end_after(store.seconds("RUN", 15 * 60))
        return check_accounts()
    print("Another run, an undo or a command is at work, so this one ends.")
    return 0


def end_after(limit):
    """launchd starts no run while one is there, so one that hangs must not stay."""
    def end():
        print(f"inbox: the run was ended after {limit:g} seconds", file=sys.stderr, flush=True)
        os._exit(1)
    timer = threading.Timer(limit, end)
    timer.daemon = True
    timer.start()


def check_accounts():
    config, state, log = store.config(), store.state(), Log()
    accounts = [account for account in config["accounts"] if store.started(account)]
    names = [account["name"] for account in accounts]
    if not accounts:
        print("No account is started. mail-init --start <address> does that.")
    _, found, problems = rules.current()
    (saved, own), checks = rules.saved_notes(), []
    asked = judge.Judge(config["model"], saved, store.answers(), store.save_answer, store.seconds("JUDGING", 60),
                        log.files_from)
    state["accounts"] = {name: state["accounts"].get(name, {}) for name in names}
    fine = True
    for account in accounts:
        name, began = account["name"], store.now()
        before = state["accounts"][name]
        if before.get("refused") and began - store.when(before["tried"]) < PAUSE:
            print(f"{name}: waits for an hour after a refused password")
            fine = False
            continue
        about = {**before, "tried": store.written(began), "error": None, "refused": False}
        check = Check(account, found, asked, log)
        checks.append(check)
        check.unsaid = before.get("unsaid", 0)
        try:
            if problems:
                raise Trouble(problems[0])
            check.run(new_since(account, before))
            about["checked"] = about["tried"]
            needed = imap.confirming(account).name and any(rule.attachments for rule in found)
            about["unsaid"] = check.unsaid if needed else 0
        except Trouble as e:
            about.update(error=clean_reason(e), refused=isinstance(e, imap.Refused))
        except Exception as e:  # a fault of ours, which leaves the other accounts alone
            about.update(error=f"{type(e).__name__}, a fault in the plugin")
            traceback.print_exc()
        print(f"{name}: " + (about["error"] or f"checked, {counted(check.decided, 'message')} decided on"))
        fine = fine and not about["error"]
        state["accounts"][name] = about
        store.save_state(state)
    state["judging"] = judging(log, names, asked, state["judging"])
    state["suspicious"] = suspicious(log)
    store.save_state(state)  # before a look into Sent, so that whatever goes wrong with it costs nothing else
    state["addresses"] = unsaved(state["addresses"], checks, saved, own)
    store.save_state(state)
    return 0 if fine else 1


def unsaved(listed, checks, saved, own):
    """The addresses that may belong to someone in the notes: those that are `listed`, until they're in the notes, and
    those of new mail whose sender has the name of someone there. Anyone can write that name. So the mail server has to
    confirm the address, and the user has to have written to it on several days, since a stranger can draw one answer.
    A letter that isn't ASCII can look like one that is."""
    listed = [one for one in listed if notes.whose(saved, one["name"], one["address"])]
    for check in checks:
        for message in check.came:
            address = message.sender
            if (message.confirmed and address.isascii() and address not in (*own, *(one["address"] for one in listed))
                    and notes.whose(saved, message.name, address)):
                days = check.past.wrote(message) or []
                if len(days) >= ENOUGH:
                    listed.append({"address": address, "name": message.name, "days": len(days), "last": days[-1]})
    return listed


def new_since(account, about):
    """The time from which on mail is new to the job, by what state.json says `about` an account that was started."""
    start = store.started(account)
    return max(store.when(about["checked"]) - SLACK, start) if "checked" in about else start


def from_outside(message, account, server):
    """Whether a message is from another domain than the account and its provider. What these deliver to themselves can
    come without a word on who it's from, so it doesn't show whether the server still says that."""
    return bool(message.sender) and message.domain not in (
        *server.own, account["address"].rpartition("@")[2].lower())


def judging(log, names, asked, before):
    """What the warnings need to know of the messages that couldn't be judged or moved. `error` is what Claude said
    about the made-up email, since its words on a real one can repeat what is in it."""
    entries = [entry for entry in log.entries.values() if entry.account in names]
    waiting = [entry.at for entry in entries if entry.open and entry.down]
    found = {"given_up": sum(entry.given_up and store.now() - entry.at < DAY for entry in entries),
             "waiting": len(waiting)}
    if waiting:
        found.update(since=store.written(min(waiting)), error=clean_reason(asked.down or before.get("error") or ""))
    return found


def suspicious(log):
    """A name for each email that went to "Suspicious" in the last days, for the notice. It's another one when the email
    goes there once more."""
    return [f"{entry.id} {store.written(entry.moved_at)}" for entry in log.entries.values()
            if entry.outcome == SUSPICIOUS and entry.moved and store.now() - entry.moved_at < DAYS * DAY]


@contextlib.contextmanager
def moving(log, entry):
    """A move that fails uses up a try, and is written down."""
    try:
        yield
    except Trouble as e:
        log.more(entry, tries=entry.tries + 1, why=clean_reason(e))
        raise


def settle(mailbox, log, entry, back=False):
    """Finish a move that was cut off: when the copy is in its folder, the original goes. One that the user flagged
    or answered since then stays, and the copy goes, unless they had named that message to a command. With `back` the
    copy goes in any case, unless the original is marked as deleted already. One that was on its way out goes too.
    Whichever goes is found first, and the other one is seen after that. Otherwise one that the user drags from the
    folder to where it was meanwhile would count as both."""
    copy = min(mailbox.copies(entry.folder, entry), key=lambda found: found.deleted, default=None)
    if not copy:
        return
    # The original can carry our mark by now. A second copy of the same message stays.
    original = min(mailbox.copies(entry.source, entry), key=lambda found: not found.deleted, default=None)
    spare = not entry.by_command
    if original and not original.deleted and (
            copy.deleted or back or spare and (original.flagged or original.answered)):
        mailbox.remove(copy.uid, entry, entry.folder)
        return
    if copy.deleted:
        return
    if original and mailbox.find(entry.folder, entry):  # or the user has just taken the copy out of there
        mailbox.remove(original.uid, entry, entry.source, spare)
    log.more(entry, moved=True)


class Check:
    """The check of one account. Trouble with the server ends it, and trouble with one message stays with that
    message. `decided` counts the messages that it decided on, and `unsaid` the new ones in a row of which the mail
    server didn't say whether they're from their address. `came` has the new ones. `extra` is what the log gets with
    each decision, besides what the job writes."""
    extra = {}

    def __init__(self, account, found, asked, log):
        self.account, self.rules, self.asked, self.log = account, found, asked, log
        self.decided = self.unsaid = 0
        self.came = []

    def run(self, since):
        """Handle the messages that came `since` then, and those that are open."""
        start = store.started(self.account)
        with imap.connect(self.account) as self.mailbox:
            self.mailbox.allow({folder for rule in self.rules for folder in rule.targets()})
            for entry in self.open_entries():
                if entry.moving:
                    with moving(self.log, entry):
                        settle(self.mailbox, self.log, entry)
                    if entry.moving and entry.by_command:  # that can be given again, and no rule has a say in it
                        self.log.more(entry, outcome=UNDONE, why="the command ended before the message was moved")
            for entry in self.open_entries():
                if entry.received < start:  # from before an uninstall, and what is in the inbox at a start stays
                    self.log.more(entry, rule=entry.rule, outcome=KEEP, folder=None, why="it came before the start")
            waiting = self.open_entries()
            oldest = min([since, *(entry.received for entry in waiting)])
            self.past = self.asked.pasts[self.account["name"]] = Past(self.account, oldest)
            messages = self.mailbox.messages(INBOX, oldest)
            there = {message.key for message in messages}
            for entry in waiting:
                if entry.key not in there:
                    self.log.more(entry, outcome=GONE)
            for message in sorted(messages, key=lambda message: message.received):
                entry = self.log.of(message)
                if message.deleted:
                    continue  # by someone else, who is about to remove it
                if not entry and message.received < since:
                    continue  # older mail that someone moved to the inbox; servers search by whole days
                if entry and not entry.open:
                    continue  # it was handled, and if it had been moved, the user put it back
                if entry and entry.outcome == WAITING and store.now() < entry.until:
                    continue
                if not entry:
                    self.came.append(message)
                    self.listen(message)
                self.handle(message, entry)

    def listen(self, message):
        """Count for `unsaid`."""
        if from_outside(message, self.account, self.mailbox.confirms):
            self.unsaid = self.unsaid + 1 if message.confirmed is None else 0

    def open_entries(self):
        return [entry for entry in self.log.entries.values() if entry.account == self.account["name"] and entry.open]

    def handle(self, message, entry):
        """Decide on a message and do it. Gives what the log has on it then, or None when it has left the inbox."""
        tries, decision = entry.tries if entry else 0, None

        def write(outcome, rule=None, folder=None, why="", tries=tries, until=None, down=False):
            suspect = {"suspect": True} if decision and decision.outcome == SUSPICIOUS != outcome else {}
            return self.log.decide(message, rule=rule and rule.name, outcome=outcome, folder=folder, why=why,
                                   tries=tries, until=until, down=down, files=decision and decision.files,
                                   looked=decision and decision.looked, **suspect, **self.extra)
        try:
            decision = self.decide(message)
            now = decision and self.look_again(message, decision)
            if not now:  # it left the inbox meanwhile
                if entry:
                    self.log.more(entry, outcome=GONE)
                return None
            if now.deleted:
                return None
            if decision.outcome == FLAG and not now.flagged:
                self.mailbox.flag(message.uid, True)
        except Trouble as e:
            write(NOT_JUDGED, decision and decision.rule, why=clean_reason(e), tries=tries + 1)
            raise
        self.decided += 1
        rule = decision.rule
        if decision.outcome == NOT_JUDGED:
            return write(NOT_JUDGED, rule, why=decision.why, tries=tries + (not decision.down), down=decision.down)
        if now.flagged and (decision.folder or decision.outcome == FLAG):
            return write(KEEP, rule, why="it had a flag already")
        if decision.folder and self.past.answered(now):
            return write(KEEP, rule, why="you answered it")
        if decision.folder and store.now() < message.received + decision.wait:
            return write(WAITING, rule, why=decision.why, until=message.received + decision.wait)
        try:
            self.mailbox.allow({decision.folder} - {None})
        except Trouble as e:  # the folders of `Do` were looked at before, so this is about what is suspicious
            return write(UNSURE, rule, why=f"it looks like prompt injection ({decision.why}), and {clean_reason(e)}")
        entry = write(decision.outcome, rule, decision.folder, decision.why)
        if entry.moving:
            with moving(self.log, entry):
                self.mailbox.move(message.uid, entry, INBOX, entry.folder, spare=True)
            self.log.more(entry, moved=True)
        return entry

    def decide(self, message):
        """What the rules say to a message, or None when it has gone."""
        if not message.trouble:
            sent = dict(self.mailbox.texts(INBOX, [message.uid]))
            if not self.mailbox.same(message.uid, message):  # or this could be the text of another one
                return None
            if sent.get(message.uid) is None:
                raise Trouble("the server didn't send a message that it lists")
            sweep.read(message, sent[message.uid], sweep.wants_attachments([self.rules], self.asked), self.past)
        return sweep.decide(message, self.rules, self.asked)

    def look_again(self, message, decision):
        """The message as it is now, or None when it has gone. The user can have dealt with it since it was listed,
        which matters when something is about to be done with it."""
        if not decision.folder and decision.outcome != FLAG:
            return message
        self.mailbox.open(INBOX, write=True)
        return self.mailbox.same(message.uid, message)
