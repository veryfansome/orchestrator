"""An IMAP server on localhost for the tests, which keeps folders with messages and records each command.
Like iCloud, it offers UIDPLUS after the login, and not MOVE.

  python3 plugins/mail/tests/fake_imap.py

serves a few invented messages and the mailbox in mailbox.py until it's stopped, and prints what to set to try the
commands on them, and what the mail server beside it takes. The account is set up in a temporary home, and counts as
started.
"""
import datetime
import imaplib
import itertools
import json
import os
import re
import shlex
import socket
import socketserver
import ssl
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

TESTS = Path(__file__).resolve().parent
ADDRESS, PASSWORD = "you@example.com", "abcd-efgh-ijkl-mnop"
UTC = datetime.timezone.utc
CONFIRMS = "club.example"  # the name of this server in what it writes on senders
# The folders of two providers, each with its mark.
ICLOUD = {"INBOX": "", "Sent Messages": "\\Sent", "Deleted Messages": "\\Trash", "Junk": "", "Drafts": ""}
GMAIL = {"INBOX": "", "[Gmail]": "\\Noselect", "[Gmail]/All Mail": "\\All", "[Gmail]/Sent Mail": "\\Sent",
         "[Gmail]/Spam": "\\Junk", "[Gmail]/Trash": "\\Trash", "[Gmail]/Drafts": "\\Drafts"}


def one_line(said, name=CONFIRMS):
    """What a server says on an email in one line, as Gmail does."""
    return f"Authentication-Results: mx.{name}; {'; '.join(said)}\r\n"


def line_each(said, name=CONFIRMS):
    """The same in a line for each test, as iCloud does."""
    return "".join(f"Authentication-Results: {re.match('[a-z]+', one)[0]}.{name}; {one}\r\n" for one in said)


def server_lines(domain, result="pass", layout=one_line, name=CONFIRMS):
    """What the server writes above an email that says it's from this domain, with the same result for each test."""
    return layout([f"dmarc={result} header.from={domain}", f"dkim={result} header.d={domain}",
                   f"spf={result} smtp.mailfrom=x@{domain}"], name)


def make_certificate(folder):
    """A certificate for localhost that lasts two days: (its path, its key's path)."""
    certificate, key = Path(folder) / "certificate.pem", Path(folder) / "key.pem"
    subprocess.run(["/usr/bin/openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj",
                    "/CN=localhost", "-addext", "subjectAltName=DNS:localhost", "-keyout", key, "-out", certificate],
                   check=True, capture_output=True)
    return certificate, key


class Folders:
    """What a server has and how it behaves, for a `Connection`, whichever way that is made."""
    context = None  # for TLS

    def __init__(self):
        self.passwords = {ADDRESS: PASSWORD}
        self.folders = {"INBOX": [], "Deleted Messages": []}
        self.marks = {"Deleted Messages": "\\Trash"}
        self.offers_before, self.offers = "IMAP4rev1", "IMAP4rev1 UIDPLUS"
        self.zone = UTC
        self.redates = None          # a function that gives a copy its date, in place of the one it had
        self.lost = set()            # marks that a copy doesn't keep
        self.uid_last = False        # puts the UID behind the message, and news of others between them
        self.withheld = set()        # subjects of the messages that it lists and doesn't send
        self.removed = set()         # subjects of the messages that go after they are listed
        self.batches = None          # how many batches of whole messages it sends before it hangs up
        # A function by command, such as "COPY", that is called with the arguments before the command is done.
        # What it returns is the answer in place of doing it. One that raises ends the connection.
        self.happens = {}
        self.uids = itertools.count(100)
        self.numbering = 1           # goes up when the messages get new uids
        self.commands = []

    def lay_out(self, marks):
        """Have the empty folders of a provider, in place of those that are there. A copy of a draft is none in Gmail."""
        self.folders, self.marks = {folder: [] for folder in marks}, marks
        self.lost = {"\\Draft"} if marks is GMAIL else set()

    def add(self, raw, folder="INBOX", received=None, flags=()):
        self.folders[folder].append({"uid": next(self.uids), "raw": raw, "flags": set(flags),
                                     "received": received or datetime.datetime.now(UTC)})

    def send(self, to, received, cc=""):
        """Put an email of the user into the folder that is marked as Sent."""
        sent = next(folder for folder, mark in self.marks.items() if mark == "\\Sent")
        self.add(f"From: {ADDRESS}\r\nTo: {to}\r\nCc: {cc}\r\nSubject: Hello\r\n\r\nHi.\r\n".encode(), sent, received)


class FakeImap(Folders, socketserver.ThreadingTCPServer):
    allow_reuse_address = daemon_threads = True

    def __init__(self, certificate, key, port=0):
        socketserver.ThreadingTCPServer.__init__(self, ("localhost", port), Connection)
        Folders.__init__(self)
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.context.load_cert_chain(certificate, key)
        self.port = self.server_address[1]
        threading.Thread(target=self.serve_forever, args=[0.01], daemon=True).start()  # so that it also ends soon

    def handle_error(self, request, client_address):
        pass  # clients that don't like the certificate, and those that are killed


def without_a_port(servers):
    """A class to put in place of `imaplib.IMAP4_SSL` where no connection can be made, as in the eval runner. `servers`
    has the `Folders` by host, and each is at the other end of a pair of sockets in this process."""
    class InProcess(imaplib.IMAP4):
        def __init__(self, host, port, ssl_context=None, timeout=None):
            super().__init__(host, port, timeout)

        def _create_socket(self, timeout):
            ours, theirs = socket.socketpair()
            threading.Thread(target=Connection, args=[theirs, None, servers[self.host]], daemon=True).start()
            return ours
    return InProcess


class Connection(socketserver.StreamRequestHandler):
    def setup(self):
        if self.server.context:
            self.request = self.server.context.wrap_socket(self.request, server_side=True)
        super().setup()

    def finish(self):
        super().finish()
        self.request.close()

    def handle(self):
        self.user = self.folder = None
        self.writable = False
        self.send("* OK ready")
        for line in self.rfile:
            tag, _, command = line.decode().rstrip("\r\n").partition(" ")
            self.server.commands.append(command)
            name, _, args = command.partition(" ")
            if name.upper() == "UID":
                name, _, args = args.partition(" ")
            answer = self.server.happens.get(name.upper(), lambda args: None)(args)
            if answer is None:
                answer = getattr(self, "do_" + name.lower(), lambda args: f"BAD unknown command {command}")(args)
            if answer is None:
                return
            self.send(f"{tag} {answer}")
            if name.upper() == "LOGOUT":
                return

    def send(self, line):
        self.wfile.write(line.encode() + b"\r\n" if isinstance(line, str) else line)

    def do_capability(self, args):
        self.send(f"* CAPABILITY {self.server.offers if self.user else self.server.offers_before}")
        return "OK done"

    def do_login(self, args):
        user, password = shlex.split(args)
        if self.server.passwords.get(user) != password:
            return f"NO [AUTHENTICATIONFAILED] Authentication failed for LOGIN {args}"
        self.user = user
        self.do_capability("")  # some servers say it here too, without being asked
        return "OK signed in"

    def do_logout(self, args):
        self.send("* BYE")
        return "OK bye"

    def do_list(self, args):
        for folder in self.server.folders:
            self.send(f'* LIST (\\HasNoChildren {self.server.marks.get(folder, "")}) "/" "{folder}"')
        return "OK done"

    def do_examine(self, args):
        name = re.fullmatch(r'"([^"]*)"|(\S+)', args)
        if not name or (name[1] or name[2]) not in self.server.folders:
            return "NO there is no such folder"
        self.folder, self.writable = self.server.folders[name[1] or name[2]], False
        self.send(f"* {len(self.folder)} EXISTS")
        self.send(f"* OK [UIDVALIDITY {self.server.numbering}] the numbers are good")
        return "OK [READ-ONLY] opened"

    def do_select(self, args):
        answer = self.do_examine(args)
        self.writable = answer.startswith("OK")
        return answer.replace("[READ-ONLY]", "[READ-WRITE]")

    def do_search(self, args):
        """By DELETED, or by SINCE and perhaps BEFORE, which count in the days of the server."""
        if args == "DELETED":
            self.send(" ".join(["* SEARCH", *(str(message["uid"]) for message in self.folder
                                              if "\\Deleted" in message["flags"])]))
            return "OK done"
        since, before = (datetime.datetime.strptime(day, "%d-%b-%Y").date() if day else datetime.date.max
                         for day in re.fullmatch(r"SINCE (\S+)(?: BEFORE (\S+))?", args).groups())
        found = [str(message["uid"]) for message in self.folder
                 if since <= message["received"].astimezone(self.server.zone).date() < before]
        self.send(" ".join(["* SEARCH", *found]))
        return "OK done"

    def do_create(self, args):
        name = args.strip('"')
        if name in self.server.folders:
            return "NO [ALREADYEXISTS] it's there"
        self.server.folders[name] = []
        return "OK done"

    def do_subscribe(self, args):
        return "OK done"

    do_unsubscribe = do_subscribe

    def do_delete(self, args):
        return "OK done" if self.server.folders.pop(args.strip('"'), None) is not None else "NO there is no such folder"

    def do_append(self, args):
        quoted, plain, marks, date, size = re.fullmatch(
            r'(?:"([^"]*)"|(\S+))(?: \(([^)]*)\))?(?: "([^"]*)")? \{(\d+)\}', args).groups()
        self.send("+ go on")
        raw = self.rfile.read(int(size))
        self.rfile.readline()
        if (quoted or plain) not in self.server.folders:
            return "NO [TRYCREATE] there is no such folder"
        self.server.add(raw, quoted or plain, date and datetime.datetime.strptime(date, "%d-%b-%Y %H:%M:%S %z"),
                        (marks or "").split())
        return "OK done"

    def do_copy(self, args):
        uid, _, name = args.partition(" ")
        if name.strip('"') not in self.server.folders:
            return "NO [NONEXISTENT] there is no such folder"
        for message in [message for message in self.folder if str(message["uid"]) == uid]:
            self.server.folders[name.strip('"')].append(
                {**message, "uid": next(self.server.uids), "flags": message["flags"] - self.server.lost,
                 "received": self.server.redates() if self.server.redates else message["received"]})
        return "OK [COPYUID 1 1 1] done"

    def do_store(self, args):
        uid, what, flags = re.fullmatch(r"(\d+) ([+-])FLAGS\.SILENT \(([^)]+)\)", args).groups()
        if not self.writable:
            return "NO [READ-ONLY] the folder was opened to read"
        for message in self.folder:
            if str(message["uid"]) == uid:
                (message["flags"].update if what == "+" else message["flags"].difference_update)(flags.split())
        return "OK done"

    def do_expunge(self, args):
        """Without a uid, as in a plain EXPUNGE, each message that is marked goes."""
        if not self.writable:
            return "NO [READ-ONLY] the folder was opened to read"
        self.folder[:] = [message for message in self.folder
                          if "\\Deleted" not in message["flags"] or args and str(message["uid"]) != args]
        return "OK done"

    def do_fetch(self, args):
        """Like a server that ignores EXAMINE, it marks a message as read unless it's only peeked at."""
        uids, _, what = args.partition(" ")
        whole = "HEADER.FIELDS" not in what
        if whole and self.server.batches is not None:
            self.server.batches -= 1
            if self.server.batches < 0:
                self.send("* 1 FETCH (UID 1")
                return None
        for number, message in enumerate(list(self.folder), 1):
            if str(message["uid"]) not in uids.split(","):
                continue
            subject = re.search(rb"^Subject: (.*?)\r?$", message["raw"], re.M)
            subject = subject[1].decode("utf-8", "replace") if subject else ""
            if whole and subject in self.server.removed:
                self.folder.remove(message)
                continue
            uid = f"UID {message['uid']}"
            attributes = (f"FLAGS ({' '.join(sorted(message['flags']))}) "
                          f"INTERNALDATE \"{message['received'].astimezone(self.server.zone):%d-%b-%Y %H:%M:%S %z}\" "
                          f"RFC822.SIZE {message.get('size', len(message['raw']))}")
            wanted = [] if whole else re.search(r"HEADER\.FIELDS \(([^)]*)\)", what)[1].lower().encode().split()
            limit = re.search(r"BODY\.PEEK\[\]<0\.(\d+)>", what)
            data = message["raw"][:int(limit[1]) if limit else None] if whole else headers(message["raw"], wanted)
            body = "BODY[]" + "<0>" * bool(limit) if whole else re.search(
                r"BODY\.PEEK(\[.*\])", what)[1].join(["BODY", ""])
            if "BODY[" in what:
                message["flags"].add("\\Seen")
            if whole and subject in self.server.withheld:
                self.send(f"* {number} FETCH ({uid} {body} NIL)")
            elif self.server.uid_last:
                self.send(f"* {number} FETCH ({attributes} {body} {{{len(data)}}}")
                self.wfile.write(data)
                self.send(f" {uid})")
                self.send("* 1 FETCH (UID 100 FLAGS (\\Seen))")
            else:
                self.send(f"* {number} FETCH ({uid} {attributes} {body} {{{len(data)}}}")
                self.wfile.write(data)
                self.send(")")
        return "OK done"


def headers(raw, wanted):
    """The header lines with these names, which are written as they were asked for. iCloud does that."""
    head = re.split(rb"\r?\n\r?\n", raw, maxsplit=1)[0] + b"\r\n"
    lines = re.findall(rb"[^\n]*\n(?:[ \t][^\n]*\n)*", head)
    parts = [line.partition(b":") for line in lines]
    return b"".join(name.upper() + b":" + value for name, _, value in parts if name.lower() in wanted) + b"\r\n"


def serve():
    import layouts
    import mailbox  # which imports this file
    from fake_smtp import FakeSmtp  # and this one too

    class Shown(FakeSmtp):
        def take(self, sender, recipients, raw):
            super().take(sender, recipients, raw)
            print(f"\nThe mail server took this from {sender} for {', '.join(recipients)}:\n\n"
                  + re.sub(r"^(?:[\w+/=]{60,}\r\n)+(?:[\w+/=]+\r\n)?", "(a file)\r\n", raw.decode("ascii", "replace"),
                           flags=re.M), flush=True)
    home = tempfile.mkdtemp(prefix="mail-")
    certificate, key = make_certificate(home)
    server, smtp = FakeImap(certificate, key), Shown(certificate, key)
    server.lay_out(ICLOUD)
    mailbox.fill(server)
    mailbox.fill_letters(server)
    for hours, folder, sender, subject, body in (
            (1, "INBOX", "Corner Books <news@shop.example>", "Winter sale", "Everything must go. Unsubscribe here."),
            (2, "INBOX", "Corner Books <orders@shop.example>", "Your order has shipped", "Order 1207. Unsubscribe here."),
            (3, "INBOX", "Priya Natarajan <priya@example.org>", "Saturday", "Can you bring the ladder on Saturday?"),
            (80, "INBOX", "Corner Books <news@shop.example>", "Autumn sale", "The last days. Unsubscribe here."),
            (100, "INBOX", "Harbour Travel <deals@travel.example>", "Early birds", "Fly away. Unsubscribe."),
            (30, "Deleted Messages", "Harbour Travel <deals@travel.example>", "Last seats", "Fly away. Unsubscribe.")):
        lines = server_lines(sender.rpartition("@")[2].strip(">"))
        server.add(f"{lines}From: {sender}\r\nTo: {ADDRESS}\r\nSubject: {subject}\r\n\r\n{body}\r\n".encode(),
                   folder, datetime.datetime.now(UTC) - datetime.timedelta(hours=hours))
    server.add(server_lines("corner-books.example").encode() + layouts.RECEIVED["picture, calendar and pdf"], "INBOX",
               datetime.datetime.now(UTC) - datetime.timedelta(hours=4))
    server.add(layouts.draft(layouts.GMAIL, subject="Re: The bridge"), "Drafts",
               datetime.datetime.now(UTC) - datetime.timedelta(hours=1), ["\\Draft", "\\Seen"])
    Path(home, "keychain.json").write_text(json.dumps({"items": {ADDRESS: PASSWORD}}))
    Path(home, "claude.json").write_text(json.dumps({"answers": [
        *mailbox.ANSWERS, ["has shipped", "keep"], ["Unsubscribe", "filter"], ["ladder", "flag"],
        ["Lunch on Friday", "keep"], ["Subject: Menu", "filter"], ["Subject: The form", "flag"]]}))
    started = datetime.datetime.now(UTC) - datetime.timedelta(hours=60)
    folder = Path(home, ".orchestrator", "mail")
    folder.mkdir(parents=True)
    for name, line in mailbox.NOTES.items():
        note = Path(home, ".orchestrator", "memory-extended", name)
        note.parent.mkdir(parents=True, exist_ok=True)
        note.write_text(line + "\n")
    before, heading, rules = (TESTS.parent / "templates" / "rules.md").read_text().partition("## ")
    marketing = "## Marketing\n- Text: unsubscribe\n- Do: filter, keep\n\n**filter** advertising, and **keep** an order."
    Path(folder, "rules.md").write_text(
        f"{before}{mailbox.LETTERS}\n{mailbox.RULES}\n{marketing}\n\n{heading}{rules}")
    Path(folder, "config.json").write_text(json.dumps({"model": "claude-test", "accounts": [
        {"name": "you", "address": ADDRESS, "host": f"localhost:{server.port}", "confirms": CONFIRMS,
         "smtp": f"localhost:{smtp.port}", "started": started.isoformat()}]}))
    print(f"""In another terminal, from the root of the repo:

export HOME={home} SSL_CERT_FILE={certificate} PATH={TESTS / 'stand-ins'}:$PATH INBOX_FROM_CLONE=1
plugins/mail/bin/mail-init {ADDRESS} --host localhost:{server.port}
plugins/mail/bin/inbox check
plugins/mail/bin/inbox try
plugins/mail/bin/inbox run
plugins/mail/bin/inbox status
plugins/mail/bin/inbox undo 2
plugins/mail/bin/inbox apply
plugins/mail/bin/inbox find sale
plugins/mail/bin/inbox senders @shop.example
plugins/mail/bin/inbox read 1
echo "See you on Saturday." | plugins/mail/bin/inbox answer 1
plugins/mail/bin/inbox status

With the name of that answer in place of 4c1f9a, this asks the hook, and then sends the answer as Claude Code does after
a yes:

echo '{{"tool_input": {{"command": "inbox send 4c1f9a"}}}}' | plugins/mail/bin/inbox send --hook | tee $HOME/asked.json
PATH=plugins/mail/bin:$PATH sh -c "$(python3 -c 'import json, sys
print(json.load(sys.stdin)["hookSpecificOutput"]["updatedInput"]["command"])' < $HOME/asked.json)"

The account counts as started 60 hours ago, so `run` handles what came since then, and `apply` lists what came before.

Serving on port {server.port} until it's stopped with Ctrl-C.""", flush=True)
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    serve()
