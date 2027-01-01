import base64
import datetime
import json
import re
from unittest import mock

from fake_imap import ICLOUD
from home import ADDRESS, NEVER, PASSWORD, PDF, UTC, MailTest, ago, email, group
import download
from message import Message
from test_try import FILTERED, NO_LONGER, REST, SALE, TICKETS, UNSURE, subjects

COPIED = "This is the mail as downloaded on "


class CopyTest(MailTest):
    def setUp(self):
        super().setUp()
        self.serve()
        self.write("rules.md", SALE)
        self.copy = self.store / "mail.json"

    def test_later_trials_ask_no_server(self):
        self.write("rules.md", SALE + REST)
        self.claude(["", "flag"])
        self.add("Winter sale")
        self.add("Hello", body="Winter raffle", sender="=?utf-8?q?Zo=C3=AB?= <zoe@example.org>")
        first = self.inbox("try")
        self.assertNotIn(COPIED, first)
        self.assertIn(f"It's kept in {self.copy} for the next trials.", first)
        self.assertEqual(self.copy.stat().st_mode & 0o777, 0o600)
        self.server.commands.clear()
        self.add("Spring sale")
        self.keychain()
        again = self.inbox("try")
        self.assertIn(COPIED, again)
        self.assertIn("1 message to judge with claude-test, 1 of them answered before", again)
        self.assertEqual(again[again.index("\n\n"):again.index("2 messages in")],
                         first[first.index("\n\n"):first.index("2 messages in")])
        # A rule that needs what no rule needed before.
        self.write("rules.md", "## Raffle\n- Text: raffle\n- From: Zoë\n- Do: filter\n")
        self.assertEqual(subjects(group(self.inbox("try"), FILTERED)), ["Hello"])
        self.assertEqual((self.server.commands, len(self.questions())), ([], 1))

    def test_download_gets_the_mail_again(self):
        self.add("Winter sale")
        self.inbox("try")
        self.add("Spring sale", hours=2)
        self.assertEqual(subjects(group(self.inbox("try"), FILTERED)), ["Winter sale"])
        output = self.inbox("try", "--download")
        self.assertNotIn(COPIED, output)
        self.assertEqual(subjects(group(output, FILTERED)), ["Winter sale", "Spring sale"])
        self.assertEqual(subjects(group(self.inbox("try"), FILTERED)), ["Winter sale", "Spring sale"])

    def test_a_copy_has_what_the_job_moved(self):
        self.write("rules.md", SALE + TICKETS)
        self.start()
        self.add("Winter sale")
        self.add("Your tickets")
        self.inbox("run")
        self.write("rules.md", SALE)  # the log still knows the folder
        for name in ("Tickets", "Elsewhere"):
            self.server.folders.setdefault(name, [])
            self.add(f"{name} by hand", folder=name)
        self.inbox("try")
        self.assertEqual({found["subject"]: found["folder"] for found in json.loads(self.copy.read_text())["messages"]}, {
            "Winter sale": "Filtered", "Your tickets": "Tickets", "Tickets by hand": "Tickets"})
        draft = self.write("draft.md", SALE.replace("sale", "summer sale"))
        self.assertEqual(subjects(group(self.inbox("try", draft), NO_LONGER)), ["Winter sale"])

    def test_a_copy_has_the_days_before_it_was_made(self):
        for hours in (1, 23.9, 24.1, 6 * 24, 8 * 24):
            self.add(f"{hours} sale", hours=hours)
        self.assertEqual(len(group(self.inbox("try"), FILTERED)), 4)
        self.assertEqual(subjects(group(self.inbox("try", "--days", 1), FILTERED)), ["1 sale", "23.9 sale"])
        copy = json.loads(self.copy.read_text())  # as if all of it had been three days earlier
        earlier = datetime.timedelta(days=3)
        for item, key in [(copy, "at")] + [(values, "received") for values in copy["messages"]]:
            item[key] = (datetime.datetime.fromisoformat(item[key]) - earlier).isoformat()
        self.copy.write_text(json.dumps(copy))
        output = self.inbox("try", "--days", 1)
        self.assertIn(f"{COPIED}{datetime.datetime.now(UTC) - earlier:%Y-%m-%d}", output)
        self.assertEqual(subjects(group(output, FILTERED)), ["1 sale", "23.9 sale"])
        output = self.inbox("try", "--days", 9)
        self.assertNotIn(COPIED, output)
        self.assertEqual(len(group(output, FILTERED)), 5)

    def test_a_copy_that_does_not_fit_is_not_used(self):
        self.add("Winter sale")
        self.inbox("try")
        good = json.loads(self.copy.read_text())
        for text in ("", "[]", "null", "{}", json.dumps({**good, "reader": "older code"}),
                     json.dumps({**good, "days": 6}),
                     json.dumps({**good, "accounts": []}), json.dumps({**good, "messages": [{}]}),
                     json.dumps({**good, "at": "yesterday"}), json.dumps({**good, "messages": None})):
            with self.subTest(text[:40]):
                self.copy.write_text(text)
                output = self.inbox("try")
                self.assertNotIn(COPIED, output)
                self.assertEqual(subjects(group(output, FILTERED)), ["Winter sale"])
        self.assertIn(COPIED, self.inbox("try"))
        config = json.loads((self.store / "config.json").read_text())
        config["accounts"].append({**config["accounts"][0], "name": "work", "address": "work@example.com"})
        self.write("config.json", json.dumps(config))
        self.server.passwords["work@example.com"] = PASSWORD
        self.keychain(items=self.server.passwords)
        self.assertEqual(len(group(self.inbox("try"), FILTERED)), 2)

    def test_mail_that_was_not_read_completely_is_not_kept(self):
        self.add("Winter sale")
        self.server.batches = 0
        output = self.inbox("try", exit=1)
        self.assertIn("you: no connection to localhost", output)
        self.assertIn("So this mail isn't kept for the next trials.\n", output)
        self.assertFalse(self.copy.exists())
        self.server.batches = None
        self.inbox("try")
        kept = self.copy.read_text()
        self.keychain()
        self.assertIn("there is no password for it", self.inbox("try", "--download", exit=1))
        self.assertEqual(self.copy.read_text(), kept)
        self.assertIn(COPIED, self.inbox("try"))

    def test_what_the_user_should_know_is_said_each_time(self):
        self.server.marks = {}
        for _ in range(2):
            self.assertIn("you: no folder is marked as the Trash", self.inbox("try"))

    def test_a_message_is_the_same_after_a_copy(self):
        messages = []
        for raw in (email(), email("=?utf-8?q?Caf=C3=A9?= \U0001f388", body="Zo\u00eb \U0001f388\x00",
                                   more="List-Id: <a.example>\r\nCc: B <b@example.com>, c@example.com\r\n"
                                        "Message-ID: <2@example.com>\r\nReferences: <1@example.com>\r\n"
                                        "Reply-To: D <d@example.com>\r\n"
                                        "Received: from a.example; Tue, 1 Dec 2026 10:30:00 +0100\r\n"),
                    email(sender="<a@example.com> <b@example.com>"),
                    email(more="Content-Type: application/pdf; name=\"a.pdf\"\r\n")):
            found = Message("you", "INBOX", "7", ago(len(messages)), raw, ("\\flagged", "\\answered"), 6 * 1024 * 1024)
            found.read(raw)
            messages.append(found)
        found = Message("you", "INBOX", "8", ago(9), email())
        found.open(found.read(email(files=[("menu.pdf", PDF), ("invite.ics", b"BEGIN")])))
        found.wrote = ["2026-11-03", "2026-12-02"]
        messages.append(found)
        self.assertEqual({*download.VALUES, *download.TIMES}, set(vars(messages[0])))
        accounts = [{"name": "you", "address": ADDRESS, "host": "imap.example"}]
        with mock.patch.object(download.store, "path", lambda *names: str(self.store.joinpath(*names))):
            download.save(download.Mail(messages, datetime.datetime.now(UTC), ["Remark"]), accounts, 7)
            copy = download.saved(accounts, 7, lambda _: {False})
        self.assertEqual([vars(found) for found in copy.messages], [vars(found) for found in messages])
        self.assertEqual((copy.remarks, copy.complete), (["Remark"], True))
        self.assertEqual([one.kind for one in copy.messages[-1].attachments], ["application/pdf", ""])


class AttachmentTest(MailTest):
    """Trials with a rule that goes by attachments. The sender of the menus is in the notes, and Tobias too."""
    SILENT = "## Menus\n- Subject: menu\n- Do: filter, flag\n\nThe menu goes.\n"
    READING = SILENT.replace("- Do", "- Attachments: read\n- Do")
    MENU = [("menu.pdf", PDF)]
    GIVEN = ["document", "application/pdf", base64.b64encode(PDF).decode()]

    def setUp(self):
        super().setUp()
        self.serve()
        self.write("rules.md", self.SILENT)
        self.draft = self.write("draft.md", self.READING)
        self.priya = self.note("people/priya.md", "- Email: priya@example.org")
        self.note("orgs/choir.md", "- Email: tobias@example.org (choir)")
        self.claude(["", "filter"])

    def kept(self):
        """The files that the copy of the mail has, by subject."""
        messages = json.loads((self.store / "mail.json").read_text())["messages"]
        return {found["subject"]: [[name, kind, base64.b64decode(data)] for name, kind, data in found["attachments"]]
                for found in messages}

    def files(self):
        """What Claude was given with each question so far."""
        return [call["files"] for call in self.asked()]

    def test_the_copy_has_the_files_that_a_rule_gives_to_claude(self):
        self.add("The menu", files=self.MENU)
        self.add("My taxes", files=[("taxes.pdf", PDF)])
        self.add("A menu", files=self.MENU, sender="a@evil.example")
        names = {subject: [[f"{name}.pdf", "", b""]]
                 for subject, name in (("The menu", "menu"), ("My taxes", "taxes"), ("A menu", "menu"))}
        self.inbox("try")
        self.assertEqual((self.kept(), self.files()), (names, [[], []]))
        output = self.inbox("try", self.draft)
        self.assertNotIn(COPIED, output)
        self.assertEqual(self.kept(), {**names, "The menu": [["menu.pdf", "application/pdf", PDF]]})
        self.assertEqual(self.files()[2:], [[self.GIVEN]])  # and what a stranger sent is the same question as before
        self.server.commands.clear()
        self.assertIn(COPIED, self.inbox("try", self.draft))
        self.assertIn(COPIED, self.inbox("try"))
        self.write("rules.md", self.READING)
        output = self.inbox("try")
        self.assertIn(COPIED, output)
        self.assertEqual(subjects(group(output, FILTERED)), ["The menu"])
        self.assertTrue(group(output, UNSURE)[0].endswith(
            f"  [Menus]  (0 of 1 files read: {NEVER.format('Menus')})"), output)
        self.assertEqual((self.server.commands, len(self.files())), ([], 3))

    def test_a_copy_knows_whom_the_server_confirmed(self):
        """So a file that stays closed isn't downloaded each time. With another name for the server, all is."""
        self.write("rules.md", self.READING)
        self.add("The menu", files=self.MENU)
        self.add("A menu", files=self.MENU, lines="")
        self.inbox("try")
        self.server.commands.clear()
        output = self.inbox("try")
        self.assertIn(COPIED, output)
        self.assertEqual((subjects(group(output, FILTERED)), subjects(group(output, UNSURE)), self.server.commands),
                         (["The menu"], ["A menu"], []))
        self.set_account(confirms="another.example")
        output = self.inbox("try")
        self.assertNotIn(COPIED, output)
        self.assertEqual(subjects(group(output, UNSURE)), ["The menu", "A menu"])

    def test_a_file_that_is_there_is_not_given_once_the_sender_is_no_longer_known(self):
        """The mail is downloaded again, since nobody has looked whether the user wrote to them."""
        self.write("rules.md", self.READING)
        self.add("The menu", files=self.MENU)
        self.assertEqual(subjects(group(self.inbox("try"), FILTERED)), ["The menu"])
        self.priya.unlink()
        output = self.inbox("try")
        self.assertNotIn(COPIED, output)
        self.assertEqual(self.kept()["The menu"], [["menu.pdf", "", b""]])
        self.assertEqual(subjects(group(output, UNSURE)), ["The menu"])
        self.assertEqual(self.files(), [[self.GIVEN], []])

    def test_a_copy_knows_to_whom_the_user_wrote(self):
        """So a second trial asks no server, whatever became of the files. When no rule needed it before, or it
        couldn't be read, the mail is downloaded again."""
        self.server.lay_out(ICLOUD)
        self.server.send("ann@example.org", ago(100))
        for subject, sender in (("The menu", "ann@example.org"), ("A menu", "bob@example.org"),
                                ("Odd menu", "ann@example.org")):
            self.add(subject, sender=sender, files=self.MENU)
        self.claude(["Subject: Odd", "leave"], ["", "filter"])
        self.inbox("try")
        self.assertEqual(self.looks_for_answers(), (1, 0))
        self.server.happens["EXAMINE"] = lambda folder: "NO not now" if "Sent" in folder else None
        for _ in range(2):
            output = self.inbox("try", self.draft)
            self.assertNotIn(COPIED, output)
            self.assertIn("\nyou: your Sent folder couldn't be read (the server didn't open \"Sent Messages\" (not "
                          "now)), so it isn't known to whom you wrote, and an answer of yours can be missing.\n",
                          output)
            self.assertIn("in the rule [Menus], and your Sent folder couldn't be read).\n", output)
        self.server.happens.clear()
        first = self.inbox("try", self.draft)
        self.assertNotIn(COPIED, first)
        self.assertNotIn("couldn't be read", first)
        self.assertEqual(self.kept(), {subject: [["menu.pdf", *read]] for subject, read in (
            ("The menu", ("application/pdf", PDF)), ("Odd menu", ("application/pdf", PDF)), ("A menu", ("", b"")))})
        self.assertIn(f"you wrote to it on 1 day, on {ago(100):%Y-%m-%d}. Claude looked first\n", first)
        self.assertIn(f"(0 of 1 files read: {NEVER.format('Menus')})\n", first)
        self.server.commands.clear()
        again = self.inbox("try", self.draft)
        self.assertIn(COPIED, again)
        self.assertEqual(self.server.commands, [])
        said = [re.search(r"^What is in quotes.*^Files: .*?$", output, re.M | re.S)[0] for output in (first, again)]
        self.assertEqual(*said)

    def test_a_message_that_cannot_be_read_has_nothing_downloaded_again(self):
        self.add("Slow menu", more="Content-Type: text/html\r\n", body="<a " * 17_000)
        self.write("rules.md", self.READING)
        self.assertIn("reading it took more than 1 seconds", self.inbox("try", INBOX_READ_SECONDS="1"))
        self.assertIn(COPIED, self.inbox("try", INBOX_READ_SECONDS="1"))

    def test_a_message_without_a_file_has_nothing_downloaded_again(self):
        self.add("The menu")
        self.inbox("try")
        self.assertIn(COPIED, self.inbox("try", self.draft))

    def test_a_message_from_before_the_days_has_nothing_downloaded_again(self):
        self.add("The menu", files=self.MENU, hours=5 * 24)
        self.inbox("try")
        self.assertIn(COPIED, self.inbox("try", self.draft, "--days", 2))
        self.assertNotIn(COPIED, self.inbox("try", self.draft))
