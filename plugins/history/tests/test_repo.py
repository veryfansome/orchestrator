"""What has to hold for the texts of the plugin: the commands in them exist."""
import re
import shlex
import subprocess

from home import PLUGIN, HistoryTest
import repo


def in_blocks(text):
    """The lines in the code blocks of a text that run `versions`, without their comments."""
    return [line.partition("  #")[0] for block in re.findall(r"^```\n(.*?)^```$", text, re.S | re.M)
            for line in block.splitlines() if line.startswith("versions ")]


def in_words(text):
    return re.findall(r"`(versions [^`]+)`", text)


class CommandsTest(HistoryTest):
    def setUp(self):
        super().setUp()
        self.fill()
        self.saved()

    def test_those_in_the_readme_and_the_skill(self):
        readme = (PLUGIN / "README.md").read_text(encoding="utf-8")
        skill = (PLUGIN / "skills" / "restore" / "SKILL.md").read_text(encoding="utf-8")
        self.assertGreater(min(len(in_blocks(readme)), len(in_words(skill))), 7)
        for command in in_blocks(readme) + in_words(skill):
            for name, value in {"3f2a91c": self.newest(), "<version>": self.newest(), "<file or folder>": "mail",
                                "<file>": "mail/rules.md", "<time>": "2027-01-09 14:05"}.items():
                command = command.replace(name, value)
            with self.subTest(command):
                self.assertNotIn("<", command)
                done = subprocess.run([str(PLUGIN / "bin" / "versions"), *shlex.split(command)[1:]], text=True,
                                      capture_output=True, cwd=self.home)
                self.assertNotEqual(done.returncode, 2, done.stderr)
                self.assertNotIn("Traceback", done.stderr)

    def test_those_in_the_text_beside_the_history_work_without_the_plugin(self):
        old = self.newest()
        self.write("mail/rules.md", "changed\n")
        self.write("mail/config.json", "changed\n")
        self.saved()
        commands = re.findall(r"^    (.*)$", (self.history / "README.txt").read_text(encoding="utf-8"), re.M)
        self.assertEqual(len(commands), 5)
        printed = [subprocess.run(["/bin/sh", "-c", command.replace("<id>", old)], capture_output=True, text=True,
                                  check=True, cwd=self.home).stdout for command in commands]
        self.assertIn(f"commit {repo.git('rev-parse', old).decode()}", printed[0])
        self.assertIn("mail/rules.md | ", printed[0])
        self.assertEqual((self.home / "rules.md").read_text(), "## Parcels\n- Do: filter\n")
        everything = self.home / "orchestrator-before"
        self.assertEqual((everything / "mail" / "config.json").read_text(), '{"accounts": []}\n')
        self.assertEqual((everything / "memory-extended" / "one.md").read_text(), "One\n")
        self.assertEqual((everything / "mail" / "config.json").stat().st_mode & 0o077, 0)
