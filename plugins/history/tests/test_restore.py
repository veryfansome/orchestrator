"""Looking at earlier versions and putting them back."""
import fcntl
import os
import re
import shlex
import shutil
import subprocess
import sys
import time

from home import MAIL_LOG, PLUGIN, HistoryTest
import repo
from words import clock

LONG_AGO = "1970-01-01"


class RestoreTest(HistoryTest):
    def setUp(self):
        super().setUp()
        self.fill()

    def modes(self, path):
        return oct((self.store / path).stat().st_mode & 0o777)

    def test_the_incident(self):
        """Through the hooks: a file changes, a message comes, and a script deletes the file."""
        self.event("SessionStart")
        self.write("mail/config.json", '{"accounts": ["changed by hand"]}\n')
        self.event("UserPromptSubmit")
        (self.store / "mail" / "config.json").unlink()
        self.assertIn("(mail/config.json)", self.said("PostToolBatch"))
        printed = self.versions("restore", "mail/config.json")
        self.assertRegex(printed, r"^Put back mail/config\.json as it was on .* \([0-9a-f]{7,}\)\.\n"
                         r"It wasn't there before, so to take that back, delete it\.\n$")
        self.assertEqual(self.there()["mail/config.json"], b'{"accounts": ["changed by hand"]}\n')
        self.assertEqual(self.modes("mail/config.json"), "0o600")

    def test_everything_is_gone_and_comes_back(self):
        self.write("memory-extended/people/bytes.md", bytes(range(256)))
        self.event("SessionStart")
        before = self.there()
        before.pop("mail/state.json")
        shutil.rmtree(self.store)
        said = self.event("PostToolBatch")["hookSpecificOutput"]["additionalContext"]
        command = shlex.split(re.search(r"versions (restore --deleted-since .*)", said)[1])
        listed = self.versions(*command)
        self.assertRegex(listed, r"^Deleted since .* and missing \(9\), with the version that --yes puts back:\n")
        for path in before:
            self.assertIn(f"  {path}  ", listed)
        self.assertIn("What was done with mail after", listed)
        self.assertFalse(self.store.exists())
        self.assertIn("Put back (9):\n", self.versions(*command, "--yes"))
        self.assertEqual(self.there(), before)
        self.assertEqual({self.modes(path) for path in before}, {"0o600"})
        folders = (".", "mail", "memory-extended", "memory-extended/people")
        self.assertEqual({self.modes(path) for path in folders}, {"0o700"})
        self.assertEqual(repo.newest().message, "Put back")
        self.assertIn("Nothing that was deleted since", self.versions(*command))

    def test_one_file_and_back_again(self):
        self.saved()
        old = self.newest()
        for path in ("mail/rules.md", "memory-extended/one.md", "memory-extended/todos/ladder.md"):
            self.write(path, "changed")
        before = self.there()
        printed = self.versions("restore", "memory-extended/one.md", old)
        self.assertEqual(self.there(), {**before, "memory-extended/one.md": b"One\n"})
        self.assertIn(f"Put back memory-extended/one.md as it was on {clock(repo.version(old).time)} ({old}).", printed)
        command = re.search(r"^To take that back: versions (restore .*)$", printed, re.M)[1]
        self.versions(*shlex.split(command))
        self.assertEqual(self.there(), before)

    def test_a_name_with_spaces_can_be_taken_back(self):
        self.write("memory-extended/a 'note'.md", "one")
        self.saved()
        self.write("memory-extended/a 'note'.md", "two")
        printed = self.versions("restore", "memory-extended/a 'note'.md", self.newest())
        self.versions(*shlex.split(re.search(r"^To take that back: versions (restore .*)$", printed, re.M)[1]))
        self.assertEqual(self.there()["memory-extended/a 'note'.md"], b"two")

    def test_what_could_not_be_saved_is_not_replaced(self):
        self.saved()
        old = self.newest()
        self.write("mail/rules.md", "precious")
        self.git_that("exit 1", "fast-import")
        said = self.versions("restore", "mail/rules.md", old, exit=1)
        self.assertEqual(said, "versions: mail/rules.md as it is now couldn't be saved (git fast-import ended with 1), "
                         "so it wasn't replaced.\n")
        self.assertEqual(self.there()["mail/rules.md"], b"precious")
        (self.front / "git").unlink()
        (self.store / "mail" / "rules.md").chmod(0)
        self.assertIn("couldn't be saved (Permission denied)", self.versions("restore", "mail/rules.md", old, exit=1))

    def test_another_file_that_cannot_be_saved_does_not_stand_in_the_way(self):
        self.saved()
        old = self.newest()
        self.write("memory-extended/one.md", "changed")
        self.saved()
        folder = self.store / "memory-extended" / "todos"
        folder.chmod(0)
        self.addCleanup(folder.chmod, 0o700)
        said = self.versions("restore", "memory-extended/one.md", old)
        self.assertIn("Put back memory-extended/one.md", said)
        self.assertIn("What was put back couldn't be saved (memory-extended/todos can't be listed (Permission denied))",
                      said)
        self.assertEqual((self.store / "memory-extended" / "one.md").read_bytes(), b"One\n")

    def test_it_waits_for_the_lock_of_the_folder(self):
        self.saved()
        old = self.newest()
        self.write("mail/lock", "")
        self.write("mail/rules.md", "changed")
        self.write("memory-extended/one.md", "changed")
        before = self.there()
        with open(self.store / "mail" / "lock", "rb") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            begun = time.monotonic()
            self.assertEqual(self.versions("restore", "mail/rules.md", old, exit=1, HISTORY_LOCK_SECONDS="0.5"),
                             "versions: something else is at work in mail/; try again in a few minutes\n")
            self.assertGreater(time.monotonic() - begun, 0.5)
            self.assertEqual(self.there(), before)
            self.versions("restore", "memory-extended/one.md", old, HISTORY_LOCK_SECONDS="0")  # that's another folder
            (self.store / "mail" / "rules.md").unlink()
            self.versions("restore", "--deleted-since", LONG_AGO, "--yes", exit=1, HISTORY_LOCK_SECONDS="0")
            self.assertNotIn("mail/rules.md", self.there())
            command = subprocess.Popen([sys.executable, str(PLUGIN / "bin" / "versions"), "restore", "mail/log.jsonl",
                                        old], stdout=subprocess.PIPE)
            time.sleep(0.5)
            self.write("mail/log.jsonl", MAIL_LOG + "one more line\n")  # as the job does while it has the lock
        command.communicate(timeout=30)
        self.assertEqual(self.there()["mail/log.jsonl"], MAIL_LOG.encode())
        replaced = repo.saves("-1", path="mail/log.jsonl")[0].before
        self.assertIn(b"one more line", repo.content(replaced, "mail/log.jsonl"))

    def test_the_search_of_memory_extended_finds_what_came_back(self):
        people = [sys.executable, str(PLUGIN.parent / "memory-extended" / "bin" / "people")]

        def find(word):
            return subprocess.run([*people, "find", word], capture_output=True, text=True, check=True,
                                  cwd=self.home).stdout
        self.write("memory-extended/people/dana-whitlock.md", "# Dana Whitlock\n\n## Notes\n- Calls before nine\n")
        self.assertIn("dana-whitlock", find("nine"))
        self.saved()
        old = self.newest()
        self.write("memory-extended/people/dana-whitlock.md", "# Dana Whitlock\n\n## Notes\n- Likes a call\n")
        self.assertNotIn("dana-whitlock", find("nine"))
        self.versions("restore", "memory-extended/people/dana-whitlock.md", old)
        self.assertIn("dana-whitlock", find("nine"))

    def test_a_link_stays_one(self):
        elsewhere = self.home / "dotfiles" / "note.md"
        elsewhere.parent.mkdir()
        elsewhere.write_text("one")
        link = self.store / "memory-extended" / "note.md"
        link.symlink_to(elsewhere)
        self.saved()
        old = self.newest()
        elsewhere.write_text("two")
        self.versions("restore", "memory-extended/note.md", old)
        self.assertTrue(link.is_symlink())
        self.assertEqual(elsewhere.read_text(), "one")

    def test_a_file_that_is_there_needs_a_version(self):
        self.saved()
        old = self.newest()
        self.write("mail/rules.md", "changed")
        said = self.versions("restore", "mail/rules.md", exit=1)
        self.assertIn("mail/rules.md is there, so name the version to put back.\n", said)
        self.assertIn(f"  {old}  mail/rules.md  +2\n", said)
        self.assertEqual(self.there()["mail/rules.md"], b"changed")
        self.assertIn("No version of mail/state.json is kept.", self.versions("restore", "mail/state.json", exit=1))

    def test_a_file_that_is_gone_takes_the_last_version(self):
        self.saved()
        self.write("mail/rules.md", "the last one")
        self.saved()
        (self.store / "mail" / "rules.md").unlink()
        self.saved()
        self.write("memory-extended/one.md", "something else happened since")
        self.versions("restore", "mail/rules.md")
        self.assertEqual(self.there()["mail/rules.md"], b"the last one")

    def test_a_file_whose_deletion_could_not_be_saved(self):
        self.saved()
        (self.store / "mail" / "rules.md").unlink()
        self.saved()
        self.write("mail/rules.md", "a newer one")
        self.saved()
        (self.store / "mail" / "rules.md").unlink()
        self.git_that("exit 1", "fast-import")
        self.assertIn(f"  mail/rules.md  {self.newest()}\n", self.versions("restore", "--deleted-since", "2090-01-01"))
        self.versions("restore", "mail/rules.md")
        self.assertEqual(self.there()["mail/rules.md"], b"a newer one")

    def test_what_was_made_anew_is_left_alone(self):
        self.saved(days_ago=3)
        old = self.newest()
        shutil.rmtree(self.store / "memory-extended")
        self.saved(days_ago=2)
        self.write("memory-extended/MEMORY.md", "- a starter\n")
        self.write("memory-extended/one.md", "One\n")  # as it was
        said = self.versions("restore", "--deleted-since", LONG_AGO, "--yes")
        self.assertIn("Put back (3):\n", said)
        self.assertTrue(said.endswith("\n\nDeleted too, and there again, so left alone. To have the earlier one back:\n"
                                      f"  versions restore memory-extended/MEMORY.md {old}\n"), said)
        self.assertEqual(self.there()["memory-extended/MEMORY.md"], b"- a starter\n")
        self.versions("restore", "memory-extended/MEMORY.md", old)
        self.assertEqual(self.there()["memory-extended/MEMORY.md"], b"- [One](one.md)\n")

    def test_one_that_cannot_be_written_does_not_stop_the_others(self):
        self.saved()
        shutil.rmtree(self.store / "memory-extended")
        (self.store / "mail" / "rules.md").unlink()
        self.write("memory-extended/people", "a file where the folder was")
        said = self.versions("restore", "--deleted-since", LONG_AGO, "--yes", exit=1)
        self.assertIn("Put back (4):\n", said)
        self.assertRegex(said, r"(?m)^memory-extended/people/dana-whitlock\.md can't be written \(.+\)$")
        self.assertNotIn("  memory-extended/people/", said)
        self.assertEqual(self.there()["memory-extended/todos/ladder.md"], b"# Return the ladder\n")

    def test_versions_and_files_that_are_not_there(self):
        self.saved()
        old = self.newest()
        self.write("later.md", "later")
        self.saved()
        blob = repo.tree()["later.md"]
        for version in ("--output=x", "main", "HEAD", "0123456", "zzzz", "abc", blob):
            with self.subTest(version):
                self.assertIn(f"There is no save called {version}. \"versions list\" shows them.",
                              self.versions("restore", "--", "mail/rules.md", version, exit=1))
        for command in (("restore", "later.md", old), ("diff", "later.md", old)):
            self.assertIn(f'later.md isn\'t in {old}. "versions list later.md" shows its versions.',
                          self.versions(*command, exit=1))
        for command in (("restore", "mail"), ("restore", "mail", old), ("restore", "~/.orchestrator"),
                        ("diff", "mail", old)):
            self.assertIn("is a folder, and this takes one file", self.versions(*command, exit=1))
        self.assertIn("No version of nothing.md is kept.", self.versions("restore", "nothing.md", exit=1))
        self.assertIn("isn't in ~/.orchestrator/", self.versions("restore", "/etc/hosts", old, exit=1))
        self.assertIn("mail/rules.md is already as it was then.", self.versions("restore", "mail/rules.md", old))

    def test_wrong_usage(self):
        self.saved()
        for args in (("restore",), ("restore", "x", "--deleted-since", LONG_AGO), ("restore", "x", "--yes"),
                     ("restore", "--deleted-since", "yesterday"), ("diff", "x"), ("nothing",)):
            with self.subTest(args):
                self.versions(*args, exit=2)

    def test_what_it_says_about_the_mail_log(self):
        self.saved()
        old = self.newest()
        self.write("mail/log.jsonl", MAIL_LOG + "more\n")
        self.write("mail/rules.md", "changed")
        warning = f"What was done with mail after {clock(repo.version(old).time)} isn't in this version."
        for command in ("diff", "restore"):
            self.assertNotIn("What was done with mail", self.versions(command, "mail/rules.md", old))
            self.assertIn(warning, self.versions(command, "mail/log.jsonl", old))
        self.assertEqual(self.there()["mail/log.jsonl"], MAIL_LOG.encode())


class LookTest(HistoryTest):
    def setUp(self):
        super().setUp()
        self.fill()

    def test_list(self):
        self.saved(days_ago=400)
        self.write("memory-extended/bytes.md", bytes(range(256)))
        self.write("memory-extended/one.md", "One\ntwo\nthree\n")
        self.write("mail/rules.md", "## Parcels\n- Do: keep\n")
        self.saved(days_ago=2)
        (self.store / "memory-extended" / "bytes.md").unlink()
        self.saved()
        ids = [(clock(save.time), save.id) for save in repo.saves()]
        wide = max(len(when) for when, _ in ids)
        rows = self.versions("list").splitlines()
        self.assertEqual(rows[:4], [
            f"{ids[0][0]:{wide}}  {ids[0][1]}  memory-extended/bytes.md                   deleted",
            f"{ids[1][0]:{wide}}  {ids[1][1]}  mail/rules.md                              +1 -1",
            f"{'':{wide}}  {'':7}  memory-extended/bytes.md                   changed",
            f"{'':{wide}}  {'':7}  memory-extended/one.md                     +2"])
        self.assertEqual(len(rows), 12)
        self.assertRegex(rows[4], r"^[A-Z][a-z]{2} \d+ \d{4}, \d\d:\d\d  ")
        self.versions("restore", "memory-extended/bytes.md")
        self.assertRegex(self.versions("list").splitlines()[0], r"memory-extended/bytes\.md +changed  put back$")
        self.assertEqual(self.versions("list", "memory-extended/one.md").splitlines(), [
            f"{ids[1][0]:{wide}}  {ids[1][1]}  memory-extended/one.md  +2",
            f"{ids[2][0]:{wide}}  {ids[2][1]}  memory-extended/one.md  +1"])
        self.assertEqual(len(self.versions("list", "~/.orchestrator/mail/").splitlines()), 4)
        self.assertIn("No version of mail/state.json is kept.", self.versions("list", "mail/state.json", exit=1))

    def test_a_history_that_began_with_nothing_it_could_read(self):
        shutil.rmtree(self.store)
        self.write("one.md", "one").chmod(0)
        self.assertIn("History: 1 file can't be saved (1 in ~/.orchestrator/ itself).", self.said())
        self.assertRegex(self.versions("list"), r"  no files\n$")
        self.assertIn("didn't change anything.", self.versions("show", self.newest(), exit=1))
        (self.store / "one.md").chmod(0o600)
        self.assertRegex(self.versions("list"), r"  one\.md    \+1\n.*  no files\n$")

    def test_a_long_list_is_cut(self):
        for number in range(12):
            self.write(f"notes/{number}.md", "x")
        self.saved()
        lines = self.versions("list").splitlines()
        self.assertEqual((len(lines), lines[-1].strip()), (11, "and 10 more"))
        for number in range(21):
            self.write("notes/0.md", f"{number}\n")
            self.saved()
        self.assertEqual(len(self.versions("list", "notes/0.md").splitlines()), 20)
        self.assertEqual(len(self.versions("list", "notes/0.md", "--all").splitlines()), 22)
        self.assertEqual(len(self.versions("list", "--all").splitlines()), 32)

    def test_diff(self):
        self.saved()
        old = self.newest()
        self.write("mail/rules.md", "## Parcels\n- Do: keep\n")
        self.assertIn("-- Do: keep\n+- Do: filter\n", self.versions("diff", "mail/rules.md", old))
        self.assertEqual(self.versions("diff", "mail/config.json", old), "No difference.\n")
        (self.store / "mail" / "rules.md").unlink()
        self.assertIn("+- Do: filter\n", self.versions("diff", "mail/rules.md", old))

    def test_show(self):
        self.saved()
        first = self.newest()
        self.write("mail/rules.md", "## Parcels\n- Do: keep\n")
        self.write("memory-extended/one.md", "Two\n")
        self.saved()
        both = self.versions("show", self.newest())
        self.assertRegex(both, r"^.*  mail/rules\.md           \+1 -1\n"
                         r".*  memory-extended/one\.md  \+1 -1\n\ndiff --git ")
        self.assertIn("+- Do: keep", both)
        self.assertIn("+Two", both)
        one = self.versions("show", self.newest(), "memory-extended/one.md")
        self.assertIn("+Two", one)
        self.assertNotIn("rules.md", one)
        self.assertEqual(len(self.versions("show", first).splitlines()), 8)
        self.assertIn("+- Do: filter", self.versions("show", first, "mail/rules.md"))
        self.assertIn("didn't change memory-extended/todos.",
                      self.versions("show", self.newest(), "memory-extended/todos", exit=1))

    def test_status(self):
        self.write("memory-extended/people/dana-whitlock.md", "x").chmod(0)
        self.write("mail/app/bin/inbox", "x")
        self.saved(days_ago=3)
        first = repo.newest()
        self.write("mail/rules.md", "changed")
        said = self.versions("status")
        self.assertRegex(said, rf"^Earlier versions are kept since {clock(first.time)}, in "
                         r"~/\.local/share/orchestrator-history/ \(0\.\d MB\)\.\nThe last save is "
                         r"[0-9a-f]+, .*\. It has 7 files\.\n\n"
                         r"Not kept:\n  mail/app/\n  mail/state\.json\n\n"
                         r"Can't be saved:\n  memory-extended/people/dana-whitlock\.md \(Permission denied\)\n$")

    def test_looking_goes_on_when_saving_fails(self):
        self.saved()
        old = self.newest()
        self.write("mail/rules.md", "changed")
        self.git_that("echo 'fatal: disk full' >&2; exit 128", "fast-import")
        for args in (("list",), ("status",), ("diff", "mail/rules.md", old), ("show", old),
                     ("restore", "--deleted-since", LONG_AGO)):
            with self.subTest(args):
                self.assertIn("This couldn't be saved first (fatal: disk full), so newer changes may be missing here.",
                              self.versions(*args))

    def test_save(self):
        self.saved()
        self.write("mail/rules.md", "changed")
        said = self.versions("save")
        self.assertEqual(said, f"The last save is {self.newest()}, {clock(repo.newest().time)}.\n")
        self.assertEqual(len(repo.saves()), 2)
        (self.store / "mail" / "rules.md").chmod(0)
        self.assertIn("mail/rules.md can't be saved (Permission denied).", self.versions("save", exit=1))
        self.git_that("echo 'fatal: disk full' >&2; exit 128", "fast-import")
        self.write("mail/config.json", "changed")
        self.assertEqual(self.versions("save", exit=1), "versions: fatal: disk full\n")

    def test_a_failing_git_is_not_an_unknown_version(self):
        self.saved()
        first = self.newest()
        self.assertIn("git can't be run (No such file or directory)",
                      self.versions("restore", "mail/rules.md", first, exit=1, PATH=str(self.front)))
        blob = repo.tree()["mail/log.jsonl"]
        damaged = self.history / "history.git" / "objects" / blob[:2] / blob[2:]
        damaged.chmod(0o600)
        damaged.write_bytes(b"")
        self.write("memory-extended/one.md", "changed")
        self.versions("restore", "memory-extended/one.md", first)
        self.assertEqual(self.there()["memory-extended/one.md"], b"One\n")
        self.assertIn("is empty", self.versions("show", first, exit=1))

    def test_save_says_that_packing_fails(self):
        self.saved()
        self.write("mail/rules.md", "changed")
        self.git_that("echo 'fatal: no room' >&2; exit 128", "gc")
        self.assertIn("The history can't be packed (fatal: no room), so it takes more and more room.\n",
                      self.versions("save", exit=1))

    def test_without_a_history_nothing_begins_one(self):
        for args in (("list",), ("status",), ("save",), ("diff", "x", "3f2a91c"), ("show", "3f2a91c"), ("restore", "x"),
                     ("restore", "--deleted-since", LONG_AGO)):
            with self.subTest(args):
                self.assertEqual(self.versions(*args, exit=1), "versions: There is no history yet. It begins with the "
                                 "next message in a session that has this plugin, unless a line from History says why "
                                 "it can't.\n")
        self.assertFalse(self.history.exists())
