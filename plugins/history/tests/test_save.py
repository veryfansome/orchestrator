"""That a save has what is there, whatever is in the way."""
import fcntl
import os
import subprocess
import sys
import time
from unittest import mock

from home import PLUGIN, HistoryTest
import files
import repo

SECRET = "The clinic moved the appointment"


class SaveTest(HistoryTest):
    def in_history(self, version="main"):
        """What a save has: path to bytes."""
        return {path: repo.content(version, path) for path in repo.tree(version)}

    def git(self, *args):
        """git on the history, without the code of the plugin."""
        return subprocess.run(["git", "--git-dir", str(self.history / "history.git"), *args], capture_output=True,
                              check=True).stdout

    def test_every_byte_and_every_name(self):
        contents = {
            "empty.md": b"", "bytes.md": bytes(range(256)), "no line break at the end.md": b"a",
            "windows.md": b"a\r\nb\r\n", "名字/笔记.md": "你好\n".encode(),
            'quotes "and" \\back\\slashes.md': b"1", "line\nbreak.md": b"2",
            "tab\tand \x01.md": b"3", "\x01first.md": b"4", ":colon.md": b"5", "-dash.md": b"6", "*.md": b"7",
            "jose\u0301.md": b"decomposed"}
        for path, content in contents.items():
            self.write(path, content)
        self.saved()
        self.assertEqual(self.in_history(), contents)
        first, = repo.saves("--numstat")
        self.assertEqual({path: change.lines for path, change in first.changes.items()}, {
            **{path: (1, 0) for path in contents}, "empty.md": (0, 0), "windows.md": (2, 0), "bytes.md": None})
        for path in contents:
            self.assertEqual([list(save.changes) for save in repo.saves(path=path)], [[path]])
            self.write(path, b"changed\n")
        self.saved()
        self.assertEqual(set(self.in_history().values()), {b"changed\n"})
        for path in contents:
            (self.store / path).unlink()
        self.saved()
        self.assertEqual(self.in_history(), {})
        self.write("again.md", "again")
        self.saved()
        self.assertEqual(self.in_history(), {"again.md": b"again"})
        self.assertEqual(len(repo.saves()), 4)

    def test_a_name_that_changes_in_case_only(self):
        for name in ("a.md", "b.md"):
            self.write(f"People/{name}", name)
        self.saved()
        os.rename(self.store / "People", self.store / "people")
        os.rename(self.store / "people" / "a.md", self.store / "people" / "A.md")
        self.saved()
        self.assertEqual(sorted(self.in_history()), ["people/A.md", "people/b.md"])

    def test_settings_of_the_user_do_not_count(self):
        fail = self.home / "hooks" / "reference-transaction"
        fail.parent.mkdir()
        fail.write_text("#!/bin/sh\nexit 1\n")
        fail.chmod(0o755)
        (self.home / "ignore").write_text("*.md\n")
        (self.home / "attributes").write_text("* text eol=crlf ident\n")
        settings = (f"[core]\n\thooksPath = {fail.parent}\n\texcludesFile = {self.home}/ignore\n"
                    f"\tattributesFile = {self.home}/attributes\n\tautocrlf = true\n[commit]\n\tgpgSign = true\n"
                    "[gpg]\n\tprogram = false\n[init]\n\tdefaultBranch = other\n[log]\n\tshowSignature = true\n"
                    "[diff]\n\tnoprefix = true\n\texternal = false\n")
        (self.home / ".gitconfig").write_text(settings)
        (self.home / ".config" / "git").mkdir(parents=True)
        (self.home / ".config" / "git" / "ignore").write_text("*.md\n")
        self.write(".gitignore", "*\n")
        self.write(".gitattributes", "* text eol=crlf\n")
        self.write("memory-extended/one.md", "$Id$\n")
        elsewhere = {"GIT_DIR": str(self.home / "other.git"), "GIT_INDEX_FILE": str(self.home / "index"),
                     "GIT_WORK_TREE": str(self.home), "GIT_CONFIG_GLOBAL": str(self.home / ".gitconfig")}
        self.assertIn("1 file in", self.said(**elsewhere))
        self.write("memory-extended/one.md", "$Id$\ntwo\n")
        self.assertEqual(self.said(**elsewhere), "")
        self.assertIn("+1", self.versions("list", "memory-extended/one.md", **elsewhere))
        self.assertIn("--- a/memory-extended/one.md", self.versions(
            "diff", "memory-extended/one.md", repo.saves()[1].id, **elsewhere))
        self.assertEqual(self.in_history(), {"memory-extended/one.md": b"$Id$\ntwo\n"})
        self.assertFalse((self.home / "other.git").exists())

    def test_text_of_mail_is_in_no_object(self):
        self.fill()
        names = ("mail.json", "mail.json.tmp", "mail-old.json", "answers.jsonl")
        for path in ("mail/saved.txt", *(f"{folder}/{name}" for folder in ("mail", "mail.bak") for name in names)):
            self.write(path, SECRET)
        elsewhere = self.home / "elsewhere"
        elsewhere.mkdir()
        (elsewhere / "mail.json").write_text(SECRET)
        (self.store / "link").symlink_to(elsewhere)
        self.write("mail.bak/rules.md", "rules")
        self.saved()
        self.write("mail/mail.json", f"{SECRET} again")
        self.write("mail/rules.md", "other rules")
        self.saved()
        objects = self.git("cat-file", "--batch-all-objects", "--batch")
        self.assertIn(b"other rules", objects)
        self.assertNotIn(SECRET.encode(), objects)
        self.assertIn("mail.bak/rules.md", self.in_history())

    def test_a_file_that_cannot_be_read_stays_and_the_others_are_saved(self):
        self.fill()
        self.write("elsewhere/a.md", "a")
        self.saved()
        self.write("memory-extended/one.md", "changed").chmod(0)
        self.write("mail/rules.md", "changed")
        done = self.saved()
        self.assertEqual(done.found.unread, {"memory-extended/one.md": "Permission denied"})
        self.assertEqual(self.in_history()["memory-extended/one.md"], b"One\n")
        self.assertEqual(self.in_history()["mail/rules.md"], b"changed")

    def test_a_linked_folder_that_cannot_be_reached_stays(self):
        self.fill()
        disk = self.home / "disk"
        (disk / "orgs").mkdir(parents=True)
        (disk / "orgs" / "gym.md").write_text("# The gym\n")
        (self.store / "memory-extended" / "orgs").symlink_to(disk / "orgs")
        self.saved()
        disk.chmod(0)
        self.addCleanup(disk.chmod, 0o700)
        self.assertEqual(self.saved().found.unread, {"memory-extended/orgs": "Permission denied"})
        self.assertEqual(self.in_history()["memory-extended/orgs/gym.md"], b"# The gym\n")

    def test_a_folder_that_cannot_be_listed_ends_the_save(self):
        self.fill()
        self.saved()
        before = self.in_history()
        self.write("mail/rules.md", "changed")
        folder = self.store / "memory-extended" / "people"
        folder.chmod(0)
        self.addCleanup(folder.chmod, 0o700)
        with self.assertRaisesRegex(files.Trouble, r"^memory-extended/people can't be listed \(Permission denied\)$"):
            self.saved()
        self.assertEqual(self.in_history(), before)

    def test_a_save_waits_for_another_and_has_what_changed_meanwhile(self):
        self.fill()
        self.saved()
        with open(self.history / "lock", "rb") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            command = subprocess.Popen([sys.executable, str(PLUGIN / "bin" / "versions"), "save"],
                                       stdout=subprocess.PIPE)
            time.sleep(0.6)
            self.assertIsNone(command.poll())
            self.write("mail/rules.md", "written while it waited")
        command.communicate(timeout=30)
        self.assertEqual(command.returncode, 0)
        self.assertEqual(self.in_history()["mail/rules.md"], b"written while it waited")

    def test_a_save_gives_up_when_another_does_not_end(self):
        self.fill()
        self.saved()
        with open(self.history / "lock", "rb") as lock, mock.patch("repo.WAIT", 0.2), files.limited():
            fcntl.flock(lock, fcntl.LOCK_EX)
            with self.assertRaisesRegex(files.Trouble, "another save has been at work"):
                self.saved()

    def test_many_saves_at_once(self):
        self.fill()
        self.saved()
        commands = []
        for number in range(6):
            self.write(f"notes/{number}.md", str(number))
            commands.append(subprocess.Popen([sys.executable, str(PLUGIN / "bin" / "versions"), "save"],
                                             stdout=subprocess.DEVNULL))
        self.assertEqual([command.wait(30) for command in commands], [0] * 6)
        self.assertEqual({f"notes/{number}.md" for number in range(6)} - self.in_history().keys(), set())

    def test_a_first_save_that_fails_leaves_no_history(self):
        self.fill()
        self.git_that("exit 1", "fast-import")
        with self.assertRaisesRegex(files.Trouble, "^git fast-import ended with 1$"):
            self.saved()
        self.assertFalse((self.history / "history.git").exists())
        (self.front / "git").unlink()
        self.saved()
        self.assertEqual(self.in_history()["mail/rules.md"], b"## Parcels\n- Do: filter\n")
        self.assertEqual(sorted(os.listdir(self.history)), ["README.txt", "history.git", "lock"])

    def test_a_file_becomes_a_folder_and_a_file_again(self):
        self.write("a", "file")
        self.saved()
        (self.store / "a").unlink()
        self.write("a/b", "below")
        self.saved()
        self.assertEqual(self.in_history(), {"a/b": b"below"})
        (self.store / "a" / "b").unlink()
        (self.store / "a").rmdir()
        self.write("a", "file")
        self.saved()
        self.assertEqual(self.in_history(), {"a": b"file"})

    def test_nothing_changed_and_nothing_is_saved(self):
        self.fill()
        self.saved()
        os.utime(self.store / "mail" / "rules.md")
        self.write("mail/state.json", "changed")
        self.saved()
        self.assertEqual(len(repo.saves()), 1)

    def test_a_save_counts_when_the_history_has_it(self):
        self.fill()
        self.saved()
        self.write("mail/rules.md", "changed")
        self.git_that("exit 0", "fast-import")
        with self.assertRaisesRegex(files.Trouble, "git doesn't have what was handed to it"):
            self.saved()

    def test_it_packs(self):
        """git counts the contents whose id begins with 17, and packs when there are more than one."""
        found = [number for number in range(3000) if files.blob(b"%d" % number).startswith("17")][:2]
        for number in found:
            self.write(f"{number}.md", str(number))
        self.saved()
        self.assertEqual(len(list((self.history / "history.git" / "objects" / "pack").glob("*.pack"))), 1)
        self.assertEqual(sorted(self.in_history()), sorted(f"{number}.md" for number in found))

    def test_a_save_that_cannot_be_packed_counts(self):
        self.fill()
        self.git_that("echo 'fatal: no room' >&2; exit 128", "gc")
        self.assertEqual(self.saved().unpacked, "fatal: no room")
        self.assertIn("mail/rules.md", self.in_history())
        self.write("mail/rules.md", "changed")
        self.assertIn("History: it can't be packed (fatal: no room), so it takes more and more room.", self.said())
        self.assertEqual(self.in_history()["mail/rules.md"], b"changed")

    def test_only_the_user_can_read_it(self):
        self.fill()
        self.event()
        for path in [self.history, *self.history.rglob("*"), self.data / "told.json"]:
            self.assertEqual(path.stat().st_mode & 0o077, 0, path)

    def test_a_disk_that_cannot_be_written_to_is_said_in_words(self):
        self.fill()
        self.history.parent.mkdir(parents=True)
        self.history.parent.chmod(0o500)
        self.addCleanup(self.history.parent.chmod, 0o700)
        with self.assertRaisesRegex(files.Trouble, r"can't be used \(Permission denied\)$"):
            self.saved()
