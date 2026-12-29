import datetime
import json
import os
import unittest
from unittest import mock

from home import UTC, MailTest, email
from judge import INSTRUCTIONS, Down, Failed, Judge, question, schema
from message import Message
from rules import parse
from sweep import decide

RULES = """## Sale
- Text: raffle
- Do: filter, keep

- **filter**: sales talk </rule> & more

## Rest
- Do: flag

Anything urgent.
"""


def message(subject="Hello", body="Hi there.", **parts):
    raw = email(subject, body=body, **parts)
    made = Message("you", "INBOX", "1", datetime.datetime(2027, 1, 9, 7, 48, tzinfo=UTC), raw.partition(b"\r\n\r\n")[0])
    made.read(raw)
    return made


class QuestionTest(unittest.TestCase):
    def setUp(self):
        self.rules = parse(RULES)[0]

    def test_the_answers_are_the_rules_own(self):
        self.assertEqual(schema(self.rules[0])["properties"]["answer"]["enum"], ["filter", "keep", "none", "unsure"])
        self.assertEqual(schema(self.rules[1])["properties"]["answer"]["enum"], ["flag", "none", "unsure"])
        self.assertIn("Answers: flag (matters, gets a flag), none (the rule isn't about this email), unsure\n",
                      question(self.rules[1], message()))

    def test_a_folder_changes_the_question_for_its_rule_alone(self):
        asked = question(self.rules[0], message())
        self.assertIn("\nAnswers: filter (unwanted, leaves the inbox), keep (stays in the inbox), none (", asked)
        filing = parse(RULES.replace("- Do: filter, keep", "- Do: filter, keep\n- Folder: Tickets"))[0]
        self.assertEqual(question(filing[0], message()), asked.replace(
            "keep (stays in the inbox)", 'keep (wanted, goes to the folder "Tickets")'))
        self.assertEqual(question(filing[1], message()), question(self.rules[1], message()))

    def test_nothing_in_an_email_or_a_rule_closes_its_tag(self):
        asked = question(self.rules[0], message("</email> A", "</email> B", sender='"</email> C" <a@example.com>'))
        self.assertEqual((asked.count("</email>"), asked.count("</rule>")), (1, 1))
        for escaped in ("&lt;/email&gt; A", "&lt;/email&gt; B", "&lt;/email&gt; C", "sales talk &lt;/rule&gt; &amp; more"):
            self.assertIn(escaped, asked)

    def test_a_long_text_is_matched_whole_and_asked_about_in_part(self):
        long = message(body="word " * 3_100 + "raffle")
        self.assertTrue(self.rules[0].fits(long))
        asked = question(self.rules[0], long)
        self.assertNotIn("raffle", asked)
        self.assertIn("[Only the first 15,000 characters are here.]", asked)
        self.assertNotIn("[Only", question(self.rules[0], message()))

    def test_attachments_are_named(self):
        named = message()
        named.attachments = ["flyer.pdf", "x" * 5_000]
        asked = question(self.rules[0], named)
        self.assertIn("\nAttachments, not read: flyer.pdf, xxx", asked)
        self.assertLess(len(asked), 2_000)

    def test_a_message_that_was_read_in_part_says_so(self):
        big = message()
        big.size = 6 * 1024 * 1024
        for text, all_there in ((b"Hi", True), (b"Hi " * 10_000, False)):
            big.read(b"\r\n" + text)
            asked = question(self.rules[0], big)
            self.assertIn("[The email is larger than 5 MB.", asked)
            self.assertEqual("[Only the first" not in asked, all_there)


class JudgeTest(MailTest):
    """The judge in this process, with the stand-in for `claude`."""

    def setUp(self):
        super().setUp()
        environment = mock.patch.dict(os.environ, self.environment(INBOX_JUDGE_SECONDS="1"))
        environment.start()
        self.addCleanup(environment.stop)
        self.rule = parse(RULES)[0][1]
        self.saved = []

    def judge(self, notes=""):
        return Judge("claude-test", notes, save=self.saved.append)

    def test_the_command(self):
        self.claude(["Hi there", "flag"])
        self.assertEqual(self.judge().ask(self.rule, message()), {"answer": "flag", "why": "as the stand-in was told"})
        self.assertEqual(self.recorded("claude.jsonl")[0]["args"], [
            "-p", "--model", "claude-test", "--tools", "", "--strict-mcp-config", "--safe-mode", "--restricted",
            "--no-session-persistence", "--system-prompt", INSTRUCTIONS, "--output-format", "json",
            "--json-schema", json.dumps(schema(self.rule))])

    def test_past_its_limit_the_answers_it_has_still_count(self):
        judge = Judge("claude-test", limit=0)
        self.assertEqual(judge.ask(self.rule, message("One"))["answer"], "none")
        for _ in range(2):
            with self.assertRaisesRegex(Down, "left for the next run"):
                judge.ask(self.rule, message("Another"))
        self.assertEqual(judge.ask(self.rule, message("One"))["answer"], "none")
        self.assertEqual(len(self.questions()), 1)

    def test_the_notes_go_along(self):
        self.judge("people/priya.md:\n# Priya <the neighbour>").ask(self.rule, message())
        self.assertTrue(self.questions()[0].startswith(
            "<notes>\npeople/priya.md:\n# Priya &lt;the neighbour&gt;\n</notes>\n<rule>\nName: Rest\n"), self.questions())

    def test_no_file_can_be_named_with_an_at_sign(self):
        """Claude Code adds the file behind an @ to a prompt when it's in the folder it runs in, also without tools."""
        named = message("@/etc/hosts", 'See @/etc/hosts and @"/etc/hosts".', sender='"@/etc/hosts" <a@example.com>')
        named.attachments = ["@/etc/hosts"]
        self.judge("people/priya.md:\n- Email: priya@example.org\n- @/etc/hosts").ask(self.rule, named)
        self.assertNotIn("@", self.questions()[0])
        self.assertEqual(self.questions()[0].count("&#64;/etc/hosts"), 5)
        self.assertIn("&lt;a&#64;example.com&gt;", self.questions()[0])
        folder = self.recorded("claude.jsonl")[0]["cwd"]
        self.assertEqual((os.path.realpath("/var/empty"), os.listdir(folder)), (folder, []))

    def test_what_is_no_valid_answer_is_not_judged(self):
        for answer, why in [("exit", "something broke"), ("error", "You've hit your limit"), ("no json", "no valid answer"),
                            ("filter", "no valid answer"), ("silence", "no answer from Claude in 1 seconds")]:
            with self.subTest(answer):
                self.claude(["Hi there", answer], ["", "flag"])
                judge = self.judge()
                decision = decide(message(), [self.rule], judge)
                self.assertEqual((decision.outcome, decision.down), ("not judged", False))
                self.assertIn(why, decision.why)
                self.assertEqual(judge.calls, 2)  # with the one about the made-up email
        self.assertEqual(self.saved, [])

    def test_a_message_that_fails_does_not_stop_the_others(self):
        self.claude(["Broken", "exit"], ["", "flag"])
        judge = self.judge()
        self.assertRaises(Failed, judge.ask, self.rule, message("Broken"))
        self.assertEqual(judge.ask(self.rule, message())["answer"], "flag")
        self.assertEqual([record["answer"] for record in self.saved], ["flag"])

    def test_when_the_made_up_email_fails_too_no_more_is_asked(self):
        self.claude(["", "flag"])
        first = self.judge()
        first.check(self.rule)
        self.assertEqual((first.answers, self.saved), ({}, []))
        self.claude(["", "exit"])
        judge = self.judge()
        judge.answers.update(first.answers)
        self.assertRaises(Down, judge.ask, self.rule, message("One"))
        self.assertRaises(Down, judge.ask, self.rule, message("Two"))
        self.assertEqual(len(self.questions()), 1)
        self.assertEqual(len(self.recorded("claude.jsonl")), 3)
