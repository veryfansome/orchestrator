"""A temporary home directory with accounts on a server on localhost, and ways to run the commands in it."""
import atexit
import base64
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(PLUGIN / "lib"), str(PLUGIN / "tests")]
from fake_imap import (ADDRESS, CONFIRMS, GMAIL, ICLOUD, PASSWORD, UTC, FakeImap, make_certificate,
                       server_lines)
from fake_smtp import FakeSmtp

PATH = f"{PLUGIN / 'tests' / 'stand-ins'}:/usr/bin:/bin"
PDF, PNG = b"%PDF-1.4\nMenu", b"\x89PNG\r\n\x1a\nMenu"  # as much of them as the plugin looks at
# Why a file from a stranger stays closed, by the name of the rule, and how one from someone known was opened.
NEVER = ("the address isn't in your notes or in the rule [{}], and no folder marked as Sent has an email to it from "
         "the two years before")
LOOKED = '. Claude looked first: "as the stand-in was told"'
for command in ("claude", "security", "launchctl"):  # or the tests would reach the user's keychain and jobs
    assert shutil.which(command, path=PATH) == str(PLUGIN / "tests" / "stand-ins" / command), command

certificates = tempfile.TemporaryDirectory()
atexit.register(certificates.cleanup)
CERTIFICATE, KEY = make_certificate(certificates.name)


def email(subject="Hello", sender="Priya Natarajan <priya@example.org>", body="Hi there.", more="", files=()):
    """`files` are pairs of a name and bytes, attached without saying what they are."""
    if files:
        more += "Content-Type: multipart/mixed; boundary=XX\r\n"
        body = f"--XX\r\n\r\n{body}\r\n" + "".join(
            f'--XX\r\nContent-Type: application/octet-stream; name="{name}"\r\n'
            f"Content-Transfer-Encoding: base64\r\n\r\n{base64.encodebytes(data).decode()}\r\n"
            for name, data in files) + "--XX--"
    return f"From: {sender}\r\nTo: {ADDRESS}\r\nSubject: {subject}\r\n{more}\r\n{body}\r\n".encode()


class MailTest(unittest.TestCase):
    """`plugin` is where the commands are, which isn't here for the tests of a clone of their own."""
    maxDiff = None
    plugin = PLUGIN

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.store = self.home / ".orchestrator" / "mail"

    def environment(self, **more):
        return {"HOME": str(self.home), "PATH": PATH, "SSL_CERT_FILE": str(CERTIFICATE), "TZ": "UTC",
                "LANG": "en_US.UTF-8", "PYTHONDONTWRITEBYTECODE": "1", "INBOX_SMTP_SECONDS": "1",
                "INBOX_ANSWER_SECONDS": "1", "INBOX_COPY_SECONDS": "0.3", **more}

    def run_command(self, name, *args, text="", **more):
        """`text` goes to stdin. More are environment variables."""
        return subprocess.run([sys.executable, str(self.plugin / "bin" / name), *map(str, args)], input=text,
                              encoding="utf-8", capture_output=True, timeout=60, cwd=self.home,
                              env=self.environment(**more))

    def inbox(self, *args, exit=0, text="", **more):
        """What `inbox` prints, or fails with."""
        done = self.run_command("inbox", *args, text=text, **more)
        self.assertEqual(done.returncode, exit, done.stdout + done.stderr)
        return done.stdout + done.stderr

    def killed_at(self, command, *args, after=""):
        """Run `inbox`, and kill it when the server gets this IMAP command, before it's done. With `after`, the first
        one after commands that fit that pattern counts."""
        started, earlier = threading.Event(), len(self.server.commands)

        def kill(_):
            if re.search(after, " ".join(self.server.commands[earlier:])):
                started.wait()
                process.kill()
                raise ConnectionResetError
        self.server.happens[command] = kill
        process = subprocess.Popen([sys.executable, str(self.plugin / "bin" / "inbox"), *map(str, args)],
                                   env=self.environment(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL)
        started.set()
        self.assertEqual(process.wait(60), -9)
        del self.server.happens[command]

    def serve(self, *names):
        """Start a server, and set up accounts on it, each with its password."""
        self.server = FakeImap(CERTIFICATE, KEY)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        accounts = [{"name": name, "address": f"{name}@example.com", "host": f"localhost:{self.server.port}",
                     "confirms": CONFIRMS} for name in names or ["you"]]
        self.server.passwords = {account["address"]: PASSWORD for account in accounts}
        self.write("config.json", json.dumps({"accounts": accounts, "model": "claude-test"}))
        self.keychain(items=self.server.passwords)
        return self.server

    def send_by(self, google=False):
        """Start a mail server for the first account, with the folders of iCloud, or of Google, whose server puts what it
        takes into Sent."""
        self.smtp = FakeSmtp(CERTIFICATE, KEY)
        self.addCleanup(self.smtp.server_close)
        self.addCleanup(self.smtp.shutdown)
        self.smtp.passwords = self.server.passwords
        self.server.lay_out(GMAIL if google else ICLOUD)
        if google:
            self.server.offers += " X-GM-EXT-1"
            self.smtp.puts_into = [(self.server, "[Gmail]/Sent Mail")]
        self.set_account(smtp=f"localhost:{self.smtp.port}", sender="Priya Nair")

    def before(self, command, given=None, **event):
        """What the plugin answers before Claude Code runs a command, or None. `given` has more of the tool's input."""
        done = self.run_command("inbox", "send", "--hook", text=json.dumps({
            "hook_event_name": "PreToolUse", "tool_name": "Bash", "permission_mode": "default",
            "tool_input": {"command": command, **(given or {})}, **event}))
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        return json.loads(done.stdout)["hookSpecificOutput"] if done.stdout else None

    def shown(self, id):
        """What the user is shown before they say yes, which is on stdin of the command afterwards."""
        command = self.before(f"inbox send {id}")["updatedInput"]["command"]
        return re.fullmatch(f"inbox send {id} <<'EMAIL'\n(.*)EMAIL", command, re.S)[1]

    def set_account(self, **values):
        """Change what config.json has on the first account. None takes something out."""
        config = json.loads((self.store / "config.json").read_text())
        account = {**config["accounts"][0], **values}
        config["accounts"][0] = {name: value for name, value in account.items() if value is not None}
        self.write("config.json", json.dumps(config))

    def start(self, *names, hours=48):
        """Have accounts count as started for so many hours, each one without names."""
        config = json.loads((self.store / "config.json").read_text())
        for account in config["accounts"]:
            if not names or account["name"] in names:
                account["started"] = ago(hours).isoformat(timespec="seconds")
        self.write("config.json", json.dumps(config))

    def state(self, account="you"):
        return json.loads((self.store / "state.json").read_text())["accounts"].get(account, {})

    def set_state(self, account="you", **values):
        """Change what state.json has on an account. A number is so many hours ago."""
        state = json.loads((self.store / "state.json").read_text())
        state["accounts"][account].update({name: ago(value).isoformat() if type(value) in (int, float) else value
                                           for name, value in values.items()})
        self.write("state.json", json.dumps(state))

    def logged(self):
        """The log by subject: a list with what each line on that message says."""
        found, subjects = {}, {}
        for line in self.recorded(".orchestrator/mail/log.jsonl"):
            subject = subjects.setdefault(line["id"], line.get("subject"))
            found.setdefault(subject, []).append(line)
        return found

    def last(self, subject):
        """What the log has on a message by now, all of its lines together."""
        return {name: value for line in self.logged().get(subject, []) for name, value in line.items()}

    def there(self, folder="INBOX"):
        """The subjects of the messages in a folder, those that are marked as deleted with a "-" in front."""
        return ["-" * ("\\Deleted" in message["flags"]) + re.search(rb"Subject: (.*?)\r\n", message["raw"])[1].decode()
                for message in self.server.folders.get(folder, [])]

    def looks_for_answers(self):
        """How often a run looked into sent mail for answers, and for whom the user wrote to, which takes two years."""
        both = re.findall(r'EXAMINE "Sent Messages" UID SEARCH SINCE (\S+)', " ".join(self.server.commands))
        long = [datetime.datetime.strptime(day, "%d-%b-%Y").replace(tzinfo=UTC) < ago(24 * 700)
                for day in both]
        return long.count(False), long.count(True)

    def answer(self, id, to="priya@example.org", hours=0.5, more=""):
        """Put an answer of the user to an email into the folder that is marked as Sent, and no mark on that email."""
        sent = next(folder for folder, mark in self.server.marks.items() if mark == "\\Sent")
        self.server.add(f"From: {ADDRESS}\r\nTo: {to}\r\nSubject: Re: Hello\r\nMessage-ID: <answer-{id}>\r\n"
                        f"In-Reply-To: <{id}>\r\n{more}\r\nNo.\r\n".encode(), sent, ago(hours))

    def write(self, name, text):
        path = self.store / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def note(self, name, *lines):
        """A note of memory-extended, such as people/priya.md, with these lines below its title."""
        path = self.home / ".orchestrator" / "memory-extended" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(["# Someone", "", *lines, ""]), encoding="utf-8")
        return path

    def keychain(self, items=(), fail=None):
        (self.home / "keychain.json").write_text(json.dumps({"items": dict(items), "fail": fail}))

    def claude(self, *answers, **more):
        """What the stand-in answers: pairs of a text in the question and the answer, and its reason if you like."""
        (self.home / "claude.json").write_text(json.dumps({"answers": answers, **more}))

    def recorded(self, name):
        path = self.home / name
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def questions(self):
        """What Claude was asked by rules so far, without the made-up emails."""
        return [call["question"] for call in self.asked()]

    def asked(self):
        """What the stand-in recorded of each question of a rule, without the made-up emails."""
        return [call for call in self.recorded("claude.jsonl")
                if "<rule>" in call["question"] and "Lunch on Friday" not in call["question"]]

    def looks(self):
        """What Claude was asked before attachments were opened."""
        return [call["question"] for call in self.recorded("claude.jsonl") if "<sender>" in call["question"]]

    def begin_anew(self, layout):
        """Empty folders, laid out like this, and nothing that was written or asked about the mail before."""
        self.server.lay_out(layout)
        for path in [self.home / "claude.jsonl", *self.store.glob("*.json*")]:
            if path.name not in ("config.json", "senders.json"):
                path.unlink(missing_ok=True)

    def add(self, subject="Hello", hours=1, folder="INBOX", flags=(), lines=None, **parts):
        """Put a message into a folder. `lines` is what the server wrote above it, which is that it's genuine if nothing
        else is given."""
        raw = email(subject, **parts)
        if lines is None:
            lines = server_lines(re.search(rb"^From: .*?([\w.-]*)>?\r$", raw, re.M)[1].decode())
        self.server.add(lines.encode() + raw, folder, ago(hours), flags)


def ago(hours):
    return datetime.datetime.now(UTC) - datetime.timedelta(hours=hours)


def group(output, title):
    """The lines below a heading of `inbox try`, or none."""
    lines = output.split("\n")
    for i, line in enumerate(lines):
        if line.startswith(f"{title} ("):
            found = lines[i + 1:]
            return found[:found.index("")]
    return []
