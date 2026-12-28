"""What has to hold for the files of the repo, and not for the code."""
import re
import shutil
import unittest

from home import PLUGIN, MailTest
from rules import parse

PLUGINS = PLUGIN.parent
README = (PLUGIN / "README.md").read_text(encoding="utf-8")
RESERVED = re.compile(r"(?:.*\.)?(?:example\.(?:com|org|net)|example|test|invalid|localhost)")


def addresses(text):
    """The addresses in a text that could be someone's."""
    found = re.findall(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", text)
    return [address for address in found if not RESERVED.fullmatch(address.rpartition("@")[2].lower())
            and address.lower() not in {f"you@{domain}" for domain in ("icloud.com", "me.com", "mac.com", "gmail.com")}]


class PrivateDataTest(unittest.TestCase):
    def test_addresses_are_invented(self):
        folders = [PLUGIN, PLUGINS / "evals" / "judge", PLUGINS / "evals" / "cases" / "mail"]
        files = [path for folder in folders for path in folder.rglob("*")
                 if path.is_file() and path.suffix != ".pyc"]
        self.assertGreater(len(files), 40)
        self.assertEqual({str(path): addresses(path.read_text(encoding="utf-8", errors="replace")) for path in files
                          if addresses(path.read_text(encoding="utf-8", errors="replace"))}, {})


class ReadmeTest(MailTest):
    def test_its_example_has_no_error(self):
        example = next(block for block in blocks() if block.startswith("## "))
        rules, errors = parse(example)
        self.assertEqual((len(rules), errors), (5, []))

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
    return re.findall(r"^```\n(.*?)^```$", README, re.S | re.M)
