"""Whom the user wrote to, and which files that opens."""
import datetime
import json
import os
import re
import time
import unittest
from unittest import mock

import mailbox
from fake_imap import CONFIRMS, GMAIL, ICLOUD, UTC
from home import LOOKED, PDF, MailTest, ago, email, group
from judge import Judge
from message import LIMIT, Message
from past import SPAN, Past
from rules import parse
from sweep import read, wants_attachments
from test_notice import HookTest

LAYOUTS = {"iCloud": ICLOUD, "Gmail": GMAIL}
DAY, HOUR = datetime.timedelta(days=1), datetime.timedelta(hours=1)
NOON = (datetime.datetime.now(UTC) - 10 * DAY).replace(hour=12, minute=0, second=0, microsecond=0)


def message(subject="The form", received=NOON, size=0, confirmed=True, files=(("form.pdf", PDF),), body="Hi"):
    """An email from Dana that wasn't read yet, and what was sent."""
    raw = email(subject, "Dana Whitlock <dana@example.org>", body, files=files)
    made = Message("you", "INBOX", "1", received, raw.partition(b"\r\n\r\n")[0], size=size)
    made.confirms, made.confirmed = CONFIRMS, confirmed
    return made, raw


class PastTest(MailTest):
    def setUp(self):
        super().setUp()
        patch = mock.patch.dict(os.environ, self.environment())
        patch.start()
        self.addCleanup(patch.stop)

    def past(self, since=NOON, **account):
        host = f"localhost:{self.server.port}"
        return Past({"name": "you", "address": "you@example.com", "host": host, **account}, since)

    def count(self, *commands):
        return [sum(command.startswith(name) for command in self.server.commands) for name in commands]

    def test_the_days_on_which_they_wrote_to_an_address(self):
        """It's the same whenever it's asked, and for an email of any age."""
        self.serve()
        for name, layout in LAYOUTS.items():
            for came in (NOON, NOON - 900 * DAY):
                self.server.lay_out(layout)
                for at in (came - 3 * DAY, came - 3 * DAY + HOUR, came - 700 * DAY, came - SPAN, came - 731 * DAY,
                           came - 745 * DAY, came, came + HOUR):
                    self.server.send("Ann <ann@example.org>, Dana <Dana@Example.org>", at)
                self.server.send("ann@example.org", came - 4 * DAY, cc="dana@example.org")
                self.server.send("dana@evil.example", came - 5 * DAY)
                days = [f"{(came - number * DAY).astimezone():%Y-%m-%d}" for number in (730, 700, 3)]
                for since in (came, came - 30 * DAY):
                    with self.subTest(name, came=came, since=since):
                        self.assertEqual(self.past(since).wrote(message(received=came)[0]), days)

    def test_each_folder_that_is_marked_counts(self):
        self.serve().lay_out({"INBOX": "", "Sent": "\\Sent", "Sent Messages": "\\Sent"})
        self.server.send("dana@example.org", NOON - 2 * DAY)
        self.server.folders["Sent Messages"], self.server.folders["Sent"] = self.server.folders["Sent"], []
        self.server.send("dana@example.org", NOON - DAY)
        self.assertEqual(len(self.past().wrote(message()[0])), 2)

    def test_without_a_folder_for_sent_mail(self):
        self.serve()
        self.assertEqual(self.past().wrote(message()[0]), [])
        self.assertEqual(self.count("LOGIN", "EXAMINE"), [1, 0])

    def test_each_account_is_looked_into_once(self):
        self.serve().lay_out(ICLOUD)
        self.server.passwords["work@example.com"] = self.server.passwords["you@example.com"]
        self.keychain(items=self.server.passwords)
        self.server.send("dana@example.org", NOON - DAY)
        first = self.past()
        self.assertEqual(self.count("LOGIN"), [0])
        self.assertEqual([len(first.wrote(message()[0])) for _ in range(2)], [1, 1])
        self.assertEqual(self.count("LOGIN", 'EXAMINE "Sent Messages"', "LOGOUT"), [1, 1, 1])
        self.server.lay_out(GMAIL)
        self.assertEqual(self.past(address="work@example.com").wrote(message()[0]), [])
        self.assertIn('LOGIN "work@example.com"', " ".join(self.server.commands))

    def test_a_folder_that_cannot_be_read_is_tried_once(self):
        self.serve().lay_out(ICLOUD)
        self.server.happens["EXAMINE"] = lambda _: "NO not now"
        past = self.past()
        self.assertEqual([past.wrote(message()[0]) for _ in range(2)], [None, None])
        self.assertEqual(past.failure, "the server didn't open \"Sent Messages\" (not now)")
        self.assertEqual(self.count("LOGIN", "EXAMINE"), [1, 1])


class ReadTest(unittest.TestCase):
    """When the past is looked at, and what is opened then."""
    READS, NAMES = ("## A\n- Subject: form\n- Do: flag\n- Attachments: read\n\nForms.\n",
                    "## B\n- From: dana@example.org\n- Do: flag\n- Attachments: read\n\nDana.\n")
    PLAIN, SILENT = "## C\n- Subject: form\n- Do: keep\n", "## D\n- Subject: form\n- Do: flag\n\nForms.\n"

    def test_what_is_looked_at_and_opened(self):
        days, saved = ["2026-12-02"], {"people/dana.md": "- Email: dana@example.org\n"}
        by_text = self.READS.replace("Subject", "Text")
        for rule_sets, says, asked, opened, notes, parts in [
                ([[self.READS]], days, 1, True, {}, {}), ([[self.READS]], [], 1, False, {}, {}),
                ([[self.READS]], None, 1, False, {}, {}), ([[self.READS]], days, 0, True, saved, {}),
                ([[self.NAMES]], days, 0, True, {}, {}), ([[self.SILENT]], days, 0, False, {}, {}),
                ([[self.SILENT, self.READS]], days, 1, True, {}, {}),
                ([[self.PLAIN, self.READS]], days, 0, False, {}, {}),
                ([[self.READS, self.PLAIN]], days, 1, True, {}, {}),
                ([[self.PLAIN, self.READS], [self.READS]], days, 1, True, {}, {}),
                # A rule that is sure of the sender comes first, or last when nobody could look.
                ([[self.NAMES, self.READS]], days, 1, True, {}, {}),
                ([[self.READS, self.NAMES]], None, 1, True, {}, {}),
                ([[self.READS]], days, 0, False, {}, {"files": ()}),
                ([[self.READS]], days, 0, False, {}, {"subject": "Hi"}),
                ([[by_text]], days, 1, True, {}, {"subject": "Hi", "body": "A form"}),
                ([[self.READS]], days, 0, False, {}, {"confirmed": False}),
                ([[self.READS]], days, 0, False, {}, {"size": LIMIT + 1}),
                ([[self.NAMES]], days, 0, False, saved, {"size": LIMIT + 1})]:
            found = [[rule for text in texts for rule in parse(text)[0]] for texts in rule_sets]
            made, raw = message(**parts)
            past = mock.Mock(**{"wrote.return_value": says})
            with self.subTest(rules=rule_sets, says=says, notes=notes, **parts):
                read(made, raw, wants_attachments(found, Judge("claude-test", notes)), past)
                self.assertIsNone(made.trouble)
                self.assertEqual((past.wrote.call_count, made.wrote), (asked, says if asked else None))
                self.assertEqual((made.opened, any(one.data for one in made.attachments)), (opened, opened))


    def test_sent_mail_can_take_longer_than_an_email(self):
        past = mock.Mock(**{"wrote.side_effect": lambda _: time.sleep(0.3) or ["2026-12-02"]})
        made, raw = message()
        with mock.patch.dict(os.environ, INBOX_READ_SECONDS="0.2"):
            read(made, raw, wants_attachments([parse(self.READS)[0]], Judge("claude-test")), past)
        self.assertEqual((made.trouble, made.opened), (None, True))


class MailboxTest(HookTest):
    """The invented mailbox, by each command that asks what the rules say. The files are the same in all of them."""

    def setUp(self):
        super().setUp()
        self.serve()
        self.write("rules.md", mailbox.RULES)
        for name, line in mailbox.NOTES.items():
            self.note(name, line)
        self.claude(["", "flag"])

    def test_which_files_are_opened(self):
        confirmed = "1 of 1 files read: your mail server confirmed the address, and "
        expected = {
            "The form": f"{confirmed}you wrote to it on 4 days, last on {ago(5 * 24):%Y-%m-%d}{LOOKED}",
            "Photos": f"{confirmed}you wrote to it on 1 day, on {ago(19 * 24):%Y-%m-%d}{LOOKED}",
            "The old form": "0 of 1 files read: people/tobias-lind.md marks the address as former",
            mailbox.FORGED: "0 of 1 files read: your mail server couldn't confirm that it's from this address",
            **{f"Menu {number}": f"{confirmed}it is saved in orgs/harbour-canteen.md{LOOKED}"
               for number in range(1, 6)}}
        for name, layout in LAYOUTS.items():
            for hours, args in ((41 * 24, ("run",)), (1, ("try", "--days", 41)), (1, ("apply", "--days", 41))):
                with self.subTest(name, command=args[0]):
                    self.begin_anew(layout)
                    mailbox.fill(self.server)
                    self.start(hours=hours)
                    output = self.inbox(*args)
                    if args == ("run",):
                        output = self.inbox("log", "--days", 41)
                    said = re.findall(r'"([^"]*)"  .*\((\d of \d files read: .*)\)$', output, re.M)
                    self.assertEqual(dict(said), expected)
                    looks = {re.search("^Subject: (.*)$", look, re.M)[1]: look for look in self.looks()}
                    self.assertEqual(set(looks), set(expected) - {"The old form", mailbox.FORGED})
                    if args == ("run",):  # the log has those before it from the same run
                        self.assertEqual([re.findall(r'^\d{4}-\d\d-\d\d (".*)$', looks[f"Menu {number}"], re.M)
                                          for number in (1, 5)],
                                         [[], [f'"Menu {number}": "menu.pdf"' for number in range(1, 5)]])

    def test_whose_addresses_are_asked_about(self):
        """Three of the people there write from an address that isn't in their note. Another one under the name of one of
        them has a single answer. Nothing but the user's yes or no goes into the notes."""
        folder = self.home / ".orchestrator" / "memory-extended"
        dana, tobias, club = (f'  "{name}" <{address}>  {file} has this name, which is the sender\'s word. By '
                              f"{ago(24 * last):%Y-%m-%d} you had written to this address on {days} days."
                              for name, address, file, days, last in (
            ("Dana Whitlock", "dana@lakeside-singers.example", "people/dana-whitlock.md", 4, 5),
            ("Tobias Lind", "tobias@allotments.example", "people/tobias-lind.md", 5, 6),
            ("Riverside Rowing Club", "boats@rrc.example", "orgs/riverside-rowing-club.md", 3, 8)))

        def listed():
            state = json.loads((self.store / "state.json").read_text())
            return [(one["address"].partition("@")[0], one["days"]) for one in state["addresses"]]

        def shown():
            return group(self.inbox("status") + "\n", "May belong to someone in your notes")
        for name, layout in LAYOUTS.items():
            with self.subTest(name):
                self.begin_anew(layout)
                mailbox.fill(self.server)
                self.start(hours=41 * 24)
                for file, line in mailbox.NOTES.items():
                    self.note(file, line)
                notes = {path: path.read_bytes() for path in folder.rglob("*.*")}
                self.inbox("run")
                self.assertEqual(listed(), [("dana", 4), ("boats", 3), ("tobias", 5)])
                self.assertEqual(shown(), [dana, club, tobias])
                self.assertIn("Mail: 3 addresses may belong to someone", self.hook()["systemMessage"])
                self.assertEqual({path: path.read_bytes() for path in folder.rglob("*.*")}, notes)
                self.note("people/dana-whitlock.md", "- Name: Dana Whitlock", "- Email: dana@lakeside-singers.example")
                self.note("orgs/riverside-rowing-club.md", "- Name: Riverside Rowing Club", "", "## Notes",
                          "- boats@rrc.example is someone else's")
                self.assertEqual((shown(), len(listed())), ([tobias], 3))
                self.inbox("run")
                self.assertEqual((shown(), listed()), ([tobias], [("tobias", 5)]))

    def test_the_inbox_stays_open_while_sent_is_read(self):
        """The emails in both have the same numbers. More than 20 aren't read at once."""
        for args in (("run",), ("try",), ("apply",)):
            with self.subTest(args):
                self.begin_anew(ICLOUD)
                self.start(hours=48 if args == ("run",) else 0.1)
                for number in range(25):
                    self.add(f"Hello {number}", hours=30 - number, sender="Dana Whitlock <dana@example.org>",
                             body=f"Text {number}", files=[("form.pdf", PDF)])
                    self.server.send("dana@example.org", ago(24 * number + 40))
                for folder in ("INBOX", "Sent Messages"):
                    for uid, one in enumerate(self.server.folders[folder], 100):
                        one["uid"] = uid
                self.inbox(*args)
                self.assertEqual(sorted(re.search(r"Subject: Hello (\d+)[^$]*Text (\d+)", question).groups()
                                        for question in self.questions()),
                                 sorted((str(number), str(number)) for number in range(25)))
