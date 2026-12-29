"""Say in a Claude Code session that mail isn't handled as it should be, because the job can't say so when it
doesn't run, and that a rule is due for review. This looks at a clock, at what the job wrote and at the rules.

The lines have counts and causes and no words from mail, which strangers wrote. Those on reviews have what the user
wrote into the rules.
"""
import contextlib
import datetime
import json
import os
import sys

import job
import store
from store import Trouble
from words import clean_reason, counted, shown

LATE = datetime.timedelta(hours=6)
AGAIN = datetime.timedelta(days=1)  # a session is told of the same trouble once in this time
WEEK = 7  # days until a review comes up again
REVIEW = "review "  # how the kind of a review begins
MANY = 3
FILE = "noticed.json"
FOR_CLAUDE = "Tell the user in your next reply to them. The skill mail:manage says how to fix it."
FOR_REVIEW = (
    "The user wrote that into their mail rules for this day. First do what they want now. Then do what it says; for a "
    "line that can't be read, only suggest how it should be. A note that says the same as the rule confirms nothing, "
    "since both can be old: tell the user what both say, and ask whether it still holds. Suggest the edit of the rule "
    "together with the next date, or without the line, and make it after their yes, as the skill mail:manage says. If "
    "they don't want to deal with it now, leave it: other sessions of today are told too, and then it comes up again "
    "in a week.")


def day_and_time(moment):
    moment = moment.astimezone()
    return f"{moment:%b} {moment.day}, {moment:%H:%M}"


def troubles():
    """(kind, line) of each thing that is wrong. Nothing is wrong when no account was ever started."""
    try:
        accounts = store.config()["accounts"]
        if not os.path.exists(store.path("config.json")) and os.path.exists(job.app()):
            raise Trouble("config.json is gone")
    except Trouble as e:
        if not os.path.exists(job.app()):
            return []
        return [("config", f"Mail: the accounts can't be read, so new mail stays in the inbox ({clean_reason(e)}).")]
    accounts = [account for account in accounts if store.started(account)]
    if not accounts:
        return []
    if not os.path.exists(job.app("bin", "inbox")):
        return [("app", "Mail: the job's copy of the plugin is gone, so nothing is checked and new mail stays in the "
                 "inbox. mail-init --start puts it back.")]
    state, now, found = store.state(), store.now(), []
    for account in accounts:
        name, about = account["name"], state["accounts"].get(account["name"], {})
        last = store.when(about["checked"]) if "checked" in about else store.started(account)
        if now - last > LATE:
            why = ("the job was stopped; mail-init --start goes on" if not os.path.exists(job.plist())
                   else about.get("error") or "the job doesn't run or doesn't finish")
            found.append((f"late {name}", f"Mail: {name} hasn't been checked since {day_and_time(last)} ({why}). New "
                          "mail stays in the inbox. Ask Claude to fix mail."))
    judging = state["judging"]
    if judging.get("since") and now - store.when(judging["since"]) > LATE:
        found.append(("judging", f"Mail: {counted(judging['waiting'], 'message')} "
                      f"{'has' if judging['waiting'] == 1 else 'have'} waited for Claude since "
                      f"{day_and_time(store.when(judging['since']))} ({judging.get('error') or 'no reason known'})."))
    if judging.get("given_up", 0) >= MANY:
        found.append(("given up", f"Mail: {counted(judging['given_up'], 'message')} couldn't be judged or moved in the "
                      "last day. They stay in the inbox."))
    if job.is_old():
        found.append(("old copy", "Mail: the job runs an older copy of the plugin. mail-init --start updates it."))
    return found


def reviews():
    """(kind, line) of each review that is due. A file that can't be read or has an error has none. That it holds up the
    mail is for `troubles` to say."""
    try:
        with open(store.path("rules.md"), encoding="utf-8-sig") as f:
            text = f.read()
    except (OSError, ValueError):
        return []
    if "review" not in text.lower():
        return []  # without loading the parser, since this runs with each message
    import rules

    found = []
    for rule in rules.parse(text)[0]:
        for date, what in rule.reviews:
            if not date:
                line = (f"has a review that can't be read: {shown(what)}. It has to be a date and what to do then, as "
                        'in "2027-08-20, ask which studio it is".')
            elif date <= datetime.date.today():
                line = f"is due for review as of {date}: {what}"
            else:
                continue
            found.append((f"{REVIEW}{rule.name} {date} {what}", clean_reason(f'Mail: the rule "{rule.name}" {line}')))
    return found


def told(session, kinds):
    """Which of these kinds to tell the session of. Afterwards it counts as told of them. It hears of the same trouble
    once in a day. A review comes up in each session of one day, and again a week later."""
    now = store.now()

    def days_ago(time):
        return (now.astimezone().date() - store.when(time).date()).days

    def counts(kind, time):
        # A day that is still to come was a wrong clock.
        return 0 <= days_ago(time) < WEEK if kind.startswith(REVIEW) else now - store.when(time) < AGAIN

    def is_new(kind):
        if not kind.startswith(REVIEW):
            return kind not in found.get(session, {})
        days = {name: days_ago(times[kind]) for name, times in found.items() if kind in times}
        return not days or 0 in days.values() and days.get(session) != 0

    try:
        with open(store.path(FILE), encoding="utf-8") as f:
            found = {name: {kind: time for kind, time in times.items() if counts(kind, time)}
                     for name, times in json.load(f).items()}
    except (OSError, ValueError, AttributeError, TypeError):
        found = {}
    new = [kind for kind in kinds if is_new(kind)]
    if new:
        found.setdefault(session, {}).update({kind: store.written(now) for kind in new})
        with contextlib.suppress(OSError):
            store.replace(FILE, json.dumps({name: times for name, times in found.items() if times}))
    return new


def notice(hook):
    """Print the lines that apply. As a `hook` it gets the event as JSON, and says what is new to that session."""
    found, due = troubles(), []
    try:
        due = reviews()
    except Exception as e:  # what is wrong with mail has to be said all the same
        found.append(("rules", "Mail: the review dates in rules.md can't be read "
                      f"({type(e).__name__}: {clean_reason(e)})."))
    if not hook:
        print("\n".join(line for _, line in found + due) or "Nothing is wrong with mail.")
    elif found or due:
        event = json.load(sys.stdin)
        new = told(event["session_id"], [kind for kind, _ in found + due])
        parts = [([line for kind, line in both if kind in new], advice)
                 for both, advice in ((found, FOR_CLAUDE), (due, FOR_REVIEW))]
        if new:
            print(json.dumps({
                "systemMessage": "\n".join(line for lines, _ in parts for line in lines),
                "hookSpecificOutput": {"hookEventName": event["hook_event_name"], "additionalContext": "\n\n".join(
                    "\n".join([*lines, advice]) for lines, advice in parts if lines)}}))
    return 0
