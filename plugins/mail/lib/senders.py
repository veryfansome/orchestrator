"""What became of the mail of each sender: how much came in 90 days, where it is now, and who put it there.

It's counted from the mailboxes and the log for all senders at once, at most once in 24 hours, and kept in senders.json
until the next time. These are facts with their origin and no verdict: a hijacked account has a perfect history.
"""
import collections
import datetime
import json
import typing

import imap
import rules
import store
from imap import ARCHIVED, INBOX, JUNK, TRASH
from log import Log
from message import normal
from rules import FILTERED
from store import Trouble
from sweep import BY_COMMAND, FLAG, GONE, PUT_BACK, UNDONE
from words import STRANGERS, called, clean, clean_reason, clock, counted, sender, show, shown

FILE = "senders.json"
SPAN = datetime.timedelta(days=90)
AGAIN = datetime.timedelta(hours=24)  # how old a count is when a new one is made
USABLE = datetime.timedelta(days=7)  # how long the last one serves when that fails
SOON = datetime.timedelta(hours=1)  # an email that was moved later can have been read before
UNFINISHED = "the count wasn't finished"
BLOCKS = 10  # addresses that are shown for a name
NAMED = 3  # rules and folders that are named, those with the most emails
MANY = 3  # emails that make a sender worth a line


class Row(typing.NamedTuple):
    """An email. `place` is where it is now: INBOX, TRASH, JUNK, ARCHIVED or a folder's name. `by_hand` is whether the
    user put it there. `filed` is the folder that `rule` moved it to before that, or "", and `judged` whether Claude
    decided so. `read` is None where the mark doesn't tell, and `flagged` leaves out a rule's flag."""
    sender: str
    name: str
    received: datetime.datetime
    place: str
    by_hand: bool
    filed: str
    rule: str
    judged: bool
    read: typing.Optional[bool]
    answered: bool
    flagged: bool


# The count

def filed_by_rule(place, entry):
    """The folder that a rule moved an email to, as the log has it, or "" when none did or that was taken back. A move
    that isn't confirmed counts once the email is there."""
    if not entry or entry.by_command or entry.outcome in (PUT_BACK, UNDONE, GONE) or not entry.folder:
        return ""
    return entry.folder if entry.moved or place.lower() == entry.folder.lower() else ""


def put_by_hand(place, entry):
    """Whether the user put an email where it is. That needs a sign of it. A rule can't move mail to the Trash, so what
    is there without one was thrown away. In another folder, mail that the log doesn't know can be theirs, or a rule's
    from before the log was lost."""
    if place == TRASH:
        return not filed_by_rule(place, entry)
    if place == JUNK or not entry:
        return False
    if not entry.is_in(place):
        return True
    if entry.outcome == BY_COMMAND:
        return place == entry.folder
    return place == INBOX and (entry.outcome == GONE or entry.outcome == PUT_BACK and entry.moved)


def row(message, place, entry):
    """The Row of a message. The log's time counts, since some servers give a copy a new one. A read mark in the Trash
    says that the email was thrown away. One on filed mail can be from before the move, unless that was soon."""
    received, filed = entry.received if entry else message.received, filed_by_rule(place, entry)
    tells = place != TRASH and (not filed or bool(entry.moved_at) and entry.moved_at - received <= SOON)
    rules_flag = bool(entry) and any(line.get("outcome") == FLAG for line in entry.lines)
    return Row(message.sender, message.name, received, place, put_by_hand(place, entry), filed,
               entry.rule if filed else "", bool(filed) and entry.judged, message.seen if tells else None,
               message.answered, message.flagged and not rules_flag)


def count(account, log):
    """(a row for each email that came to an account, whether a folder is marked as its Trash)."""
    now = store.now()
    with imap.connect(account) as mailbox:
        if "X-GM-EXT-1" in mailbox.offers and not mailbox.marked("\\all"):  # kept mail would be missing
            raise Trouble('Gmail doesn\'t show "All Mail" here, which has what was archived. Its settings have "Show '
                          'in IMAP" for that, under "Labels"')
        # What comes during the count can be missing in a folder that was read before, and be in the view of all mail.
        return [found for message, found in emails(mailbox, log, now - SPAN, account["address"])
                if message.received <= now], bool(mailbox.trash)


def emails(mailbox, log, since, address):
    """(an email, its Row) for each one that came to this address since then. One that is in several folders counts
    once: in the inbox, or else where the log has it, or else in the others, the Trash, Junk and the view of all mail,
    in this order. What the user wrote didn't come from anyone. It can be anywhere: in a view of all mail, under the
    label of its conversation, in the Trash with the rest of it, or sent back by a mailing list with other Received
    lines and maybe the list's own address. The folders for it tell what they sent from another address. Whoever got
    an email knows its id, so that alone doesn't make one the user's. An answer that is elsewhere counts unless it's a
    draft or the server says that it's forged."""
    address = address.lower()
    sent, drafts = (written(mailbox, mark, since) for mark in ("\\sent", "\\drafts"))
    own = {mailbox.trash: TRASH, mailbox.junk: JUNK, mailbox.marked("\\all"): ARCHIVED}
    copies = collections.defaultdict(list)
    for folder in [*(name for name in mailbox.mail_folders() if name not in own), *filter(None, own)]:
        for message in mailbox.messages(folder, since):
            if message.sender and not message.deleted:
                copies[message.key].append(message)
    others, unsent = [], {message.key for message in drafts}
    mine = {message.message_id or message.key: message.sender for message in sent + drafts}
    for found in copies.values():
        entry = log.of(found[0])
        message = next((one for one in found if one.folder == INBOX or entry and entry.is_in(one.folder)), found[0])
        place = own.get(message.folder, message.folder)
        by = mine.get(message.message_id or message.key)
        if message.sender not in (address, by) and not (by and message.list_id):
            others.append((message, place, entry))
        elif message.sender == address and place in (TRASH, ARCHIVED) and message.confirmed is not False and not (
                message.draft or message.key in unsent):
            sent.append(message)
    answers = answered(sent)
    for message, place, entry in others:
        message.answered = was_answered(message, answers)
        yield message, row(message, place, entry)


def written(mailbox, mark, since):
    """The user's emails in the folders with this mark. It goes on without a folder that can't be read."""
    found = []
    for folder in mailbox.all_marked(mark):
        try:
            found += mailbox.messages(folder, since)
        except Trouble as e:
            print(f"{mailbox.name}: {clean_reason(e)}. So answers can be missing in the count.")
    return found


def answered(sent):
    """{(id of an email, an address): when the user last sent it an answer to that}. Both header lines that name
    earlier emails end with the one that is answered. One that is only forwarded is named there too, so the address has
    to be its sender's. A vacation responder's answer isn't the user's."""
    return {(message.thread[-1], address): message.received
            for message in sorted(sent, key=lambda message: message.received)
            if message.thread and not message.automatic for _, address in message.to}


def was_answered(message, answers):
    """Whether the user answered an email. The mark for that can be missing, as after an answer on Gmail's website. An
    answer is no older than the email, or a stranger who was answered once could send more under the same id."""
    return message.answered or any(message.came <= answers[message.message_id, address]
                                   for address in (message.sender, *message.reply_to)
                                   if (message.message_id, address) in answers)


# What is kept

def read():
    """What senders.json has on each account by its name: when a count was `tried` last and its `error`, and of the last
    one that was finished, when it began (`at`), whether it had a `trash`, and its `rows`. A file that can't be read, or
    that another version wrote, counts as none."""
    try:
        with open(store.path(FILE), encoding="utf-8") as f:
            return {name: {"tried": store.when(about["tried"]), "error": about["error"],
                           "at": about["at"] and store.when(about["at"]), "trash": about["trash"],
                           "rows": [Row(*values)._replace(received=datetime.datetime.fromisoformat(values[2]))
                                    for values in about["rows"]]}
                    for name, about in json.load(f)["accounts"].items()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def save(kept):
    """Write what is kept to senders.json, without the accounts that aren't set up any more."""
    names = [account["name"] for account in store.config()["accounts"]]
    store.replace(FILE, json.dumps({"accounts": {name: kept[name] for name in names if name in kept}},
                                   default=store.written))


def is_counted(kept, name, span):
    """Whether an account has a count that is no older than this. One that is still to come was a wrong clock."""
    at = kept.get(name, {}).get("at")
    return bool(at) and datetime.timedelta(0) <= store.now() - at < span


def renew(accounts):
    """Count the accounts without a count of the last 24 hours. Gives whether each of them has one then. The lock keeps
    a run from moving mail between the look at the log and the one into the folders, which would seem to be the user's
    doing. When a count fails, the last one stays."""
    kept = read()
    if all(is_counted(kept, account["name"], AGAIN) for account in accounts):
        return True
    fine = True
    try:
        with store.locked(store.seconds("LOCK", 60)):
            kept, log = read(), Log()  # again, since another command can have counted meanwhile
            for account in accounts:
                name = account["name"]
                if is_counted(kept, name, AGAIN):
                    continue
                print(f"{name}: counting the mail of {SPAN.days} days. This can take a minute.")
                began = store.now()
                about = kept[name] = {"at": None, "trash": True, "rows": [], **kept.get(name, {}),
                                      "tried": began, "error": UNFINISHED}
                save(kept)  # before it begins, so that one that is ended from outside leaves a trace
                try:
                    rows, trash = count(account, log)
                    about.update(error=None, at=began, trash=trash, rows=rows)
                except Trouble as e:
                    about["error"], fine = clean_reason(e), False
                    print(f"{name}: {about['error']}. So there is no new count of it.")
                save(kept)
    except store.Busy as e:
        print(f"Nothing was counted now: {e}.")
        return False
    return fine


# What it says

class Filed(typing.NamedTuple):
    """What a rule moved to a folder: how many `emails`, how many of them are `in_trash` by now, and of how many it's
    `known` whether they were read, and how many of those were."""
    emails: int
    in_trash: int
    known: int
    read: int


class History:
    """What became of some emails. Each is in one of `by_hand` and `left`, which count by place, `by_rules`, which has a
    Filed by (folder, rule, whether Claude decided), and `junk`, so these add up to `received`. `left` is what neither
    is known to have put where it is, and `unread` how much of it is in the inbox and wasn't read. `answered` and
    `flagged` are marks on emails that are counted there."""

    def __init__(self, rows):
        times = sorted(row.received for row in rows)
        self.received, self.days = len(rows), len({time.astimezone().date() for time in times})
        self.first, self.last = (times[0], times[-1]) if times else (None, None)
        self.addresses = len({row.sender for row in rows})
        self.answered, self.flagged = sum(row.answered for row in rows), sum(row.flagged for row in rows)
        self.by_hand, self.left, self.junk, self.unread = collections.Counter(), collections.Counter(), 0, 0
        by_rules = collections.defaultdict(list)
        for row in rows:
            if row.place == JUNK:
                self.junk += 1
            elif row.by_hand:
                self.by_hand[row.place] += 1
            elif row.filed:
                by_rules[row.filed, row.rule, row.judged].append(row)
            else:
                self.left[row.place] += 1
                self.unread += row.place == INBOX and not row.read
        self.by_rules = {by: Filed(len(found), sum(row.place == TRASH for row in found),
                                   sum(row.read is not None for row in found), sum(bool(row.read) for row in found))
                         for by, found in by_rules.items()}


def in_words(history):
    """The lines that say it, for a history with emails. What is zero is left out: "0 put back" would sound like
    approval, and mostly means that nobody looked."""
    first, last = (f"{time.astimezone():%Y-%m-%d}" for time in (history.first, history.last))
    lines = [f"{counted(history.received, 'email')}{', Junk included,' * bool(history.junk)} on "
             f"{counted(history.days, 'day')}, {first}" + f" to {last}" * (first != last)]
    if history.by_hand:
        lines.append("by hand: " + in_places(history.by_hand, {TRASH: "in the Trash now",
                                                               INBOX: "put back into the inbox",
                                                               ARCHIVED: "archived"}))
    by_rules = sorted(history.by_rules.items(), key=lambda both: (-both[1].emails, both[0]))
    for (folder, rule, judged), filed in by_rules[:NAMED]:
        lines.append(f"by rules: {filed.emails:,} to {called(folder)} by [{clean(rule)}]" + " (Claude judged)" * judged
                     + f", {filed.in_trash:,} of them in the Trash now" * bool(filed.in_trash)
                     + (f"; of {filed.known:,} filed as {'it' if filed.known == 1 else 'they'} came, {filed.read:,} "
                        f"{'was' if filed.read == 1 else 'were'} read" if filed.known else ""))
    if by_rules[NAMED:]:
        lines.append(f"by rules: {sum(filed.emails for _, filed in by_rules[NAMED:]):,} others")
    if history.left:
        lines.append("the rest: " + in_places(history.left, {
            INBOX: f"in the inbox, {history.unread:,} of them unread", ARCHIVED: "archived"}))
    if history.junk:
        lines.append(f"in Junk, where the mail server puts what it takes for junk: {history.junk:,}")
    marks = [f"{number:,} {what}" for number, what in (
        (history.answered, "answered"), (history.flagged, "flagged by hand")) if number]
    if marks:
        lines.append(f"of these {history.received:,}: {', '.join(marks)}")
    return lines


def in_places(places, own):
    """How many are where. `own` has the words for the Trash, the inbox and the archive, which come before the
    folders."""
    folders = sorted((-number, place) for place, number in places.items() if place not in own)
    more = -sum(number for number, _ in folders[NAMED:])
    return ", ".join([*(f"{places[place]:,} {words}" for place, words in own.items() if places[place]),
                      *(f"{-number:,} in {called(folder)}" for number, folder in folders[:NAMED]),
                      *[f"{more:,} in other folders"] * bool(more)])


# inbox senders

def look_up(names):
    """Print what became of the mail of some senders, each named as in a From: line, or which senders are worth a look.
    Exit code 1 when an account that was due couldn't be counted."""
    accounts, wanted = store.config()["accounts"], rules.Rule("", 0)
    if not accounts:
        raise Trouble("there are no accounts yet; mail-init <address> adds one")
    saved = rules.saved_notes()
    problems = [problem for name in names for problem in rules.read_field(wanted, "from", name, *saved)]
    if problems:
        raise Trouble(problems[0])
    fine = renew(accounts)
    rows = usable(read(), [account["name"] for account in accounts])
    if rows is None:
        return 1
    if names:
        for said in rules.covers([wanted]):
            print(said)
        print_senders(rows, wanted.matches["from"])
    else:
        print_worth_a_look(rows)
    return 0 if fine else 1


def usable(kept, names):
    """Say what the answer goes by. Gives the rows of the accounts that were counted in the last seven days, or None
    when there are none. They begin with the same day for each account."""
    ours = {name: kept[name] for name in names if is_counted(kept, name, USABLE)}
    missing = [f"{shown(name)}: it wasn't counted " + ("in the last seven days." if kept.get(name, {}).get("at")
                                                       else "yet.") for name in names if name not in ours]
    if not ours:
        print(" ".join(["There is no count to go by.", *missing]))
        return None
    since = max(about["at"] for about in ours.values()) - SPAN
    print(" ".join([
        "Counted " + " and ".join(f"{clock(about['at'])} in {shown(name)}" for name, about in ours.items())
        + f", from the mail since {since.astimezone():%Y-%m-%d}. What came or was done after that isn't in it. It goes "
        "by the address that each email gives, and nobody checked whether those are real.",
        *(f"Without {one}" for one in missing),
        *(f"In {shown(name)}, no folder is marked as the Trash, so what was thrown away isn't known."
          for name, about in ours.items() if not about["trash"])]))
    return [row for about in ours.values() for row in about["rows"] if row.received >= since]


def print_senders(rows, wanted):
    """A block for each address, with the emails from it that fit what is wanted. There is no total for a name, since
    anyone can write under it. Each name has room for the addresses with the most emails, so one that is asked for by
    itself is there, whatever else is."""
    def fits(row, value):
        return rules.fits_mailbox(value, normal(row.name), row.sender)

    def addresses(rows):
        numbers = collections.Counter(row.sender for row in rows)
        return sorted(numbers, key=lambda address: (-numbers[address], address))
    by_name = {value: addresses([row for row in rows if fits(row, value)]) for value in wanted}
    first = {address for found in by_name.values() for address in found[:BLOCKS]}
    ours = [row for row in rows if any(fits(row, value) for value in wanted)]
    blocks = [[row for row in ours if row.sender == address] for address in addresses(ours) if address in first]
    rest = [row for row in ours if row.sender not in first]
    if blocks:
        print(f"{STRANGERS}\n")
    for found in blocks:
        print_block(sender(newest(found)), History(found))
    if rest:
        history = History(rest)
        print_block(f"{history.addresses:,} other address{'es' * (history.addresses != 1)}", history)
    for value, found in by_name.items():
        if not found:
            print(f"No email from {clean(value)} by then.")


def print_block(title, history):
    first, *more = in_words(history)
    print("\n  ".join([f"{title}: {first}", *more]))


def newest(rows):
    return max(rows, key=lambda row: row.received)


# The lists of senders that are worth a look: (title, which of a sender's emails it's about, which of those count, the
# percentage of them that puts a sender on the list, what they are). The costly mistake comes first, as in a trial.
LISTS = (
    ("Filtered, and you read it",
     lambda row: row.filed == FILTERED and not row.by_hand and row.read is not None, lambda row: row.read, 50, "read"),
    ("You throw it away, and no rule took it",
     lambda row: not row.filed, lambda row: row.place == TRASH, 50, "in the Trash now"),
    ("It lies unread in the inbox",
     lambda row: not row.filed, lambda row: row.place == INBOX and not row.read, 80, "unread in the inbox"))


def print_worth_a_look(rows):
    """Addresses with few emails are taken together by domain, for companies that use a new one each time. What is in
    Junk plays no part, since that is the mail server's guess."""
    rows = [row for row in rows if row.place != JUNK]
    numbers, groups = collections.Counter(row.sender for row in rows), collections.defaultdict(list)
    for row in rows:
        groups[row.sender if numbers[row.sender] >= MANY else "@" + row.sender.rpartition("@")[2]].append(row)
    lists = {title: [] for title, *_ in LISTS}
    for title, about, counts, share, what in LISTS:
        for name, found in groups.items():
            of = [row for row in found if about(row)]
            number = sum(map(counts, of))
            if len(of) >= MANY and 100 * number >= share * len(of):
                who = (f"{clean(name)} ({len({row.sender for row in of})} addresses)" if name.startswith("@")
                       else sender(newest(of)))
                lists[title].append((-number, f"  {who}: {number:,} of {len(of):,} {what}, the last from "
                                     f"{newest(of).received.astimezone():%Y-%m-%d}"))
    if not any(lists.values()):
        print("No sender stands out.")
        return
    print(STRANGERS)
    for title, lines in lists.items():
        show(title, [line for _, line in sorted(lines)])
    print("\nA rule may take their new mail by now: this counts what rules did, and not what they would do. "
          "`inbox senders <sender>` says more about one.")
