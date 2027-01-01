"""What an account shows of the time before an email came."""
import datetime
import re
import threading
import time

import imap
import senders
from imap import ARCHIVED, INBOX, JUNK, TRASH
from log import Log
from message import normal
from store import Trouble
from words import called, clean, counted, shown

SPAN = datetime.timedelta(days=730)  # not longer, since domains lapse and are bought by someone else
FRESH = 20  # for how many seconds a look for answers counts
MOST = 8  # how many earlier emails Claude gets for a second look


class Past:
    """For emails that came `since` then. It's read when it's first needed, on a connection of its own, so that the
    folder that someone else has open stays open. Each object reads it once and keeps what goes wrong with it too, so
    whoever shares one tries once. `failure` says why sent mail can't be read."""

    def __init__(self, account, since):
        self.account, self.since, self.failure, self.found, self.looked = account, since, None, {}, None
        self.reading = threading.Lock()  # eight emails can be judged at once

    def remarks(self):
        """What the user should know about it."""
        return [f"{self.account['name']}: your Sent folder couldn't be read ({self.failure}), so it isn't known to "
                "whom you wrote, and an answer of yours can be missing."] * bool(self.failure)

    def once(self, read):
        """What `read` gives of the signed-in account."""
        with self.reading:
            if read not in self.found:
                try:
                    with imap.connect(self.account) as mailbox:
                        self.found[read] = list(read(mailbox))
                except Exception as e:
                    self.found[read] = e
        if isinstance(self.found[read], Exception):
            raise self.found[read]
        return self.found[read]

    def sent(self, mailbox):
        """The user's emails, from what is marked as Sent, which can be two folders."""
        for folder in mailbox.all_marked("\\sent"):
            yield from mailbox.messages(folder, self.since - SPAN)

    def answers(self, mailbox):
        """What the user answered since then."""
        return senders.answered(one for folder in mailbox.all_marked("\\sent")
                                for one in mailbox.messages(folder, self.since)).items()

    def there(self, mailbox):
        """The others, each with its Row. The log is read right before, or what the job moved meanwhile would look like
        the user's doing. Like Junk, the archive goes by its name when no folder is marked as it."""
        archive = mailbox.marked("\\archive") or mailbox.named("Archive")
        for one, row in senders.emails(mailbox, Log(), self.since - senders.SPAN, self.account["address"]):
            yield one, row._replace(place=ARCHIVED) if row.place == archive else row

    def days(self, message, counts):
        """The days in the two years before an email on which the user sent one that `counts`, the oldest first. It goes
        by the email's time, so the answer is the same whenever it's asked."""
        return sorted({f"{one.received.astimezone():%Y-%m-%d}" for one in self.once(self.sent)
                       if message.received - SPAN <= one.received < message.received and counts(one)})

    def wrote(self, message):
        """The days on which the user wrote to an email's address, or None when that can't be read. It goes by the To
        lines. Whom they had in Cc doesn't count: in an answer to all, the sender chose those."""
        try:
            return self.days(message, lambda one: message.sender in one.direct)
        except Trouble as e:
            self.failure = str(e)
            return None

    def answered(self, message):
        """Whether the user answered an email that came since then. They can answer more during a long run, so this is
        read anew after a while. When sent mail can't be read, only the mark says."""
        if not self.failure and (self.looked is None or time.monotonic() - self.looked > FRESH):
            self.found.pop(self.answers, None)
            self.looked = time.monotonic()
        try:
            return message.answered or senders.was_answered(message, dict(self.once(self.answers)))
        except Trouble as e:
            self.failure = str(e)
            return False

    def earlier(self, message):
        """What a second look at an email goes by, as `told` gives it. An email that the mail server couldn't confirm is
        no part of its sender's past, and one that it says nothing on is only that of an email like it. What Claude had
        moved shows nothing either, unless the user put it back or elsewhere, answered or flagged it."""
        wrote, took_part = (self.days(message, counts) if self.once(self.sent) else None for counts in (
            lambda one: message.sender in one.direct, lambda one: related(one, message)))
        found = [(one, row) for one, row in self.once(self.there)
                 if message.received - senders.SPAN <= row.received < message.received
                 and one.key != message.key
                 and (one.confirmed or one.confirmed is message.confirmed)
                 and (one.sender == message.sender or related(one, message))
                 and (not row.judged or row.by_hand or row.answered or row.flagged)]
        found.sort(key=lambda both: (related(both[0], message),
                                     len(words(both[0].subject) & words(message.subject)), both[1].received))
        return told(message, wrote, took_part, found[-MOST:])


def related(one, message):
    """Whether an earlier email is in the conversation of this one: it's among those that this one answers, or answers
    one of them too."""
    return not {one.message_id, *one.thread}.isdisjoint(message.thread)


def words(subject):
    """What makes two subjects alike. "Re:" and numbers don't."""
    return set(re.findall(r"[^\W\d_]{3,}", normal(subject)))


def told(message, wrote, took_part, found):
    """(what Claude gets of the past of an email, or "" when there is none, what the user is told of it). `wrote` has
    the days on which the user wrote to the address, `took_part` those on which they wrote in the conversation, both
    None when there is no sent mail to go by, and `found` earlier emails, each with its Row."""
    def on(days, what):
        if days is None:
            return f"No sent mail was found, so it isn't known whether the person wrote {what}."
        return (f"The person wrote {what} on {counted(len(days), 'day')}, {'last ' * (len(days) > 1)}on {days[-1]}."
                if days else f"The person's sent mail has nothing {what}.")
    to_address, in_conversation = "to this address", "in this conversation"
    seen = [f"at {counted(len(found), 'earlier email')}"] * bool(found) + [
        f"at your mail {what} on {counted(len(days), 'day')}"
        for days, what in ((wrote, to_address), (took_part, in_conversation)) if days]
    if not seen:
        return "", "no earlier email was found"
    lines = ["The address is confirmed." if message.confirmed else
             "The mail server doesn't say whether this email is from its address.", on(wrote, to_address)]
    if message.thread:
        lines.append(on(took_part, in_conversation))
    for one, row in sorted(found, key=lambda both: both[1].received, reverse=True):
        lines.append(f"- {row.received.astimezone():%Y-%m-%d} {shown(one.subject)}"
                     + f", {in_conversation}" * related(one, message)
                     + f", from {shown(one.name or one.sender)}" * (one.sender != message.sender) + f": {fate(row)}")
    return "\n".join(lines), f"after a look {', and '.join(seen)}"


def fate(row):
    """What became of an email, and whose doing that was, but for one that was archived, since that shows little."""
    if row.place == JUNK:
        said = "in Junk, where the mail server put it"
    elif row.filed and not row.by_hand:
        said = (f"moved to {called(row.filed)} by the rule [{clean(row.rule)}]"
                + ", in the Trash now" * (row.place == TRASH))
    elif row.place == ARCHIVED:
        said = "archived"
    elif row.by_hand:
        said = {TRASH: "thrown away by the person", INBOX: "put back into the inbox by the person"}.get(
            row.place, f"moved to {called(row.place)} by the person")
    else:
        said = f"in {called(row.place)}"
    return (said + {True: ", read", False: ", unread"}.get(row.read, "") * (row.place == INBOX)
            + ", answered by the person" * row.answered + ", flagged by the person" * row.flagged)
