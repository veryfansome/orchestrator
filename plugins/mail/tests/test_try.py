import base64
import json
import os
import re
import signal
import ssl
import subprocess
import sys
import time
from datetime import timedelta, timezone
from unittest import mock

from home import ADDRESS, LOOKED, NEVER, PASSWORD, PDF, PLUGIN, MailTest, ago, group
import imap
import smtp
from fake_imap import CONFIRMS, GMAIL, ICLOUD, line_each, make_certificate, one_line, server_lines

FILTERED, TRASHED = "Would be filtered, and still in the inbox", "Would be filtered, and in the Trash"
SUSPICIOUS, FLAGGED, UNSURE, NOT_JUDGED = "Suspicious", "Would get a flag", "Unsure", "Not judged"
TO_FOLDER, ELSEWHERE = "Would go to a folder, and still in the inbox", "In a folder, and the rules say something else"
LEFT_IN_TRASH, STAYS = "In the Trash, and no rule would filter them", "Would stay in the inbox"
AS_THEY_SAY, WITH_FILES = "In a folder, as the rules say", "Other emails with files"
NOW, NOW_TRASHED = "Would now be filtered, and still in the inbox", "Would now be filtered, and in the Trash"
NO_LONGER, NOW_TO_FOLDER = "Would no longer be filtered", "Would now go to a folder"
NOW_SUSPICIOUS, OTHER, NOT_COMPARED = "Would now be suspicious", "Other changes", "Couldn't be compared"

SALE = "## Sale\n- Subject: sale\n- Do: filter\n"
REST = "\n## Rest\n- Do: flag\n\nAnything urgent.\n"
TICKETS = "\n## Choir\n- Subject: your tickets\n- Do: keep\n- Folder: Tickets\n"
NOTHING_APPLIES = "Nothing applies these rules yet. mail-init --start <address> starts that.\n"


def subjects(lines):
    """The subjects of a group's lines, in order."""
    return [line.split('"')[3] for line in lines]


class TrialTest(MailTest):
    def test_the_first_rule_that_fits_decides(self):
        self.serve()
        self.write("rules.md", """## News
- Text: news
- Do: filter, keep

Newsletters.

## Orders
- Subject: order
- Do: keep

## Shop
- From: @shop.example
- Do: filter
""")
        self.claude(["PASS", "pass"], ["UNSURE", "unsure"])
        self.add("PASS news", sender="a@shop.example")
        self.add("UNSURE news", sender="b@shop.example")  # so that no earlier email has the other word
        self.add("Your order", sender="a@shop.example")
        output = self.inbox("try")
        self.assertEqual(subjects(group(output, FILTERED)), ["PASS news"])
        self.assertEqual(subjects(group(output, UNSURE)), ["UNSURE news"])
        self.assertEqual(group(output, STAYS), ['  1 × "" <a@shop.example>, newest "Your order"'])

    def test_a_trial_changes_nothing_in_the_mailbox(self):
        server = self.serve()
        self.write("rules.md", SALE + REST)
        self.claude(["", "flag"])
        self.add("Winter sale")
        self.add("Hello", flags=["\\Flagged"])
        self.add("Old sale", folder="Deleted Messages", flags=["\\Seen"])
        server.folders["Filtered"] = []
        self.add("Summer sale", folder="Filtered")
        self.assertEqual(subjects(group(self.inbox("try"), TRASHED)), ["Old sale"])
        verbs = {" ".join(command.split()[:2 if command.startswith("UID") else 1]) for command in server.commands}
        self.assertEqual(verbs, {"CAPABILITY", "LOGIN", "LIST", "EXAMINE", "UID SEARCH", "UID FETCH", "LOGOUT"})
        self.assertEqual([[sorted(message["flags"]) for message in folder] for folder in server.folders.values()],
                         [[[], ["\\Flagged"]], [["\\Seen"]], [[]]])

    def test_without_a_marked_trash_the_inbox_is_read_alone(self):
        server = self.serve()
        self.write("rules.md", SALE)
        server.marks = {}
        self.add("Winter sale")
        self.add("Old sale", folder="Deleted Messages")
        output = self.inbox("try")
        self.assertIn("you: no folder is marked as the Trash", output)
        self.assertEqual((subjects(group(output, FILTERED)), group(output, TRASHED)), (["Winter sale"], []))

    def test_the_days_are_exact_on_a_server_whose_day_is_the_one_before(self):
        server = self.serve()
        self.write("rules.md", SALE)
        inside = ago(23.9)
        just_before_midnight = -min(inside.hour * 60 + inside.minute + 1, 24 * 60 - 1)  # the day before, at any hour
        for minutes in (just_before_midnight, -8 * 60, 14 * 60):
            server.zone = timezone(timedelta(minutes=minutes))
            server.folders["INBOX"].clear()
            self.add("Inside sale", hours=23.9)
            self.add("Outside sale", hours=24.1)
            with self.subTest(minutes):
                self.assertEqual(subjects(group(self.inbox("try", "--days", 1, "--download"), FILTERED)),
                                 ["Inside sale"])

    def test_an_unknown_certificate_is_refused_before_the_password_is_sent(self):
        server = self.serve()
        self.write("rules.md", SALE)
        other, _ = make_certificate(self.home)
        output = self.inbox("try", exit=1, SSL_CERT_FILE=str(other))
        self.assertIn("you: the certificate of localhost can't be verified", output)
        self.assertEqual(server.commands, [])

    def test_the_certificates_are_those_of_macos(self):
        """Python from python.org has none of its own, and the other tests bring theirs."""
        with mock.patch.dict(os.environ), mock.patch.object(imap.store, "password", return_value="x"), \
                mock.patch.object(ssl, "create_default_context", side_effect=ValueError("far enough")) as context:
            os.environ.pop("SSL_CERT_FILE", None)
            with self.assertRaisesRegex(imap.Trouble, "far enough"), \
                    imap.connect({"name": "you", "address": ADDRESS, "host": "imap.example"}):
                pass
        context.assert_called_once_with(cafile="/etc/ssl/cert.pem")

    def test_what_is_malformed_stays_with_its_message(self):
        server = self.serve()
        self.write("rules.md", "## Sale\n- Text: sale\n- Do: filter\n")
        self.add("Normal sale")
        self.add("Odd sale", more="Date: yesterday?\r\nMessage-ID: <@>\r\nContent-Type: text/plain; charset=x-odd\r\n")
        self.add("Two senders", sender="<a@example.com> <b@example.com>")
        self.add("Slow", more="Content-Type: text/html\r\n", body="<a " * 17_000)
        output = self.inbox("try", INBOX_READ_SECONDS="1")
        self.assertEqual(sorted(subjects(group(output, FILTERED))), ["Normal sale", "Odd sale"])
        failed = {line.split('"')[3]: line.split('"')[5] for line in group(output, NOT_JUDGED)}
        self.assertEqual(failed, {"Two senders": "sender can't be read",
                                  "Slow": "reading it took more than 1 seconds"})

    def test_what_the_keychain_says(self):
        self.serve()
        self.write("rules.md", SALE)
        command = f"security add-generic-password -U -s orchestrator-mail -a {ADDRESS} -w"
        for keychain, reason, has_command in [
                ({}, "there is no password for it in the keychain", True),
                ({"items": {ADDRESS: PASSWORD}, "fail": "locked"}, "User interaction is not allowed", False),
                ({"items": {ADDRESS: PASSWORD}, "fail": "silence"}, "no answer in 1 seconds", False)]:
            with self.subTest(reason):
                self.keychain(**keychain)
                output = self.inbox("try", exit=1, INBOX_KEYCHAIN_SECONDS="1")
                self.assertIn(reason, output)
                self.assertEqual(command in output, has_command)

    def test_a_refused_password_leaves_the_other_account_and_is_not_shown(self):
        server = self.serve("work", "you")
        self.write("rules.md", SALE)
        self.add("Winter sale")
        server.passwords["work@example.com"] = "another"
        output = self.inbox("try", exit=1)
        self.assertIn("work: the server refused the password (", output)
        self.assertEqual(subjects(group(output, FILTERED)), ["Winter sale"])
        self.assertNotIn(PASSWORD, output)
        self.keychain(items={"work@example.com": "pässword", ADDRESS: PASSWORD})
        output = self.inbox("try", exit=1)
        self.assertIn("work: the password in the keychain can't be an app-specific one", output)
        self.assertNotIn("pässword", output)

    def test_the_groups_and_the_numbers(self):
        self.serve()
        self.write("rules.md", SALE.replace("- Do: filter", "- Do: filter\n- After: 1 day")
                   + "\n## News\n- Subject: news\n- Do: filter, flag, keep\n\nNewsletters.\n"
                   "\n## Board\n- Subject: news\n- Do: flag, keep\n\nThe board.\n")
        self.claude(["Bad news", "filter"], ["Good news", "flag"], ["Odd news", "unsure"], ["Broken news", "exit"],
                    ["Dull news", "pass"], ["", "keep"])
        self.add("Winter sale", hours=1)
        self.add("Spring sale", hours=2, flags=["\\Flagged"])
        self.add("Bad news", hours=3, folder="Deleted Messages")
        self.add("Good news", hours=4, flags=["\\Answered"])
        self.add("Good news again", hours=5, folder="Deleted Messages")
        for hours, subject in enumerate(["Odd news", "Broken news", "Dull news", "Lunch", "Dinner"], 6):
            self.add(subject, hours=hours)
        self.add("Bill", hours=0.5, sender="Ann <ann@example.org>")
        self.add("Old lunch", hours=21, folder="Deleted Messages")
        output = self.inbox("try", "--days", 2)
        titles = [line.rpartition(" (")[0] for line in output.split("\n") if line.endswith(")") and line[0] not in " 0123456789"]
        self.assertEqual(titles, [FILTERED, UNSURE, NOT_JUDGED, FLAGGED, TRASHED, LEFT_IN_TRASH, STAYS])
        self.assertEqual({title: subjects(group(output, title)) for title in titles[:5]}, {
            FILTERED: ["Winter sale", "Spring sale"], UNSURE: ["Odd news"], NOT_JUDGED: ["Broken news"],
            FLAGGED: ["Good news again", "Good news"], TRASHED: ["Bad news"]})
        self.assertEqual(group(output, STAYS), ['  3 × "Priya Natarajan" <priya@example.org>, newest "Dull news"',
                                                '  1 × "Ann" <ann@example.org>, newest "Bill"'])
        self.assertEqual(group(output, LEFT_IN_TRASH), ['  1 × "Priya Natarajan" <priya@example.org>, newest "Old lunch"'])
        winter, spring = group(output, FILTERED)
        self.assertTrue(winter.endswith('"Winter sale"  [Sale]  (after 1 day)'), winter)
        self.assertTrue(spring.endswith('"Spring sale"  [Sale]  (flagged)  (after 1 day)'), spring)
        self.assertIn("[News]  \"as the stand-in was told\"  (in the Trash)", group(output, TRASHED)[0])
        self.assertIn("(answered)", group(output, FLAGGED)[1])
        self.assertIn("6 messages to judge with claude-test, 0 of them answered before\n", output)
        self.assertIn("12 messages in 2 days, 6 a day: 2 by a plain rule, 5 judged (1 unsure), 1 not judged, "
                      "4 that no rule reached.\n9 calls to Claude, ", output)
        self.assertIn("s each, $0.08 at list price.", output)

    def test_what_was_decided_after_a_second_look(self):
        """What ends as it is now has a line of its own then, wherever it is. With a draft, what differs says it too."""
        self.serve()
        policy = "## News\n- Subject: news\n- Do: filter, keep\n\nWhat I read.\n"
        self.write("rules.md", policy)
        self.claude(["Filter this", "filter"], ["Keep this", "keep"], ["", "unsure"])
        self.server.folders["Filtered"] = []
        for number, (subject, folder, earlier) in enumerate((
                ("Dull news", "INBOX", "Keep this"), ("Thrown news", "Deleted Messages", "Keep this"),
                ("Old news", "Filtered", "Filter this"), ("Odd news", "INBOX", ""))):
            sender = f"{number}@example.org"
            self.add(subject, hours=number + 1, folder=folder, sender=sender)
            if earlier:
                self.add(earlier, hours=30, sender=sender)
        output = self.inbox("try")
        remark = "(after a look at 1 earlier email)"
        lines = group(output, "Decided after a second look, and as it is now")
        self.assertEqual(sorted(subjects(lines)), ["Dull news", "Old news", "Thrown news"])
        self.assertEqual([line for line in lines if not line.endswith(f'  {remark}')], [])
        self.assertTrue(group(output, UNSURE)[0].endswith("  (no earlier email was found)"), output)
        self.assertLess(output.index(f"\n{STAYS} ("), output.index("\nDecided after a second look"))
        self.write("rules.md", SALE.replace("sale", "news"))
        output = self.inbox("try", self.write("draft.md", policy))
        self.assertEqual([line.endswith(f'  {remark}') for line in group(output, NO_LONGER)
                          if "Odd news" not in line], [True, True], output)

    def test_words_from_mail_are_shown_as_one_harmless_line(self):
        self.serve()
        self.write("rules.md", REST)
        bad = "A\u202eB\u200b\x1b[31m\x07C\" [Rest] \"D"
        word = "=?utf-8?b?" + base64.b64encode(f"{bad}\nE".encode()).decode() + "?="
        self.claude(["", "flag"], why=bad + "\nE" + "x" * 200)
        self.add(word, sender=f"{word} <a@example.org>")
        found = group(self.inbox("try"), FLAGGED)
        harmless = "AB[31mC' [Rest] 'D E"
        self.assertEqual(len(found), 1)
        self.assertIn(f'"{harmless}" <a@example.org>  "{harmless}"  [Rest]  "{harmless}xxx', found[0])
        self.assertEqual(len(found[0].split('"')[5]), 120)

    def test_an_error_in_the_file_ends_the_trial_before_it_connects(self):
        server = self.serve()
        self.write("rules.md", "## Sale\n- Subject: sale\n\n## Rest\n- Do: flag\n")
        output = self.inbox("try", exit=1)
        self.assertEqual(output, 'rules.md, line 1: "Sale" has no "Do"\nrules.md, line 4: "Rest" fits every message and '
                         "has no policy; add a From, To, List, Subject or Text\n")
        self.assertEqual(server.commands, [])

    def test_without_accounts_the_file_alone_is_checked(self):
        self.write("rules.md", SALE + REST)
        self.assertEqual(self.inbox("try"), "There are no accounts, so only the file was checked. It has 2 rules and no "
                         f"errors.\n{NOTHING_APPLIES}")
        self.assertIn("No accounts yet.", self.inbox("check"))
        self.assertIn("a number from 1 to 365", self.inbox("try", "--days", 0, exit=2))
        self.write("config.json", "{")
        self.assertIn("config.json can't be read", self.inbox("try", exit=1))
        self.assertIn("config.json can't be read", self.inbox("check", exit=1))

    def test_the_review_dates_that_it_read(self):
        """For a draft its own. Without any there is no such line, as the test above has it."""
        rules = SALE + "- Review: 2027-08-20, ask whether I buy there\n" + TICKETS + "- Review: next summer\n"
        self.write("rules.md", rules)
        self.assertTrue(self.inbox("try").startswith(
            'Reviews: "Sale" on 2027-08-20, "Choir" now, since "next summer" can\'t be read.\nThere are no accounts, '))
        draft = self.write("draft.md", rules.replace("next summer", "2027-09-01, ask who leads it"))
        self.assertIn('\n\nReviews: "Sale" on 2027-08-20, "Choir" on 2027-09-01.\nThere are no accounts, ',
                      self.inbox("try", draft))

    def test_whom_a_rule_means_that_names_a_note(self):
        """For a draft its own. Without such a rule there is no such line, as the test of the file alone has it."""
        self.note("orgs/lakeside-singers.md", "- Name: Lakeside Singers")
        self.note("people/dana-whitlock.md", "- Email: dana@example.org", "- Org: Lakeside Singers")
        self.note("people/tobias-lind.md", "- Org: Lakeside Singers")
        rules = SALE + "\n## Choir\n- From: orgs/lakeside-singers.md\n- Do: keep\n"
        self.write("rules.md", rules)
        said = "[Choir] orgs/lakeside-singers.md: 1 address, none in people/tobias-lind.md\n"
        self.assertTrue(self.inbox("try").startswith(f"{said}There are no accounts, "))
        self.assertTrue(self.inbox("check").endswith(f"\nRules: 2, 0 of them with a policy\n  {said}{NOTHING_APPLIES}"))
        draft = self.write("draft.md", rules.replace("orgs/lakeside-singers", "people/dana-whitlock"))
        self.assertIn("\n\n[Choir] people/dana-whitlock.md: 1 address\nThere are no accounts, ",
                      self.inbox("try", draft))


class ServerTest(MailTest):
    def test_a_server_that_puts_the_uid_last_and_news_between(self):
        server = self.serve()
        server.uid_last = True
        self.write("rules.md", "## Raffle\n- Text: raffle\n- Do: filter\n")
        for number in range(3):
            self.add(f"Number {number}", hours=number + 1, body="Winter raffle" if number else "Hi")
        output = self.inbox("try")
        self.assertEqual(subjects(group(output, FILTERED)), ["Number 1", "Number 2"])
        self.assertIn("3 messages in 7 days", output)

    def test_what_was_not_delivered_is_not_judged(self):
        server = self.serve()
        self.write("rules.md", "## Raffle\n- Text: raffle\n- Do: filter\n")
        for number in range(25):
            self.add(f"Number {number}", hours=number + 1, body="Winter raffle")
        server.withheld, server.batches = {"Number 3"}, 1
        output = self.inbox("try", exit=1)
        self.assertEqual(subjects(group(output, FILTERED)), [f"Number {n}" for n in range(20) if n != 3])
        failed = {line.split('"')[3]: line.split('"')[5] for line in group(output, NOT_JUDGED)}
        self.assertEqual(sorted(failed), sorted(f"Number {n}" for n in (3, 20, 21, 22, 23, 24)))
        self.assertEqual(failed["Number 3"], "the server didn't send it")
        self.assertIn("no connection to localhost", failed["Number 24"])
        self.assertIn("you: no connection to localhost", output)
        server.withheld, server.removed, server.batches = set(), {"Number 3"}, None
        output = self.inbox("try")
        self.assertEqual((len(group(output, FILTERED)), group(output, NOT_JUDGED)), (24, []))
        self.assertIn("24 messages in 7 days", output)

    def test_check(self):
        server = self.serve("work", "you")
        self.write("rules.md", SALE + REST)
        for offers, can_move in [("IMAP4rev1 MOVE UIDPLUS", "yes (UIDPLUS)"), ("IMAP4rev1 MOVE", "no")]:
            server.offers = offers
            output = self.inbox("check", exit=can_move == "no")
            self.assertIn(f"you (localhost:{server.port}): signed in\n  Can move single messages: {can_move}\n"
                          f'  Trash: "Deleted Messages"\n  Sent: none is marked, so it isn\'t known to whom you wrote\n'
                          f"  Offers: {offers}\n", output)
            self.assertEqual("so mail can't be moved" in output, can_move == "no")
        server.offers, server.folders["Filtered"], server.marks["Filtered"] = "IMAP4rev1 UIDPLUS", [], "\\Junk"
        self.assertIn('mail can\'t be moved to "Filtered", which is the server\'s own folder',
                      self.inbox("check", exit=1))
        output = self.inbox("check", "You@example.com", exit=1)
        self.assertNotIn("work (", output)
        self.assertNotIn(NOTHING_APPLIES, output)
        self.assertIn("ann@example.org isn't set up", self.inbox("check", "ann@example.org", exit=1))
        server.passwords["work@example.com"], server.marks = "another", {}
        output = self.inbox("check", exit=1)
        self.assertIn(f"work (localhost:{server.port}): the server refused the password", output)
        self.assertIn("  Trash: none is marked, so inbox try goes without it\n", output)
        self.assertRegex(output, r"Judge: claude-test answered in \d\.\d s\nNotes: none\nRules: 2, 1 of them with a policy\n"
                         + NOTHING_APPLIES)
        for layout, names in (({"INBOX": "", "Sent": "\\Sent", "Sent Messages": "\\Sent"}, '"Sent", "Sent Messages"'),
                              (ICLOUD, '"Sent Messages"'), (GMAIL, '"[Gmail]/Sent Mail"')):
            server.lay_out(layout)
            self.assertIn(f"\n  Sent: {names}\n", self.inbox("check", "you@example.com"))
        server.happens["EXAMINE"] = lambda folder: "NO not now" if "Sent" in folder else None
        self.assertIn('\n  Sent: "[Gmail]/Sent Mail", which can\'t be read (the server didn\'t open "[Gmail]/Sent '
                      'Mail" (not now)), so it isn\'t known to whom you wrote\n', self.inbox("check", ADDRESS))
        server.happens.clear()
        note = self.home / ".orchestrator" / "memory-extended" / "people" / "priya-natarajan.md"
        note.parent.mkdir(parents=True)
        note.write_text("# Priya Natarajan\n" + "The neighbour. " * 100)
        server.passwords["work@example.com"] = PASSWORD
        self.assertIn("\nNotes: 2 KB on people and orgs\n", self.inbox("check"))
        asked = len(self.recorded("claude.jsonl"))
        self.write("rules.md", SALE.replace("- Do: filter\n", "") + REST)
        self.assertTrue(self.inbox("check", exit=1).endswith(
            "\nJudge: not asked, since the rules can't be read\nrules.md, line 1: \"Sale\" has no \"Do\"\n"))
        self.assertEqual(len(self.recorded("claude.jsonl")), asked)
        self.write("rules.md", SALE + REST)
        self.claude(["", "exit"])
        self.assertIn("Judge: claude-test can't be asked: Claude gave no valid answer: claude: something broke\n",
                      self.inbox("check", exit=1))


class ConfirmsTest(MailTest):
    """What `inbox check` says on how the server confirms senders, by its newest 20 emails."""
    UNKNOWN = "not known of this server, so attachments stay closed and no address is brought up. "
    TOO_FEW = "No name says it on nine in ten of {}, so look again after more mail"

    def setUp(self):
        super().setUp()
        self.serve()
        self.write("rules.md", SALE)

    def fill(self, *lines, domains=5, hours=10):
        """Put an email into the inbox for each function that gives the server's lines for a domain, the oldest first."""
        for number, give in enumerate(lines):
            domain = f"d{number % domains}.example"
            self.add(f"Email {number}", hours=hours - number / 100, sender=f"ann@{domain}", lines=give(domain))

    def begin_again(self, **account):
        self.server.folders["INBOX"].clear()
        self.set_account(**account)

    def proposal(self, name, on, of="the newest 20 emails"):
        return (f'"{name}" says it on {on} of {of}. If that is your provider\'s, add "confirms": "{name}" to the account in '
                "config.json")

    def said(self):
        return re.search("^  Confirms senders: (.*)$", self.inbox("check"), re.M)[1]

    def test_with_a_name_that_is_known(self):
        self.assertEqual(self.said(), "no email of the last 30 days to tell by")
        self.add("Old", hours=24 * 31)
        self.add("From myself", sender=ADDRESS, lines="")
        self.assertEqual(self.said(), "no email of the last 30 days to tell by")
        self.fill(*[server_lines] * 10, *[lambda _: ""] * 10)
        self.assertEqual(self.said(), "on 10 of the newest 20 emails")
        self.add("Without a word", lines="")
        self.assertEqual(self.said(), f"on 9 of the newest 20 emails. {self.TOO_FEW.format('them')}")

    def test_a_name_is_proposed(self):
        def by_machine(layout):
            return [lambda domain, number=number: server_lines(domain, "fail" if number % 2 else "pass", layout,
                                                               f"m{number % 7}.{CONFIRMS}") for number in range(20)]
        for lines, name in (([server_lines] * 20, "mx.club.example"), (by_machine(one_line), CONFIRMS),
                            ([lambda domain: server_lines(domain, layout=line_each)] * 20, CONFIRMS),
                            (by_machine(line_each), CONFIRMS)):
            self.begin_again(confirms=None)
            self.fill(*lines)
            self.assertEqual(self.said(), self.UNKNOWN + self.proposal(name, 20))
        self.set_account(confirms="another.example")
        self.assertEqual(self.said(), f"on 0 of the newest 20 emails. {self.proposal(CONFIRMS, 20, 'them')}")

    def test_when_none_is_proposed(self):
        few = f"{self.UNKNOWN}There are too few emails of the last 30 days to tell more"
        none = f"{self.UNKNOWN}It writes no lines on senders that can be used here"
        without_spf = lambda domain: one_line([f"dmarc=pass header.from={domain}"])
        silent = lambda _: ""
        for lines, domains, said in [
                ([server_lines] * 19, 5, few), ([server_lines] * 20, 4, few), ([silent] * 20, 5, none),
                ([without_spf] * 20, 5, none), 
                ([silent] * 3 + [server_lines] * 17, 5, self.UNKNOWN + self.TOO_FEW.format("the newest 20 emails")),
                ([silent] * 2 + [server_lines] * 18, 5, self.UNKNOWN + self.proposal("mx.club.example", 18))]:
            self.begin_again(confirms=None)
            self.fill(*lines, domains=domains)
            self.assertEqual(self.said(), said)

    def test_a_server_that_changed_its_name(self):
        """The newest 20 emails count, so it's right on the day of the change, and right after `confirms` is set."""
        self.fill(*[lambda domain: server_lines(domain, name="old.example")] * 30, hours=50)
        self.fill(*[server_lines] * 20)
        self.set_account(confirms="old.example")
        self.assertEqual(self.said(),
                         f"on 0 of the newest 20 emails. {self.proposal('mx.club.example', 20, 'them')}")
        self.set_account(confirms=" MX.Club.example ")
        self.assertEqual(self.said(), "on 20 of the newest 20 emails")

    def test_the_newest_are_looked_for_where_the_job_and_the_user_put_them(self):
        """The notice counts all new mail. So the check has to say the same when little of it is still in the inbox."""
        self.start()
        self.write("rules.md", "## Email\n- Subject: email\n- Do: keep\n- Folder: Tickets\n" + SALE)
        self.fill(*[lambda domain: server_lines(domain, name="old.example")] * 30, hours=50)
        for subject, folder, number in ("Email", "INBOX", 10), ("Winter sale", "INBOX", 5), ("Thrown away", "Deleted Messages", 5):
            for at in range(number):
                domain = f"d{at % 5}.example"
                self.add(f"{subject} {at}", hours=1 - at / 100, sender=f"ann@{domain}", folder=folder)
        self.inbox("run")
        self.assertEqual({name: len(self.server.folders[name]) for name in ("INBOX", "Tickets", "Filtered")},
                         {"INBOX": 30, "Tickets": 10, "Filtered": 5})
        self.set_account(confirms="old.example")
        self.assertEqual(self.said(),
                         f"on 0 of the newest 20 emails. {self.proposal('mx.club.example', 20, 'them')}")

    def test_a_look_that_fails_is_said_and_no_more(self):
        self.server.happens["SEARCH"] = lambda _: "NO not now"
        self.assertEqual(self.said(), "that can't be looked at now (the server didn't search (not now))")

    def test_a_value_that_names_no_server(self):
        for key in ("confirms", "smtp"):
            for value in ("", "  ", 5, ["club.example"], {}):
                with self.subTest(key, value=value):
                    self.set_account(**{key: value})
                    self.assertIn("config.json has a value that isn't text, or an empty one", self.inbox("check", exit=1))
            self.set_account(**{key: None})

    def test_what_a_host_is_known_by(self):
        icloud = ("icloud.com", ("icloud.com", "me.com", "mac.com"), "iCloud")
        for host, more, known in [("imap.mail.me.com", {}, icloud), ("IMAP.Gmail.com:993", {}, ("google.com", (), "")),
                                  ("imap.club.example", {}, ("", (), "")),
                                  ("imap.club.example", {"confirms": " Club.Example"}, ("club.example", (), "")),
                                  ("imap.mail.me.com", {"confirms": "new.example"}, ("new.example", *icloud[1:]))]:
            self.assertEqual(imap.confirming({"host": host, **more}), known)


class SendsTest(MailTest):
    def test_as_whom_and_whether_it_works(self):
        """What is wrong there is said and no more, since mail is sorted without it."""
        self.serve()
        self.write("rules.md", SALE)

        def said(exit=0):
            return re.search("^  Confirms senders: .*\n  Sends: (.*)$", self.inbox("check", exit=exit), re.M)[1]
        self.assertEqual(said(), "no, since it isn't known which server sends mail for you. Your provider's help names it. Add "
                         f'"smtp": "<server>:587" to that account in {self.store / "config.json"}')
        self.send_by()
        self.assertEqual(said(), 'as "Priya Nair" <you@example.com>, through localhost')
        for name in (None, ""):
            self.set_account(sender=name)
            self.assertEqual(said(), "as you@example.com, through localhost")
        self.assertEqual(self.smtp.took, [])
        self.smtp.passwords = {}
        self.assertEqual(said(), "no, since localhost refused the password (5.7.8 no, neither ... nor ...)")
        self.server.offers = "IMAP4rev1"
        self.assertIn("no, since", said(exit=1))  # by the rule that moves mail

    def test_which_server_sends(self):
        """The password goes there, so one provider's must not get to the other. What the user has set goes first."""
        for host, more, server in [("imap.mail.me.com", {}, ("smtp.mail.me.com", "587")),
                                   ("IMAP.Gmail.com:993", {}, ("smtp.gmail.com", "587")),
                                   ("imap.club.example", {"smtp": "smtp.club.example"}, ("smtp.club.example", "587")),
                                   ("imap.club.example", {"smtp": "smtp.club.example:2525"}, ("smtp.club.example", "2525")),
                                   ("imap.mail.me.com", {"smtp": "new.example:587"}, ("new.example", "587"))]:
            self.assertEqual(smtp.server({"name": "you", "host": host, **more}), server)


class PlacesTest(MailTest):
    """The inbox, the Trash and the folders that the job moves mail to."""

    def setUp(self):
        super().setUp()
        self.serve()
        self.start()
        self.write("rules.md", SALE + TICKETS)

    def test_what_the_job_moved_is_in_a_trial(self):
        self.add("Winter sale")
        self.add("Your tickets")
        self.add("Lunch")
        self.inbox("run")
        self.server.folders["Elsewhere"] = []
        self.add("Filed by hand sale", folder="Elsewhere")
        self.add("Your tickets, too", hours=2)
        self.add("Hello", hours=2, folder="Tickets")
        self.add("Your tickets, once more", hours=2, folder="Deleted Messages")
        output = self.inbox("try")
        titles = [line.rpartition(" (")[0] for line in output.split("\n") if line.endswith(")") and line[0] not in " 0123456789"]
        self.assertEqual(titles, [TO_FOLDER, ELSEWHERE, LEFT_IN_TRASH, AS_THEY_SAY, STAYS])
        self.assertEqual({title: subjects(group(output, title)) for title in titles[:2]},
                         {TO_FOLDER: ["Your tickets, too"], ELSEWHERE: ["Hello"]})
        self.assertTrue(group(output, TO_FOLDER)[0].endswith('[Choir]  (to "Tickets")'), output)
        self.assertTrue(group(output, ELSEWHERE)[0].endswith('[no rule]  (in "Tickets")'), output)
        self.assertEqual(len(group(output, AS_THEY_SAY)), 1)
        self.assertIn('  2 × "Priya Natarajan"', group(output, AS_THEY_SAY)[0])
        self.assertNotIn("Filed by hand", output)

        draft = self.write("draft.md", SALE.replace("sale", "summer sale") + TICKETS.replace("- Folder: Tickets\n", ""))
        output = self.inbox("try", draft)
        self.assertEqual({title: subjects(group(output, title)) for title in (NOW, NOW_TRASHED, NO_LONGER, NOW_TO_FOLDER)},
                         {NOW: [], NOW_TRASHED: [], NO_LONGER: ["Winter sale"], NOW_TO_FOLDER: []})
        self.assertIn('filter → keep  [no rule]  (in "Filtered")', group(output, NO_LONGER)[0])
        self.assertEqual(len(group(output, OTHER)), 3)
        self.assertIn('to "Tickets" → keep  [Choir]', group(output, OTHER)[0])

    def test_what_was_moved_by_command_is_in_a_trial_once(self):
        """The folder of the user's that it went to isn't read for it."""
        self.server.folders["Archive"] = []
        for subject in ("Winter sale", "Summer sale", "Autumn sale"):
            self.add(subject)
        self.add("Filed by hand", folder="Archive")
        self.inbox("run")
        for number, folder in ((1, "Archive"), (2, "inbox"), (3, "trash")):
            self.inbox("move", number, "--to", folder)
        output = self.inbox("try")
        self.assertEqual((subjects(group(output, FILTERED)), subjects(group(output, TRASHED))),
                         (["Summer sale"], ["Autumn sale"]))
        self.assertIn("\n2 messages in 7 days", output)

    def test_what_is_suspicious_comes_first_unless_it_is_in_its_folder(self):
        self.write("rules.md", SALE + "\n## News\n- Subject: news\n- Do: filter, keep\n- After: 1 day\n\nNewsletters.\n")
        self.claude(["Odd", "suspicious"], ["", "filter"], why="as told")
        self.add("Odd news from before", hours=3)
        self.inbox("run")
        self.assertEqual(self.there("Suspicious"), ["Odd news from before"])
        self.add("Odd news", hours=1)
        self.add("Odd news in the Trash", hours=2, folder="Deleted Messages")
        self.add("Dull news", hours=1)
        output = self.inbox("try")
        titles = [line.rpartition(" (")[0] for line in output.split("\n") if line.endswith(")") and line[0] not in " 0123456789"]
        self.assertEqual(titles, [SUSPICIOUS, FILTERED, AS_THEY_SAY])
        in_the_trash, in_the_inbox = group(output, SUSPICIOUS)
        self.assertTrue(in_the_trash.endswith('"Odd news in the Trash"  [News]  "as told"  (in the Trash)'), output)
        self.assertTrue(in_the_inbox.endswith('"Odd news"  [News]  "as told"'), output)
        self.assertTrue(group(output, FILTERED)[0].endswith('"Dull news"  [News]  "as told"  (after 1 day)'), output)
        self.assertIn('newest "Odd news from before"', group(output, AS_THEY_SAY)[0])

    def test_a_draft_that_adds_a_folder(self):
        self.write("rules.md", SALE + TICKETS.replace("- Folder: Tickets\n", ""))
        self.server.folders["Filtered"] = []
        self.add("Your tickets")
        self.add("Hello", folder="Filtered")
        self.add("Ticket sale", hours=2)
        draft = self.write("draft.md", "## Hello\n- Subject: hello\n- Do: filter\n\n## Sale\n- Subject: sale\n- Do: keep\n"
                           "- Folder: Sales\n" + TICKETS.replace("- Folder", "- After: 2 hours\n- Folder"))
        output = self.inbox("try", draft)
        self.assertEqual({title: subjects(group(output, title)) for title in (NOW, NOW_TRASHED, NO_LONGER, NOW_TO_FOLDER, OTHER)},
                         {NOW: [], NOW_TRASHED: [], NO_LONGER: ["Ticket sale"], NOW_TO_FOLDER: ["Your tickets"],
                          OTHER: ["Hello"]})
        self.assertTrue(group(output, NOW_TO_FOLDER)[0].endswith('keep → to "Tickets"  [Choir]  (after 2 hours)'), output)
        self.assertIn('filter → to "Sales"', group(output, NO_LONGER)[0])
        self.assertTrue(group(output, OTHER)[0].endswith('keep → filter  [Hello]  (in "Filtered")'), output)

    def test_the_last_line_says_whether_the_rules_are_applied(self):
        self.serve("work", "you")
        self.assertEqual(self.inbox("try").split("\n")[-2] + "\n", NOTHING_APPLIES)
        self.start("you")
        stopped = "The job is stopped, so nothing applies these rules. mail-init --start goes on."
        self.assertEqual(self.inbox("try").split("\n")[-2], stopped)
        self.assertEqual(self.inbox("check").split("\n")[-2], stopped)
        plist = self.home / "Library" / "LaunchAgents" / "io.github.veryfansome.orchestrator.mail.plist"
        plist.parent.mkdir(parents=True)
        plist.write_text("")
        self.assertEqual(self.inbox("try").split("\n")[-2], "The job applies rules.md to new mail of you, and not of work. "
                         "mail-init --start <address> starts that.")
        self.start()
        self.assertEqual(self.inbox("check").split("\n")[-2], "The job applies rules.md to new mail of work and you.")


class JudgingTest(MailTest):
    """What is asked, and what is kept of it."""

    def setUp(self):
        super().setUp()
        self.serve()
        self.write("rules.md", "## News\n- Subject: news\n- Do: filter, keep\n\nNewsletters.\n" + REST)

    def test_claude_down_is_one_line(self):
        self.claude(["", "exit"])
        for number in range(30):
            self.add(f"News {number}")
        self.add("Two senders", sender="<a@example.com> <b@example.com>")
        output = self.inbox("try", exit=1)
        self.assertIn("30 messages weren't judged, because Claude couldn't be reached (Claude gave no valid answer: "
                      "claude: something broke). Answers so far are kept, and a trial without --fresh uses them.\n", output)
        self.assertEqual(subjects(group(output, NOT_JUDGED)), ["Two senders"])
        self.assertLess(len(self.recorded("claude.jsonl")), 10)

    def test_a_trial_that_was_cut_off_goes_on_where_it_stopped(self):
        self.claude(["", "keep"])
        for number in range(40):
            self.add(f"News {number}")
        trial = subprocess.Popen([sys.executable, str(PLUGIN / "bin" / "inbox"), "try"], env=self.environment(),
                                 stdout=subprocess.PIPE, text=True)
        while len(self.recorded(".orchestrator/mail/answers.jsonl")) < 5:
            self.assertIsNone(trial.poll())
            time.sleep(0.01)
        trial.send_signal(signal.SIGKILL)
        self.assertIn("40 messages to judge with claude-test, 0 of them answered before", trial.communicate()[0])
        time.sleep(0.5)  # for the calls that were open
        saved, asked = len(self.recorded(".orchestrator/mail/answers.jsonl")), len(self.questions())
        self.assertLess(asked, 40)
        output = self.inbox("try")
        self.assertIn(f"40 messages to judge with claude-test, {saved} of them answered before", output)
        self.assertEqual(len(self.questions()), asked + 40 - saved)

    def test_ctrl_c_ends_a_trial_without_further_calls(self):
        self.claude(["", "silence"])
        for number in range(20):
            self.add(f"News {number}")
        trial = subprocess.Popen([sys.executable, str(PLUGIN / "bin" / "inbox"), "try"], env=self.environment(),
                                 stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, start_new_session=True,
                                 # A shell that runs the tests in the background has them ignore Ctrl-C.
                                 preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))
        while len(self.recorded("claude.jsonl")) < 8:
            self.assertIsNone(trial.poll())
            time.sleep(0.05)
        os.killpg(trial.pid, signal.SIGINT)  # as a terminal does, so to the open calls too
        self.assertIn("inbox: stopped. Answers so far are kept, and a trial without --fresh uses them.", trial.communicate(timeout=20)[1])
        self.assertEqual((trial.returncode, len(self.recorded("claude.jsonl"))), (130, 8))

    def test_a_question_is_asked_again_when_it_changed(self):
        self.claude(["Subject: News", "keep"], ["", "flag"])
        self.add("News")
        self.add("Lunch")
        self.inbox("try")
        self.assertEqual(len(self.questions()), 2)
        with open(self.store / "answers.jsonl", "a") as f:
            f.write("not JSON\n[]\n{\"question\": 1}\n")
        for name, note in (("people/priya-natarajan.md", "The neighbour"), ("orgs/rowing-club.md", "Tuesdays at 19:00")):
            path = self.home / ".orchestrator" / "memory-extended" / name
            path.parent.mkdir(parents=True)
            path.write_text(f"# A name\n\n## Notes\n- {note}\n")
        self.assertIn("2 of them answered before", self.inbox("try"))
        self.assertEqual(len(self.questions()), 2)
        self.write("rules.md", (self.store / "rules.md").read_text().replace("Newsletters.", "Newsletters, not bills."))
        self.inbox("try")
        self.assertEqual(len(self.questions()), 3)
        self.assertIn("Newsletters, not bills.", self.questions()[2])
        self.assertRegex(self.questions()[2], r"orgs/rowing-club\.md:[\s\S]*Tuesdays at 19:00[\s\S]*"
                         r"people/priya-natarajan\.md:[\s\S]*The neighbour[\s\S]*</notes>")
        self.inbox("try", "--fresh")
        self.assertEqual(len(self.questions()), 5)

    def test_fresh_answers_show_no_difference_by_chance(self):
        self.claude(["", "another"])
        for number in range(3):
            self.add(f"News {number}")
            self.add(f"Lunch {number}")
        draft = self.write("draft.md", (self.store / "rules.md").read_text().replace("Newsletters.", "News."))
        output = self.inbox("try", draft, "--fresh")
        self.assertEqual(sorted(subjects(group(output, NO_LONGER))), ["News 0", "News 1", "News 2"])
        self.assertEqual([group(output, title) for title in (NOW, OTHER, NOT_COMPARED)], [[], [], []])
        self.assertEqual(len(self.questions()), 9)


class DraftTest(MailTest):
    def setUp(self):
        super().setUp()
        self.serve()
        self.rules = SALE + "\n## News\n- Subject: news\n- Do: filter, keep\n\nNewsletters.\n"
        self.write("rules.md", self.rules)
        self.claude(["Newsletters and clubs", "keep"], ["", "filter"])

    def draft(self, old, new):
        return self.write("draft.md", self.rules.replace(old, new))

    def test_shows_the_changed_lines_and_what_they_would_do(self):
        self.add("Winter sale")
        self.add("Winter raffle")
        self.add("Old raffle", folder="Deleted Messages")
        self.add("Lunch")
        output = self.inbox("try", self.draft("- Subject: sale", "- Subject: raffle"))
        self.assertIn("\n ## Sale\n-- Subject: sale\n+- Subject: raffle\n - Do: filter\n", output)
        titles = [line.rpartition(" (")[0] for line in output.split("\n") if line.endswith("(1)")]
        self.assertEqual(titles, [NOW, NOW_TRASHED, NO_LONGER])
        self.assertEqual([subjects(group(output, title)) for title in titles],
                         [["Winter raffle"], ["Old raffle"], ["Winter sale"]])
        self.assertIn('"Winter raffle"  keep → filter  [Sale]', output)
        self.assertIn('"Winter sale"  filter → keep  [no rule]', output)
        self.assertNotIn("Lunch", output)
        self.assertIn("4 messages in 7 days, 1 a day: 2 by a plain rule, 0 judged", output)

    def test_what_becomes_suspicious_and_what_no_longer_is(self):
        self.claude(["Newsletters of clubs", "suspicious"], ["Bad news", "filter"], ["", "keep"])
        self.add("Bad news", hours=1)
        self.add("Dull news", hours=2)
        output = self.inbox("try", self.draft("Newsletters.", "Newsletters of clubs."))
        titles = [line.rpartition(" (")[0] for line in output.split("\n") if line.endswith(("(1)", "(2)"))]
        self.assertEqual((titles, subjects(group(output, NOW_SUSPICIOUS))), ([NOW_SUSPICIOUS], ["Bad news", "Dull news"]))
        self.assertIn('"Bad news"  filter → suspicious  [News]', group(output, NOW_SUSPICIOUS)[0])
        draft = self.write("draft.md", self.rules)
        self.write("rules.md", self.rules.replace("Newsletters.", "Newsletters of clubs."))
        output = self.inbox("try", draft)
        self.assertEqual({title: subjects(group(output, title)) for title in (NOW_SUSPICIOUS, NOW, OTHER)},
                         {NOW_SUSPICIOUS: [], NOW: ["Bad news"], OTHER: ["Dull news"]})
        self.assertIn('"Dull news"  suspicious → keep  [News]', group(output, OTHER)[0])

    def test_a_review_changes_nothing_for_the_mail(self):
        self.add("News for you")
        self.inbox("try")
        for field in ("- Do: filter, keep\n", "Newsletters.\n"):
            output = self.inbox("try", self.draft(field, field + "- Review: 2027-08-20, ask whether I read them\n"))
            self.assertIn("\n+- Review: 2027-08-20, ask whether I read them\n", output)
            self.assertIn('\nReviews: "News" on 2027-08-20.\n', output)
            self.assertIn("\nNo message would end up differently.\n", output)
        self.assertEqual(len(self.questions()), 1)

    def test_a_message_that_either_file_judges_is_counted_once(self):
        self.add("News for you")
        self.add("Summer sale")
        output = self.inbox("try", self.draft("## Sale\n- Subject: sale\n- Do: filter\n",
                                              "## Sale\n- Subject: sale\n- Do: filter, keep\n\nNewsletters and clubs.\n"))
        self.assertIn("2 messages to judge", output)
        self.assertEqual(subjects(group(output, NO_LONGER)), ["Summer sale"])

    def test_another_rule_with_the_same_outcome_is_no_change(self):
        self.add("Winter sale")
        output = self.inbox("try", self.draft("## Sale", "## Winter\n- Subject: winter\n- Do: filter\n\n## Sale"))
        self.assertIn("\nNo message would end up differently.\n", output)
        self.assertNotIn("Winter sale", output)

    def test_what_was_not_judged_is_no_effect_of_the_draft(self):
        self.claude(["Broken", "exit"], ["Newsletters and clubs", "keep"], ["", "filter"])
        self.add("Broken news")
        self.add("Good news")
        output = self.inbox("try", self.draft("Newsletters.", "Newsletters and clubs."))
        self.assertIn("1 message couldn't be compared", output)
        self.assertEqual(subjects(group(output, NOT_COMPARED)), ["Broken news"])
        self.assertEqual(subjects(group(output, NO_LONGER)), ["Good news"])

    def test_when_claude_goes_down_halfway(self):
        for number in range(20):
            self.add(f"News {number}")
        self.claude(["Newsletters and clubs", "keep"], ["", "filter"], down_after=15)
        output = self.inbox("try", self.draft("Newsletters.", "Newsletters and clubs."), exit=1)
        self.assertRegex(output, r"\n(\d+) messages weren't judged, .*\n\1 messages couldn't be compared")
        compared = len(group(output, NO_LONGER))
        self.assertIn(f"\n{20 - compared} messages weren't judged", output)
        self.assertEqual([group(output, title) for title in (NOW, NOW_TRASHED, OTHER, NOT_COMPARED)], [[]] * 4)

    def test_with_an_error_in_the_rules_the_draft_is_shown_by_itself(self):
        self.add("Winter sale")
        draft = self.draft("", "")
        self.write("rules.md", self.rules.replace("- Do: filter\n", "", 1))
        output = self.inbox("try", draft, exit=1)
        self.assertIn('rules.md, line 1: "Sale" has no "Do"\nSo this is what the draft would do by itself.\n', output)
        self.assertEqual(subjects(group(output, FILTERED)), ["Winter sale"])
        (self.store / "rules.md").unlink()
        output = self.inbox("try", draft, exit=1)
        self.assertIn("rules.md can't be read: No such file or directory", output)
        self.assertEqual(subjects(group(output, FILTERED)), ["Winter sale"])

    def test_an_account_that_was_not_read_is_no_sign_of_no_effect(self):
        server = self.serve("work", "you")
        server.passwords["work@example.com"] = "another"
        self.add("Lunch")
        output = self.inbox("try", self.draft("- Subject: sale", "- Subject: raffle"), exit=1)
        self.assertIn("\nNo message would end up differently, of those that could be read and compared.\n", output)

    def test_a_draft_without_a_change_says_so(self):
        self.assertEqual(self.inbox("try", self.draft("", "")), "The draft says the same as rules.md.\n")
        self.assertEqual(self.server.commands, [])

    def test_an_error_in_the_draft_ends_the_trial(self):
        self.assertEqual(self.inbox("try", self.draft("- Do: filter\n", ""), exit=1),
                         'The draft, line 1: "Sale" has no "Do"\n')
        self.assertEqual(self.server.commands, [])
        self.assertIn("The draft can't be read: No such file", self.inbox("try", "nothing.md", exit=1))


class FilesTest(MailTest):
    """What a trial says of attachments."""
    SILENT = "## Menus\n- Subject: menu\n- Do: flag, keep\n\nThe menu.\n"
    READING = SILENT.replace("- Do", "- Attachments: read\n- Do")
    OPEN = "1 of 1 files read: your mail server confirmed the address, and it is saved in people/priya.md"
    CLOSED = f"0 of 1 files read: {NEVER.format('Menus')}"

    def setUp(self):
        super().setUp()
        self.serve()
        self.note("people/priya.md", "- Email: priya@example.org")
        self.claude(["Urgent", "flag"], ["", "keep"])
        for hours, subject, sender in ((6, "The menu", "priya@example.org"), (5, "A menu", "ann@example.org"),
                                       (4, "Another menu", "ann@example.org"), (3, "Urgent menu", "priya@example.org")):
            self.add(subject, hours=hours, sender=sender, files=[("menu.pdf", PDF)])
        self.add("No menu", hours=2, sender="ann@example.org")

    def test_what_stays_in_the_inbox_is_listed_too(self):
        self.write("rules.md", self.READING)
        output = self.inbox("try")
        self.assertTrue(group(output, FLAGGED)[0].endswith(f"({self.OPEN}{LOOKED})"), output)
        self.assertEqual(group(output, WITH_FILES), [
            f'  2 × "" <ann@example.org>  {self.CLOSED}',
            f'  1 × "" <priya@example.org>  {self.OPEN}. Claude looked first'])
        self.assertIn(f"\n{WITH_FILES} (3)\n", output)
        self.assertIn(f"\nFiles: read in 2 emails, not in 2 (2 × {NEVER.format('Menus')}).\n", output)
        self.assertLess(output.index(f"\n{STAYS} ("), output.index(f"\n{WITH_FILES} ("))

    def test_a_draft_that_adds_the_line_alone(self):
        self.write("rules.md", self.SILENT)
        output = self.inbox("try")
        self.assertNotIn("files", output.lower())
        output = self.inbox("try", self.write("draft.md", self.READING))
        self.assertIn("\nNo message would end up differently.\n", output)
        self.assertEqual(sorted(group(output, WITH_FILES)), [
            f'  2 × "" <ann@example.org>  {self.CLOSED}',
            f'  2 × "" <priya@example.org>  {self.OPEN}. Claude looked first'])
        self.assertIn("\nFiles: read in 2 emails, not in 2 (2 × ", output)
        self.write("rules.md", self.READING)
        output = self.inbox("try", self.write("draft.md", self.SILENT))
        self.assertNotIn("Files: ", output)
        self.assertNotIn(WITH_FILES, output)

    def test_groups_go_by_what_became_of_the_files(self):
        """Whatever Claude said of each, those of one sender that it got are one line, with what the newest rests on."""
        self.server.lay_out(ICLOUD)
        self.server.send("ann@example.org", ago(100))
        self.server.send("ann@example.org", ago(48))
        for hours, subject in ((72, "Menu 1"), (24, "Menu 2"), (23, "Menu 3"), (22, "Odd menu"), (21, "Bad menu")):
            self.add(subject, hours=hours, sender="ann@example.org", files=[("menu.pdf", PDF)])
        self.add("Menu 4", hours=20, sender="ann@example.org", files=[("menu.pdf", PDF), ("menu.txt", b"The menu")])
        self.claude(["Menu 1", "open", "a (first) one"], ["Menu 2", "open", "a second"],
                    ["Odd", "leave", "odd: \"it\""], ["Bad", "leave", "bad"], ["", "keep"])
        self.write("rules.md", self.READING)
        output = self.inbox("try")
        first, last = (f"{ago(hours):%Y-%m-%d}" for hours in (100, 48))
        rests = f"your mail server confirmed the address, and you wrote to it on 2 days, last on {last}"
        others = "; the others are neither PDFs nor JPEG, PNG, GIF or WebP images"
        self.assertEqual(sorted(group(output, WITH_FILES)), [f'  {line}' for line in (
            f'1 × "" <ann@example.org>  0 of 1 files read: Claude left them closed: "bad", though {rests}',
            f'1 × "" <ann@example.org>  0 of 1 files read: Claude left them closed: "odd: \'it\'", though {rests}',
            f'1 × "" <ann@example.org>  1 of 2 files read: {rests}{others}. Claude looked first',
            f'3 × "" <ann@example.org>  1 of 1 files read: {rests}. Claude looked first')])
        self.assertNotIn(f"on {first}", output)
        self.assertIn("\nFiles: read in 4 emails, not in 2 (2 × Claude left them closed).\n", output)

    def test_an_email_without_a_look_counts_as_not_answered(self):
        self.write("rules.md", self.READING)
        self.inbox("try")
        self.assertIn("\n5 messages to judge with claude-test, 5 of them answered before\n", self.inbox("try"))
        answers = self.store / "answers.jsonl"
        kept = [line for line in answers.read_text().splitlines(True) if '"answer": "open"' not in line]
        self.assertEqual(len(kept), 5)
        answers.write_text("".join(kept))
        self.assertIn("\n5 messages to judge with claude-test, 3 of them answered before\n", self.inbox("try"))

    def test_nothing_is_written_into_the_notes(self):
        folder = self.home / ".orchestrator" / "memory-extended"
        before = {path: path.is_file() and path.read_bytes() for path in folder.rglob("*")}
        self.write("rules.md", self.READING)
        self.start()
        self.inbox("check")
        self.inbox("try")
        self.start(hours=1)
        listed = self.inbox("apply")
        self.inbox("apply", "--yes", re.search("--yes ([0-9a-f]{6})", listed)[1])
        self.start()
        self.inbox("run")
        self.assertEqual({path: path.is_file() and path.read_bytes() for path in folder.rglob("*")}, before)
