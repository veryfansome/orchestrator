"""Send an email that waits, once the user has seen it and said yes, and say what became of it.

Claude Code shows it and asks. Before it runs `inbox send 4c1f9a`, it calls the `hook`, which puts the email behind the
command as its stdin. `send` compares what it gets there with the email as it is then, and sends nothing else.
"""
import json
import os
import re
import time
import types

import imap
import letter
import outbox
import single
import smtp
import store
from log import Log
from message import ref
from outbox import GOING, REFUSED, SENT
from store import Trouble
from words import clean_reason, clock, some

LONGEST = 20_000  # characters that the user is shown. Somewhat more were there whole in Claude Code's prompt
NOBODY_ASKED = {"bypassPermissions", "dontAsk"}  # modes of Claude Code


def ready(id):
    """(what is in the file of an email, its account, the addresses of its recipients, the remarks on it, what the user
    is shown). Raises Trouble when it can't be sent as it is. This connects to nothing, so the hook can ask it too."""
    waiting = outbox.load(id)
    if waiting["handing"]:
        raise Trouble(outbox.unsettled(id))
    account = outbox.account_of(id, waiting)
    try:
        smtp.server(account)
    except Trouble as e:
        raise Trouble(f"{e}. {or_drafts(id)}") from None
    made, odd = letter.read(waiting["raw"], waiting["own"]), outbox.all_remarks(id, waiting)
    people = [address for _, address in outbox.everyone(made, waiting["bcc"])]
    if not people:
        raise Trouble(f"It's for nobody yet. inbox change {id} --to <address> says for whom")
    shown = letter.view(waiting, odd)
    if len(shown) > LONGEST:
        raise Trouble(f"It has {len(shown):,} characters, and more than {LONGEST:,} can't be shown to you for a yes. "
                      + or_drafts(id))
    return waiting, account, people, odd, shown


def or_drafts(id):
    return f"Or inbox to-drafts {id} puts it into your Drafts folder, and you send it from your mail app"


# The question

def hook(event):
    """Answer Claude Code, which is about to run a command with `inbox send` in it. Nothing is said when no email in it
    can be sent now: the command says why by itself, and it can be one that only has these words in it."""
    event = json.loads(event)
    given = event["tool_input"]
    for id in re.findall(r"inbox send\s+([0-9a-f]{6})\b", given["command"]):
        try:
            if outbox.went(id):
                continue
            *_, odd, shown = ready(id)
        except Trouble:
            continue
        if event.get("agent_id") or event.get("permission_mode") in NOBODY_ASKED:
            return answer("deny", "An email goes out from the conversation with the user, in a mode in which they are "
                          f"asked. There it's inbox send {id}. Or inbox to-drafts {id} puts it into their Drafts "
                          "folder, if they want that")
        if not re.fullmatch(fr"\s*inbox send {id}\s*", given["command"]):
            return answer("deny", f"Run it by itself, as: inbox send {id}")
        given.pop("run_in_background", None)
        # Each line of the email that isn't empty has a mark in front, so none of them ends the text in the shell. The
        # description is in view on a phone, where the reason isn't shown.
        return answer("ask", "Send this email?", updatedInput={
            **given, "command": f"inbox send {id} <<'EMAIL'\n{shown}\nEMAIL", "timeout": 600_000,
            "description": described(odd)})


def described(odd):
    """What stands by the question, and in view on a phone: the remarks themselves. Three of the usual length were seen
    whole there. All of them are below the email too."""
    if len(odd) < 2:
        return f"Warning: {odd[0]}" if odd else "Send this email"
    more = [f"and {len(odd) - 3} more, below the email"] * (len(odd) > 3)
    return "\n".join([f"{len(odd)} warnings:", *odd[:3], *more])


def answer(decision, reason, **more):
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": decision,
                                             "permissionDecisionReason": reason, **more}}))


# inbox send

def send(id, given):
    """Exit code 0 when the email went out, now or before. The first words of what this prints are the outcome. `given`
    is what came on stdin. Old emails aren't deleted first, as by the other commands: this one can be a week old, and the
    user has just said yes to it."""
    try:
        with outbox.locked():
            if outbox.went(id):
                return settle(id)
            waiting, account, people, _, shown = ready(id)
            if given != f"{shown}\n":
                why = "This isn't the email as it is now" if given else "You weren't asked about this email"
                raise Trouble(f"{why}. Claude Code asks when the command stands alone, as: inbox send {id}. If no "
                              f"question comes, /reload-plugins can help. {or_drafts(id)}")
            return hand_over(id, waiting, account, people)
    except store.Busy:  # by the one that sends this very email, for all that is known here
        print("NOT KNOWN: Another command is at work on the emails that wait, and it may be sending this one. Give the "
              f"same command again in a moment: inbox send {id}.")
    except Trouble as e:
        print(f"NOT SENT: {clean_reason(e)}.")
    return 1


def going_out(waiting, bcc, date):
    return letter.complete(letter.for_others(waiting["raw"]), bcc, date)


def hand_over(id, waiting, account, people):
    """Send an email to these people. Just before it can be out it's written down that it may be, and right after that
    what the server said to it."""
    made, date, (host, _) = letter.read(waiting["raw"], waiting["own"]), outbox.today(), smtp.server(account)
    try:
        # The mark and the copy need this, and trouble with the network or the password shows before anything goes.
        with imap.connect(account) as mailbox:
            google = "X-GM-EXT-1" in mailbox.offers
        with smtp.connect(account) as connection:
            smtp.begin(connection, host, account["address"], people, going_out(waiting, [], date))
            outbox.record(id, GOING, account=account["name"], google=google, date=date, **{"from": account["address"]},
                          to=[address for _, address in made.to], cc=[address for _, address in made.cc],
                          bcc=waiting["bcc"], subject=made.subject, message_id=made.id,
                          original=waiting["original"] and waiting["original"]["key"])
            try:
                lost = smtp.end(connection, host)
            except Trouble:
                outbox.record(id, REFUSED)
                raise
            if not lost:
                outbox.record(id, SENT)
    except smtp.Final as e:
        raise Trouble(f"{e}. The same would happen again. inbox change {id} puts other people, words or files into it. "
                      + or_drafts(id)) from None
    except Trouble as e:
        raise Trouble(f"{e}. It's still here, and inbox send {id} asks you again. {or_drafts(id)}") from None
    return settle(id, f"{lost}. ") if lost else finish(id)


def settle(id, why=""):
    """Go on with an email that went out or may have, and send nothing. One that is in Sent went out. `why` says how
    the word of the mail server was lost. No trouble here gets to `send`, which would say that the email wasn't sent."""
    one = outbox.records()[id]
    if one["step"] == SENT:
        return finish(id, before=True)
    try:
        with imap.connect(outbox.account_of(id, one)) as mailbox:
            if not mailbox.all_marked("\\sent"):
                raise Trouble("no folder is marked as Sent" + (
                    ". In Gmail's settings, have Sent Mail shown in IMAP" if one["google"] else ""))
            there = is_in_sent(mailbox, one, 30)
    except Trouble as e:
        print(f"NOT KNOWN: {why}Your Sent folder couldn't be read ({clean_reason(e)}), so it isn't known whether the "
              f"email went out. Give the same command again: inbox send {id}. It only looks.")
        return 1
    if not there:
        print(f"NOT KNOWN: {why}The email isn't in your Sent folder. " + (
            "Gmail puts there what goes out, so it probably didn't." if one["google"] else
            "Your mail server may put nothing there by itself, so that doesn't say whether it went out. Ask whom it "
            "was for.") + " It isn't sent a second time. To send it all the same, have it written anew.")
        return 1
    outbox.record(id, SENT)
    return finish(id)


def finish(id, before=False):
    """Say that an email went out, and then mark the original and put the copy into Sent. The file is there until both
    are done, so the same command can go on with them. Google's servers make the copy by themselves."""
    one = outbox.records()[id]
    print(f"SENT on {clock(one['at'])} from {one['account']} to {some(one['to'] + one['cc'] + one['bcc'])}. " + (
        "That was before, and nothing was sent now." if before else "The mail server has it. If an address is wrong, "
        "an email about that comes into your inbox."))
    if not os.path.exists(outbox.path(id)):
        return 0
    try:
        waiting = outbox.load(id)
        if waiting["original"] or not one["google"]:
            with imap.connect(outbox.account_of(id, one)) as mailbox:
                if waiting["original"]:
                    mark(mailbox, waiting["original"])
                if not one["google"]:
                    put_copy(mailbox, one, waiting)
        os.remove(outbox.path(id))
    except Trouble as e:
        left = "the mark on the original" if one["google"] else "the copy in your Sent folder"
        print(f"One thing is left, {left}: {clean_reason(e)}. inbox send {id} tries that again, and sends nothing.")
    return 0


def mark(mailbox, original):
    """Mark the email that was answered as answered and read, as a mail app does. It's found as `inbox read` finds it,
    since it can have been moved. Without the mark the answer is there all the same, so what goes wrong is only said."""
    name = ref(types.SimpleNamespace(key=original["key"], received=store.when(original["received"])))
    try:
        found = single.look_in(mailbox, Log().named(name), name, single.everywhere(mailbox))
        if found:
            mailbox.open(found.folder, write=True)
            found = mailbox.same(found.uid, found)
        if found:
            mailbox.flag(found.uid, True, r"(\Answered \Seen)")
        else:
            print("The original isn't there any more, so it has no mark that you answered it.")
    except Trouble as e:
        print(f"The original couldn't be marked as answered ({clean_reason(e)}).")


def put_copy(mailbox, one, waiting):
    """Put the email into Sent, with the date that went out. Some servers do that by themselves, so it looks first. It
    looks afterwards too, since the file is the only other copy."""
    sent = mailbox.marked("\\sent")
    if not sent:
        print("No folder is marked as Sent, so there is no copy of it.")
    elif not is_in_sent(mailbox, one, 5):
        mailbox.add(sent, going_out(waiting, waiting["bcc"], one["date"]), r"(\Seen)")
        if not is_in_sent(mailbox, one, 5):
            raise Trouble("the server said that it took it, and it isn't there yet")


def is_in_sent(mailbox, one, limit):
    """Whether an email is in a folder that is marked as Sent. A new one can take some seconds to be listed."""
    end = time.monotonic() + store.seconds("COPY", limit)
    while True:
        if any(found.message_id == one["message_id"] and not found.deleted for folder in mailbox.all_marked("\\sent")
               for found in mailbox.messages(folder, one["at"] - imap.DAY)):
            return True
        if time.monotonic() >= end:
            return False
        time.sleep(store.seconds("COPY", 5))
