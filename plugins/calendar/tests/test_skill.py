"""The command in the skill, which puts calendars.md in front of Claude, and what the skill may do without asking."""
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

SKILL = (Path(__file__).parents[1] / "skills" / "manage" / "SKILL.md").read_text(encoding="utf-8")


def command():
    """The one that Claude Code runs when it loads the skill."""
    (found,) = re.findall(r"^!`(.*)`$", SKILL, re.M)
    return found


class CommandTest(unittest.TestCase):
    """It has to end with 0 each time. When it doesn't, Claude Code drops the whole skill."""

    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = Path(home.name)

    def run_it(self):
        done = subprocess.run(["bash", "-c", command()], env={**os.environ, "HOME": str(self.home)},
                              encoding="utf-8", capture_output=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout

    def test_without_a_file_it_says_so(self):
        self.assertEqual(self.run_it(), "There is no calendars.md yet.\n")  # the first setup, without ~/.orchestrator/
        (self.home / ".orchestrator" / "calendar").mkdir(parents=True)
        self.assertEqual(self.run_it(), "There is no calendars.md yet.\n")

    def test_it_prints_the_file_to_the_letter(self):
        text = "# Calendars\n\n## Mine\n\nGoogle, `primary` in the connector. Für alles."
        file = self.home / ".orchestrator" / "calendar" / "calendars.md"
        file.parent.mkdir(parents=True)
        file.write_text(text, encoding="utf-8")
        self.assertEqual(self.run_it(), text)


class PermissionsTest(unittest.TestCase):
    def test_what_is_allowed_is_what_the_text_does(self):
        """Without the rule for reading, Claude Code drops the skill outside auto mode."""
        (allowed,) = re.findall(r"^allowed-tools: (.*)$", SKILL, re.M)
        file = command().split()[1]
        (mkdir,) = re.findall(r"`(mkdir [^`]*)`", SKILL)
        self.assertEqual(allowed, f"Read({file}) Edit({os.path.dirname(file)}/**) Bash({mkdir})")
