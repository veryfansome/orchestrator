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
import rules
import store
import sweep
from imap import INBOX
from log import Log
from store import Trouble
from sweep import FLAG, GONE, KEEP, NOT_JUDGED, WAITING
from words import clean_reason, counted

DAY = datetime.timedelta(days=1)
SLACK = datetime.timedelta(minutes=10)  # for a server whose clock isn't ours
PAUSE = datetime.timedelta(hours=1)  # after a refused password, or the tries could look like an attack


def run():
    """Exit code 1 when an account couldn't be checked."""
    with contextlib.suppress(store.Busy), store.locked(0):
        store.private_file("job.err", os.O_TRUNC).close()  # so it has what the last run printed
        end_after(store.seconds("RUN", 15 * 60))
        return check_accounts()
    print("Another run or an undo is at work, so this one ends.")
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
    found, problems = rules.current()
    asked = judge.Judge(config["model"], judge.notes(), store.answers(), store.save_answer,
                        store.seconds("JUDGING", 60))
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
        try:
            if problems:
                raise Trouble(problems[0])
            check.run(store.when(before["checked"]) if "checked" in before else store.started(account))
            about["checked"] = about["tried"]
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
    store.save_state(state)
    return 0 if fine else 1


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


def settle(mailbox, log, entry):
    """Finish a move that was cut off: when the copy is in its folder, the original goes. One that the user flagged
    or answered since then stays, and the copy goes. Whichever goes is found first, and the other one is seen after
    that. Otherwise one that the user drags from the folder to the inbox meanwhile would count as both."""
    copy = mailbox.find(entry.folder, entry)
    if not copy:
        return
    # The original can carry our mark by now. A second copy of the same message stays.
    original = min(mailbox.copies(INBOX, entry), key=lambda found: not found.deleted, default=None)
    if original and not original.deleted and (original.flagged or original.answered):
        mailbox.remove(copy, entry, entry.folder)
        return
    if original and mailbox.find(entry.folder, entry):  # or the user has just taken the copy out of there
        mailbox.remove(original.uid, entry, INBOX, spare=True)
    log.more(entry, moved=True)


class Check:
    """The check of one account. Trouble with the server ends it, and trouble with one message stays with that
    message. `decided` counts the messages that it decided on."""

    def __init__(self, account, found, asked, log):
        self.account, self.rules, self.asked, self.log = account, found, asked, log
        self.decided = 0

    def run(self, checked):
        name, start = self.account["name"], store.started(self.account)
        since = max(checked - SLACK, start)
        with imap.connect(self.account) as self.mailbox:
            self.mailbox.allow({folder for rule in self.rules for folder in rule.targets()})
            for entry in self.open_entries():
                if entry.moving:
                    with self.moving(entry):
                        settle(self.mailbox, self.log, entry)
            for entry in self.open_entries():
                if entry.received < start:  # from before an uninstall, and what is in the inbox at a start stays
                    self.log.more(entry, rule=entry.rule, outcome=KEEP, folder=None, why="it came before the start")
            waiting = self.open_entries()
            messages = self.mailbox.messages(INBOX, min([since, *(entry.received for entry in waiting)]))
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
                self.handle(message, entry)

    def open_entries(self):
        return [entry for entry in self.log.entries.values() if entry.account == self.account["name"] and entry.open]

    @contextlib.contextmanager
    def moving(self, entry):
        """A move that fails uses up a try, and ends the check of this account."""
        try:
            yield
        except Trouble as e:
            self.log.more(entry, tries=entry.tries + 1, why=clean_reason(e))
            raise

    def handle(self, message, entry):
        tries, decision = entry.tries if entry else 0, None

        def write(outcome, rule=None, folder=None, why="", tries=tries, until=None, down=False):
            return self.log.decide(message, rule=rule and rule.name, outcome=outcome, folder=folder, why=why,
                                   tries=tries, until=until, down=down)
        try:
            decision = self.decide(message)
            now = decision and self.look_again(message, decision)
            if not now:  # it left the inbox meanwhile
                if entry:
                    self.log.more(entry, outcome=GONE)
                return
            if now.deleted:
                return
            if decision.outcome == FLAG and not now.flagged:
                self.mailbox.flag(message.uid, True)
        except Trouble as e:
            write(NOT_JUDGED, decision and decision.rule, why=clean_reason(e), tries=tries + 1)
            raise
        self.decided += 1
        rule = decision.rule
        if decision.outcome == NOT_JUDGED:
            write(NOT_JUDGED, rule, why=decision.why, tries=tries + (not decision.down), down=decision.down)
        elif now.flagged and (decision.folder or decision.outcome == FLAG):
            write(KEEP, rule, why="it had a flag already")
        elif now.answered and decision.folder:
            write(KEEP, rule, why="you answered it")
        elif decision.folder and store.now() < message.received + rule.wait():
            write(WAITING, rule, why=decision.why, until=message.received + rule.wait())
        else:
            entry = write(decision.outcome, rule, decision.folder, decision.why)
            if entry.moving:
                with self.moving(entry):
                    self.mailbox.move(message.uid, entry, INBOX, entry.folder)
                self.log.more(entry, moved=True)

    def decide(self, message):
        """What the rules say to a message, or None when it has gone."""
        if not message.trouble:
            sent = dict(self.mailbox.texts(INBOX, [message.uid]))
            if not self.mailbox.same(message.uid, message):  # or this could be the text of another one
                return None
            if sent.get(message.uid) is None:
                raise Trouble("the server didn't send a message that it lists")
            sweep.read(message, sent[message.uid])
        return sweep.decide(message, self.rules, self.asked)

    def look_again(self, message, decision):
        """The message as it is now, or None when it has gone. The user can have dealt with it since it was listed,
        which matters when something is about to be done with it."""
        if not decision.folder and decision.outcome != FLAG:
            return message
        self.mailbox.open(INBOX, write=True)
        return self.mailbox.same(message.uid, message)
