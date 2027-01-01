"""Apply the rules to mail that is in the inbox already: first a list of what they would do, and then what it says.

The list is kept in apply.json, and the yes to it names it. So what is done is what was shown, and a message that isn't
as it was by then is left alone.
"""
import collections
import contextlib
import datetime
import hashlib
import json
import os
import types

import imap
import judge
import notes
import rules
import run
import store
import sweep
from download import with_texts
from imap import INBOX
from log import Log
from past import Past
from status import what_happened
from store import Trouble
from sweep import FILTER, FLAG, GONE, KEEP, NOT_JUDGED, PUT_BACK, SUSPICIOUS, UNDONE, UNSURE
from words import (
    STRANGERS, called, clean, clean_reason, counted, line, marks, remarks, show, show_files, show_others, shown)

FILE = "apply.json"
SECONDS = 3  # about how long a message takes
IN_A_ROW = 3  # so many failures mean that the rest would fail too


def fingerprint(text):
    return hashlib.sha256(text.encode()).hexdigest()


# The list

def list_mail(days, name):
    """Print what the rules would do with the mail of these days, or one of them, and keep that. Exit code 1 when the
    rules, an account or Claude wasn't in order."""
    text, found, problems = rules.current()
    if problems:
        print("\n".join(problems))
        return 1
    wanted = next((rule for rule in found if rule.name.casefold() == name.casefold()), None) if name else None
    if name and not wanted:
        raise Trouble(f'there is no rule "{name}". There are: {", ".join(rule.name for rule in found)}')
    config, state = store.config(), store.state()
    accounts = {account["name"]: account for account in config["accounts"]}
    if not accounts:
        raise Trouble("there are no accounts yet; mail-init <address> adds one")

    asked = judge.Judge(config["model"], notes.read(), store.answers(), store.save_answer, earlier=Log().files_from)
    since, messages, fine = store.now() - datetime.timedelta(days=days), [], True
    asked.pasts = {name: Past(account, since) for name, account in accounts.items()}
    for account in accounts.values():
        try:
            messages += in_inbox(asked.pasts[account["name"]], found, sweep.wants_attachments([found], asked))
        except Trouble as e:
            print(f"{account['name']}: {clean_reason(e)}. So this is without its mail.")
            fine = False
    log = Log()  # after the inbox, so that it has what a run did meanwhile
    ours = [message for message in messages if not the_jobs(
        message, log.of(message), accounts[message.account], state["accounts"].get(message.account, {}))]
    left, would, unsure, others, read = collections.Counter(), [], [], [], []
    for message, (decision,) in zip(ours, sweep.decide_each(ours, [found], asked)):
        if wanted and decision.rule is not wanted and decision.outcome != NOT_JUDGED:
            continue
        read.append(decision.files)
        as_it_is = decision.outcome == KEEP and not decision.folder
        why = None if as_it_is else stays(message, log.of(message), decision)
        if why:
            left[why] += 1
        if decision.outcome == UNSURE:
            unsure.append((message, decision))
        elif not (as_it_is or why):
            would.append((message, decision))
        elif decision.files:
            others.append((message, decision))
    left["that the job has yet to decide on"] = len(messages) - len(ours)

    if asked.down:
        print(f"Claude can't be asked now ({clean_reason(asked.down)}). Its answers so far are kept.")
        fine = False
    for past in asked.pasts.values():
        print("".join(f"{said}\n" for said in past.remarks()), end="")
    print_list(would + unsure, others, log)
    print(f"\n{counted(len(messages), 'message')} looked at in the inbox, from {counted(days, 'day')}. "
          f"{f'[{wanted.name}]' if wanted else 'The rules'} would act on {len(would):,}.")
    show_files(read)
    if any(left.values()):
        print("Left alone: " + ", ".join(f"{number:,} {why}" for why, number in left.items() if number) + ".")
    print("Nothing was changed." + (f" `inbox apply --yes {keep(would, text)}` does this, in about "
                                    f"{counted(max(1, round(len(would) * SECONDS / 60)), 'minute')}. New mail waits "
                                    "until it's done." if would else ""))
    return 0 if fine else 1


def in_inbox(past, found, wanted):
    """The messages in the inbox of an account since the start of its Past, with their texts and the attachments that
    are `wanted`. Of two copies of a message it's one."""
    with imap.connect(past.account) as mailbox:
        mailbox.allow({folder for rule in found for folder in rule.targets()})
        there = {}
        for message in with_texts(mailbox, INBOX, past.since, wanted, past):
            if not message.deleted:
                there.setdefault(message.key, message)
        return list(there.values())


def the_jobs(message, entry, account, about):
    """Whether the job has yet to decide on a message, or to finish what it decided. `about` is what state.json says
    about the account."""
    return bool(store.started(account)) and (
        entry.open if entry else message.received >= run.new_since(account, about))


def the_users(entry):
    """Whether it's the user's decision that a message is in the inbox as it is: they put it there, or had something
    done with it by command."""
    return bool(entry) and (entry.by_command or entry.outcome in (PUT_BACK, GONE) or not entry.is_in(INBOX))


def stays(message, entry, decision):
    """Why a message is left alone that the rules would move or flag, or that they can't decide on, or None."""
    if decision.outcome == NOT_JUDGED:
        return "that couldn't be judged"
    if decision.outcome == UNSURE:
        return "unsure"
    if the_users(entry) or entry and entry.outcome == FLAG == decision.outcome and not message.flagged:
        return "that you dealt with yourself"
    if message.flagged or message.answered and decision.folder:
        return "with a flag or an answer"
    if decision.folder and store.now() < message.received + decision.wait:
        return "whose time (After) hasn't come"
    return None


def print_list(listed, others, log):
    """By group, rule and sender, so that it can be summed up. The `others` are left as they are, and have files."""
    groups = {title: [] for title in ('Would go to "Suspicious"', "Would be filtered", "Would go to a folder",
                                      "Would get a flag", "Unsure, so left alone")}
    suspicious, filtered, to_folder, flagged, unsure = groups.values()
    by_outcome = {SUSPICIOUS: suspicious, FILTER: filtered, FLAG: flagged, UNSURE: unsure}
    for message, decision in sorted(listed, key=lambda both: (both[1].rule.line, both[0].sender, both[0].received)):
        entry = log.of(message)
        by_outcome.get(decision.outcome, to_folder).append(line(
            message, f"[{clean(decision.rule.name)}]", shown(decision.why) if decision.why else "",
            f'→ "{decision.folder}"' if decision.outcome == KEEP else "", *marks(message),
            "(taken back before)" if entry and entry.outcome == UNDONE else "",
            *remarks(decision.files, decision.looked), name=log.name(message)))
    if listed or others:
        print(f"\n{STRANGERS}")
    for title, lines in groups.items():
        show(title, lines)
    show_others(others)


def keep(would, text):
    """Save the list, in place of the one before. Gives its id."""
    found = {"at": store.written(store.now()), "rules": fingerprint(text), "messages": [
        {"account": message.account, "key": message.key, "received": store.written(message.received),
         "subject": message.subject, "rule": decision.rule.name, "outcome": decision.outcome, "why": decision.why,
         "files": decision.files, "looked": decision.looked}
        for message, decision in sorted(would, key=lambda both: both[0].received)]}
    id = fingerprint(json.dumps(found))[:6]
    store.replace(FILE, json.dumps({"id": id, **found}))
    return id


def kept():
    """The list that was kept, or None when there is none or it can't be read."""
    try:
        with open(store.path(FILE), encoding="utf-8") as f:
            found = json.load(f)
        return types.SimpleNamespace(id=found["id"], rules=found["rules"], messages=[
            types.SimpleNamespace(**{
                "looked": None, **values, "received": store.when(values["received"]),
                "files": judge.Files(*values["files"]) if values.get("files") else None})  # older ones lack both
            for values in found["messages"]])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def forget():
    with contextlib.suppress(FileNotFoundError):
        os.remove(store.path(FILE))


# Doing what it says

def do(id):
    """Do what the list says, oldest first, or go on with it. Exit code 1 when something of it failed."""
    with store.locked(store.seconds("LOCK", 60)):
        text, found, problems = rules.current()
        listed = kept()
        if not listed or listed.id != id:
            raise Trouble(f"there is no list {id} to do: it's done, a newer one was made, or mail was taken back "
                          "since. Nothing was changed. `inbox apply` makes a new list")
        if text is None or fingerprint(text) != listed.rules:
            raise Trouble(f"rules.md has changed since the list {id} was made. Nothing was changed. `inbox apply` "
                          "makes a new list")
        if problems:  # though rules.md is the same, as when a note that it names is gone
            raise Trouble(f"{problems[0]}. Nothing was changed")
        log, did, fine = Log(), collections.Counter(), True
        accounts = {account["name"]: account for account in store.config()["accounts"]}
        print(STRANGERS)
        for name in dict.fromkeys(message.account for message in listed.messages):
            ours = [message for message in listed.messages if message.account == name]
            try:
                if name not in accounts:
                    raise Trouble("this account isn't set up any more")
                Listed(accounts[name], found, log, id, did).go_through(ours)
            except Trouble as e:
                print(f"{name}: {clean_reason(e)}. So the rest there wasn't tried.")
                fine = False
        fine = fine and "failed" not in did
        print(f"\n{', '.join(f'{number:,} {what}' for what, number in did.most_common()) or 'Nothing was done'}.")
        if any(entry.list == id and entry.acted for entry in log.entries.values()):
            print(f"`inbox undo --list {id}` takes back what was done.")
        if not fine:
            print(f"`inbox apply --yes {id}` goes on with the rest.")
        if fine and kept() and kept().id == id:  # and not one that was made meanwhile
            forget()
        return 0 if fine else 1


class Listed(run.Check):
    """The job's check of one account, with the decisions of a list in place of new ones. So the check right before a
    move, the flag, the lines in the log and the move are those of the job. `did` counts what became of each message."""

    def __init__(self, account, found, log, id, did):
        super().__init__(account, found, None, log)
        self.extra, self.did = {"list": id}, did

    def go_through(self, listed):
        oldest = min(one.received for one in listed)
        self.past = Past(self.account, oldest)
        with imap.connect(self.account) as self.mailbox:
            self.mailbox.allow({folder for rule in self.rules for folder in rule.targets()})
            there = {}
            for message in self.mailbox.messages(INBOX, oldest):
                if not message.deleted:
                    there.setdefault(message.key, message)
            failed = 0
            for one in listed:
                try:
                    (what, why), failed = self.act(one, there.get(one.key)), 0
                except Trouble as e:
                    what, why, failed = "failed", clean_reason(e), failed + 1
                self.did[what] += 1
                print(f"  {self.log.name(one)}  {shown(one.subject)}  {what}{why and ': '}{why}")
                if failed == IN_A_ROW:
                    raise Trouble(f"{IN_A_ROW} messages in a row failed")
        print("".join(f"{said}\n" for said in self.past.remarks()), end="")

    def act(self, one, message):
        """What became of a message of the list, and why it was left alone. `message` is what is in the inbox now."""
        entry = self.log.of(one)
        if entry and entry.by_command:
            return "left alone", "you dealt with it since"
        decision = sweep.Decision(one.outcome, next(rule for rule in self.rules if rule.name == one.rule), one.why,
                                  files=one.files, looked=one.looked)
        if entry and entry.moving:  # that was cut off. A new decision forgets the copy, so it goes, or it's what is due
            with run.moving(self.log, entry):
                run.settle(self.mailbox, self.log, entry, back=entry.folder != decision.folder)
            if entry.moved:
                return "done before", ("" if entry.list == self.extra["list"] else
                                       f"a move that was cut off took it to {called(entry.folder)}")
        if entry and entry.outcome == FLAG == one.outcome or not message and entry and not entry.is_in(INBOX):
            return "done before", ""
        if not message:
            return "left alone", "it has left the inbox"
        if the_users(entry):
            return "left alone", "you dealt with it since"
        self.decision = decision
        entry = self.handle(message, None)  # without what was before, so that it has each of its tries
        if not entry:
            return "left alone", "it has left the inbox"
        if (entry.outcome, entry.folder) != (self.decision.outcome, self.decision.folder):
            return "left alone", entry.why
        return what_happened(entry), ""

    def decide(self, message):
        return self.decision
