"""Mail over IMAP. Reading leaves no trace: folders are opened read-only, and what is read stays unread. What
changes a mailbox is `move`, `remove` and `flag`, for the job, for commands and for undo, and `add`, for a draft and for
the copy of what was sent. This is the one module that knows IMAP."""
import contextlib
import datetime
import imaplib
import os
import re
import ssl

import store
from message import LIMIT, SERVERS, Message, Server
from store import Trouble

TIMEOUT = 60
PIECE = 64 * 1024  # bytes that are sent at a time, each with the whole time limit
HEADERS = ("FROM TO CC REPLY-TO SUBJECT LIST-ID DATE MESSAGE-ID IN-REPLY-TO REFERENCES AUTO-SUBMITTED RECEIVED "
           "AUTHENTICATION-RESULTS")
INBOX = "INBOX"
# These stand for the Trash, Junk and the archive, whatever their names are. A rule can't name a folder like this.
TRASH, JUNK, ARCHIVED = "\\Trash", "\\Junk", "\\Archive"
OWN = {"\\trash": "Trash", "\\junk": "Junk", "\\sent": "Sent", "\\drafts": "Drafts"}
# Folders with mail that the user didn't get or put there, views of mail that is elsewhere, and names without a folder.
OTHER = {"\\junk", "\\sent", "\\drafts", "\\all", "\\flagged", "\\important", "\\noselect", "\\nonexistent"}
DAY = datetime.timedelta(days=1)


class Refused(Trouble):
    """The server didn't take the password."""


class Lost(Trouble):
    """The connection failed, so it isn't known whether the server did what it was asked last."""


@contextlib.contextmanager
def connect(account):
    """Sign in to an account, and out again at the end. What goes wrong with the server is raised as Trouble."""
    host, _, port = account["host"].partition(":")
    password = store.password(account["address"])
    with in_words(host):
        server = imaplib.IMAP4_SSL(host, int(port or 993), ssl_context=verified(), timeout=TIMEOUT)
    server.send = in_pieces(server.send)
    try:
        with in_words(host):
            try:
                server.login(quoted(account["address"]), password)
            except imaplib.IMAP4.abort:
                raise
            except imaplib.IMAP4.error as e:
                # Without the password, in case the server repeats the line it didn't like.
                raise Refused(f"the server refused the password ({words(e).replace(password, '...')})") from None
        yield Mailbox(server, account["name"], host, confirming(account))
    finally:
        with contextlib.suppress(imaplib.IMAP4.error, OSError):
            server.logout()


def verified():
    """TLS with a server whose certificate is verified, for each server that gets a password."""
    return ssl.create_default_context(cafile=os.environ.get("SSL_CERT_FILE") or "/etc/ssl/cert.pem")


def in_pieces(send):
    """A socket has one time limit for all that it's given at once, and a draft can have pictures and files."""
    def send_all(data):
        for start in range(0, len(data), PIECE):
            send(data[start:start + PIECE])
    return send_all


def confirming(account):
    """How the server of an account says whether an email is from its address. `confirms` in config.json goes before the
    name that is known here, so that a user can put right what a provider has changed."""
    known = SERVERS.get(account["host"].partition(":")[0].lower(), Server())
    return known._replace(name=account.get("confirms", known.name).strip().lower())


@contextlib.contextmanager
def in_words(host):
    try:
        yield
    except ssl.SSLCertVerificationError as e:
        raise Trouble(f"the certificate of {host} can't be verified ({e.verify_message})") from None
    except (imaplib.IMAP4.abort, OSError) as e:  # among them no network, no answer in time and a lost connection
        raise Lost(f"no connection to {host} ({words(e)})") from None
    except imaplib.IMAP4.error as e:
        raise Trouble(f"{host} answered with an error ({words(e)})") from None
    except ValueError as e:  # a port that isn't a number, or a name that can't be read
        raise Trouble(f"{host} can't be used ({e})") from None


def words(error):
    first = error.args[0] if error.args else ""
    return first.decode("utf-8", "replace") if isinstance(first, bytes) else str(error)


def quoted(name):
    """A folder or user name as IMAP wants it. imaplib leaves this to its caller."""
    return '"' + name.replace("\\", "\\\\").replace('"', '\\"') + '"'


class Mailbox:
    """A signed-in account: `offers` is what the server says it can do, `folders` has each folder's marks by its
    name, and `trash`, `junk` and `drafts` are the names of its Trash, its Junk and its folder for drafts, or None. Junk
    and Drafts are the folders with that name when none is marked as it, as on iCloud. `confirms` is how the server says
    whether an email is from its address.

    A folder is opened again for each step, because what a server says about it is as old as its opening."""

    def __init__(self, server, name, host, confirms=Server()):
        self.server, self.name, self.host, self.confirms = server, name, host, confirms
        self.opened = None
        # imaplib keeps the answer from before the login, when servers offer less. The last one counts, since
        # a server can also have said it while signing in.
        offers = self.ask("say what it can do", server.capability)[-1:]
        self.offers = b" ".join(offers).decode("ascii", "replace").split()
        self.folders = {INBOX: set(), **self.list_folders()}
        self.trash = self.marked("\\trash")
        self.junk = self.marked("\\junk") or self.named("Junk")
        self.drafts = self.marked("\\drafts") or self.named("Drafts")

    def ask(self, what, command, *args):
        """The data that a command gives. imaplib returns a refusal like any other answer."""
        with in_words(self.host):
            status, data = command(*args)
        if status != "OK":
            raise Trouble(f"the server didn't {what} ({b' '.join(d for d in data if d).decode('utf-8', 'replace')})")
        return [item for item in data if item]

    def list_folders(self):
        folders = {}
        for item in self.ask("list the folders", self.server.list, '""', '"*"'):
            line, literal = item if isinstance(item, tuple) else (item, None)
            found = re.match(rb'\(([^)]*)\) (?:"(?:[^"\\]|\\.)*"|NIL) (.*)', line, re.S)
            if found:
                name = (literal or found[2]).decode("utf-8", "replace")
                if literal is None and name.startswith('"'):
                    name = re.sub(r"\\(.)", r"\1", name[1:-1])
                folders[name] = set(found[1].decode("ascii", "replace").lower().split())
        return folders

    def marked(self, mark):
        """The first folder that the server marks like this, or None."""
        return next(iter(self.all_marked(mark)), None)

    def all_marked(self, mark):
        return [name for name, marks in self.folders.items() if mark in marks]

    def allow(self, folders):
        """Raise Trouble unless messages can be moved to these folders."""
        if folders:
            self.can_move()
        for name, marks in self.folders.items():
            own = marks & OWN.keys()
            if own and name.lower() in [folder.lower() for folder in folders]:
                raise Trouble(f'mail can\'t be moved to "{name}", which is the server\'s own folder for '
                              f"{OWN[own.pop()]}")

    def can_move(self):
        """Raise Trouble unless a message can be moved at all."""
        if "UIDPLUS" not in self.offers:
            raise Trouble("the server can't remove a single message (it doesn't offer UIDPLUS), so mail can't be moved")

    def mail_folders(self):
        """Where the user's mail can be: the inbox, the Trash, and then the others by name."""
        others = sorted(name for name, marks in self.folders.items()
                        if not marks & OTHER and name.lower() != INBOX.lower() and name != self.trash)
        return [INBOX, *[self.trash] * bool(self.trash), *others]

    def named(self, folder):
        """The name that the server has for a folder, or None. A rule's "tickets" is the "Tickets" that is there,
        since some servers take them for one."""
        return folder if folder in self.folders else next(
            (name for name in self.folders if name.lower() == folder.lower()), None)

    def open(self, folder, write=False):
        self.ask(f'open "{folder}"',
                 lambda: self.server.select(quoted(self.named(folder) or folder), readonly=not write))
        self.opened = folder
        self.numbering = self.server.response("UIDVALIDITY")[1]  # another one means that all uids are new

    def messages(self, folder, since, before=None):
        """The messages that were received in a folder since a time, from their headers, and `before` another one."""
        self.open(folder)
        # Servers search by their own calendar day, which can be the one before or the one after.
        found = self.search("SINCE", day(since) - DAY, *(["BEFORE", day(before) + 2 * DAY] if before else []))
        return [one for one in found if one.received >= since and (not before or one.received < before)]

    def copies(self, folder, item):
        """The messages in a folder with the key of `item`, which has a `key` and the time it was `received`.
        A copy keeps that time, or has a later one."""
        if not self.named(folder):
            return []
        self.open(folder)
        return [found for found in self.search("SINCE", day(item.received) - DAY) if found.key == item.key]

    def find(self, folder, item):
        """The uid of a message in a folder, or None. One that is marked as deleted is on its way out, whether
        it's a copy or the original, so it doesn't count."""
        return next((found.uid for found in self.copies(folder, item) if not found.deleted), None)

    def look(self, uid):
        """A message in the open folder as it is now, or None."""
        return next((found for found in self.listed([uid.encode()]) if found.uid == uid), None)

    def same(self, uid, item):
        """The message in the open folder as it is now, or None when it has left. A server can number its messages
        anew before a folder is opened, so a uid from before that can be another message's by now."""
        found = self.look(uid)
        if found and found.key == item.key:
            return found
        if self.copies(self.opened, item):
            raise Trouble("the server has given its messages new numbers")
        return None

    def search(self, *terms):
        terms = [term if isinstance(term, str) else term.strftime("%d-%b-%Y") for term in terms]
        return list(self.listed(b" ".join(self.ask("search", self.server.uid, "SEARCH", *terms)).split()))

    def listed(self, uids):
        for batch in batches(uids, 200):
            for attributes, headers in self.fetch(
                    batch, f"(UID FLAGS INTERNALDATE RFC822.SIZE BODY.PEEK[HEADER.FIELDS ({HEADERS})])"):
                yield Message(
                    self.name, self.opened, attribute(rb"UID (\d+)", attributes), received(attributes), headers or b"",
                    attribute(rb"FLAGS \(([^)]*)\)", attributes).lower().split(),
                    int(attribute(rb"RFC822\.SIZE (\d+)", attributes)), self.confirms)

    def authentication(self, messages):
        """The Authentication-Results lines of each message as they are there."""
        found = {}
        for folder in {message.folder for message in messages}:
            self.open(folder)
            uids = [message.uid.encode() for message in messages if message.folder == folder]
            found.update({(folder, attribute(rb"UID (\d+)", attributes)): lines for attributes, lines in self.fetch(
                uids, "(UID BODY.PEEK[HEADER.FIELDS (AUTHENTICATION-RESULTS)])")})
        return [found.get((message.folder, message.uid)) or b"" for message in messages]

    def texts(self, folder, uids, limit=LIMIT):
        """The same as `sent`, of messages in a folder that isn't open yet."""
        self.open(folder)
        return self.sent(uids, limit)

    def sent(self, uids, limit=LIMIT):
        """(uid, the message as it was sent) of messages in the open folder, up to a `limit` of bytes, or whole when
        that is None. One that has gone is left out, and one that the server lists but doesn't send has None."""
        part = f"<0.{limit}>" if limit else ""
        for batch in batches([uid.encode() for uid in uids], 20):
            for attributes, raw in self.fetch(batch, f"(UID BODY.PEEK[]{part})"):
                yield attribute(rb"UID (\d+)", attributes), raw or None

    def fetch(self, uids, what):
        """(attributes, literal) of each message. The attributes that a server puts behind the literal are
        in the item that follows. Other items are news about other messages, unless they have a BODY."""
        found, behind = [], False
        for item in self.ask("hand out messages", self.server.uid, "FETCH", b",".join(uids).decode(), what):
            if isinstance(item, tuple):
                found.append(item)
            elif behind:
                found[-1] = (found[-1][0] + b" " + item, found[-1][1])
            elif b"BODY[" in item:
                found.append((item, None))
            behind = isinstance(item, tuple)
        return found

    def flag(self, uid, on, marks=r"(\Flagged)"):
        """Set or clear the flag of a message in the folder that is open for writing, or other marks."""
        self.ask("change its flag", self.server.uid, "STORE", uid, "+FLAGS.SILENT" if on else "-FLAGS.SILENT", marks)

    def add(self, folder, raw, marks):
        """Put an email into a folder, with these marks."""
        self.ask(f'add it to "{folder}"', self.server.append, quoted(folder), marks, None, raw)

    def move(self, uid, item, source, target, spare):
        """Move a message by copy, look and remove. So it's in one of the folders at each moment, and in both
        at worst. A second attempt goes on where the first was cut off. `spare` is as for `remove`."""
        if not self.named(target):
            self.ask(f'create the folder "{target}"', self.server.create, quoted(target))
            self.folders[target] = set()
            with contextlib.suppress(Trouble):  # some mail apps list only the folders that are subscribed to
                self.ask("subscribe to it", self.server.subscribe, quoted(target))
        if not self.find(target, item):
            self.open(source, write=True)
            if not self.same(uid, item):
                raise Trouble(f'it has left "{source}"')
            self.ask(f'copy it to "{target}"', self.server.uid, "COPY", uid, quoted(self.named(target)))
            if not self.find(target, item):
                raise Trouble(f'the server said that it copied it to "{target}", but it isn\'t there')
        self.remove(uid, item, source, spare)

    def remove(self, uid, item, folder, spare=False):
        """Remove one message for good, for when a copy of it is elsewhere. With `spare`, one that the user has
        flagged or answered meanwhile stays."""
        self.open(folder, write=True)
        found, numbering = self.same(uid, item), self.numbering
        if found:
            if spare and (found.flagged or found.answered) and not found.deleted:
                raise Trouble("it was flagged or answered meanwhile")
            self.ask("mark it as deleted", self.server.uid, "STORE", uid, "+FLAGS.SILENT", r"(\Deleted)")
            self.ask(f'remove it from "{folder}"', self.server.uid, "EXPUNGE", uid)
            self.open(folder)
            if self.numbering != numbering:  # so the look below wouldn't find it, removed or not
                raise Trouble("the server has given its messages new numbers")
            if self.look(uid):
                raise Trouble(f'the server said that it removed it from "{folder}", but it\'s still there')


def day(time):
    return time.astimezone(datetime.timezone.utc).date()


def received(attributes):
    text = attribute(rb'INTERNALDATE "([^"]*)"', attributes).strip()
    try:
        return datetime.datetime.strptime(text, "%d-%b-%Y %H:%M:%S %z")
    except ValueError:
        raise Trouble("the server's list of messages can't be read") from None


def attribute(pattern, attributes):
    found = re.search(pattern, attributes)
    if not found:
        raise Trouble("the server's list of messages can't be read")
    return found[1].decode("ascii", "replace")


def batches(items, size):
    return [items[i:i + size] for i in range(0, len(items), size)]
