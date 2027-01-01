"""Whom the user wrote to, and which files that opens. And what a second look at an email goes by."""
import concurrent.futures
import datetime
import json
import os
import re
import time
import types
import unittest
from unittest import mock

import mailbox
import senders
from fake_imap import CONFIRMS, GMAIL, ICLOUD, UTC, server_lines
from home import LOOKED, PDF, MailTest, ago, email, group
from imap import ARCHIVED, INBOX, JUNK, TRASH
from judge import Judge
from log import Log
from message import LIMIT, Message
from past import FRESH, SPAN, Past, fate, told
from rules import parse
from store import Trouble
from sweep import read, wants_attachments
from test_notice import HookTest

LAYOUTS = {"iCloud": ICLOUD, "Gmail": GMAIL}
DAY, HOUR = datetime.timedelta(days=1), datetime.timedelta(hours=1)
NOON = (datetime.datetime.now(UTC) - 10 * DAY).replace(hour=12, minute=0, second=0, microsecond=0)


def message(subject="The form", received=NOON, size=0, confirmed=True, files=(("form.pdf", PDF),), body="Hi", more=""):
    """An email from Dana that wasn't read yet, and what was sent."""
    raw = email(subject, "Dana Whitlock <dana@example.org>", body, more, files)
    made = Message("you", "INBOX", "1", received, raw.partition(b"\r\n\r\n")[0], size=size)
    made.confirms, made.confirmed = CONFIRMS, confirmed
    return made, raw


def day(time):
    return f"{time.astimezone():%Y-%m-%d}"


class PastTest(MailTest):
    def setUp(self):
        super().setUp()
        patch = mock.patch.dict(os.environ, self.environment())
        patch.start()
        self.addCleanup(patch.stop)

    def past(self, since=NOON, **account):
        host = f"localhost:{self.server.port}"
        return Past({"name": "you", "address": "you@example.com", "host": host, "confirms": CONFIRMS, **account}, since)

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

    # What a second look goes by

    ANSWER = "References: <1@example.org> <2@example.com>\r\n"

    def put(self, subject, days, folder="INBOX", sender="Dana Whitlock <dana@example.org>", domain="example.org",
            result="pass", more="", flags=()):
        """An email that came so many days before NOON. Without a `result` the server says nothing on it."""
        raw = email(subject, sender, more=more)
        lines = server_lines(domain, result) if result else ""
        self.server.add(lines.encode() + raw, folder, NOON - days * DAY, flags)
        return Message("you", folder, "1", NOON - days * DAY, raw.partition(b"\r\n\r\n")[0])

    def filed(self, subject, days, folder="Filtered", there="Filtered", why="", flags=(), log=None):
        """One that a rule moved to a folder, and Claude decided so if there is a `why`. It's `there` now."""
        log = log or Log()
        entry = log.decide(self.put(subject, days, there, flags=flags), rule="News", outcome="filter", folder=folder,
                           why=why, tries=0, until=None, down=False, files=None, looked=None)
        log.more(entry, moved=True)

    @staticmethod
    def lines(said):
        """What became of each earlier email, by its subject."""
        return dict(re.findall(r'^- \S+ "(.*?)"(?:, .*?)?: (.*)$', said[0], re.M))

    def test_which_earlier_emails_count(self):
        """What is in the Trash, in Junk and in the view of all mail alone is part of it."""
        self.serve().lay_out({**GMAIL, "Filtered": "", "Reading": ""})
        view, trash = "[Gmail]/All Mail", "[Gmail]/Trash"
        ours, raw = message(more=self.ANSWER)
        self.server.add(raw, "INBOX", NOON - DAY)  # a copy of it, on a server that gives copies another time
        self.server.add(raw, "INBOX", NOON)
        self.put("In the Trash", 20, trash)
        self.put("In Junk", 21, "[Gmail]/Spam")
        self.put("In the view alone", 22, view)
        for folder in ("INBOX", view):
            self.put("In both", 23, folder, flags=["\\Seen"])
        for folder in ("Reading", view):
            self.put("With a label", 24, folder)
        self.put("89 days before", 89)
        self.put("A form of 91 days before", 91)  # by its subject, it would be among the eight
        self.put("Later", -0.01)
        self.put("Forged", 10, result="fail")
        self.put("Silent", 11, result="")
        self.put("Ann's", 12, sender="Ann <ann@example.net>", domain="example.net")
        self.put("What it answers", 13, sender="Ann <ann@example.net>", domain="example.net",
                 more="Message-ID: <1@example.org>\r\n")
        self.put("Another answer", 12.5, sender="Bob <bob@example.net>", domain="example.net",
                 more="Message-ID: <3@example.net>\r\nIn-Reply-To: <1@example.org>\r\n")
        for folder in ("[Gmail]/Sent Mail", view):
            self.put("The user's own", 12.4, folder, sender="You <you@example.com>", domain="example.com",
                     more="Message-ID: <4@example.com>\r\nIn-Reply-To: <1@example.org>\r\n")
        self.put("The user's own", 12.3, sender="You <you@example.com>", domain="example.com",  # as a list sends it back
                 more="Received: from lists.example\r\nMessage-ID: <4@example.com>\r\nIn-Reply-To: <1@example.org>\r\n")
        expected = {"In the Trash": "thrown away by the person", "In Junk": "in Junk, where the mail server put it",
                    "In the view alone": "archived", "In both": "in the inbox, read", "With a label": 'in "Reading"',
                    **dict.fromkeys(("What it answers", "Another answer", "89 days before"), "in the inbox, unread")}
        since = NOON - 5 * DAY  # a run can have older emails too, and then more is read than this one's 90 days
        said = self.past(since).earlier(ours)
        self.assertEqual(self.lines(said), expected)
        self.assertIn(f"The person wrote in this conversation on 1 day, on {day(NOON - 12.4 * DAY)}.\n", said[0])
        self.assertEqual(said[1], "after a look at 8 earlier emails, and at your mail in this conversation on 1 day")
        self.server.folders["[Gmail]/Spam"].clear()  # or there would be nine, which is more than it gives
        del expected["In Junk"]
        ours.confirmed = None
        self.assertEqual(self.lines(self.past(since).earlier(ours)), {**expected, "Silent": "in the inbox, unread"})

    def test_what_claude_had_moved_shows_nothing_until_the_user_does_something(self):
        self.serve().lay_out({**ICLOUD, "Filtered": "", "Reading": ""})
        for number, (subject, there, why, flags) in enumerate((
                ("By a plain rule", "Filtered", "", ()), ("By Claude", "Filtered", "as told", ()),
                ("By Claude, and thrown away since", "Deleted Messages", "as told", ()),
                ("Put back", "INBOX", "as told", ()), ("Moved on", "Reading", "as told", ()),
                ("Answered", "Filtered", "as told", ["\\Answered"]),
                ("Flagged", "Filtered", "as told", ["\\Flagged"]))):
            self.filed(subject, 10 + number, there=there, why=why, flags=flags)
        by_rule = 'moved to "Filtered" by the rule [News]'
        self.assertEqual(self.lines(self.past().earlier(message()[0])), {
            "By a plain rule": by_rule, "Put back": "put back into the inbox by the person",
            "Moved on": 'moved to "Reading" by the person', "Answered": f"{by_rule}, answered by the person",
            "Flagged": f"{by_rule}, flagged by the person"})

    def test_a_conversation_that_was_deleted(self):
        """On Gmail that takes the user's own answers to the Trash too. They threw nobody's mail away with those, and
        they did answer."""
        self.serve().lay_out(GMAIL)
        trash = "[Gmail]/Trash"
        self.put("The plan", 5, trash, more="Message-ID: <1@example.org>\r\n")
        self.put("My answer", 4, trash, sender="You <you@example.com>", domain="example.com",
                 more="To: dana@example.org\r\nMessage-ID: <2@example.com>\r\nIn-Reply-To: <1@example.org>\r\n")
        self.assertEqual(self.lines(self.past().earlier(message(more=self.ANSWER)[0])),
                         {"The plan": "thrown away by the person, answered by the person"})

    def test_what_was_archived_is_not_said_to_be_wanted(self):
        """The log had it in the inbox. By its mark or its name, the archive isn't a folder that someone picked."""
        for folders, archive in (({"Archive": ""}, "Archive"), ({"Old mail": "\\Archive", "Archive": ""}, "Old mail")):
            with self.subTest(archive):
                self.serve().lay_out({**ICLOUD, "Reading": "", **folders})
                self.filed("Archived", 10, there=archive)
                self.filed("In a folder", 11, there="Reading")
                self.assertEqual(self.lines(self.past().earlier(message()[0])), {
                    "Archived": "archived", "In a folder": 'moved to "Reading" by the person'})
                (self.store / "log.jsonl").unlink()

    def test_the_eight_that_say_the_most(self):
        """Those of the conversation, then those with like subjects, then the newest."""
        self.serve().lay_out(ICLOUD)
        for number in range(1, 7):  # the newest first, so their order there isn't the one that counts
            self.put(f"Re: Lunch 2027 {number}", number)
        for number, subject in enumerate(("FORMS and rules", "A Form", "One more form"), 20):
            self.put(subject, number)
        self.put("Hello", 40, sender="Ann <ann@example.net>", domain="example.net",
                 more="Message-ID: <1@example.org>\r\n")
        text, looked = self.past().earlier(message("Re: form rules 2027 5", more=self.ANSWER)[0])
        self.assertEqual(re.findall('^- .*? "(.*?)"', text, re.M), [
            *(f"Re: Lunch 2027 {number}" for number in range(1, 5)), "FORMS and rules", "A Form", "One more form",
            "Hello"])
        self.assertEqual(looked, "after a look at 8 earlier emails")

    def test_without_sent_mail_it_is_not_known_to_whom_they_wrote(self):
        self.serve()
        for layout in ({"INBOX": ""}, ICLOUD):
            self.server.lay_out(layout)
            self.put("An old form", 10)
            text, looked = self.past().earlier(message(more=self.ANSWER)[0])
            unknown = "No sent mail was found, so it isn't known whether the person wrote"
            self.assertIn(f"\n{unknown} to this address.\n{unknown} in this conversation.\n", text)
            self.assertEqual((looked, self.past().wrote(message()[0])), ("after a look at 1 earlier email", []))
        self.server.send("ann@example.org", NOON - 9 * DAY)
        nothing = "The person's sent mail has nothing"
        self.assertIn(f"\n{nothing} to this address.\n{nothing} in this conversation.\n",
                      self.past().earlier(message(more=self.ANSWER)[0])[0])

    def test_eight_emails_that_look_at_once_share_what_is_read(self):
        self.serve().lay_out(ICLOUD)
        self.put("An old form", 10)
        self.server.happens["LOGIN"] = lambda _: time.sleep(0.05)
        past, ours = self.past(), message()[0]
        with concurrent.futures.ThreadPoolExecutor(8) as pool:
            said = list(pool.map(past.earlier, [ours] * 8))
        self.assertEqual({looked for _, looked in said}, {"after a look at 1 earlier email"})
        self.assertEqual(self.count("LOGIN", 'EXAMINE "Sent Messages"', 'EXAMINE "INBOX"'), [2, 2, 1])  # a look each

    def test_an_answer_during_a_long_run(self):
        """What was read counts for some seconds, and what went wrong for good. With the mark, nothing is read."""
        self.serve().lay_out(ICLOUD)
        past, (ours, _) = self.past(), message(more="Message-ID: <1@example.org>\r\n")
        self.assertFalse(past.answered(ours))
        self.answer("1@example.org", to="dana@example.org")
        self.assertFalse(past.answered(ours))
        past.looked -= FRESH
        self.assertTrue(past.answered(ours))
        self.assertEqual(self.count("LOGIN"), [2])
        self.server.happens["EXAMINE"] = lambda _: "NO not now"
        past.looked -= FRESH
        self.assertFalse(past.answered(ours))
        past.looked -= FRESH
        self.assertFalse(past.answered(ours))
        ours.answered = True
        self.assertTrue(past.answered(ours))
        self.assertEqual(self.count("LOGIN"), [3])

    def test_what_goes_wrong_is_tried_once(self):
        """And trouble with the folders doesn't take away to whom they wrote."""
        self.serve().lay_out(ICLOUD)
        self.server.send("dana@example.org", NOON - DAY)
        for folder, logins, wrote in (("Sent Messages", 1, None), ("INBOX", 2, [day(NOON - DAY)])):
            self.server.happens["EXAMINE"] = lambda name: "NO not now" if folder in name else None
            self.server.commands.clear()
            past = self.past()
            for _ in range(2):
                self.assertRaisesRegex(Trouble, f'didn\'t open "{folder}" \\(not now\\)', past.earlier, message()[0])
            self.assertEqual((self.count("LOGIN"), past.wrote(message()[0])), ([logins], wrote))
        self.server.happens.clear()
        past = self.past()
        with mock.patch.object(senders, "emails", side_effect=KeyError) as emails:
            for _ in range(2):
                self.assertRaises(KeyError, past.earlier, message()[0])
        self.assertEqual(emails.call_count, 1)

    def test_what_the_job_moved_meanwhile_is_not_the_users_doing(self):
        self.serve().lay_out({**ICLOUD, "Filtered": ""})
        past = self.past()
        self.filed("An old form", 10)
        self.assertEqual(self.lines(past.earlier(message()[0])), {
            "An old form": 'moved to "Filtered" by the rule [News]'})


class ToldTest(unittest.TestCase):
    """The words of a second look, for Claude and for the user."""
    USUAL = dict(name="", by_hand=False, filed="", rule="", judged=False, read=None, answered=False, flagged=False)

    def row(self, days=1, sender="dana@example.org", place=INBOX, **values):
        return senders.Row(sender=sender, received=NOON - days * DAY, place=place, **{**self.USUAL, **values})

    def earlier(self, days, subject, sender="dana@example.org", name="Dana Whitlock", id="", **values):
        return (types.SimpleNamespace(subject=subject, sender=sender, name=name, message_id=id, thread=[]),
                self.row(days, sender, **values))

    def test_the_whole_text(self):
        """The server's word comes first, then what the user wrote, then the emails, the newest first."""
        ann = dict(sender="ann@example.net", id="<1@example.org>")
        found = [self.earlier(3, "Two\nlines", read=True), self.earlier(9, "Who?", name="Ann", **ann),
                 self.earlier(5, "And?", name="", **ann, place=TRASH, by_hand=True)]
        emails = [f'- {day(NOON - 3 * DAY)} "Two lines": in the inbox, read',
                  f'- {day(NOON - 5 * DAY)} "And?", in this conversation, from "ann@example.net": thrown away by the '
                  'person',
                  f'- {day(NOON - 9 * DAY)} "Who?", in this conversation, from "Ann": in the inbox']
        fine, silent = ("The address is confirmed.",
                        "The mail server doesn't say whether this email is from its address.")
        answer = message(more="In-Reply-To: <1@example.org>\r\n")[0]
        self.assertEqual(told(answer, ["2026-12-01", "2026-12-04"], ["2026-12-04"], found), ("\n".join([
            fine, "The person wrote to this address on 2 days, last on 2026-12-04.",
            "The person wrote in this conversation on 1 day, on 2026-12-04.", *emails]),
            "after a look at 3 earlier emails, and at your mail to this address on 2 days, and at your mail in this "
            "conversation on 1 day"))
        self.assertEqual(told(answer, [], None, found[:1]), ("\n".join([
            fine, "The person's sent mail has nothing to this address.",
            "No sent mail was found, so it isn't known whether the person wrote in this conversation.", emails[0]]),
            "after a look at 1 earlier email"))
        for confirmed, first in ((True, fine), ("iCloud", fine), (None, silent)):
            self.assertEqual(told(message(confirmed=confirmed)[0], ["2026-12-04"], [], []), (
                f"{first}\nThe person wrote to this address on 1 day, on 2026-12-04.",
                "after a look at your mail to this address on 1 day"))

    def test_nothing_is_told_when_there_is_nothing(self):
        for wrote in ([], None):
            self.assertEqual(told(message(more="In-Reply-To: <1@example.org>\r\n")[0], wrote, wrote, []),
                             ("", "no earlier email was found"))

    def test_what_became_of_each(self):
        by_rule = dict(filed="Filtered", rule="News")
        for values, said in [
                ({}, "in the inbox"), ({"read": True}, "in the inbox, read"), ({"read": False}, "in the inbox, unread"),
                ({"by_hand": True, "read": True}, "put back into the inbox by the person, read"),
                ({"place": "Reading", "read": True}, 'in "Reading"'),
                ({"place": "Reading", "by_hand": True, "flagged": True},
                 'moved to "Reading" by the person, flagged by the person'),
                ({"place": TRASH, "by_hand": True, "read": True, "answered": True},
                 "thrown away by the person, answered by the person"),
                ({"place": JUNK, "by_hand": True, "read": False}, "in Junk, where the mail server put it"),
                ({"place": ARCHIVED, "read": True}, "archived"), ({"place": ARCHIVED, "by_hand": True}, "archived"),
                ({"place": "Filtered", **by_rule}, 'moved to "Filtered" by the rule [News]'),
                ({"place": TRASH, **by_rule}, 'moved to "Filtered" by the rule [News], in the Trash now'),
                ({"by_hand": True, **by_rule}, "put back into the inbox by the person")]:
            with self.subTest(**values):
                self.assertEqual(fate(self.row(**values)), said)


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

    def test_the_second_looks(self):
        """By each command, the three new emails get the same answers. The letter that wasn't confirmed and the one from
        before the 90 days are in no question."""
        self.write("rules.md", mailbox.LETTERS)
        self.claude(*mailbox.ANSWERS)
        own = "at your mail in this conversation on 1 day"
        for name, layout in LAYOUTS.items():
            expected = {
                "A letter about gardens": ("filter", f"after a look at {4 + (name == 'Gmail')} earlier emails"),
                f"Re: {mailbox.STOVE}": ("keep", f"after a look at 1 earlier email, and {own}"),
                "A letter from nobody": ("unsure", "no earlier email was found")}
            for args, titles in ((("run",), {}),
                                 (("try", "--days", 2), {"filter": "Would be filtered, and still in the inbox",
                                                         "keep": "Decided after a second look, and as it is now",
                                                         "unsure": "Unsure"}),
                                 (("apply", "--days", 2), {"filter": "Would be filtered",
                                                           "unsure": "Unsure, so left alone"})):
                with self.subTest(name, command=args[0]):
                    self.begin_anew(layout)
                    mailbox.fill_letters(self.server)
                    self.start(hours=48 if args == ("run",) else 1)
                    output = self.inbox(*args)
                    if args == ("run",):
                        self.assertEqual({subject: (self.last(subject)["outcome"], self.last(subject)["looked"])
                                          for subject in expected}, expected)
                    for outcome, title in titles.items():
                        said = [re.search(r'"([^"]*)"  \[Letters\]  .*\((.*)\)$', line).groups()
                                for line in group(output, title)]
                        self.assertEqual(said, [(subject, looked) for subject, (end, looked) in expected.items()
                                                if end == outcome])
                    asked = self.questions()
                    self.assertEqual((len(asked), sum("<earlier>" in question for question in asked)), (5, 2))
                    self.assertEqual([word for word in ("prize", "May") if word in " ".join(asked)], [])
                    self.inbox(*args)
                    self.assertEqual(len(self.questions()), 5)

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
