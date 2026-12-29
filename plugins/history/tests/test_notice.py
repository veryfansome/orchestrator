"""What the hook says, and when it's silent."""
import json
import os
import shutil
import time
from unittest import mock

from home import HOOKS, MAIL_LOG, HistoryTest
import files
import notice
import repo


class NoticeTest(HistoryTest):
    def some(self, number, folder="notes"):
        for name in range(number):
            self.write(f"{folder}/{name}.md", f"{name}\n")

    def delete(self, *paths):
        for path in paths:
            (self.store / path).unlink()

    def later(self, days):
        """Have told.json count as written so many days ago."""
        path = self.data / "told.json"
        known = json.loads(path.read_text())
        known["told"] = {session: {kind: moment - days * 86400 for kind, moment in kinds.items()}
                         for session, kinds in known["told"].items()}
        path.write_text(json.dumps(known))

    def old_history(self, days=30):
        """A history that began so long ago, which a session knows."""
        self.fill()
        self.saved(days_ago=days)
        self.assertEqual(self.said(), "")

    def test_it_says_once_that_it_began(self):
        self.fill()
        self.assertEqual(self.event("SessionStart"), {
            "systemMessage": "History: earlier versions of 8 files in ~/.orchestrator/ are kept from now on, in "
                             "~/.local/share/orchestrator-history/."})
        self.assertEqual(self.event(), {})
        self.assertIn("8 files", self.said(session="b"))
        self.write("mail/rules.md", "changed")
        self.assertEqual(self.event("PostToolBatch"), {})

    def test_it_began_days_ago(self):
        self.fill()
        self.saved(days_ago=2)
        self.assertEqual(self.event(), {})
        known = json.loads((self.data / "told.json").read_text())
        self.assertAlmostEqual(known["began"], time.time() - 2 * 86400, delta=60)

    def test_without_files_it_leaves_nothing_behind(self):
        for name in HOOKS:
            self.assertEqual(self.event(name), {})
        self.write("mail/state.json", "{}")
        self.assertEqual(self.event(), {})
        self.assertFalse(self.history.exists())

    def test_failures_that_are_real(self):
        self.old_history()
        objects = self.history / "history.git" / "objects"
        lock = self.history / "history.git" / "refs" / "heads" / "main.lock"

        def closed(mode):
            for folder in [objects, *(path for path in objects.rglob("*") if path.is_dir())]:
                folder.chmod(mode)
        self.write("mail/rules.md", "changed")
        self.addCleanup(closed, 0o700)
        for session, begin, end, why in (
                ("no git", lambda: None, lambda: None, "git can't be run (No such file or directory)"),
                ("closed", lambda: closed(0o500), lambda: closed(0o700), "(fatal: "),
                ("lock", lock.touch, lock.unlink, "main.lock': File exists")):
            with self.subTest(session):
                begin()
                path = {"PATH": str(self.front)} if session == "no git" else {}
                said = self.event(session=session, **path)
                self.assertRegex(said["systemMessage"], r"^History: changes in ~/\.orchestrator/ aren't being saved "
                                 r"\(.*\)\. Ask Claude to fix it\.$")
                self.assertIn(why, said["systemMessage"])
                self.assertEqual(said["hookSpecificOutput"], {
                    "hookEventName": "UserPromptSubmit",
                    "additionalContext": f"{said['systemMessage']}\n{notice.FOR_CLAUDE}"})
                self.assertEqual(self.event("PostToolBatch", session, **path), {})
                end()
        self.assertEqual(self.said(session="closed"), "")
        self.assertEqual(repo.content("main", "mail/rules.md"), b"changed")

    def test_a_failure_is_said_once_a_day_whatever_its_reason(self):
        self.old_history()
        self.write("mail/rules.md", "changed")
        self.git_that("echo 'fatal: one' >&2; exit 1", "fast-import")
        self.assertIn("(fatal: one)", self.said())
        self.git_that("echo 'error: two' >&2; exit 1", "fast-import")
        self.assertEqual(self.said(), "")
        self.later(days=0.9)
        self.assertEqual(self.said(), "")
        self.later(days=0.2)
        self.assertIn("(error: two)", self.said())
        self.assertIn("(error: two)", self.said(session="b"))

    def test_what_a_failing_git_leaves_is_removed(self):
        """A report, and what it had written until then, as when the disk is full."""
        self.old_history()
        self.write("mail/rules.md", "changed")
        report = self.history / "history.git" / "fast_import_crash_21752"
        half = self.history / "history.git" / "objects" / "pack" / "tmp_pack_a1b2c3"
        self.git_that(f"echo x > {report}; echo x > {half}; echo 'fatal: disk full' >&2; exit 128", "fast-import")
        self.assertIn("(fatal: disk full)", self.said())
        self.assertEqual((report.exists(), half.exists()), (False, False))

    def test_a_fault_of_the_plugin_is_said_too(self):
        self.old_history()
        self.git_that("echo nonsense; exit 0", "ls-tree")
        self.assertIn("aren't being saved (IndexError, a fault in the plugin)", self.said())

    def test_a_subagent_saves_and_hears_nothing(self):
        self.old_history()
        self.delete("mail/config.json")
        self.assertEqual(self.event("PostToolBatch", fields={"agent_id": "x"}), {})
        self.assertNotIn("mail/config.json", repo.tree())
        self.assertIn("mail/config.json", self.said("PostToolBatch"))

    def test_the_history_is_gone(self):
        self.old_history(days=40)
        shutil.rmtree(self.history)
        began = notice.day(time.time() - 40 * 86400)
        said = self.event("PostToolBatch")
        self.assertEqual(said["systemMessage"], f"History: the earlier versions kept since {began} are gone. A new "
                         "history began with 8 files. If you didn't delete it, ask Claude what is left.")
        self.assertIn(notice.FOR_CLAUDE, said["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(self.said(), "")
        self.assertIn("are gone", self.said(session="b"))
        self.later(days=2)
        self.assertEqual(self.said(), "")

    def test_a_second_history_is_gone(self):
        self.old_history()
        shutil.rmtree(self.history)
        self.assertIn("are gone. A new history began with 8 files.", self.said())
        path = self.data / "told.json"
        known = json.loads(path.read_text())
        path.write_text(json.dumps({**known, "began": known["began"] - 2 * 86400}))
        shutil.rmtree(self.history)
        self.assertIn("are gone. A new history began with 8 files.", self.said())
        self.assertEqual(self.said(), "")

    def test_the_history_that_was_gone_is_no_news_after_a_week(self):
        self.old_history(days=40)
        shutil.rmtree(self.history)
        self.saved(days_ago=8)
        self.assertEqual(self.said(), "")

    def test_the_history_and_the_files_are_gone(self):
        self.old_history(days=40)
        shutil.rmtree(self.history)
        shutil.rmtree(self.store)
        began = notice.day(time.time() - 40 * 86400)
        self.assertEqual(self.said(), f"History: the earlier versions kept since {began} are gone, and so are the "
                         "files in ~/.orchestrator/. If you didn't delete them, ask Claude what is left.")
        self.assertEqual(self.said(), "")
        self.assertIn("are gone", self.said(session="b"))
        self.assertFalse(self.history.exists())

    def test_everything_is_gone(self):
        self.old_history()
        self.some(33, "memory-extended/orgs")
        self.event()
        shutil.rmtree(self.store)
        said = self.event("PostToolBatch")
        lost = repo.saves("-1")[0].time
        self.assertEqual(said["systemMessage"], "History: 41 files are gone from ~/.orchestrator/ since "
                         f"{notice.clock(lost)} (38 in memory-extended/, 3 in mail/, mail/config.json, mail/log.jsonl, "
                         "mail/rules.md and "
                         "memory-extended/MEMORY.md among them). If that wasn't meant, ask Claude to put them back.")
        self.assertIn(time.strftime('versions restore --deleted-since "%Y-%m-%d %H:%M"', time.localtime(lost)),
                      said["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(self.said(), "")
        self.assertIn("41 files", self.said(session="b"))

    def test_how_many_have_to_be_lost(self):
        self.fill()
        self.some(9)
        self.saved(days_ago=30)
        self.delete(*(f"notes/{name}.md" for name in range(4)))
        self.assertEqual(self.said(), "")
        self.delete(*(f"notes/{name}.md" for name in range(4, 9)))
        self.assertIn("History: 5 files are gone from ~/.orchestrator/ since", self.said())
        self.write("notes/4.md", "there again")
        self.assertEqual(self.said(session="b"), "")

    def test_a_central_file_is_lost(self):
        self.old_history()
        for path in ("mail/rules.md", "mail/config.json", "mail/log.jsonl", "memory-extended/MEMORY.md"):
            with self.subTest(path):
                content = (self.store / path).read_bytes()
                self.delete(path)
                said = self.said(session=path)
                self.assertIn("History: 1 file is gone from ~/.orchestrator/ since", said)
                self.assertIn(f"({path}). If that wasn't meant, ask Claude to put it back.", said)
                self.write(path, content)
                self.assertEqual(self.said(session=f"{path} is back"), "")

    def test_a_loss_is_told_for_a_week(self):
        self.old_history()
        self.delete("mail/rules.md")
        self.saved(days_ago=6.9)
        self.assertIn("mail/rules.md", self.said())

        self.write("mail/rules.md", "rules")
        self.saved()
        shutil.rmtree(self.history)
        self.data.joinpath("told.json").unlink()
        self.saved(days_ago=30)
        self.delete("mail/rules.md")
        self.saved(days_ago=7.1)
        self.assertEqual(self.said(session="b"), "")

    def test_a_second_loss_in_the_same_session(self):
        self.old_history()
        self.delete("mail/rules.md")
        self.assertIn("1 file is gone", self.said())
        self.assertEqual(self.said(), "")
        self.delete("mail/config.json")
        self.assertIn("History: 2 files are gone", self.said())

    def test_what_is_left_out_by_now_is_not_lost(self):
        """As when a version of the plugin leaves out more than the one before."""
        self.fill()
        for name in range(5):
            self.write(f"notes/{name}.tmp", "then")
        with mock.patch("files.LEFT_OUT", ()):
            self.saved(days_ago=30)
        for name in range(5):
            self.write(f"notes/{name}.tmp", "now")
        self.assertEqual(self.said(), "")
        self.assertNotIn("notes/0.tmp", repo.tree())
        before = self.there()
        self.assertRegex(self.versions("restore", "--deleted-since", "2020-01-01 00:00", "--yes"),
                         r"^Nothing that was deleted since Jan 1 2020, 00:00 is missing\.\n$")
        self.assertEqual(self.there(), before)

    def test_the_mail_log_is_begun_anew(self):
        self.old_history()
        self.write("mail/log.jsonl", MAIL_LOG[:20])
        said = self.said()
        self.assertEqual(said, f"History: mail/log.jsonl has lost lines since {notice.clock(repo.newest().time)}. If "
                         "that wasn't meant, ask Claude to put them back.")
        self.assertEqual(self.said(), "")
        self.write("mail/log.jsonl", MAIL_LOG[:30])
        self.assertEqual(self.said(), "")
        self.assertIn("has lost lines", self.said(session="b"))
        self.write("mail/log.jsonl", MAIL_LOG)
        self.assertEqual(self.said(session="c"), "")

    def test_the_mail_log_is_deleted_and_begun_anew(self):
        self.old_history()
        self.delete("mail/log.jsonl")
        self.assertIn("(mail/log.jsonl)", self.said())
        self.write("mail/log.jsonl", MAIL_LOG[:20])
        self.assertIn("mail/log.jsonl has lost lines", self.said())

    def test_an_older_mail_log_was_put_back(self):
        """A log can have grown before someone sees that it's damaged. Putting back the good one is no loss."""
        self.old_history()
        good = self.newest()
        for damaged in ("damaged\n" * 20, "damaged\n" * 20 + "one more\n"):
            self.write("mail/log.jsonl", damaged)
            self.assertEqual(self.said(), "")
        self.versions("restore", "mail/log.jsonl", good)
        self.assertEqual(self.said("PostToolBatch"), "")
        self.assertEqual(self.said(session="b"), "")
        self.write("mail/log.jsonl", "")
        self.assertIn("mail/log.jsonl has lost lines since", self.said())
        for path in ("memory-extended/one.md", "mail/log.jsonl"):  # neither says that the lines weren't wanted
            self.delete(path)
            self.versions("restore", path)
            self.assertIn("mail/log.jsonl has lost lines since", self.said(session=path))

    def test_a_git_that_does_not_end(self):
        self.old_history()
        self.git_that("exec sleep 30", "ls-tree")
        begun = time.monotonic()
        self.assertIn("aren't being saved (it took longer than 0.5 seconds, at git ls-tree)",
                      self.said(HISTORY_LIMIT_SECONDS="0.5"))
        self.assertLess(time.monotonic() - begun, 5)

    def test_a_folder_that_does_not_end(self):
        self.fill()
        usual = os.listdir

        def slow(folder):
            if folder.endswith("/people"):
                time.sleep(30)
            return usual(folder)
        with mock.patch("os.listdir", slow), mock.patch.dict(os.environ, HISTORY_LIMIT_SECONDS="0.2"):
            with self.assertRaisesRegex(files.Trouble, "^it took longer than 0.2 seconds, at memory-extended/people/$"):
                with files.limited():
                    self.saved()

    def test_a_hook_that_cannot_run_ends_with_1(self):
        """2 would block the message or stop Claude."""
        self.fill()
        self.assertEqual(set(HOOKS), {"SessionStart", "UserPromptSubmit", "PostToolBatch"})
        broken = self.home / "broken"
        (broken / "bin").mkdir(parents=True)
        (broken / "bin" / "versions").write_text("#!/bin/sh\necho 'versions: error' >&2\nexit 2\n")
        (broken / "bin" / "versions").chmod(0o755)
        empty = self.home / "empty"
        empty.mkdir()
        os.symlink("/usr/bin/env", empty / "env")
        for name in HOOKS:
            for variables in ({"CLAUDE_PLUGIN_ROOT": str(broken)}, {"PATH": str(empty)}):
                done, = self.run_hooks(name, **variables)
                self.assertEqual(done.returncode, 1, name)
                self.assertTrue(done.stderr)

    def test_told_json_cannot_be_written(self):
        self.old_history()
        self.delete("mail/config.json")
        self.data.chmod(0o500)
        self.addCleanup(self.data.chmod, 0o700)
        self.assertEqual(self.event("PostToolBatch"), {})
        for name in ("UserPromptSubmit", "SessionStart", "UserPromptSubmit"):
            self.assertIn("mail/config.json", self.said(name))
        self.data.chmod(0o700)
        with mock.patch.dict(os.environ):
            del os.environ["CLAUDE_PLUGIN_DATA"]
            self.assertEqual(self.event("PostToolBatch"), {})
            self.assertIn("mail/config.json", self.said())

    def test_a_told_json_that_cannot_be_read_counts_as_missing(self):
        self.old_history()
        for text in ("", "[]", "{}", '{"told": []}', '{"told": {"a": 1}}', '{"began": "x", "told": {}}'):
            with self.subTest(text):
                (self.data / "told.json").write_text(text)
                self.assertEqual(self.said(), "")
                self.assertEqual(json.loads((self.data / "told.json").read_text()), {"began": repo.began(), "told": {}})

    def test_files_that_cannot_be_read_are_counted_and_not_named(self):
        self.old_history()
        for path in ("memory-extended/one.md", "memory-extended/people/dana-whitlock.md", "mail/rules.md"):
            (self.store / path).chmod(0)
        self.assertEqual(self.said(), "History: 3 files can't be saved (2 in memory-extended/, 1 in mail/). \"versions "
                         "status\" names them.")
        self.assertEqual(self.said(), "")
        self.assertIn("  memory-extended/people/dana-whitlock.md (Permission denied)\n", self.versions("status"))
