"""What has to hold for the files of the repo, and not for the code."""
import datetime
import fcntl
import re
import shutil
import subprocess
import sys
import textwrap
import unittest

from home import PLUGIN, MailTest, ago
from message import Message
from rules import parse

PLUGINS = PLUGIN.parent
README = (PLUGIN / "README.md").read_text(encoding="utf-8")
RESERVED = re.compile(r"(?:.*\.)?(?:example\.(?:com|org|net)|example|test|invalid|localhost)")


def addresses(text):
    """The addresses in a text that could be someone's."""
    found = re.findall(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", text)
    return [address for address in found if not RESERVED.fullmatch(address.rpartition("@")[2].lower())
            and address.lower() not in {f"you@{domain}" for domain in ("icloud.com", "me.com", "mac.com", "gmail.com")}]


def homes(text):
    """The paths in someone's home folder that a text has."""
    return re.findall(r"/(?:Users|home)/[\w.-]+/", text)


def private_links(text):
    """The part of a calendar's private link at Google that opens the calendar."""
    return re.findall(r"/private-[0-9a-f]{8,}", text)


class PrivateDataTest(unittest.TestCase):
    def test_addresses_paths_and_links_are_nobodys(self):
        found = {}
        for folder in ("mail", "calendar", "shared", "evals/judge", "evals/setup", "evals/calendar-connector",
                       "evals/cases/mail", "evals/cases/calendar"):
            files = [path for path in (PLUGINS / folder).rglob("*") if path.is_file() and path.suffix != ".pyc"]
            self.assertTrue(files, folder)
            for path in files:
                text = path.read_text(encoding="utf-8", errors="replace")
                found[str(path)] = addresses(text) + homes(text) + private_links(text)
        self.assertEqual({path: private for path, private in found.items() if private}, {})


class LiveTest(MailTest):
    """tests/live, which is for real mailboxes, on the server of these tests."""

    def live(self, exit, *args):
        done = subprocess.run([sys.executable, str(PLUGIN / "tests" / "live"), "you", *args], text=True, timeout=60,
                              env=self.environment(INBOX_ARRIVE_SECONDS="1"), capture_output=True)
        self.assertEqual(done.returncode, exit, done.stdout + done.stderr)
        return done.stdout + done.stderr

    def test_it_leaves_the_mailbox_as_it_was(self):
        self.serve()
        self.add("Hello", hours=80)
        self.server.add(b"Subject: Someone's\r\n\r\n", received=ago(70), flags=["\\Deleted"])
        before = repr(self.server.folders)
        self.assertNotIn("BAD", self.live(0))
        self.assertEqual(repr(self.server.folders), before)
        self.server.happens["COPY"] = lambda _: "NO not now"
        self.assertIn("BAD  the server does what it's asked: the server didn't copy it", self.live(1))
        self.assertEqual(repr(self.server.folders), before)
        self.server.happens["COPY"] = lambda _: "NO not now" if any(self.there("Deleted Messages")) else None
        self.assertIn("ok   a search up to a minute later finds it", self.live(1))
        self.assertEqual(repr(self.server.folders), before)  # it was in the Trash by then
        self.server.happens = {"SEARCH": lambda _: "OK done"}  # it's there, and the server doesn't list it
        said = self.live(1)
        self.assertIn("it was put into the inbox and can't be found there", said)
        self.assertIn("it has to be deleted by hand", said)
        self.assertNotIn("nothing of it is left", said)
        self.server.happens.clear()
        self.server.folders["Orchestrator test"] = []
        self.assertIn("delete it first", self.live(1))

    def test_it_sends_to_the_account_itself(self):
        """And leaves no more than these emails in the Trash, also when something isn't as it should be."""
        for google in (False, True):
            with self.subTest(google=google):
                self.serve()
                self.send_by(google)
                self.smtp.puts_into.append((self.server, "INBOX"))
                self.add("Hello", more="Message-ID: <hello@example.org>\r\n")
                before, config = repr(self.server.folders["INBOX"]), (self.store / "config.json").read_text()
                held = []

                def is_held(_):
                    with open(self.store / "lock") as f:
                        try:
                            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        except BlockingIOError:
                            held.append(True)
                self.smtp.happens["."] = self.server.happens["COPY"] = is_held
                output = self.live(0, "--send")
                self.assertNotIn("BAD", output)
                who = "server" if google else "plugin"
                self.assertEqual(output.count(f"     in Sent, where the {who} puts it, after "), 3)
                self.assertEqual(output.count("ok   "), 35)
                self.assertGreater(len(held), 3)
                self.assertEqual([recipients for _, recipients, _ in self.smtp.took], [["you@example.com"]] * 3)
                self.assertEqual(min(len(Message("", "", "", ago(0), raw).message_id) for _, _, raw in self.smtp.took), 120)
                self.left(before, 4)
                self.assertEqual(config, (self.store / "config.json").read_text())
                self.assertEqual(sorted(path.name for path in self.store.iterdir()), ["config.json", "lock"])

                take = self.smtp.take
                self.smtp.take = lambda sender, recipients, raw: take(sender, recipients, re.sub(
                    rb"(?s)\r\nSubject: .*?\r\nM", b"\r\nSubject: Changed\r\nM",
                    raw.replace(b"\r\niVBORw0", b"\r\niVBORw1")))
                output = self.live(1, "--send")
                self.assertIn("BAD  its subject in INBOX is as it was: Changed", output)
                self.assertIn("BAD  its picture and its file are as they were, without the calendar entry", output)
                self.left(before, 8 if google else 11)  # the plugin's copies have the subject that was sent
                self.smtp.take = take
                self.smtp.puts_into.pop()
                output = self.live(1, "--send")
                self.assertIn("BAD  the email is in the inbox once: 0 times", output)
                self.assertIn("One may still arrive.", output)
                self.left(before, 9 if google else 12)

    def test_it_takes_a_draft_there_and_back(self):
        """And leaves nothing of it, also when a server doesn't do as it should."""
        for google in (False, True):
            with self.subTest(google=google):
                self.serve()
                self.send_by(google)
                drafts, trash = ("[Gmail]/Drafts", "[Gmail]/Trash") if google else ("Drafts", "Deleted Messages")
                for folder in (drafts, trash):
                    self.add("Someone's", folder=folder, flags=["\\Draft"])
                before, held = repr(self.server.folders), []

                def copy(_):
                    with open(self.store / "lock") as f:
                        try:
                            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        except BlockingIOError:
                            held.append(True)
                self.server.happens["COPY"] = copy
                output = self.live(0, "--drafts")
                self.assertNotIn("BAD", output)
                self.assertEqual((output.count("ok   "), len(held)), (10 if google else 8, 2))
                self.assertEqual((repr(self.server.folders), self.smtp.commands), (before, []))
                self.assertEqual(sorted(path.name for path in self.store.iterdir()), ["config.json", "lock"])

                self.server.lost = {"\\Draft"}
                self.server.happens["STORE"] = lambda args: "NO not that" if "Draft" in args else None
                self.assertIn("BAD  the draft is in the Trash once, and is a draft there: [False]", self.live(1, "--drafts"))
                self.assertEqual(repr(self.server.folders), before)
                add, self.server.add = self.server.add, lambda raw, *args: self.server.folders[drafts] and add(
                    raw.replace(b"bridge.png", b"other.png"), *args)
                self.server.happens.clear()
                self.assertIn("BAD  its picture, its file and its formatted text are as they were", self.live(1, "--drafts"))
                self.server.add = lambda *args: None
                self.assertIn("BAD  the server does what it's asked: the draft is 0 times in", self.live(1, "--drafts"))
                self.server.happens["COPY"] = lambda _: "NO not now"
                self.server.add = add
                self.assertIn(f"BAD  the draft has left {drafts}", self.live(1, "--drafts"))
                self.assertEqual(repr(self.server.folders), before)

    def left(self, inbox, trashed):
        """Whether the inbox is as it was, and Sent is empty."""
        sent, trash = (self.server.folders[next(name for name, marked in self.server.marks.items() if marked == mark)]
                       for mark in ("\\Sent", "\\Trash"))
        self.assertEqual((repr(self.server.folders["INBOX"]), sent, len(trash)), (inbox, [], trashed))


class ReadmeTest(MailTest):
    def test_its_example_has_no_error(self):
        example = next(block for block in blocks() if block.startswith("## "))
        rules, errors = parse(example)
        self.assertEqual((len(rules), errors), (6, []))
        self.assertEqual([review for rule in rules for review in rule.reviews],
                         [(datetime.date(2027, 9, 1), "ask whether Dana Whitlock still leads the choir")])

    def test_its_example_that_names_a_note_has_no_error(self):
        example = next(block for block in blocks() if "- From: orgs/" in block)
        rules, errors = parse(example, {"orgs/lakeside-singers.md": "# Lakeside Singers\n"})
        self.assertEqual((len(rules), errors), (1, []))

    def test_the_commands_in_it_exist(self):
        commands = [line.partition("#")[0].split() for block in blocks() for line in block.splitlines()
                    if line.startswith(("inbox ", "mail-init "))]
        self.assertGreater(len(commands), 5)
        for name, *args in commands:
            with self.subTest([name, *args]):
                help = self.run_command(name, *args[:name == "inbox"], "--help").stdout
                for option in [arg for arg in args if arg.startswith("--")]:
                    self.assertIn(option, help)
                shutil.rmtree(self.store, ignore_errors=True)  # without accounts, no command signs in anywhere
                self.assertNotEqual(self.run_command(name, *args).returncode, 2)


def blocks():
    """The blocks in the README, also those in a list, which are indented."""
    return [textwrap.dedent(block) for _, block in re.findall(r"^( *)```\n(.*?)^\1```$", README, re.S | re.M)]
