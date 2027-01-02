"""What was done, by the rules and by command, from the log, and what the user changed in their mail app, from the
mailboxes. It goes by when something was done, and not by when a message came. And whose an address may be."""
import collections
import datetime
import os

import imap
import job
import notes
import notice
import outbox
import senders
import store
from imap import INBOX
from log import DAYS, TRIES, Log
from rules import FILTERED
from store import Trouble
from sweep import BY_COMMAND, FLAG, GONE, NOT_JUDGED, PUT_BACK, SUSPICIOUS, UNDONE, UNSURE, WAITING
from words import STRANGERS, called, clean, clean_reason, clock, counted, line, remarks, show, show_files, shown


def status():
    """Exit code 1 when an account can't be reached."""
    accounts, state, log = store.config()["accounts"], store.state(), Log()
    since = store.now() - datetime.timedelta(days=DAYS)
    entries = [entry for entry in log.entries.values() if entry.at >= since]
    print("".join(f"{warning}\n" for _, warning in notice.troubles()), end="")
    kept = senders.read()
    for account in accounts:
        name = account["name"]
        print(standing(account, state["accounts"].get(name, {}), log) + of_senders(kept.get(name)))
    if not accounts:
        print("No accounts yet. mail-init <address> adds one.")
    print(applied(accounts))

    oldest = min((entry.received for entry in log.entries.values()), default=store.now())
    back, dragged, reached = set(), [], True
    for account in accounts:
        ours, start = {entry for entry in entries if entry.account == account["name"]}, store.started(account)
        if ours or start:
            try:
                found = by_hand(account, log, ours, start and max(since, oldest, start))
                back |= found[0]
                dragged += found[1]
            except Trouble as e:
                print(f"{account['name']} can't be looked at now ({clean_reason(e)}), so this is from the log alone.")
                reached = False
    back |= {entry for entry in entries if entry.outcome == PUT_BACK}

    if entries:
        print(f"\nIn {DAYS} days, by rule:")
        print("\n".join(by_rule(entries, back)))
    show_files([entry.files for entry in entries])
    groups = {
        "Suspicious": [entry for entry in entries
                       if entry.outcome == SUSPICIOUS and entry.moved and entry not in back],
        "Unsure": [entry for entry in entries if entry.outcome == UNSURE],
        "Decided after a second look": [entry for entry in entries if entry.looked
                                        and entry.outcome not in (UNSURE, NOT_JUDGED, UNDONE)
                                        and entry not in back],
        "Not judged": [entry for entry in entries if entry.outcome == NOT_JUDGED],
        "Not moved": [entry for entry in entries if entry.moving],
        "Waiting": [entry for entry in entries if entry.outcome == WAITING],
        "Put back": sorted(back, key=lambda entry: entry.id),
        f'In "{FILTERED}" and not put there by the job': dragged}
    addresses = list(may_belong(state["addresses"], notes.read()))
    outbox.tidy()
    not_sent = outbox.listed()
    if any(groups.values()) or addresses or not_sent:  # an answer has the subject of a stranger
        print(f"\n{STRANGERS}")
    for title, found in groups.items():
        show(title, [listed(item, log) for item in reversed(found)])
    show("May belong to someone in your notes", addresses)
    show("Not sent, or not finished", not_sent)
    calls, cost = store.judging_cost(since)
    if calls:
        print(f"\n{counted(calls, 'answer')} from Claude in {DAYS} days, ${cost:.2f} at list price, trials and looks "
              "at emails before they were read included.")
    if log.unreadable:
        print(f"\n{counted(log.unreadable, 'line')} of the log can't be read ({store.path('log.jsonl')}).")
    return 0 if reached else 1


def applied(accounts):
    """Whether the rules are applied, and to which accounts."""
    on = [account["name"] for account in accounts if store.started(account)]
    off = [account["name"] for account in accounts if not store.started(account)]
    if not on:
        return "Nothing applies these rules yet. mail-init --start <address> starts that."
    if not os.path.exists(job.plist()):
        return "The job is stopped, so nothing applies these rules. mail-init --start goes on."
    return f"The job applies rules.md to new mail of {' and '.join(on)}" + (
        f", and not of {' and '.join(off)}. mail-init --start <address> starts that." if off else ".")


def standing(account, about, log):
    if not store.started(account):
        return f"{account['name']}: not started."
    newest = max((entry.received for entry in log.entries.values() if entry.account == account["name"]), default=None)
    checked = f"checked {clock(store.when(about['checked']))}" if "checked" in about else "not checked yet"
    return (f"{account['name']}: {checked}" + (f" ({about['error']})" if about.get("error") else "")
            + f", started {store.started(account).astimezone():%Y-%m-%d}."
            + (f" Newest message in the log: {clock(newest)}." if newest else ""))


def may_belong(addresses, saved):
    """A line for each of these addresses that isn't in the notes by now. It has the address whole, for the user to say
    yes to."""
    for one in addresses:
        files = notes.whose(saved, one["name"], one["address"])
        if files:
            yield (f"  {shown(one['name'])} <{one['address']}>  {' and '.join(files)} {'have' if files[1:] else 'has'} "
                   f"this name, which is the sender's word. By {one['last']} you had written to this address on "
                   f"{counted(one['days'], 'day')}.")


def of_senders(about):
    """When the senders of an account were counted, and how a later try failed. That one has its time too, since it's
    made when someone asks and can be weeks old."""
    if not about:
        return ""
    return (f" Senders counted {clock(about['at'])}" if about["at"] else " Senders not counted yet") + (
        f"; the try of {clock(about['tried'])} failed ({about['error']})" if about["error"] else "") + "."


def by_hand(account, log, ours, since):
    """What the user did in their mail app: (which entries of `ours` they put back, the messages that they moved to
    Filtered since then, if there is a time). It isn't asked what they filed in the folder of a rule, where mail that
    isn't the job's belongs too."""
    with imap.connect(account) as mailbox:
        inbox = mailbox.messages(INBOX, min(entry.received for entry in ours)) if ours else []
        filtered = mailbox.messages(FILTERED, since) if since and mailbox.named(FILTERED) else []

    def belongs(message, folder):
        """Whether the log has a message in this folder."""
        entry = log.of(message)
        return bool(entry) and entry.is_in(folder)
    return ({log.of(found) for found in inbox
             if not found.deleted and log.of(found) in ours and not belongs(found, INBOX)},
            [found for found in filtered if not found.deleted and not belongs(found, FILTERED)])


def by_rule(entries, back):
    """A line per rule with what it did, those that did the most first. Then what was done by command, and what no rule
    was about."""
    rules = collections.defaultdict(list)
    for entry in entries:
        rules[f"[{entry.rule}]" if entry.rule else BY_COMMAND if entry.by_command else "no rule"].append(entry)
    width, last = max(map(len, rules)), {BY_COMMAND: 1, "no rule": 2}
    for name, found in sorted(rules.items(), key=lambda both: (last.get(both[0], 0), -len(both[1]))):
        did = [f"{number:,} {what}" for what, number in collections.Counter(map(what_happened, found)).most_common()]
        for number, what in ((len(back.intersection(found)), "put back"),
                             (sum(entry.outcome == UNDONE for entry in found), "undone")):
            did += [f"{number:,} of them {what}"] * bool(number)
        yield f"  {name:{width}}  {', '.join(did)}"


def what_happened(entry):
    if entry.flag is not None:
        return "flagged" if entry.flag else "flag taken off"
    if entry.moved:
        return "filtered" if entry.folder == FILTERED and not entry.by_command else f"to {called(entry.folder)}"
    if entry.outcome == GONE:
        return "gone before their turn"
    if entry.folder:
        return "not moved"
    return {FLAG: "flagged", "keep": "left alone"}.get(entry.decided, entry.decided)


# inbox log

def show_log(id, rule, outcome, days):
    log = Log()
    if id is not None:
        if id not in log.entries:
            raise Trouble(f"the log has no message {id}")
        print(f"{STRANGERS}\n\n{line(log.entries[id], name=str(id))}")
        print("\n".join(f"    {clock(store.when(values['at']))}  {step(values)}" for values in log.entries[id].lines))
        return 0
    since = store.now() - datetime.timedelta(days=days)
    found = [entry for entry in log.entries.values() if entry.at >= since
             and (rule is None or (entry.rule or "").casefold() == rule.casefold())
             and (outcome is None or entry.outcome == outcome)]
    if found:
        print(STRANGERS)
    for entry in sorted(found, key=lambda entry: entry.received, reverse=True):
        print(listed(entry, log))
    print(f"{counted(len(found), 'message')} in {counted(days, 'day')}.")
    return 0


def listed(item, log):
    """A message with its name, or one of the log with its number and what became of it."""
    return line(item, in_short(item) if hasattr(item, "id") else "", name=log.name(item))


def in_short(entry):
    """What was decided on a message, and then what became of it."""
    decided = step({**entry.values, "outcome": entry.decided,
                    "until": entry.values["until"] if entry.outcome == WAITING else None})
    return decided if entry.outcome == entry.decided else f"{decided}  then {clean(str(entry.outcome))}"


def step(values):
    """What a line of the log says."""
    outcome, folder, tries = (values.get(name) for name in ("outcome", "folder", "tries"))
    return "  ".join(filter(None, [
        clean(str(outcome)) if outcome else "",
        "" if values.get("flag") is None else "flag set" if values["flag"] else "flag taken off",
        f"from {called(values['source'])}" if folder and values.get("source") else "",
        f"→ {called(folder)}" if folder else "",
        "moved" if values.get("moved") else "", f"[{clean(values['rule'])}]" if values.get("rule") else "",
        shown(values["why"]) if values.get("why") else "",
        f"until {clock(store.when(values['until']))}" if values.get("until") else "",
        f"(list {clean(str(values['list']))})" if values.get("list") else "",
        f"({tries} of {TRIES} tries used)" if tries else "", *remarks(values.get("files"), values.get("looked"))]))
