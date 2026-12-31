"""What an account shows of the time before an email came."""
import collections
import datetime

import imap
from store import Trouble

SPAN = datetime.timedelta(days=730)  # not longer, since domains lapse and are bought by someone else


class Past:
    """For emails that came `since` then. It's read when it's first needed, on a connection of its own, so that the
    folder that someone else has open stays open. What is there is kept as long as this object, and so is the `failure`
    to read it, so that a run tries once."""

    def __init__(self, account, since):
        self.account, self.since, self.sent, self.failure = account, since, None, None

    def wrote(self, message):
        """The days in the two years before an email on which the user wrote to its address, the oldest first, or None
        when that can't be read. It goes by the email's time, so the answer is the same whenever it's asked."""
        if self.sent is None and not self.failure:
            try:
                self.sent = self.read_sent()
            except Trouble as e:
                self.failure = str(e)
        if self.failure:
            return None
        return sorted({f"{at.astimezone():%Y-%m-%d}" for at in self.sent[message.sender]
                       if message.received - SPAN <= at < message.received})

    def read_sent(self):
        """{address: when the user wrote to it}, by the To lines in what is marked as Sent, which can be two folders. Whom
        they had in Cc doesn't count: in an answer to all, the sender chose those."""
        found = collections.defaultdict(list)
        with imap.connect(self.account) as mailbox:
            for folder in mailbox.all_marked("\\sent"):
                for message in mailbox.messages(folder, self.since - SPAN):
                    for address in message.direct:
                        found[address].append(message.received)
        return found
