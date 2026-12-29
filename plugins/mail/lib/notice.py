"""Say in a Claude Code session that mail isn't handled as it should be, because the job can't say so when it
doesn't run. This looks at a clock and at what the job wrote.

The lines have counts and causes and no words from mail, which strangers wrote.
"""
import contextlib
import datetime
import json
import os
import sys

import job
import store
from store import Trouble
from words import clean_reason, counted

LATE = datetime.timedelta(hours=6)
AGAIN = datetime.timedelta(days=1)  # a session is told of the same thing once in this time
MANY = 3
FILE = "noticed.json"
FOR_CLAUDE = "Tell the user in your next reply to them. The skill mail:manage says how to fix it."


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


def told(session, kinds):
    """Which of these kinds the session wasn't told of in the last day. Afterwards it counts as told of them."""
    now = store.now()
    try:
        with open(store.path(FILE), encoding="utf-8") as f:
            found = {name: {kind: time for kind, time in times.items() if now - store.when(time) < AGAIN}
                     for name, times in json.load(f).items()}
    except (OSError, ValueError, AttributeError, TypeError):
        found = {}
    new = [kind for kind in kinds if kind not in found.get(session, {})]
    if new:
        found.setdefault(session, {}).update({kind: store.written(now) for kind in new})
        with contextlib.suppress(OSError):
            store.replace(FILE, json.dumps({name: times for name, times in found.items() if times}))
    return new


def notice(hook):
    """Print the lines that apply. As a `hook` it gets the event as JSON, and says what is new to that session."""
    found = troubles()
    if not hook:
        print("\n".join(line for _, line in found) or "Nothing is wrong with mail.")
    elif found:
        event = json.load(sys.stdin)
        new = told(event["session_id"], [kind for kind, _ in found])
        lines = "\n".join(line for kind, line in found if kind in new)
        if new:
            print(json.dumps({"systemMessage": lines, "hookSpecificOutput": {
                "hookEventName": event["hook_event_name"], "additionalContext": f"{lines}\n{FOR_CLAUDE}"}}))
    return 0
