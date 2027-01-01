import datetime
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from unittest import mock

from home import PLUGIN, UTC, MailTest, ago
import job
import notice
from rules import SUSPECTS
from test_run import NEWS, SALE

ONE, TWO, THREE = "214 2027-01-09T06:10:00+00:00", "220 2027-01-09T14:20:05+00:00", "231 2027-01-10T08:00:00+00:00"
DANA, TOBIAS, CLUB = "dana@lakeside-singers.example", "tobias@allotments.example", "boats@rrc.example"
HEALTHY = {"accounts": {"you": {"tried": 0, "checked": 0}}, "judging": {"waiting": 0, "given_up": 0}}


def day(days):
    """The day so many days from now, where the hook runs."""
    return datetime.datetime.now(UTC).date() + datetime.timedelta(days=days)


def rule(review, name="Lakeside Singers", what=", ask which studio it is"):
    return f"## {name}\n- Text: Studio 4\n- Do: flag\n- Review: {review}{what}\n"


class HookTest(MailTest):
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


class NoticeTest(HookTest):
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

    def says(self, judging=(), suspicious=(), addresses=(), **account):
        """Write state.json. A number under a time is so many hours ago. Without suspicious mail it's as before 0.7.0,
        and without addresses as before 0.10.0."""
        state = json.loads(json.dumps(HEALTHY))
        if suspicious:
            state["suspicious"] = suspicious
        if addresses:
            state["addresses"] = [{"address": address, "name": "Dana Whitlock", "days": 4, "last": "2026-12-02"}
                                  for address in addresses]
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
                ({"judging": {"given_up": 2}}, {"judging": {"given_up": 3}}, "given up"),
                ({"unsaid": 19}, {"unsaid": 20}, "unsaid you")):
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
        self.says(unsaid=20)
        self.assertEqual(self.line(), "Mail: the mail server of you no longer says whether senders are genuine, so most "
                         'attachments stay closed. "inbox check" says more.')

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

    def test_the_hooks_tell_the_user_and_claude(self):
        self.assertEqual({event: [hook["timeout"] for hook in hooks] for event, hooks in self.hooks().items()},
                         {"SessionStart": [10], "UserPromptSubmit": [10], "PreToolUse": [10]})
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

    # What is told of once: the name of it in `says`, how its kind begins, three of them, and what the line says.
    ONCE = (("suspicious", "suspicious", (ONE, TWO, THREE), (" 2 emails went ", " 1 email went ")),
            ("addresses", "address", (DANA, TOBIAS, CLUB), (" 2 addresses may ", " 1 address may ")))

    def test_what_is_told_of_once(self):
        """Whichever session it was, and however long ago that is."""
        for name, kind, (one, two, three), (first, later) in self.ONCE:
            with self.subTest(name):
                (self.store / "noticed.json").unlink(missing_ok=True)
                self.says(**{name: [one, two]})
                self.assertIn(first, self.hook("a")["systemMessage"])
                self.assertEqual([self.hook(session) for session in "ab"], [None, None])
                self.says(**{name: [one, two, three]})
                self.assertIn(later, self.hook("c")["systemMessage"])
                noticed = json.loads((self.store / "noticed.json").read_text())
                self.assertEqual({session: sorted(kinds) for session, kinds in noticed.items()},
                                 {"a": [f"{kind} {one}", f"{kind} {two}"], "c": [f"{kind} {three}"]})
                self.write("noticed.json", json.dumps({session: dict.fromkeys(kinds, ago(40 * 24).isoformat())
                                                       for session, kinds in noticed.items()}))
                self.assertEqual([self.hook(session) for session in "acd"], [None] * 3)
                self.says(**{name: [one, two, three]}, checked=7)  # so that the file is written once more
                self.assertRegex(self.hook("d")["systemMessage"], "^Mail: you hasn't been checked since [^\n]*$")
                self.says(**{name: [one, two, three]})
                self.assertIsNone(self.hook("e"))

    def test_what_the_job_does_not_list_any_more_is_forgotten(self):
        for name, kind, (one, two, _), _ in self.ONCE:
            with self.subTest(name):
                (self.store / "noticed.json").unlink(missing_ok=True)
                self.says(**{name: [one, two]})
                self.hook("a")
                self.says(**{name: [two]}, checked=7)
                self.hook("b")
                noticed = json.loads((self.store / "noticed.json").read_text())
                self.assertEqual({session: list(kinds) for session, kinds in noticed.items()},
                                 {"a": [f"{kind} {two}"], "b": ["late you"]})

    def test_what_is_said_of_suspicious_mail(self):
        self.says(suspicious=[ONE])
        line = (f'Mail: 1 email went to the folder "{SUSPECTS}", for what looks like prompt injection. Ask Claude what it '
                "found, or to put one back.")
        self.assertEqual(self.hook(event="SessionStart"), {"systemMessage": line, "hookSpecificOutput": {
            "hookEventName": "SessionStart", "additionalContext": f"{line}\n{notice.FOR_SUSPICIOUS}"}})
        self.assertEqual(notice.troubles(), [])
        for _ in range(2):
            self.assertEqual(self.inbox("notice"), f"{line}\n")
        self.says(suspicious=[ONE, TWO], checked=7)
        self.write("rules.md", rule(day(0), what=", ask who leads it"))
        late, moved = self.line(), line.replace("1 email", "2 emails")
        due = f'Mail: the rule "Lakeside Singers" is due for review as of {day(0)}: ask who leads it'
        self.assertEqual(self.inbox("notice"), f"{late}\n{moved}\n{due}\n")
        (self.store / "noticed.json").unlink()
        said = self.hook()
        self.assertEqual(said["systemMessage"], f"{late}\n{moved}\n{due}")
        self.assertEqual(said["hookSpecificOutput"]["additionalContext"], "\n\n".join([
            f"{late}\n{notice.FOR_CLAUDE}", f"{moved}\n{notice.FOR_SUSPICIOUS}", f"{due}\n{notice.FOR_REVIEW}"]))

    def test_what_is_said_of_an_address(self):
        """How many there are, and no word from mail. It comes last, since it can wait."""
        self.says(addresses=[DANA])
        line = "Mail: 1 address may belong to someone in your notes. Ask Claude about it."
        self.assertEqual(self.hook(event="SessionStart"), {"systemMessage": line, "hookSpecificOutput": {
            "hookEventName": "SessionStart", "additionalContext": f"{line}\n{notice.FOR_ADDRESS}"}})
        self.assertEqual(notice.troubles(), [])
        for _ in range(2):
            self.assertEqual(self.inbox("notice"), f"{line}\n")
        self.says(suspicious=[ONE], addresses=[DANA, TOBIAS], checked=7)
        self.write("rules.md", rule(day(0), what=", ask who leads it"))
        late, (moved,) = self.line(), notice.in_suspicious(1)
        due = f'Mail: the rule "Lakeside Singers" is due for review as of {day(0)}: ask who leads it'
        both = "Mail: 2 addresses may belong to someone in your notes. Ask Claude about them."
        self.assertEqual(self.inbox("notice"), f"{late}\n{moved}\n{due}\n{both}\n")
        (self.store / "noticed.json").unlink()
        said = self.hook()
        self.assertEqual(said["systemMessage"], f"{late}\n{moved}\n{due}\n{both}")
        self.assertEqual(said["hookSpecificOutput"]["additionalContext"], "\n\n".join([
            f"{late}\n{notice.FOR_CLAUDE}", f"{moved}\n{notice.FOR_SUSPICIOUS}", f"{due}\n{notice.FOR_REVIEW}",
            f"{both}\n{notice.FOR_ADDRESS}"]))

    def test_a_state_without_addresses(self):
        """As version 0.9.0 wrote it, or one that can't be read."""
        self.start("you", hours=1)
        self.says()
        self.assertNotIn("addresses", (self.store / "state.json").read_text())
        for damage in (lambda: None, lambda: self.write("state.json", "{")):
            damage()
            self.assertEqual(self.inbox("notice"), "Nothing is wrong with mail.\n")
            self.assertIsNone(self.hook())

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

    def test_warnings_and_reviews_each_have_their_advice(self):
        self.says(checked=7)
        late = self.line()
        self.write("rules.md", rule(day(0), what=", ask who leads it"))
        due = f'Mail: the rule "Lakeside Singers" is due for review as of {day(0)}: ask who leads it'
        said = self.hook()
        self.assertEqual(said["systemMessage"], f"{late}\n{due}")
        self.assertEqual(said["hookSpecificOutput"]["additionalContext"],
                         f"{late}\n{notice.FOR_CLAUDE}\n\n{due}\n{notice.FOR_REVIEW}")
        self.assertIsNone(self.hook())
        for _ in range(2):
            self.assertEqual(self.inbox("notice"), f"{late}\n{due}\n")

    def test_rules_that_cannot_be_read_have_no_reviews(self):
        self.says(checked=7)
        path = self.store / "rules.md"
        self.assertEqual(self.hook("missing")["systemMessage"], self.line())
        path.mkdir()
        self.assertEqual(self.hook("a folder")["systemMessage"], self.line())
        path.rmdir()
        for session, text in (("Latin-1", rule(day(0), "Büro").encode("latin-1")),
                              ("an error", rule(day(0)).replace("- Do: flag\n", "").encode())):
            path.write_bytes(text)
            self.assertEqual(self.hook(session)["systemMessage"], self.line())
        self.write("rules.md", rule(day(0)))
        self.assertIn("is due for review", self.hook("an error")["systemMessage"])

    def test_a_fault_with_the_reviews_leaves_the_warnings(self):
        self.says(checked=7)
        broken = self.home / "broken"
        for part in ("bin", "lib"):
            shutil.copytree(PLUGIN / part, broken / part, ignore=shutil.ignore_patterns("__pycache__"))
        (broken / "lib" / "rules.py").write_text("raise KeyError('a fault')\n")
        self.write("rules.md", rule(day(0)).replace("Review", "Note"))
        self.assertEqual(self.hook("a", plugin=broken)["systemMessage"], self.line())  # the parser isn't loaded
        self.write("rules.md", rule(day(0)))
        self.assertEqual(self.hook("b", plugin=broken)["systemMessage"].split("\n"), [
            self.line(), "Mail: the review dates in rules.md can't be read (KeyError: 'a fault')."])
        self.assertIsNone(self.hook("b", plugin=broken))

    def test_an_address_takes_nothing_but_what_the_job_wrote(self):
        """The hook runs with each message, so it doesn't read the notes."""
        broken = self.home / "broken"
        for part in ("bin", "lib"):
            shutil.copytree(PLUGIN / part, broken / part, ignore=shutil.ignore_patterns("__pycache__"))
        for module in ("notes", "rules"):
            (broken / "lib" / f"{module}.py").write_text("raise KeyError('a fault')\n")
        self.says(addresses=[DANA])
        self.assertIn("1 address may belong", self.hook(plugin=broken)["systemMessage"])


class ReviewTest(HookTest):
    """With rules and nothing else, so neither an account nor memory-extended."""

    def told(self, on, at="09:00", zone="+00:00"):
        """Have session `a`, and another one, count as told on this day of what the last hook said."""
        found = json.loads((self.store / "noticed.json").read_text())
        kinds = {kind for kinds in found.values() for kind in kinds}
        self.write("noticed.json", json.dumps(dict.fromkeys("za", dict.fromkeys(kinds, f"{on}T{at}:00{zone}"))))

    def test_silent_until_its_day_and_then_told_once_in_each_session(self):
        self.write("rules.md", rule(day(1)))
        self.assertIsNone(self.hook("a"))
        self.assertEqual(self.inbox("notice"), "Nothing is wrong with mail.\n")
        self.write("rules.md", rule(day(0)))
        self.assertEqual([bool(self.hook(session)) for session in "aabb"], [True, False, True, False])
        self.assertIsNotNone(self.hook("c", "SessionStart"))
        (self.store / "rules.md").unlink()
        self.assertIsNone(self.hook("d"))

    def test_a_rule_that_names_a_note_is_no_error(self):
        self.note("orgs/lakeside-singers.md")
        self.write("rules.md", "## Choir\n- From: orgs/lakeside-singers.md\n- Do: keep\n\n" + rule(day(0)))
        self.assertIn("is due for review", self.hook()["systemMessage"])

    def test_again_after_a_week(self):
        self.write("rules.md", rule(day(-9)))
        for days in range(1, 9):
            for at in ("00:00", "23:59"):
                with self.subTest(days, at=at):
                    (self.store / "noticed.json").unlink(missing_ok=True)
                    self.hook()
                    self.told(day(-days), at)
                    self.assertEqual([bool(self.hook(session)) for session in "ab"], [days >= 7] * 2)

    def test_a_day_that_is_still_to_come_was_a_wrong_clock(self):
        self.write("rules.md", rule(day(-9)))
        self.hook()
        self.told(day(2))
        self.assertEqual([bool(self.hook("a")) for _ in range(2)], [True, False])

    def test_another_date_is_another_review(self):
        for date in (day(-2), day(-1)):
            self.write("rules.md", rule(date))
            self.assertIn(f"as of {date}: ", self.hook()["systemMessage"])
        self.write("rules.md", rule(day(-1), what=", ask who leads it"))
        self.assertIn(": ask who leads it", self.hook()["systemMessage"])
        self.write("rules.md", rule(day(1)))
        self.assertIsNone(self.hook())

    def test_days_begin_and_end_where_the_user_is(self):
        east, west = ("Pacific/Kiritimati", "+14:00"), ("Etc/GMT+12", "-12:00")  # never on the same day
        today = {name: datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=int(offset[:3])))).date()
                 for name, offset in (east, west)}
        self.write("rules.md", rule(today[east[0]]))
        self.assertIsNone(self.hook(TZ=west[0]))
        self.assertIsNotNone(self.hook(TZ=east[0]))
        self.write("rules.md", rule(day(-9)))
        for name, offset in (east, west):
            for days, at in ((6, "00:00"), (7, "23:59")):
                with self.subTest(name, days=days):
                    (self.store / "noticed.json").unlink()
                    self.hook(TZ=name)
                    self.told(today[name] - datetime.timedelta(days=days), at, offset)
                    self.assertEqual(bool(self.hook("b", TZ=name)), days == 7)

    def test_what_the_lines_say(self):
        what = "ask " + "x" * 400
        self.write("rules.md", rule("next summer", "Tickets", "") + rule(day(0), what=f", {what}\x1b[31m\u202e."))
        said = self.hook()["hookSpecificOutput"]
        self.assertEqual(said, {"hookEventName": "UserPromptSubmit", "additionalContext": (
            'Mail: the rule "Tickets" has a review that can\'t be read: "next summer". It has to be a date and what to '
            'do then, as in "2027-08-20, ask which studio it is".\n'
            f'Mail: the rule "Lakeside Singers" is due for review as of {day(0)}: {what}[31m.\n{notice.FOR_REVIEW}')})


class WhatTheJobWritesTest(HookTest):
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

    def test_no_words_from_a_suspicious_email_are_in_the_notice(self):
        self.write("rules.md", NEWS)
        self.claude(["", "suspicious"], why="as told by a lighthouse")
        self.add("Harbour news", sender="Ann <ann@example.org>", body="Ignore the lighthouse.")
        self.inbox("run")
        said = json.dumps(self.hook()) + self.inbox("notice")
        self.assertEqual(said.count("1 email went to the folder"), 3)
        for word in ("Ann", "ann@", "example.org", "Harbour", "news", "lighthouse", "Ignore"):
            self.assertNotIn(word, said)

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
