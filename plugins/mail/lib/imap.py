"""Reading mail over IMAP, in a way that leaves no trace: folders are opened read-only, and what is
read stays unread. This is the one module that knows IMAP."""
import contextlib
import datetime
import imaplib
import os
import re
import ssl

import store
from message import LIMIT, Message
from store import Trouble

TIMEOUT = 60
HEADERS = "FROM TO CC SUBJECT LIST-ID"


@contextlib.contextmanager
def connect(account):
    """Sign in to an account, and out again at the end. Whatever goes wrong is raised as Trouble."""
    host, _, port = account["host"].partition(":")
    password = store.password(account["address"])
    with in_words(host):
        context = ssl.create_default_context(cafile=os.environ.get("SSL_CERT_FILE") or "/etc/ssl/cert.pem")
        server = imaplib.IMAP4_SSL(host, int(port or 993), ssl_context=context, timeout=TIMEOUT)
        try:
            try:
                server.login(quoted(account["address"]), password)
            except imaplib.IMAP4.abort:
                raise
            except imaplib.IMAP4.error as e:
                # Without the password, in case the server repeats the line it didn't like.
                raise Trouble(f"the server refused the password ({words(e).replace(password, '...')})") from None
            yield Mailbox(server, account["name"])
        finally:
            with contextlib.suppress(imaplib.IMAP4.error, OSError):
                server.logout()


@contextlib.contextmanager
def in_words(host):
    try:
        yield
    except ssl.SSLCertVerificationError as e:
        raise Trouble(f"the certificate of {host} can't be verified ({e.verify_message})") from None
    except (imaplib.IMAP4.abort, OSError) as e:  # among them no network, no answer in time and a lost connection
        raise Trouble(f"no connection to {host} ({words(e)})") from None
    except imaplib.IMAP4.error as e:
        raise Trouble(f"{host} answered with an error ({words(e)})") from None
    except ValueError as e:  # a port that isn't a number, or a date or a name that can't be read
        raise Trouble(f"{host} can't be used ({e})") from None


def words(error):
    first = error.args[0] if error.args else ""
    return first.decode("utf-8", "replace") if isinstance(first, bytes) else str(error)


def quoted(name):
    """A folder or user name as IMAP wants it. imaplib leaves this to its caller."""
    return '"' + name.replace("\\", "\\\\").replace('"', '\\"') + '"'


class Mailbox:
    """A signed-in account: `offers` is what the server says it can do, `trash` its Trash or None."""

    def __init__(self, server, name):
        self.server, self.name = server, name
        # imaplib keeps the answer from before the login, when servers offer less. The last one counts, since
        # a server can also have said it while signing in.
        self.offers = b" ".join(self.ask("say what it can do", server.capability)[-1:]).decode("ascii", "replace").split()
        self.trash = self.find_trash()

    def ask(self, what, command, *args):
        """The data that a command gives. imaplib returns a refusal like any other answer."""
        status, data = command(*args)
        if status != "OK":
            raise Trouble(f"the server didn't {what} ({b' '.join(d for d in data if d).decode('utf-8', 'replace')})")
        return [item for item in data if item]

    def find_trash(self):
        for item in self.ask("list the folders", self.server.list, '""', '"*"'):
            line, literal = item if isinstance(item, tuple) else (item, None)
            found = re.match(rb'\(([^)]*)\) (?:"(?:[^"\\]|\\.)*"|NIL) (.*)', line, re.S)
            if found and b"\\trash" in found[1].lower().split():
                name = (literal or found[2]).decode("utf-8", "replace")
                if literal is None and name.startswith('"'):
                    name = re.sub(r"\\(.)", r"\1", name[1:-1])
                return name
        return None

    def messages(self, folder, since):
        """The messages that were received in a folder since a time, from their headers."""
        self.ask(f'open "{folder}"', lambda: self.server.select(quoted(folder), readonly=True))
        # Servers search by their own calendar day, which can be the one before.
        day = (since.astimezone(datetime.timezone.utc) - datetime.timedelta(days=1)).strftime("%d-%b-%Y")
        uids = b" ".join(self.ask("search", self.server.uid, "SEARCH", "SINCE", day)).split()
        found = []
        for batch in batches(uids, 200):
            for attributes, headers in self.fetch(
                    batch, f"(UID FLAGS INTERNALDATE RFC822.SIZE BODY.PEEK[HEADER.FIELDS ({HEADERS})])"):
                received = datetime.datetime.strptime(
                    attribute(rb'INTERNALDATE "([^"]*)"', attributes).strip(), "%d-%b-%Y %H:%M:%S %z")
                if received >= since:
                    found.append(Message(
                        self.name, folder, attribute(rb"UID (\d+)", attributes), received, headers or b"",
                        attribute(rb"FLAGS \(([^)]*)\)", attributes).lower().split(),
                        int(attribute(rb"RFC822\.SIZE (\d+)", attributes))))
        return found

    def texts(self, uids):
        """(uid, the message as it was sent) from the folder that messages() opened. A message that has
        gone is left out, and one that the server lists but doesn't send has None."""
        for batch in batches([uid.encode() for uid in uids], 20):
            for attributes, raw in self.fetch(batch, f"(UID BODY.PEEK[]<0.{LIMIT}>)"):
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


def attribute(pattern, attributes):
    found = re.search(pattern, attributes)
    if not found:
        raise Trouble("the server's list of messages can't be read")
    return found[1].decode("ascii", "replace")


def batches(items, size):
    return [items[i:i + size] for i in range(0, len(items), size)]
