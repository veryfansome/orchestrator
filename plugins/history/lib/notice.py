"""What the hook does: save, and say in the session what the user has to know, which is that saving fails, or that files
or the history itself are gone.

The lines have counts, folders and the names of a few central files. Another name can be a person's.
"""
import collections
import itertools
import json
import os
import sys
import time
from typing import NamedTuple

import files
import repo
from files import LOG, Trouble
from words import clock, counted, day, listed

CENTRAL = {"mail/rules.md", "mail/config.json", LOG, "memory-extended/MEMORY.md"}  # losing one of these is said
MANY = 5  # and so is losing this many files
DAY = 86400
WEEK = 7 * DAY
DAILY = {"failed", "unpacked", "unread"}  # said again after a day, and the rest once in a session
FOR_CLAUDE = ("Tell the user in your next reply to them. The skill history:restore says what to do. Put nothing back "
              "before they say so.")
TOLD = "told.json"


class Line(NamedTuple):
    kind: str  # what a session is told of once, or once a day
    text: str
    more: str = ""  # for Claude alone


def hook():
    """Save, and say what is new to the session. That includes a failure, so this ends with 0."""
    event, known = json.load(sys.stdin), recall()
    try:
        with files.limited():
            lines = look(repo.save(), known)
    except Exception as e:
        why = str(e) if isinstance(e, Trouble) else f"{type(e).__name__}, a fault in the plugin"
        lines = [Line("failed", f"changes in ~/.orchestrator/ aren't being saved ({why}). Ask Claude to fix it.")]
    if not event.get("agent_id"):  # a subagent would get the lines, and the session would count as told
        tell(event, known, lines)
    return 0


def look(done, known):
    """What there is to say after a save. Notes in `known` when the history began."""
    if not done:
        if "began" not in known:
            return []
        return [Line(f"gone {known['began']}",
                     f"the earlier versions kept since {day(known['began'])} are gone, and so are the files in "
                     "~/.orchestrator/. If you didn't delete them, ask Claude what is left.")]
    week = repo.saves(repo.since(int(time.time()) - WEEK))
    first = next((save for save in week if not save.before), None)
    if "began" not in known:
        known["began"] = first.time if first else repo.began()
    elif first and first.time > known["began"]:
        known["earlier"], known["began"] = known["began"], first.time
    lines = []
    if first and "earlier" in known:
        lines.append(Line(f"gone {known['earlier']}",
                          f"the earlier versions kept since {day(known['earlier'])} are gone. A new history began "
                          f"with {counted(len(first.changes), 'file')}. If you didn't delete it, ask Claude what "
                          "is left."))
    elif first and time.time() - first.time < DAY:
        lines.append(Line("began", f"earlier versions of {counted(len(first.changes), 'file')} in ~/.orchestrator/ are "
                          f"kept from now on, in {repo.PLACE}/."))
    if done.unpacked:
        lines.append(Line("unpacked", f"it can't be packed ({done.unpacked}), so it takes more and more room. Ask "
                          "Claude to fix it."))
    if done.found.unread:
        where = [f"{number} in {folder}" for folder, number in by_folder(done.found.unread)]
        lines.append(Line("unread", f"{counted(len(done.found.unread), 'file')} can't be saved ({', '.join(where)}). "
                          '"versions status" names them.'))
    return lines + lost_files(week) + lost_lines(week)


def lost_files(week):
    """What the saves of a week lost, until it's back. One save has to have lost much, or a central file."""
    lost = []
    for save in week:
        missing = {path for path, change in save.changes.items() if change.status == "D" and not files.is_there(path)}
        if len(missing) >= MANY or missing & CENTRAL:
            lost.append((save, missing))
    if not lost:
        return []
    since, missing = lost[-1][0].time, set().union(*(paths for _, paths in lost))
    where = [f"{number} in {folder}" for folder, number in by_folder(missing)]
    central = sorted(missing & CENTRAL)
    if central:
        where = [listed(central)] if len(central) == len(missing) else [*where, f"{listed(central)} among them"]
    are, them = ("is", "it") if len(missing) == 1 else ("are", "them")
    return [Line(f"lost {lost[0][0].id}",
                 f"{counted(len(missing), 'file')} {are} gone from ~/.orchestrator/ since {clock(since)} "
                 f"({', '.join(where)}). If that wasn't meant, ask Claude to put {them} back.",
                 "This lists what would be put back: versions restore --deleted-since "
                 f'"{time.strftime("%Y-%m-%d %H:%M", time.localtime(since))}"')]


def lost_lines(week):
    """The mail log is smaller than before a save of the week. It only grows, and the job begins a new one when it's
    gone. What was before an older one was put back doesn't count, since that was meant."""
    changed = (save for save in week if LOG in save.changes)
    since = itertools.takewhile(lambda save: save.message != "Put back", changed)
    changed = [save for save in since if save.changes[LOG].status != "A"]
    if changed and files.is_there(LOG):
        now = os.path.getsize(files.full(LOG))
        for save, size in zip(changed, repo.sizes(save.changes[LOG].old for save in changed)):
            if size > now:
                return [Line(f"log {save.id}", f"{LOG} has lost lines since {clock(save.time)}. If that wasn't meant, "
                             "ask Claude to put them back.")]
    return []


def by_folder(paths):
    """How many of the paths are in each folder, the most first."""
    return collections.Counter(path.split("/")[0] + "/" if "/" in path else "~/.orchestrator/ itself"
                               for path in sorted(paths)).most_common()


def tell(event, known, lines):
    """Print what this session wasn't told yet, for the user and for Claude. Afterwards it counts as told."""
    now, told = int(time.time()), known["told"].get(event["session_id"], {})
    new = [line for line in lines if line.kind not in told or line.kind in DAILY and now - told[line.kind] >= DAY]
    if new:
        known["told"][event["session_id"]] = {**told, **{line.kind: now for line in new}}
    if not remember(known) and event["hook_event_name"] == "PostToolBatch":
        return  # or it would be said after each step
    if new:
        said = {"systemMessage": "\n".join(f"History: {line.text}" for line in new)}
        for_claude = [line for line in new if line.kind != "began"]  # which leaves nothing to do
        if for_claude:
            said["hookSpecificOutput"] = {"hookEventName": event["hook_event_name"], "additionalContext": "\n".join([
                *(f"History: {line.text}" for line in for_claude), FOR_CLAUDE,
                *(line.more for line in for_claude if line.more)])}
        print(json.dumps(said))


def recall():
    """What told.json has: when the history `began`, when an `earlier` one did that is gone, and which session was
    `told` of what in the last week. One that can't be read counts as empty."""
    try:
        with open(os.path.join(os.environ["CLAUDE_PLUGIN_DATA"], TOLD), encoding="utf-8") as f:
            known = json.load(f)
        told = {session: {kind: moment for kind, moment in kinds.items() if time.time() - moment < WEEK}
                for session, kinds in known["told"].items()}
        return {**{name: int(known[name]) for name in ("began", "earlier") if name in known},
                "told": {session: kinds for session, kinds in told.items() if kinds}}
    except (OSError, ValueError, KeyError, AttributeError, TypeError):
        return {"told": {}}


def remember(known):
    """Write told.json if it changed. Whether that worked."""
    if known == recall():
        return True
    try:
        file = os.path.join(os.environ["CLAUDE_PLUGIN_DATA"], TOLD)
        os.makedirs(os.path.dirname(file), exist_ok=True)
        with open(f"{file}.{os.getpid()}", "w", encoding="utf-8") as f:  # another session can be writing too
            json.dump(known, f)
        os.replace(f.name, file)
        return True
    except (OSError, KeyError):
        return False
