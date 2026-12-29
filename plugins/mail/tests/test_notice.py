import json
import os
import subprocess
import sys
from pathlib import Path
from unittest import mock

from home import PLUGIN, MailTest, ago
import job
import notice
from test_run import NEWS, SALE

HEALTHY = {"accounts": {"you": {"tried": 0, "checked": 0}}, "judging": {"waiting": 0, "given_up": 0}}


class NoticeTest(MailTest):
    """In this process, with a job that is as it should be."""

    def setUp(self):
        super().setUp()
        self.write("config.json", json.dumps({"accounts": [
            {"name": name, "address": f"{name}@example.com", "host": "localhost:1"} for name in ("you", "work")]}))
        self.start("you")
        self.write("app/bin/inbox", "")
        self.write("app/ids", job.ids() or "")
        self.plist = self.home / "Library" / "LaunchAgents" / f"{job.LABEL}.plist"
        self.plist.parent.mkdir(parents=True)
        self.plist.write_text("")
        self.says()
        environment = mock.patch.dict(os.environ, self.environment())
        environment.start()
        self.addCleanup(environment.stop)

    def says(self, judging=(), **account):
        """Write state.json. A number under a time is so many hours ago."""
        state = json.loads(json.dumps(HEALTHY))
        state["accounts"]["you"].update(account)
        state["judging"].update(judging)
        for part in (state["accounts"]["you"], state["judging"]):
            part.update({name: ago(part[name]).isoformat() for name in ("tried", "checked", "since") if name in part})
        self.write("state.json", json.dumps(state))

    def kinds(self):
        return [kind for kind, _ in notice.troubles()]

    def line(self):
        (_, line), = notice.troubles()
        return line

    def test_each_kind_begins_at_its_limit(self):
        self.assertEqual(self.kinds(), [])
        for inside, outside, kind in (
                ({"checked": 5.9}, {"checked": 6.1}, "late you"),
                ({"judging": {"waiting": 2, "since": 5.9}}, {"judging": {"waiting": 2, "since": 6.1}}, "judging"),
                ({"judging": {"given_up": 2}}, {"judging": {"given_up": 3}}, "given up")):
            with self.subTest(kind):
                self.says(**inside)
                self.assertEqual(self.kinds(), [])
                self.says(**outside)
                self.assertEqual(self.kinds(), [kind])

    def test_what_the_lines_say(self):
        self.says(checked=7, error="the server refused the password (no)")
        then = f"{ago(7):%b} {ago(7).day}, {ago(7):%H:}"
        self.assertRegex(self.line(), rf"^Mail: you hasn't been checked since {then}\d\d \(the server refused the password "
                         r"\(no\)\)\. New mail stays in the inbox\. Ask Claude to fix mail\.$")
        self.says(checked=7)
        self.assertIn("(the job doesn't run or doesn't finish)", self.line())
        self.plist.unlink()
        self.says(checked=7, error="the server refused the password (no)")
        self.assertIn("(the job was stopped; mail-init --start goes on)", self.line())
        self.plist.write_text("")
        self.says(judging={"waiting": 4, "since": 7, "error": "Claude gave no valid answer"})
        self.assertRegex(self.line(), rf"^Mail: 4 messages have waited for Claude since {then}\d\d \(Claude gave no valid "
                         r"answer\)\.$")
        self.says(judging={"given_up": 5})
        self.assertIn("Mail: 5 messages couldn't be judged or moved in the last day.", self.line())

    def test_when_the_job_was_never_started(self):
        config = json.loads((self.store / "config.json").read_text())
        del config["accounts"][0]["started"]
        self.write("config.json", json.dumps(config))
        self.says(checked=100)
        self.assertEqual(self.kinds(), [])
        for path in (self.store / "app" / "bin" / "inbox", self.store / "app" / "ids"):
            path.unlink()
        self.assertEqual(self.kinds(), [])

    def test_without_a_state_the_start_counts(self):
        for damage in (lambda: (self.store / "state.json").unlink(), lambda: self.write("state.json", "{")):
            damage()
            self.start("you", hours=5.9)
            self.assertEqual(self.kinds(), [])
            self.start("you", hours=6.1)
            self.assertEqual(self.kinds(), ["late you"])

    def test_what_the_job_needs_is_gone(self):
        self.says(checked=100)
        (self.store / "app" / "bin" / "inbox").unlink()
        self.assertEqual(self.kinds(), ["app"])
        good = json.loads((self.store / "config.json").read_text())
        for damaged in ("{", json.dumps({"accounts": [{**good["accounts"][0], "started": "soon"}]}),
                        json.dumps({"accounts": [{**good["accounts"][0], "started": 5}]})):
            self.write("config.json", damaged)
            self.assertEqual(self.kinds(), ["config"])
        self.assertIn("Mail: the accounts can't be read, so new mail stays in the inbox (", self.line())
        (self.store / "config.json").unlink()
        self.assertIn("config.json is gone", self.line())
        (self.store / "app" / "bin").rmdir()
        (self.store / "app" / "ids").unlink()
        (self.store / "app").rmdir()
        self.assertEqual(self.kinds(), [])
        self.write("config.json", "{")  # by someone who never started the job
        self.assertEqual(self.kinds(), [])

    def test_a_time_as_people_type_it(self):
        config = json.loads((self.store / "config.json").read_text())
        for text in ("2027-01-02", "2027-01-02T09:00:00Z", "2027-01-02 09:00"):
            config["accounts"][0]["started"] = text
            self.write("config.json", json.dumps(config))
            self.assertEqual(self.kinds(), [])

    # The hooks

    def hook(self, session="a", event="UserPromptSubmit", exit=0, plugin=PLUGIN, **more):
        """What the hook's command prints, as Claude Code runs it."""
        command, = {hook["command"] for hook in self.hooks()[event]}
        done = subprocess.run(["sh", "-c", command], env=self.environment(CLAUDE_PLUGIN_ROOT=str(plugin), **more), text=True,
                              capture_output=True, input=json.dumps({"session_id": session, "hook_event_name": event}))
        self.assertEqual(done.returncode, exit, done.stderr)
        return json.loads(done.stdout) if done.stdout else None

    def hooks(self):
        found = json.loads((PLUGIN / "hooks" / "hooks.json").read_text())["hooks"]
        return {event: [hook for group in groups for hook in group["hooks"]] for event, groups in found.items()}

    def test_the_hooks_tell_the_user_and_claude(self):
        self.assertEqual({event: [hook["timeout"] for hook in hooks] for event, hooks in self.hooks().items()},
                         {"SessionStart": [10], "UserPromptSubmit": [10]})
        for event in ("SessionStart", "UserPromptSubmit"):
            self.says()
            self.assertIsNone(self.hook(event, event))
            self.says(checked=7)
            said = self.hook(event, event)
            self.assertEqual(said["systemMessage"], self.line())
            self.assertEqual(said["hookSpecificOutput"]["hookEventName"], event)
            self.assertTrue(said["hookSpecificOutput"]["additionalContext"].startswith(f"{self.line()}\nTell the user"))

    def test_a_session_is_told_once_a_day(self):
        self.says(judging={"waiting": 2, "since": 7})
        self.assertIn("2 messages", self.hook("a")["systemMessage"])
        self.says(judging={"waiting": 9, "since": 7}, checked=7)
        self.assertRegex(self.hook("a")["systemMessage"], "^Mail: you hasn't been checked since [^\n]*$")
        self.assertIsNone(self.hook("a"))
        self.assertEqual(len(self.hook("b")["systemMessage"].split("\n")), 2)
        noticed = json.loads((self.store / "noticed.json").read_text())
        noticed["a"] = {"judging": ago(24.1).isoformat(), "late you": ago(23.9).isoformat()}
        self.write("noticed.json", json.dumps(noticed))
        self.assertRegex(self.hook("a")["systemMessage"], "^Mail: 9 messages have waited [^\n]*$")
        for damaged in ("{", "[]", '{"a": {"judging": "soon"}}', '{"a": 5}'):
            self.write("noticed.json", damaged)
            self.assertIsNotNone(self.hook("a"))
            self.assertIsNone(self.hook("a"))

    def test_a_hook_never_stands_in_the_way(self):
        self.write("state.json", '{"accounts": {"you": {}}, "judging": {"waiting": "x", "given_up": "x"}}')
        self.hook()
        older = self.home / "older"
        (older / "bin").mkdir(parents=True)
        (older / "bin" / "inbox").write_text(f"#!{sys.executable}\nimport argparse\n"
                                             "argparse.ArgumentParser().add_subparsers().add_parser('check')\n"
                                             "import sys; sys.exit(2)\n")
        (older / "bin" / "inbox").chmod(0o755)
        self.assertIsNone(self.hook(plugin=older))
        self.assertIsNone(self.hook(plugin=self.home / "nowhere"))


class WhatTheJobWritesTest(MailTest):
    """The numbers behind the lines come from real runs."""

    def setUp(self):
        super().setUp()
        self.serve()
        self.start()

    def judging(self):
        return json.loads((self.store / "state.json").read_text())["judging"]

    def test_messages_that_wait_for_claude(self):
        self.write("rules.md", SALE + NEWS)
        for number in (1, 2):
            self.add(f"News {number}", hours=number)
        self.claude(["Subject: News", "error"], ["", "exit"])  # what it says about the made-up email is what counts
        self.inbox("run")
        found = self.judging()
        self.assertEqual((found["waiting"], found["given_up"]), (2, 0))
        self.assertEqual(found["error"], "Claude gave no valid answer: claude: something broke")
        lines = self.recorded(".orchestrator/mail/log.jsonl")
        lines[0]["at"] = found["since"] = ago(5).isoformat(timespec="seconds")  # the one that has waited the longest
        self.write("log.jsonl", "".join(json.dumps(line) + "\n" for line in lines))
        self.inbox("run")
        self.assertEqual(self.judging(), found)
        self.server.happens["SEARCH"] = lambda _: "NO not now"  # nothing is asked, and they still wait
        self.inbox("run", exit=1)
        self.assertEqual(self.judging(), found)
        self.server.happens.clear()
        self.claude(["", "keep"])
        self.inbox("run")
        self.assertEqual(self.judging(), {"waiting": 0, "given_up": 0})

    def test_messages_that_were_given_up(self):
        self.write("rules.md", SALE)
        self.server.happens["COPY"] = lambda _: "NO [OVERQUOTA] mailbox full"
        for number in range(3):
            self.add(f"Sale {number}", hours=number + 1)
        for _ in range(9):
            self.inbox("run", exit=1)
        self.assertEqual(self.judging()["given_up"], 3)
        lines = self.recorded(".orchestrator/mail/log.jsonl")
        for line in lines:
            line["at"] = ago(25).isoformat()
        self.write("log.jsonl", "".join(json.dumps(line) + "\n" for line in lines))
        self.inbox("run")
        self.assertEqual(self.judging()["given_up"], 0)
