"""A temporary home directory with accounts on a server on localhost, and ways to run the commands in it."""
import atexit
import datetime
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(PLUGIN / "lib"), str(PLUGIN / "tests")]
from fake_imap import ADDRESS, PASSWORD, UTC, FakeImap, make_certificate

PATH = f"{PLUGIN / 'tests' / 'stand-ins'}:/usr/bin:/bin"
assert shutil.which("claude", path=PATH) and "stand-ins" in shutil.which("security", path=PATH)

certificates = tempfile.TemporaryDirectory()
atexit.register(certificates.cleanup)
CERTIFICATE, KEY = make_certificate(certificates.name)


def email(subject="Hello", sender="Priya Natarajan <priya@example.org>", body="Hi there.", more=""):
    return f"From: {sender}\r\nTo: {ADDRESS}\r\nSubject: {subject}\r\n{more}\r\n{body}\r\n".encode()


class MailTest(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.store = self.home / ".orchestrator" / "mail"

    def environment(self, **more):
        return {"HOME": str(self.home), "PATH": PATH, "SSL_CERT_FILE": str(CERTIFICATE), "TZ": "UTC",
                "LANG": "en_US.UTF-8", "PYTHONDONTWRITEBYTECODE": "1", **more}

    def run_command(self, name, *args, **more):
        """More are environment variables."""
        return subprocess.run([sys.executable, str(PLUGIN / "bin" / name), *map(str, args)], text=True,
                              encoding="utf-8", capture_output=True, timeout=60, cwd=self.home,
                              env=self.environment(**more))

    def inbox(self, *args, exit=0, **more):
        """What `inbox` prints, or fails with."""
        done = self.run_command("inbox", *args, **more)
        self.assertEqual(done.returncode, exit, done.stdout + done.stderr)
        return done.stdout + done.stderr

    def serve(self, *names):
        """Start a server, and set up accounts on it, each with its password."""
        self.server = FakeImap(CERTIFICATE, KEY)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        accounts = [{"name": name, "address": f"{name}@example.com", "host": f"localhost:{self.server.port}"}
                    for name in names or ["you"]]
        self.server.passwords = {account["address"]: PASSWORD for account in accounts}
        self.write("config.json", json.dumps({"accounts": accounts, "model": "claude-test"}))
        self.keychain(items=self.server.passwords)
        return self.server

    def write(self, name, text):
        path = self.store / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def keychain(self, items=(), fail=None):
        (self.home / "keychain.json").write_text(json.dumps({"items": dict(items), "fail": fail}))

    def claude(self, *answers, **more):
        """What the stand-in answers: pairs of a text in the question and the answer."""
        (self.home / "claude.json").write_text(json.dumps({"answers": answers, **more}))

    def recorded(self, name):
        path = self.home / name
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def questions(self):
        """What Claude was asked so far, without the made-up emails."""
        return [call["stdin"] for call in self.recorded("claude.jsonl") if "Lunch on Friday" not in call["stdin"]]

    def add(self, subject="Hello", hours=1, folder="INBOX", flags=(), **parts):
        self.server.add(email(subject, **parts), folder, ago(hours), flags)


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
