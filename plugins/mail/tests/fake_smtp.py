"""A server on localhost that takes emails for the tests, and keeps them. It offers STARTTLS, and signing in after it."""
import base64
import re
import socketserver
import ssl
import threading

from fake_imap import ADDRESS, PASSWORD


class FakeSmtp(socketserver.ThreadingTCPServer):
    allow_reuse_address = daemon_threads = True

    def __init__(self, certificate, key):
        super().__init__(("localhost", 0), Connection)
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.context.load_cert_chain(certificate, key)
        self.port = self.server_address[1]
        self.passwords = {ADDRESS: PASSWORD}
        self.offers = ["STARTTLS", "SIZE 30000000"]
        self.puts_into = []      # (the `Folders` of a mailbox, a folder in it) for each place that gets what it takes
        self.took = []           # (the sender, the recipients, the email) of each
        self.commands = []       # (a command, whether it came over TLS)
        # A function by command, such as "RCPT", that is called with the command before it's done. What it returns is the
        # answer in place of doing it. One that raises ends the connection. "TEXT" is the first line of an email, and "."
        # its end, where the function gets another one that takes the email.
        self.happens = {}
        threading.Thread(target=self.serve_forever, args=[0.01], daemon=True).start()  # so that it also ends soon

    def handle_error(self, request, client_address):
        pass  # clients that don't like the certificate, and those that are killed

    def take(self, sender, recipients, raw):
        self.took.append((sender, recipients, raw))
        for folders, folder in self.puts_into:
            folders.add(raw, folder)


class Connection(socketserver.StreamRequestHandler):
    def setup(self):
        super().setup()
        self.secure, self.user, self.sender, self.recipients = False, None, None, []

    def finish(self):
        super().finish()
        self.request.close()

    def say(self, *lines):
        self.wfile.write("".join(f"{line}\r\n" for line in lines).encode())

    def handle(self):
        self.say("220 ready")
        for line in iter(lambda: self.rfile.readline(), b""):  # STARTTLS puts another one in its place
            command = line.decode().rstrip("\r\n")
            self.server.commands.append((command, self.secure))
            name = command.partition(" ")[0].upper()
            answer = self.server.happens.get(name, lambda command: None)(command)
            if answer is None:
                answer = getattr(self, "do_" + name.lower(), lambda command: "500 what?")(command)
            if answer:
                self.say(answer)
            if name == "QUIT":
                return

    def do_ehlo(self, command):
        offers = [offer for offer in self.server.offers if offer != "STARTTLS" or not self.secure]
        self.say("250-localhost", *(f"250-{offer}" for offer in offers + ["AUTH PLAIN"] * self.secure))
        return "250 HELP"

    def do_starttls(self, command):
        self.say("220 go on")
        self.request = self.server.context.wrap_socket(self.request, server_side=True)
        super().setup()
        self.secure = True

    def do_auth(self, command):
        """Its words when the password is wrong repeat it, as no server should."""
        given = command.split()[2]
        _, user, password = base64.b64decode(given).decode().split("\0")
        if self.server.passwords.get(user) != password:
            return f"535 5.7.8 no, neither {password} nor {given}"
        self.user = user
        return "235 signed in"

    def do_mail(self, command):
        self.sender, self.recipients = re.search("<(.*)>", command)[1], []
        return "250 ok" if self.user else "530 sign in first"

    def do_rcpt(self, command):
        self.recipients.append(re.search("<(.*)>", command)[1])
        return "250 ok"

    def do_data(self, command):
        self.say("354 go on")
        lines = []
        for line in iter(self.rfile.readline, b".\r\n"):
            if not lines:
                self.server.happens.get("TEXT", lambda line: None)(line)
            if not line:
                raise ConnectionResetError
            lines.append(line[1:] if line.startswith(b".") else line)

        taken = []

        def take():
            taken.append(True)
            self.server.take(self.sender, self.recipients, b"".join(lines))
        answer = self.server.happens.get(".", lambda take: None)(take)
        if not answer and not taken:
            take()
        return answer or "250 2.0.0 queued"

    def do_quit(self, command):
        return "221 bye"
