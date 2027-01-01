"""What has to hold for the files of the repo, and not for the code."""
import datetime
import re
import shutil
import subprocess
import sys
import textwrap
import unittest

from home import PLUGIN, MailTest, ago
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


class PrivateDataTest(unittest.TestCase):
    def test_addresses_and_paths_are_nobodys(self):
        folders = [PLUGIN, PLUGINS / "evals" / "judge", PLUGINS / "evals" / "cases" / "mail", PLUGINS / "evals" / "setup"]
        files = [path for folder in folders for path in folder.rglob("*")
                 if path.is_file() and path.suffix != ".pyc"]
        self.assertGreater(len(files), 40)
        texts = {str(path): path.read_text(encoding="utf-8", errors="replace") for path in files}
        self.assertEqual({path: addresses(text) + homes(text) for path, text in texts.items()
                          if addresses(text) or homes(text)}, {})


class LiveTest(MailTest):
    """tests/live, which is for real mailboxes, on the server of these tests."""

    def live(self, exit):
        done = subprocess.run([sys.executable, str(PLUGIN / "tests" / "live"), "you"], env=self.environment(), text=True,
                              capture_output=True, timeout=60)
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
