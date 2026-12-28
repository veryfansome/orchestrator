"""An IMAP server on localhost for the tests, which keeps folders with messages and records each command.

  python3 plugins/mail/tests/fake_imap.py

serves a few invented messages until it's stopped, and prints what to set to try the commands on them.
"""
import datetime
import json
import os
import re
import shlex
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


def make_certificate(folder):
    """A certificate for localhost that lasts two days: (its path, its key's path)."""
    certificate, key = Path(folder) / "certificate.pem", Path(folder) / "key.pem"
    subprocess.run(["/usr/bin/openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj",
                    "/CN=localhost", "-addext", "subjectAltName=DNS:localhost", "-keyout", key, "-out", certificate],
                   check=True, capture_output=True)
    return certificate, key


class FakeImap(socketserver.ThreadingTCPServer):
    allow_reuse_address = daemon_threads = True

    def __init__(self, certificate, key, port=0):
        super().__init__(("localhost", port), Connection)
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.context.load_cert_chain(certificate, key)
        self.port = self.server_address[1]
        self.passwords = {ADDRESS: PASSWORD}
        self.folders = {"INBOX": [], "Deleted Messages": []}
        self.marks = {"Deleted Messages": "\\Trash"}
        self.offers_before, self.offers = "IMAP4rev1", "IMAP4rev1 MOVE"
        self.zone = UTC
        self.uid_last = False        # puts the UID behind the message, and news of others between them
        self.withheld = set()        # subjects of the messages that it lists and doesn't send
        self.removed = set()         # subjects of the messages that go after they are listed
        self.batches = None          # how many batches of whole messages it sends before it hangs up
        self.commands = []
        threading.Thread(target=self.serve_forever, daemon=True).start()

    def handle_error(self, request, client_address):
        pass  # clients that don't like the certificate, and those that are killed

    def add(self, raw, folder="INBOX", received=None, flags=()):
        messages = self.folders[folder]
        messages.append({"uid": 100 + len(messages), "raw": raw, "received": received or datetime.datetime.now(UTC),
                         "flags": set(flags)})


class Connection(socketserver.StreamRequestHandler):
    def setup(self):
        self.request = self.server.context.wrap_socket(self.request, server_side=True)
        super().setup()

    def finish(self):
        super().finish()
        self.request.close()

    def handle(self):
        self.user = self.folder = None
        self.send("* OK ready")
        for line in self.rfile:
            tag, _, command = line.decode().rstrip("\r\n").partition(" ")
            self.server.commands.append(command)
            name, _, args = command.partition(" ")
            if name.upper() == "UID":
                name, _, args = args.partition(" ")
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
        self.folder = self.server.folders[name[1] or name[2]]
        self.send(f"* {len(self.folder)} EXISTS")
        return "OK [READ-ONLY] opened"

    def do_select(self, args):
        return self.do_examine(args).replace("[READ-ONLY]", "[READ-WRITE]")

    def do_search(self, args):
        since = datetime.datetime.strptime(args.split()[1], "%d-%b-%Y").date()
        found = [str(message["uid"]) for message in self.folder
                 if message["received"].astimezone(self.server.zone).date() >= since]
        self.send(" ".join(["* SEARCH", *found]))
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
        for number, message in enumerate(self.folder, 1):
            if str(message["uid"]) not in uids.split(","):
                continue
            subject = re.search(rb"^Subject: (.*?)\r?$", message["raw"], re.M)
            subject = subject[1].decode("utf-8", "replace") if subject else ""
            if whole and subject in self.server.removed:
                continue
            uid = f"UID {message['uid']}"
            attributes = (f"FLAGS ({' '.join(sorted(message['flags']))}) "
                          f"INTERNALDATE \"{message['received'].astimezone(self.server.zone):%d-%b-%Y %H:%M:%S %z}\" "
                          f"RFC822.SIZE {message.get('size', len(message['raw']))}")
            data = message["raw"][:5 * 1024 * 1024] if whole else headers(message["raw"])
            body = "BODY[]<0>" if whole else re.search(r"BODY\.PEEK(\[.*\])", what)[1].join(["BODY", ""])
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


def headers(raw):
    """The header lines that the plugin asks for, as they are in the message."""
    head = re.split(rb"\r?\n\r?\n", raw, maxsplit=1)[0] + b"\r\n"
    lines = re.findall(rb"[^\n]*\n(?:[ \t][^\n]*\n)*", head)
    return b"".join(line for line in lines
                    if line.partition(b":")[0].lower() in (b"from", b"to", b"cc", b"subject", b"list-id")) + b"\r\n"


def serve():
    home = tempfile.mkdtemp(prefix="mail-")
    certificate, key = make_certificate(home)
    server = FakeImap(certificate, key)
    for hours, folder, sender, subject, body in (
            (1, "INBOX", "Corner Books <news@shop.example>", "Winter sale", "Everything must go. Unsubscribe here."),
            (2, "INBOX", "Corner Books <orders@shop.example>", "Your order has shipped", "Order 1207. Unsubscribe here."),
            (3, "INBOX", "Priya Natarajan <priya@example.org>", "Saturday", "Can you bring the ladder on Saturday?"),
            (30, "Deleted Messages", "Harbour Travel <deals@travel.example>", "Last seats", "Fly away. Unsubscribe.")):
        server.add(f"From: {sender}\r\nTo: {ADDRESS}\r\nSubject: {subject}\r\n\r\n{body}\r\n".encode(), folder,
                   datetime.datetime.now(UTC) - datetime.timedelta(hours=hours))
    Path(home, "keychain.json").write_text(json.dumps({"items": {ADDRESS: PASSWORD}}))
    Path(home, "claude.json").write_text(json.dumps({"answers": [
        ["has shipped", "keep"], ["Unsubscribe", "filter"], ["ladder", "flag"], ["Lunch on Friday", "keep"]]}))
    print(f"""In another terminal, from the root of the repo:

export HOME={home} SSL_CERT_FILE={certificate} PATH={TESTS / 'stand-ins'}:$PATH
plugins/mail/bin/mail-init {ADDRESS} --host localhost:{server.port}
plugins/mail/bin/inbox check
plugins/mail/bin/inbox try

Serving on port {server.port} until it's stopped with Ctrl-C.""", flush=True)
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    serve()
