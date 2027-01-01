import datetime
import fcntl
import json
import re
import time
import types
import unittest
from unittest import mock

from fake_imap import GMAIL, ICLOUD, server_lines
from home import NEVER, PASSWORD, PDF, MailTest, ago, email
import mailbox
import run
from message import SERVERS

SALE = "## Sale\n- Subject: sale\n- Do: filter\n"
TICKETS = "\n## Choir\n- Subject: your tickets\n- Do: keep\n- Folder: Tickets\n"
NEWS = "\n## News\n- Subject: news\n- Do: filter, flag, keep\n\nNewsletters.\n"
FLAGS_NEWS = "## News\n- Subject: news\n- Do: flag\n\nNewsletters.\n"
LOG = ".orchestrator/mail/log.jsonl"


class RunTest(MailTest):
    """One account, which was started two days ago."""

    def setUp(self):
        super().setUp()
        self.serve()
        self.start()
        self.write("rules.md", SALE + TICKETS)

    def apply(self, exit=0, **more):
        return self.inbox("run", exit=exit, **more)

    def commands(self, *names):
        """The commands with these names that the server got, in order."""
        return [command for command in self.server.commands
                if command.replace("UID ", "", 1).split()[0] in names]

    def begin_again(self):
        """Empty mailboxes, and nothing written about them."""
        self.server.folders = {"INBOX": [], "Deleted Messages": []}
        self.server.commands.clear()
        self.server.happens.clear()
        for name in ("log.jsonl", "state.json"):
            (self.store / name).unlink(missing_ok=True)

    def waited(self, subject):
        """Have the time come for a message that waits."""
        lines = self.recorded(LOG)
        for line in lines:
            if line.get("subject") == subject:
                line["until"] = ago(1).isoformat()
        self.write("log.jsonl", "".join(json.dumps(line) + "\n" for line in lines))


class MoveTest(RunTest):
    def test_each_message_ends_where_the_rules_put_it_and_has_a_line(self):
        self.add("Winter sale", hours=3)
        self.add("Your tickets", hours=2, flags=["\\Seen"])
        self.add("Hello", hours=1)
        received = {message["raw"]: message["received"] for message in self.server.folders["INBOX"]}
        self.assertIn("you: checked, 3 messages decided on\n", self.apply())
        self.assertEqual([self.there(folder) for folder in ("INBOX", "Filtered", "Tickets")],
                         [["Hello"], ["Winter sale"], ["Your tickets"]])
        sale, tickets = self.server.folders["Filtered"] + self.server.folders["Tickets"]
        self.assertEqual((sale["flags"], tickets["flags"]), (set(), {"\\Seen"}))
        self.assertEqual({message["raw"]: message["received"] for folder in self.server.folders.values()
                          for message in folder}, received)
        first, moved = self.logged()["Winter sale"]
        self.assertEqual({name: value for name, value in first.items() if name not in ("key", "at", "received")}, {
            "id": 1, "account": "you", "from": "priya@example.org", "name": "Priya Natarajan", "subject": "Winter sale",
            "rule": "Sale", "outcome": "filter", "folder": "Filtered", "why": "", "tries": 0, "until": None, "down": False,
            "files": None, "looked": None})
        self.assertEqual({**moved, "at": None}, {"id": 1, "at": None, "moved": True})
        for subject, expected in (("Your tickets", ("Choir", "keep", "Tickets", True)), ("Hello", (None, "keep", None, None))):
            last = self.last(subject)
            self.assertEqual((last["rule"], last["outcome"], last["folder"], last.get("moved")), expected)
        self.assertEqual((self.store / "log.jsonl").stat().st_mode & 0o777, 0o600)
        self.assertIn("you: checked, 0 messages decided on\n", self.apply())
        self.assertEqual(len(self.recorded(LOG)), 5)
        self.assertEqual(self.commands("SUBSCRIBE"), ['SUBSCRIBE "Filtered"', 'SUBSCRIBE "Tickets"'])

    def test_a_new_folder_that_cannot_be_subscribed_to_is_as_good(self):
        self.server.happens["SUBSCRIBE"] = lambda _: "NO not here"
        self.add("Winter sale")
        self.apply()
        self.assertEqual((self.there(), self.there("Filtered")), ([], ["Winter sale"]))

    def test_a_folder_that_is_there_in_another_case_is_the_one(self):
        self.write("rules.md", TICKETS.replace("Folder: Tickets", "Folder: tickets"))
        self.server.folders["Tickets"] = []
        self.add("Your tickets")
        self.apply()
        self.assertEqual((self.there(), self.there("Tickets"), self.commands("CREATE")), ([], ["Your tickets"], []))
        self.assertIn("\nIn a folder, as the rules say (1)\n", self.inbox("try"))
        self.write("rules.md", TICKETS)
        self.set_state(checked=2)
        self.add("More of your tickets")
        self.apply()
        output = self.inbox("try", "--download")
        self.assertIn("\nIn a folder, as the rules say (2)\n", output)
        self.assertIn("\n2 messages in 7 days", output)
        self.inbox("undo", 2)
        self.inbox("undo", 1)
        self.assertEqual((self.there(), self.there("Tickets")), (["More of your tickets", "Your tickets"], []))

    def test_another_message_with_that_uid_is_left_alone(self):
        """A server can number its messages anew each time before the inbox is opened: to read the message, for the
        check right before a move, for the copy and for the removal."""
        for command, number in (("EXAMINE", 2), ("SELECT", 1), ("SELECT", 2), ("SELECT", 3)):
            for swapped in (False, True):
                with self.subTest(command, number=number, swapped=swapped):
                    self.begin_again()
                    self.write("rules.md", "## Sale\n- Text: winter\n- Do: filter\n")
                    self.add("One", body="Winter sale.", hours=20)
                    self.add("Lunch", hours=20)
                    sale, lunch = self.server.folders["INBOX"]

                    def number_anew(_):
                        if len(self.commands(command)) == number:
                            sale["uid"], lunch["uid"] = (lunch["uid"], sale["uid"]) if swapped else (901, 902)
                    self.server.happens[command] = number_anew
                    self.assertIn("the server has given its messages new numbers", self.apply(exit=1))
                    self.assertEqual((self.there(), self.there("Filtered")),
                                     (["One", "Lunch"], ["One"] * (number == 3)))
                    self.assertEqual(self.commands("STORE", "EXPUNGE"), [])
                    self.server.happens.clear()
                    self.apply()
                    self.assertEqual((self.there(), self.there("Filtered")), (["Lunch"], ["One"]))

    def test_new_numbers_dont_hide_that_the_original_is_still_there(self):
        """The server says that it removed it, and then has it under another number."""
        self.add("Winter sale")

        def number_anew(_):
            self.server.folders["INBOX"][0]["uid"], self.server.numbering = 901, 2
            return "OK done"
        self.server.happens["EXPUNGE"] = number_anew
        self.assertIn("the server has given its messages new numbers", self.apply(exit=1))
        self.assertEqual((self.there(), self.there("Filtered")), (["-Winter sale"], ["Winter sale"]))
        self.server.happens.clear()
        self.apply()
        self.assertEqual((self.there(), self.there("Filtered")), ([], ["Winter sale"]))
        self.assertTrue(self.recorded(LOG)[-1]["moved"])

    def test_a_move_is_finished_when_the_original_has_a_new_number(self):
        self.add("Winter sale")
        self.add("Lunch")
        self.killed_at("EXPUNGE", "run")
        self.assertEqual((self.there(), self.there("Filtered")), (["-Winter sale", "Lunch"], ["Winter sale"]))
        sale, lunch = self.server.folders["INBOX"]

        def swap(_):
            sale["uid"], lunch["uid"] = lunch["uid"], sale["uid"]
        self.server.happens["SELECT"] = swap
        self.assertIn("the server has given its messages new numbers", self.apply(exit=1))
        self.server.happens.clear()
        self.apply()
        self.assertEqual((self.there(), self.there("Filtered")), (["Lunch"], ["Winter sale"]))

    def test_the_original_goes_once_its_copy_was_seen_and_nothing_else_goes(self):
        self.add("Winter sale")
        self.add("Someone's sale", flags=["\\Deleted"])
        self.apply()
        steps = self.commands("COPY", "SELECT", "EXAMINE", "SEARCH", "STORE", "EXPUNGE")
        steps = steps[next(i for i, step in enumerate(steps) if "COPY" in step):]
        self.assertEqual([step.split(" SINCE")[0] for step in steps], [
            'UID COPY 100 "Filtered"', 'EXAMINE "Filtered"', "UID SEARCH", 'SELECT "INBOX"',
            "UID STORE 100 +FLAGS.SILENT (\\Deleted)", "UID EXPUNGE 100", 'EXAMINE "INBOX"'])
        self.assertEqual((self.there(), self.there("Filtered")), (["-Someone's sale"], ["Winter sale"]))
        self.assertEqual(list(self.logged()), ["Winter sale"])

    def test_a_copy_that_fails_uses_up_a_try_and_then_the_others_get_their_turn(self):
        for answer, reason in (("NO [OVERQUOTA] mailbox full", "mailbox full"), ("OK done", "it isn't there")):
            with self.subTest(answer):
                self.begin_again()
                self.apply()
                self.set_state(checked=3)
                checked = self.state()["checked"]
                self.add("First sale", hours=2)
                self.add("Second sale", hours=1)
                self.server.happens["COPY"] = lambda _: answer
                for tries in (1, 2, 3):
                    self.assertIn(reason, self.apply(exit=1))
                    self.assertEqual((len(self.commands("COPY")), self.commands("STORE")), (tries, []))
                    self.assertEqual((self.last("First sale")["tries"], self.last("Second sale")), (tries, {}))
                self.assertEqual(self.state()["checked"], checked)
                self.assertIn(reason, self.state()["error"])
                self.server.happens.clear()
                self.apply()
                self.assertEqual((self.there(), self.there("Filtered")), (["First sale"], ["Second sale"]))
                self.assertIsNone(self.state()["error"])

    def test_a_removal_that_fails_leaves_both_and_uses_up_a_try(self):
        self.add("Winter sale")
        for answer in ("NO not now", "OK done"):
            self.server.happens["EXPUNGE"] = lambda _: answer
            self.apply(exit=1)
        self.assertEqual((self.there(), self.there("Filtered")), (["-Winter sale"], ["Winter sale"]))
        self.assertEqual((self.last("Winter sale")["tries"], len(self.commands("COPY"))), (2, 1))
        self.server.happens.clear()
        self.apply()
        self.assertEqual((self.there(), self.there("Filtered")), ([], ["Winter sale"]))

    def test_a_flag_that_the_server_refuses_uses_up_a_try(self):
        self.write("rules.md", "## Ann\n- From: ann@example.org\n- Do: flag\n")
        self.add("Hello", sender="Ann <ann@example.org>", hours=2)
        self.add("Lunch")
        self.server.happens["STORE"] = lambda _: "NO not now"
        for tries in (1, 2, 3):
            self.apply(exit=1)
            last = self.last("Hello")
            self.assertEqual((last["outcome"], last["rule"], last["tries"], self.last("Lunch")), ("not judged", "Ann", tries, {}))
        self.apply()
        self.assertEqual(self.last("Lunch")["outcome"], "keep")

    def test_a_run_that_was_killed_is_finished_by_the_next(self):
        for command, after in (("COPY", ""), ("STORE", ""), ("EXPUNGE", ""), ("EXAMINE", "EXPUNGE")):
            for wait in ("", "- After: 1 day\n"):
                with self.subTest(command, wait=wait):
                    self.begin_again()
                    self.write("rules.md", SALE + wait)
                    self.add("Winter sale", hours=25 if wait else 1)
                    if wait:
                        self.write("rules.md", SALE + "- After: 2 days\n")
                        self.apply()
                        self.assertEqual(self.last("Winter sale")["outcome"], "waiting")
                        self.waited("Winter sale")
                        self.write("rules.md", SALE + wait)
                    self.killed_at(command, "run", after=after)
                    self.assertNotIn("moved", self.last("Winter sale"))
                    self.assertTrue(self.there() or self.there("Filtered"))
                    self.apply()
                    self.assertEqual((self.there(), self.there("Filtered")), ([], ["Winter sale"]))
                    self.assertTrue(self.last("Winter sale")["moved"])

    def test_what_was_copied_is_finished_whatever_the_rules_say_by_then(self):
        self.add("Winter sale")
        self.killed_at("STORE", "run")
        self.write("rules.md", SALE.replace("filter", "keep"))
        self.apply()
        self.assertEqual((self.there(), self.there("Filtered")), ([], ["Winter sale"]))
        self.assertTrue(self.last("Winter sale")["moved"])

    def test_what_the_user_flags_or_answers_before_a_move_is_finished_stays(self):
        for flag, why in (("\\Flagged", "it had a flag already"), ("\\Answered", "you answered it")):
            with self.subTest(flag):
                self.begin_again()
                self.add("Winter sale")
                self.killed_at("STORE", "run")
                self.assertEqual((self.there(), self.there("Filtered")), (["Winter sale"], ["Winter sale"]))
                self.server.folders["INBOX"][0]["flags"].add(flag)
                self.apply()
                self.assertEqual((self.there(), self.there("Filtered")), (["Winter sale"], []))
                self.assertEqual(self.server.folders["INBOX"][0]["flags"], {flag})
                last = self.last("Winter sale")
                self.assertEqual((last["outcome"], last["why"], last.get("moved")), ("keep", why, None))

    def test_a_copy_that_the_user_takes_back_while_a_move_is_finished_stays(self):
        """It's the only one then, and it was seen in the folder a moment ago."""
        for command in (["run"], ["undo", 1]):
            for original in (False, True):
                with self.subTest(command, original=original):
                    self.begin_again()
                    self.add("Winter sale")
                    self.killed_at("EXAMINE" if not original else "STORE", "run", after="EXPUNGE" if not original else "")
                    inbox, filtered = self.server.folders["INBOX"], self.server.folders["Filtered"]
                    self.assertEqual((len(inbox), len(filtered)), (original, 1))

                    def drag(folder):
                        if "INBOX" in folder:
                            inbox.extend({**message, "uid": next(self.server.uids)} for message in filtered)
                            filtered.clear()
                    self.server.happens["EXAMINE"] = drag
                    self.inbox(*command)
                    self.server.happens.clear()
                    self.apply()
                    self.assertEqual((self.there(), self.there("Filtered")), (["Winter sale"] * (1 + original), []))

    def test_what_the_user_flags_or_answers_during_a_move_stays(self):
        for cut_off in (False, True):
            for flag in ("\\Flagged", "\\Answered"):
                with self.subTest(flag, cut_off=cut_off):
                    self.begin_again()
                    self.add("Winter sale")
                    if cut_off:
                        self.killed_at("STORE", "run")

                    def mark(_):
                        if self.commands("COPY"):  # so this is where the inbox is opened for the removal
                            self.server.folders["INBOX"][0]["flags"].add(flag)
                    self.server.happens["SELECT"] = mark
                    self.assertIn("it was flagged or answered meanwhile", self.apply(exit=1))
                    self.server.happens.clear()
                    self.assertEqual((self.there(), self.there("Filtered")), (["Winter sale"], ["Winter sale"]))
                    self.apply()
                    self.assertEqual((self.there(), self.there("Filtered")), (["Winter sale"], []))
                    self.assertEqual((self.server.folders["INBOX"][0]["flags"], self.last("Winter sale")["outcome"]),
                                     ({flag}, "keep"))

    def test_a_server_that_gives_a_copy_a_new_date(self):
        self.start(hours=200)
        self.server.redates = lambda: ago(0)
        self.add("Winter sale", hours=100)
        self.apply()
        self.assertEqual((self.there(), self.there("Filtered")), ([], ["Winter sale"]))
        self.inbox("undo", 1)
        self.apply()
        self.assertEqual((self.there(), self.there("Filtered")), (["Winter sale"], []))

    def test_a_copy_that_is_being_deleted_is_not_what_was_moved(self):
        """It goes, and the message is copied once more."""
        self.add("Winter sale")
        self.killed_at("STORE", "run")
        self.server.folders["Filtered"][0]["flags"].add("\\Deleted")
        self.apply()
        self.assertEqual((self.there(), self.there("Filtered")), ([], ["Winter sale"]))
        self.assertEqual(len(self.commands("COPY")), 2)

    def test_a_second_copy_stays_when_a_move_is_finished(self):
        self.add("Winter sale")
        self.killed_at("EXPUNGE", "run")
        self.server.add(self.server.folders["INBOX"][0]["raw"], received=self.server.folders["INBOX"][0]["received"])
        self.apply()
        self.assertEqual((self.there(), self.there("Filtered")), (["Winter sale"], ["Winter sale"]))

    def test_what_the_user_does_meanwhile_counts(self):
        """Between the listing and the move, which begins with opening the inbox to write."""
        inbox = self.server.folders["INBOX"]
        for what, happens, outcome, left in (
                ("gone", lambda _: inbox.clear(), "gone", []),
                ("flagged", lambda _: inbox[0]["flags"].add("\\Flagged"), "keep", ["Winter sale"]),
                ("deleted", lambda _: inbox[0]["flags"].add("\\Deleted"), "waiting", ["-Winter sale"])):
            with self.subTest(what):
                self.begin_again()
                self.server.folders["INBOX"] = inbox
                inbox.clear()
                self.write("rules.md", SALE + "- After: 1 day\n")
                self.add("Winter sale")
                self.apply()
                self.waited("Winter sale")
                self.write("rules.md", SALE)
                self.server.happens["SELECT"] = happens
                self.apply()
                self.assertEqual((self.there(), self.there("Filtered")), (left, []))
                self.assertEqual(self.last("Winter sale")["outcome"], outcome)
        self.begin_again()  # one that the log doesn't know yet
        self.server.folders["INBOX"] = inbox
        inbox.clear()
        self.add("Winter sale")
        self.server.happens["SELECT"] = lambda _: inbox.clear()
        self.apply()
        self.assertEqual((self.logged(), self.commands("COPY")), ({}, []))

    def test_an_answer_that_left_no_mark(self):
        """As one that was written on a website. It has to be to this email, and to its sender."""
        for layout in (ICLOUD, GMAIL):
            with self.subTest(layout):
                self.begin_again()
                self.server.lay_out(layout)
                for number, subject in enumerate(("Winter sale", "Winter sale, answered", "Winter sale, sent again",
                                                  "Winter sale, answered by a program")):
                    self.add(subject, hours=3, more=f"Message-ID: <{number}@example.org>\r\n")
                self.answer("0@example.org", to="dana@example.org")
                self.answer("1@example.org", more="Auto-Submitted: No\r\n")
                self.answer("3@example.org", more="Auto-Submitted: auto-replied\r\n")
                for id in ("1@example.org", "2@example.org"):  # older than what came under these ids by now
                    self.answer(id, hours=4)
                self.apply()
                self.assertEqual(self.there(), ["Winter sale, answered"])
                self.assertEqual(self.last("Winter sale, answered")["why"], "you answered it")

    def test_flagged_and_answered_messages_stay(self):
        for number, (subject, flag) in enumerate([(subject, flag) for subject in ("Winter sale", "Your tickets")
                                                  for flag in ("\\Flagged", "\\Answered")]):
            self.add(f"{subject} {number}", flags=[flag])
        self.apply()
        self.assertEqual((len(self.there()), self.commands("COPY")), (4, []))
        self.assertEqual([self.last(subject)["why"] for subject in self.there()],
                         ["it had a flag already", "you answered it"] * 2)

    def test_a_flag_is_set_once_and_the_users_own_is_left_to_them(self):
        self.write("rules.md", "## Ann\n- From: ann@example.org\n- Do: flag\n")
        self.server.offers = "IMAP4rev1"  # it takes no UIDPLUS
        self.add("Hello", hours=0.05, sender="Ann <ann@example.org>")  # so the next run lists it again
        self.add("Hello again", hours=0.05, sender="Ann <ann@example.org>", flags=["\\Flagged"])
        self.apply()
        self.assertEqual([message["flags"] for message in self.server.folders["INBOX"]], [{"\\Flagged"}] * 2)
        self.assertEqual([(self.last(subject)["outcome"], self.last(subject)["why"]) for subject in self.there()],
                         [("flag", ""), ("keep", "it had a flag already")])
        self.server.folders["INBOX"][0]["flags"].clear()
        self.apply()
        self.assertEqual(self.server.folders["INBOX"][0]["flags"], set())

    def test_after_holds_back_the_move_alone(self):
        self.write("rules.md", SALE + "- After: 1 day\n" + NEWS.replace("\n\n", "\n- After: 1 day\n\n"))
        self.claude(["Good news", "flag"], ["Bad news", "filter"])
        for subject in ("Winter sale", "Summer sale", "Autumn sale", "Good news", "Bad news"):
            self.add(subject, hours=3)
        self.apply()
        self.assertEqual({subject: self.last(subject)["outcome"] for subject in self.there()}, {
            "Winter sale": "waiting", "Summer sale": "waiting", "Autumn sale": "waiting", "Good news": "flag",
            "Bad news": "waiting"})
        self.assertEqual((len(self.questions()), self.server.folders["INBOX"][3]["flags"]), (2, {"\\Flagged"}))
        until = datetime.datetime.fromisoformat(self.last("Bad news")["until"])
        self.assertAlmostEqual((until - ago(3)).total_seconds(), 24 * 3600, delta=60)
        lines = len(self.recorded(LOG))
        del self.server.folders["INBOX"][2]
        self.server.commands.clear()
        self.apply()  # nothing's time has come, and one has left
        self.assertEqual((len(self.recorded(LOG)), self.last("Autumn sale")["outcome"]), (lines + 1, "gone"))
        self.assertNotIn("BODY.PEEK[]", " ".join(self.server.commands))  # so no text was read
        for subject in ("Winter sale", "Summer sale", "Bad news"):
            self.waited(subject)
        self.write("rules.md", "## Summer\n- Subject: summer\n- Do: keep\n\n" + (self.store / "rules.md").read_text()
                   .replace("1 day", "2 hours"))
        self.apply()
        self.assertEqual((sorted(self.there()), sorted(self.there("Filtered"))),
                         (["Good news", "Summer sale"], ["Bad news", "Winter sale"]))
        self.assertEqual((self.last("Summer sale")["outcome"], len(self.questions())), ("keep", 2))


class ScopeTest(RunTest):
    """Which messages it's about."""

    def test_what_was_put_back_stays(self):
        for hours in (1, 0):
            with self.subTest(hours):
                self.begin_again()
                self.add("Winter sale", hours=1)
                self.apply()
                message, = self.server.folders["Filtered"]
                self.server.folders.update(Filtered=[], INBOX=[{**message, "received": ago(hours)}])
                self.apply()
                self.assertEqual((self.there(), self.there("Filtered")), (["Winter sale"], []))

    def test_the_same_message_in_two_accounts_is_handled_in_both(self):
        servers, accounts = [], []
        for name in ("work", "you"):
            servers.append(self.serve(name))
            accounts += json.loads((self.store / "config.json").read_text())["accounts"]
            servers[-1].add(email("Winter sale"), received=ago(1))
        self.write("config.json", json.dumps({"accounts": accounts}))
        self.keychain(items={account["address"]: PASSWORD for account in accounts})
        self.start()
        self.apply()
        self.assertEqual([(len(server.folders["INBOX"]), len(server.folders["Filtered"])) for server in servers], [(0, 1)] * 2)
        first = [line for line in self.recorded(LOG) if "account" in line]
        self.assertEqual([(line["id"], line["account"]) for line in first], [(1, "work"), (2, "you")])
        self.assertEqual(first[0]["key"], first[1]["key"])

    def test_mail_from_before_is_left_alone(self):
        self.start(hours=5)
        self.write("rules.md", SALE + "\n## Later\n- Subject: parcel\n- Do: filter\n- After: 1 day\n")
        self.add("Your parcel", hours=4)  # it waits, so the listing goes back to it
        self.apply()
        self.add("Moved in by hand sale", hours=3)
        self.add("A clock that differs sale", hours=0.05)
        self.set_state(checked=0)
        self.apply()
        self.assertEqual((self.there(), list(self.logged())),
                         (["Your parcel", "Moved in by hand sale"], ["Your parcel", "A clock that differs sale"]))
        self.begin_again()
        self.start(hours=1)
        self.add("Before the start sale", hours=1.05)
        self.apply()
        self.assertEqual((self.there(), self.logged()), (["Before the start sale"], {}))

    def test_what_was_open_before_a_new_start_is_left_alone(self):
        """After an uninstall, which leaves the log. A move that was cut off is still finished."""
        self.write("rules.md", SALE + "- After: 1 day\n\n## Parcels\n- Subject: parcel\n- Do: filter\n" + NEWS)
        self.claude(["", "error"])
        for subject in ("Winter sale", "Good news"):
            self.add(subject, hours=3)
        self.apply()
        self.set_state(checked=3)
        self.add("Your parcel", hours=2)
        self.killed_at("STORE", "run")
        self.assertEqual([self.last(subject)["outcome"] for subject in ("Winter sale", "Good news", "Your parcel")],
                         ["waiting", "not judged", "filter"])
        self.waited("Winter sale")
        self.start(hours=1)
        self.claude(["", "filter"])
        (self.store / "state.json").unlink()
        self.add("Another parcel", hours=0.5)
        self.apply()
        self.assertEqual((self.there(), self.there("Filtered")),
                         (["Winter sale", "Good news"], ["Your parcel", "Another parcel"]))
        for subject in self.there():
            self.assertEqual((self.last(subject)["outcome"], self.last(subject)["why"]), ("keep", "it came before the start"))
        self.assertEqual(json.loads((self.store / "state.json").read_text())["judging"]["waiting"], 0)
        self.assertIn("[News]     1 left alone\n", self.inbox("status"))

    def test_an_account_that_was_not_started_is_not_signed_in_to(self):
        self.serve("work", "you")
        self.add("Winter sale")
        self.assertIn("No account is started.", self.apply())
        self.assertEqual(self.server.commands, [])
        self.start("you")
        self.apply()
        self.assertEqual({command.split()[1] for command in self.commands("LOGIN")}, {'"you@example.com"'})

    def test_mail_from_an_outage_is_handled_afterwards(self):
        self.apply()
        self.set_state(checked=10)
        checked = self.state()["checked"]
        self.add("Winter sale", hours=9)
        self.add("Summer sale", hours=1)
        self.server.happens["SEARCH"] = lambda _: "NO not now"
        self.assertIn("you: the server didn't search (not now)", self.apply(exit=1))
        self.assertEqual(self.state()["checked"], checked)
        self.assertGreater(self.state()["tried"], checked)
        self.server.happens.clear()
        self.apply()
        self.assertEqual((self.there(), len(self.there("Filtered"))), ([], 2))
        self.assertEqual(self.state()["checked"], self.state()["tried"])

    def test_the_days_of_a_server_that_is_behind(self):
        """Late in the day there, it's the next day in UTC."""
        inside = ago(1)
        self.server.zone = datetime.timezone(-datetime.timedelta(
            minutes=min(inside.hour * 60 + inside.minute + 1, 24 * 60 - 1)))
        self.start(hours=2)
        self.write("rules.md", SALE + "- After: 1 day\n")
        self.add("Winter sale", hours=1)
        self.apply()
        self.assertEqual(self.last("Winter sale")["outcome"], "waiting")
        self.waited("Winter sale")
        self.write("rules.md", SALE)
        self.apply()
        self.assertEqual((self.last("Winter sale")["outcome"], self.there("Filtered")), ("filter", ["Winter sale"]))


class NoteTest(RunTest):
    def test_a_rule_follows_the_notes_that_it_goes_by(self):
        """rules.md stays as it is when someone joins or leaves. The user is a member too, and their own mail stays,
        also with capitals in the address of the account."""
        self.set_account(address="You@Example.com")
        self.server.passwords = {"You@Example.com": PASSWORD}
        self.keychain(items=self.server.passwords)
        self.write("rules.md", "## Choir\n- From: orgs/lakeside-singers.md\n- Do: keep\n- Folder: Choir\n")
        self.note("orgs/lakeside-singers.md", "- Name: Lakeside Singers")
        self.note("people/me.md", "- Email: you@example.com", "- Org: Lakeside Singers")
        for number, (dana, tobias, gone) in enumerate([
                ("Lakeside Singers (leader)", "Corner Books", ["dana@example.org 0"]),
                ("Lakeside Singers (leader, former)", "Corner Books", []),
                ("Lakeside Singers (leader, former)", "Lakeside Singers", ["tobias@example.org 2"])]):
            self.note("people/dana-whitlock.md", "- Email: dana@example.org", f"- Org: {dana}")
            self.note("people/tobias-lind.md", "- Email: tobias@example.org", f"- Org: {tobias}")
            for address in ("dana@example.org", "tobias@example.org", "you@example.com"):
                self.add(f"{address} {number}", sender=address, hours=0.05)
            self.apply()
            self.assertEqual([subject for subject in self.there("Choir") if subject.endswith(str(number))], gone)


class FailureTest(RunTest):
    def test_after_a_refused_password_it_waits_for_an_hour(self):
        self.server.passwords["you@example.com"] = "another"
        self.assertIn("you: the server refused the password", self.apply(exit=1))
        self.assertIs(self.state()["refused"], True)
        self.server.passwords["you@example.com"] = PASSWORD
        self.set_state(tried=0.9)
        self.assertIn("waits for an hour", self.apply(exit=1))
        self.assertEqual(len(self.commands("LOGIN")), 1)
        self.set_state(tried=1.1)
        self.apply()
        self.assertEqual((len(self.commands("LOGIN")), self.state()["refused"]), (2, False))

    def test_what_is_malformed_stays_with_its_message(self):
        self.add("Odd sale", hours=3, more="Date: yesterday?\r\nMessage-ID: <@>\r\n"
                                           "Content-Type: text/plain; charset=x-odd\r\n")
        self.add("Two senders sale", hours=2, sender="<a@example.com> <b@example.com>")
        self.add("Winter sale", hours=1)
        for _ in range(4):
            self.apply()
        self.assertEqual((self.there(), self.there("Filtered")), (["Two senders sale"], ["Odd sale", "Winter sale"]))
        self.assertEqual([(line["outcome"], line["why"], line["tries"]) for line in self.logged()["Two senders sale"]],
                         [("not judged", "sender can't be read", tries) for tries in (1, 2, 3)])

    def test_a_server_that_hands_out_nothing_costs_one_message_a_try(self):
        self.add("Winter sale", hours=2)
        self.add("Summer sale", hours=1)
        self.server.withheld = {"Winter sale", "Summer sale"}
        self.assertIn("the server didn't send a message that it lists", self.apply(exit=1))
        self.assertEqual((self.last("Winter sale")["tries"], self.last("Summer sale")), (1, {}))
        self.assertNotIn("checked", self.state())
        self.server.withheld = set()
        self.server.removed = {"Winter sale"}  # it goes while the message is fetched
        self.apply()
        self.assertEqual((self.last("Winter sale")["outcome"], self.there("Filtered")), ("gone", ["Summer sale"]))

    def test_a_server_that_does_not_fit_the_rules_is_left_alone(self):
        self.add("Winter sale")
        self.server.offers = "IMAP4rev1 MOVE"
        self.assertIn("UIDPLUS", self.apply(exit=1))
        self.assertIn("UIDPLUS", self.state()["error"])
        self.server.offers = "IMAP4rev1 UIDPLUS"
        for folder, mark in (("Tickets", "\\Junk"), ("tickets", "\\Trash"), ("Filtered", "\\Sent"), ("TICKETS", "\\Drafts")):
            self.server.folders = {"INBOX": self.server.folders["INBOX"], folder: []}
            self.server.marks = {folder: mark}
            self.assertIn(f'mail can\'t be moved to "{folder}", which is the server\'s own folder for {mark[1:]}',
                          self.apply(exit=1))
        self.assertEqual((self.commands("SEARCH"), self.there()), ([], ["Winter sale"]))

    def test_without_rules_that_can_be_read_nothing_happens(self):
        self.add("Winter sale")
        choir = "## Choir\n- From: orgs/lakeside-singers.md\n- Do: keep\n\n"
        for rules, problem in ((SALE + "\n## Ann\n- From: ann@example.org\n", 'line 5: "Ann" has no "Do"'),
                               (choir + SALE, 'line 2: there is no note "orgs/lakeside-singers.md"'),
                               ("# My rules\n", "rules.md has no rule"), (None, "rules.md can't be read")):
            self.write("rules.md", rules or "")
            if rules is None:
                (self.store / "rules.md").unlink()
            self.assertIn(problem, self.apply(exit=1))
            self.assertIn(problem, self.state()["error"])
            self.assertNotIn("checked", self.state())
        self.assertEqual((self.server.commands, self.there()), ([], ["Winter sale"]))

    def test_a_review_that_cannot_be_read_does_not_stop_it(self):
        self.write("rules.md", SALE + "- Review: next summer\n" + TICKETS)
        self.add("Winter sale")
        self.apply()
        self.assertEqual((self.there(), self.there("Filtered")), ([], ["Winter sale"]))

    def test_while_the_lock_is_held_it_does_nothing(self):
        with open(self.store / "lock", "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.assertIn("Another run, an undo or a command is at work", self.apply())
        self.assertEqual(self.server.commands, [])

    def test_a_run_that_hangs_is_ended_and_the_next_one_goes_on(self):
        self.write("job.err", "from an earlier run")
        self.add("Winter sale")
        self.server.happens["SEARCH"] = lambda _: time.sleep(5)
        self.assertIn("inbox: the run was ended after 1 seconds", self.apply(exit=1, INBOX_RUN_SECONDS="1"))
        self.assertEqual((self.store / "job.err").read_text(), "")
        self.server.happens.clear()
        self.apply()
        self.assertEqual(self.there("Filtered"), ["Winter sale"])

    def test_damaged_files(self):
        self.add("Winter sale", hours=2)
        self.apply()
        good = (self.store / "log.jsonl").read_text()
        self.write("log.jsonl", good + '[]\n{"id": 7, "at": "2027-01-09", "moved": true}\n{"id": 1, "at": "soon"}\n{"id": 2, "acc')
        for damaged in ("{", "[]", '{"accounts": {"you": {"checked": "soon"}}, "judging": {}}'):
            self.write("state.json", damaged)
            self.add(f"Sale {len(damaged)}", hours=1)
            self.apply()
            self.assertEqual(self.state()["checked"], self.state()["tried"])
        self.assertEqual((self.there(), len(self.there("Filtered"))), ([], 4))
        lines = (self.store / "log.jsonl").read_text().split("\n")
        self.assertEqual((lines[5], json.loads(lines[6])["subject"], json.loads(lines[6])["id"]), ('{"id": 2, "acc', "Sale 1", 2))
        self.assertIn("4 lines of the log can't be read", self.inbox("status"))

    def test_a_fault_of_ours_leaves_the_other_account_alone(self):
        self.serve("work", "you")
        self.start()
        self.add("Winter sale")
        from message import Message
        key = Message("work", "INBOX", "1", ago(1), email("Winter sale").partition(b"\r\n\r\n")[0]).key
        self.write("log.jsonl", json.dumps({
            "id": 1, "account": "work", "key": key, "at": ago(1).isoformat(), "received": ago(1).isoformat(),
            "from": "", "name": "", "subject": "", "rule": None, "outcome": "waiting", "folder": None, "why": "", "tries": 0,
            "until": None, "down": False}) + "\n")
        output = self.apply(exit=1)
        self.assertIn("work: TypeError, a fault in the plugin\nyou: checked, 1 message", output)
        self.assertIn("Traceback", output)
        self.assertIn("TypeError", self.state("work")["error"])
        self.assertEqual(self.there("Filtered"), ["Winter sale"])


class PolicyTest(RunTest):
    def setUp(self):
        super().setUp()
        self.write("rules.md", SALE + NEWS)

    def test_claude_down_costs_a_line_per_message_and_no_try(self):
        for number in (3, 2, 1):
            self.add(f"News {number}", hours=number)
        self.add("Winter sale", hours=0.5)
        for answer in ("exit", "error", "exit"):  # with other words each time
            self.claude(["", answer])
            self.apply()
        self.assertEqual({subject: len(lines) for subject, lines in self.logged().items()},
                         {"News 3": 1, "News 2": 1, "News 1": 1, "Winter sale": 2})
        last = self.last("News 3")
        self.assertEqual((last["outcome"], last["down"], last["tries"]), ("not judged", True, 0))
        self.assertEqual(self.there("Filtered"), ["Winter sale"])
        self.claude(["", "filter"])
        self.apply()
        self.assertEqual((self.there(), len(self.there("Filtered"))), ([], 4))

    def test_a_message_that_cannot_be_judged_uses_up_its_tries(self):
        self.claude(["Broken", "exit"], ["", "keep"])
        self.add("Broken news", hours=2)
        self.add("Good news", hours=1)
        for _ in range(4):
            self.apply()
        self.assertEqual([(line["tries"], line["down"]) for line in self.logged()["Broken news"]],
                         [(1, False), (2, False), (3, False)])
        self.assertEqual(self.last("Good news")["outcome"], "keep")

    def test_past_the_time_for_judging_the_rest_is_left_for_the_next_run(self):
        self.claude(["", "filter"])
        for number in (3, 2, 1):
            self.add(f"News {number}", hours=number)
        self.add("Winter sale", hours=0.5)
        self.apply(INBOX_JUDGING_SECONDS="0")
        self.assertEqual(self.there("Filtered"), ["News 3", "Winter sale"])
        last = self.last("News 1")
        self.assertEqual((last["down"], last["tries"], last["why"], len(self.questions())),
                         (True, 0, "left for the next run", 1))
        self.apply()
        self.assertEqual((self.there(), len(self.questions())), ([], 3))

    def letters(self):
        self.server.lay_out(ICLOUD)
        mailbox.fill_letters(self.server)
        self.write("rules.md", mailbox.LETTERS)
        self.claude(*mailbox.ANSWERS)

    def test_a_second_look_that_fails_holds_nothing_up(self):
        """The server is asked once for all of them, and the job doesn't come back to them."""
        self.letters()
        self.server.happens["EXAMINE"] = lambda folder: "NO not now" if "Deleted" in folder else None
        self.assertIn("you: checked, 3 messages decided on", self.apply())
        remark = "earlier emails couldn't be looked up: the server didn't open \"Deleted Messages\" (not now)"
        self.assertEqual([(lines[-1]["outcome"], lines[-1]["looked"]) for lines in self.logged().values()],
                         [("unsure", remark)] * 3)
        self.assertEqual(self.commands("EXAMINE").count('EXAMINE "Deleted Messages"'), 1)
        self.assertEqual(self.inbox("log").count(f'"as the stand-in was told"  ({remark})\n'), 3)
        self.server.happens.clear()
        self.assertIn("you: checked, 0 messages decided on", self.apply())
        self.assertEqual(len(self.questions()), 3)

    def test_a_second_look_can_wait_for_the_next_run(self):
        self.letters()
        self.apply(INBOX_JUDGING_SECONDS="0")
        self.assertEqual(({lines[-1]["why"] for lines in self.logged().values()}, len(self.questions())),
                         ({"left for the next run"}, 1))
        self.apply()
        self.assertEqual([self.last(subject)["outcome"] for subject in self.logged()], ["filter", "keep", "unsure"])
        self.assertEqual(len(self.questions()), 5)

    def test_without_a_policy_claude_is_not_asked(self):
        self.write("rules.md", SALE + TICKETS)
        self.claude(["", "exit"])
        self.add("Winter sale")
        self.apply()
        self.assertIn("Judge: not asked, since no rule has a policy\nRules: 2, 0 of them with a policy\n", self.inbox("check"))
        self.assertEqual(self.recorded("claude.jsonl"), [])


class AttachmentTest(RunTest):
    """A rule that goes by attachments, with a note on Priya."""

    def setUp(self):
        super().setUp()
        self.write("rules.md", NEWS.lstrip().replace("- Do", "- Attachments: read\n- Do"))
        self.note("people/priya.md", "- Email: priya@example.org")
        self.claude(["", "filter"], why="as told")

    def test_what_opens_a_file_and_what_the_log_says_of_it(self):
        forged = server_lines("example.org", "fail")
        for hours, subject, more in [
                (5, "Good news", {}), (4, "Odd news", {"sender": "Priya Natarajan <priya@evil.example>"}),
                (3, "Forged news", {"lines": forged + server_lines("example.org")}), (2, "Bare news", {"lines": ""})]:
            self.add(subject, hours=hours, files=[("news.pdf", PDF)], **more)
        self.add("Large news", hours=1.5)
        self.server.folders["INBOX"][-1]["size"] = 6 * 1024 ** 2
        self.add("Plain news")
        self.apply()
        self.assertEqual((self.there(), self.there("Filtered")),
                         (["Odd news", "Forged news", "Bare news", "Large news"], ["Good news", "Plain news"]))
        self.assertEqual([len(call["files"]) for call in self.asked()], [1, 0, 0, 0, 0, 0])
        for subject, outcome, why, files, names, said in [
                ("Good news", "filter", "as told", [1, 1], ["news.pdf"],
                 'your mail server confirmed the address, and it is saved in people/priya.md. Claude looked first: '
                 '"as told"'),
                ("Odd news", "unsure", "", [0, 1], ["news.pdf"], NEVER.format("News")),
                ("Forged news", "unsure", "", [0, 1], None,
                 "your mail server couldn't confirm that it's from this address"),
                ("Bare news", "unsure", "", [0, 1], None, "your mail server doesn't say whether it's from this address"),
                ("Large news", "unsure", "", [0, 0], None, "the email is larger than 5 MB")]:
            with self.subTest(subject):
                first = self.logged()[subject][0]
                self.assertEqual((first["outcome"], first["why"], first["files"], first.get("attachments")),
                                 (outcome, why, [*files, said], names))
                shown = next(line for line in self.inbox("log").split("\n") if f'"{subject}"' in line)
                began = f"{files[0]} of 1 files read" if files[1] else "files not read"
                self.assertTrue(shown.endswith(f"  ({began}: {said})"), shown)
        plain = self.logged()["Plain news"][0]
        self.assertEqual((plain["files"], "attachments" in plain), (None, False))

    def test_nothing_is_asked_that_nothing_hangs_on(self):
        """Sent is read for whom the user wrote to, and Claude looks first, only for a file that this can open."""
        self.server.lay_out(ICLOUD)
        self.server.send("ann@example.org", ago(100))
        reading = NEWS.replace("- Do", "- Attachments: read\n- Do")
        self.write("rules.md", SALE + reading + reading.replace("News", "Bills").replace("news", "bill")
                   .replace("- Attachments: read\n", ""))
        for subject, sender, more in [
                ("Plain news", "ann@example.org", {"files": ()}), ("A bill", "ann@example.org", {}),
                ("The news sale", "ann@example.org", {}), ("Hello", "ann@example.org", {}),
                ("Good news", "priya@example.org", {}), ("Forged news", "ann@example.org", {"lines": ""})]:
            self.add(subject, sender=sender, **{"files": [("news.pdf", PDF)], **more})
        self.apply()
        self.assertEqual((len(self.looks()), len(self.questions())), (1, 4))
        self.assertEqual((self.looks_for_answers(), len(self.commands("LOGIN"))), ((1, 0), 2))
        for number in range(2):
            self.add(f"Good news {number}", hours=0, sender="ann@example.org", files=[("news.pdf", PDF)])
        self.apply()
        self.assertEqual((len(self.looks()), len(self.questions())), (3, 6))
        self.assertEqual((self.looks_for_answers(), len(self.commands("LOGIN"))), ((2, 1), 5))

    def test_when_sent_cannot_be_read(self):
        """The files stay closed, what the text says counts, and nothing waits."""
        self.server.lay_out(ICLOUD)
        self.server.send("ann@example.org", ago(100))
        self.server.happens["EXAMINE"] = lambda folder: "NO not now" if "Sent" in folder else None
        self.claude(["Urgent", "flag"], ["", "filter"])
        for hours, subject, sender in ((4, "Urgent news", "ann@example.org"), (3, "Dull news", "ann@example.org"),
                                       (2, "Good news", "priya@example.org")):
            self.add(subject, hours=hours, sender=sender, files=[("news.pdf", PDF)])
        self.assertIn("you: checked, 3 messages decided on", self.apply())
        closed = "the address isn't in your notes or in the rule [News], and your Sent folder couldn't be read"
        self.assertEqual([(self.last(subject)["outcome"], self.last(subject)["files"]) for subject in (
            "Urgent news", "Dull news")], [("flag", [0, 1, closed]), ("unsure", [0, 1, closed])])
        self.assertEqual((self.last("Good news")["outcome"], self.last("Good news")["files"][:2]), ("filter", [1, 1]))
        self.assertEqual(self.commands("EXAMINE").count('EXAMINE "Sent Messages"'), 2)  # once for each reason
        self.server.happens.clear()
        self.assertIn("you: checked, 0 messages decided on", self.apply())

    def test_what_claude_leaves_closed(self):
        """The rule is asked without the file, and an answer that would file the message doesn't count."""
        self.claude(["<sender>", "leave"], ["Urgent", "flag"], ["", "filter"], why="as told")
        self.add("Good news", hours=2, files=[("news.pdf", PDF)])
        self.add("Urgent news", files=[("news.pdf", PDF)])
        self.apply()
        left = ('Claude left them closed: "as told", though your mail server confirmed the address, and it is saved in '
                "people/priya.md")
        self.assertEqual([(self.last(subject)["outcome"], self.last(subject)["files"]) for subject in (
            "Good news", "Urgent news")], [("unsure", [0, 1, left]), ("flag", [0, 1, left])])
        self.assertEqual(([call["files"] for call in self.asked()], self.there("Filtered")), ([[], []], []))
        self.assertIn(f"  [News]  (0 of 1 files read: {left})\n", self.inbox("log"))

    def test_which_earlier_emails_claude_is_told_of(self):
        """The last five with files from the same address, unless they stayed closed or were suspicious, also when
        something was done with them since. A trial and a list say the same as the job did."""
        files = [("news.pdf", PDF), ("news.txt", b"News")]
        self.claude(["Subject: News 3", "leave"], ["Subject: News 5", "suspicious"], ["", "keep"])
        for number in range(1, 11):
            self.add(f"News {number}", hours=40 - number, files=files if number != 6 else (),
                     sender="ann@example.org" if number == 7 else "priya@example.org")
        for sender in ("priya@example.org", "ann@example.org"):  # no rule is about these, so nobody looked at them
            self.add("Hello", hours=20, sender=sender, files=[("hello.txt", b"Hello")])
        self.apply()
        self.inbox("move", self.last("News 3")["id"], "--to", "trash")
        self.inbox("flag", self.last("News 5")["id"])
        self.add("News last", hours=0, files=[("news.pdf", PDF)])
        self.apply()

        def told():
            return {re.search("^Subject: (.*)$", look, re.M)[1]: re.findall('^[0-9-]{10} "(.*?)": (.*)$', look, re.M)
                    for look in self.looks()}
        names = '"news.pdf", "news.txt"'
        job = told()
        self.assertEqual(job["News 1"], [])
        self.assertEqual(job["News 4"], [("News 1", names), ("News 2", names)])
        self.assertEqual(job["News last"], [*((f"News {number}", names) for number in (4, 8, 9, 10)),
                                            ("Hello", '"hello.txt"')])
        for command, gone in (("try", ["News 5"]), ("apply", ["News 3", "News 5"])):  # by the folders that it reads
            for file in (self.home / "claude.jsonl", self.store / "answers.jsonl"):
                file.unlink()
            self.inbox(command)
            self.assertEqual(told(), {subject: before for subject, before in job.items() if subject not in gone})

    def test_a_suspicious_email_that_stays_is_no_earlier_one_either(self):
        self.write("rules.md", NEWS.replace("filter, flag, keep", "flag, keep\n- Attachments: read"))
        for offers, flags, outcome in (("IMAP4rev1 UIDPLUS", ["\\Flagged"], "keep"),
                                       ("IMAP4rev1 UIDPLUS", ["\\Answered"], "keep"), ("IMAP4rev1", [], "unsure")):
            with self.subTest(offers, flags=flags):
                self.begin_anew(ICLOUD)
                self.server.offers = offers
                self.claude(["Odd", "suspicious"], ["", "flag"])
                self.add("Good news", hours=3, files=[("good.pdf", PDF)])
                self.add("Odd news", hours=2, flags=flags, files=[("odd.pdf", PDF)])
                self.add("More news", hours=1, files=[("more.pdf", PDF)])
                self.apply()
                self.assertEqual((self.last("Odd news")["outcome"], self.last("Odd news")["files"][:2]), (outcome, [1, 1]))
                look = next(look for look in self.looks() if "Subject: More news" in look)
                self.assertEqual([name in look for name in ("good.pdf", "odd.pdf")], [True, False])

    def test_the_names_in_the_log_are_limited(self):
        self.add("Good news", files=[("x" * 5_000 + ".pdf", PDF)] + [(f"{number}.pdf", PDF) for number in range(11)])
        self.apply()
        first = self.logged()["Good news"][0]
        self.assertEqual(first["attachments"], ["x" * 100, *(f"{number}.pdf" for number in range(9))])
        self.assertEqual(first["files"][:2], [12, 12])

    def test_a_run_that_was_killed_leaves_one_decision(self):
        self.add("Good news", files=[("news.pdf", PDF)])
        self.killed_at("COPY", "run")
        self.apply()
        first, moved = self.logged()["Good news"]
        self.assertEqual((first["files"][:2], moved.get("moved"), "rule" in moved), ([1, 1], True, False))
        self.assertIn("(1 of 1 files read: ", self.inbox("log"))
        self.inbox("move", 1, "--to", "trash")  # which is a decision that rests on no file
        self.assertNotIn("files read", self.inbox("log"))

    def test_a_log_from_before(self):
        """0.7.1 wrote neither `files` nor `attachments`, and an update reads its lines."""
        self.add("Good news", files=[("news.pdf", PDF)])
        self.apply()
        lines = [{name: value for name, value in line.items() if name not in ("files", "attachments")}
                 for line in self.recorded(LOG)]
        self.write("log.jsonl", "".join(json.dumps(line) + "\n" for line in lines))
        output = self.inbox("log")
        self.assertIn('"Good news"', output)
        self.assertNotIn("files", output)
        self.assertNotIn("can't be read", output + self.inbox("status"))
        self.assertIn("0 messages decided on", self.apply())


class UnsaidTest(RunTest):
    """How many new emails in a row came without a word of the server on their sender."""
    READING = "## News\n- Subject: news\n- Attachments: read\n- Do: flag\n\nNewsletters.\n"

    def setUp(self):
        super().setUp()
        self.write("rules.md", self.READING)

    def after(self, *lines, **parts):
        """Handle one new email for each of these, and give the number."""
        for one in lines:
            self.number = getattr(self, "number", 0) + 1
            self.add(f"Email {self.number}", hours=0.01 - self.number / 10_000, lines=one, **parts)
        self.apply()
        return self.state()["unsaid"]

    def test_it_counts_those_in_a_row(self):
        self.assertEqual(self.after(), 0)
        self.assertEqual(self.after("", ""), 2)
        self.assertEqual(self.after(""), 3)
        self.assertEqual(self.after(), 3)
        for lines in (None, server_lines("example.org", "fail")):
            self.assertEqual(self.after("", lines, ""), 1)

    def test_what_says_nothing_about_the_server_is_passed_over(self):
        self.assertEqual(self.after("", ""), 2)
        self.assertEqual(self.after("", None, sender="ann@example.com"), 2)  # the account's own domain
        self.assertEqual(self.after("", sender="Ann"), 2)

    def test_what_a_provider_delivers_to_itself_is_passed_over(self):
        icloud, account = SERVERS["imap.mail.me.com"], {"address": "ann@club.example"}
        self.assertEqual(len(icloud.own), 3)
        for domain, counts in (*((own, False) for own in icloud.own), ("club.example", False),
                               ("lakeside.example", True)):
            message = types.SimpleNamespace(sender=f"dana@{domain}", domain=domain)
            self.assertIs(run.from_outside(message, account, icloud), counts, domain)
        self.assertFalse(run.from_outside(types.SimpleNamespace(sender="", domain=""), account, icloud))

    def test_an_email_that_is_tried_again_counts_once(self):
        self.write("rules.md", self.READING.replace("email", "news"))
        self.claude(["", "exit"])
        self.add("News", lines="")
        for _ in range(3):
            self.apply()
        self.assertEqual((self.state()["unsaid"], self.last("News")["outcome"]), (1, "not judged"))

    def test_without_a_name_or_a_rule_that_needs_it_there_is_nothing_to_count(self):
        for change in (lambda: self.set_account(confirms=None),
                       lambda: self.write("rules.md", self.READING.replace("- Attachments: read\n", ""))):
            self.begin_again()
            self.write("rules.md", self.READING)
            self.set_account(confirms="club.example")
            self.assertEqual(self.after("", ""), 2)
            change()
            self.assertEqual(self.after(""), 0)

    def test_a_run_that_fails_keeps_the_number(self):
        self.assertEqual(self.after("", ""), 2)
        self.set_state(checked=1)
        self.server.happens["SEARCH"] = lambda _: "NO not now"
        self.add("Another", lines="")
        self.apply(exit=1)
        self.assertEqual(self.state()["unsaid"], 2)


class SuspiciousTest(RunTest):
    """Mail in which Claude finds prompt injection."""

    def setUp(self):
        super().setUp()
        self.write("rules.md", FLAGS_NEWS)
        self.claude(["Odd", "suspicious"], ["", "flag"], why="as told")

    def listed(self):
        return json.loads((self.store / "state.json").read_text())["suspicious"]

    def test_it_goes_to_its_folder_at_once_whatever_the_rule_does(self):
        self.write("rules.md", FLAGS_NEWS + "\n## Menus\n- Subject: menu\n- Do: filter, keep\n- After: 1 day\n"
                   "- Attachments: read\n\nMenus.\n\n## Rest\n- Do: flag\n\nAnything urgent.\n")
        self.add("Odd news", hours=3, flags=["\\Seen"])
        self.add("Odd menu", hours=2, files=[("menu.pdf", PDF)])
        self.add("Odd request", hours=1)
        self.add("Good news", hours=0.5)
        received = [message["received"] for message in self.server.folders["INBOX"]]
        self.apply()
        self.assertEqual((self.there(), self.there("Suspicious")), (["Good news"], ["Odd news", "Odd menu", "Odd request"]))
        self.assertEqual([(message["received"], message["flags"]) for message in self.server.folders["Suspicious"]],
                         list(zip(received, [{"\\Seen"}, set(), set()])))
        self.assertEqual(self.server.folders["INBOX"][0]["flags"], {"\\Flagged"})
        for subject, rule in (("Odd news", "News"), ("Odd menu", "Menus"), ("Odd request", "Rest")):
            last = self.last(subject)
            self.assertEqual((last["rule"], last["outcome"], last["folder"], last["why"], last["moved"]),
                             (rule, "suspicious", "Suspicious", "as told", True))
        lines = len(self.recorded(LOG))
        self.apply()
        self.assertEqual((len(self.recorded(LOG)), self.there("Suspicious")), (lines, ["Odd news", "Odd menu", "Odd request"]))

    def test_what_the_user_flagged_or_answered_stays(self):
        self.add("Odd news", hours=2, flags=["\\Flagged"])
        self.add("Odd news again", hours=1, flags=["\\Answered"])
        self.apply()
        self.assertEqual((self.there(), self.commands("COPY")), (["Odd news", "Odd news again"], []))
        self.assertEqual([(self.last(subject)["outcome"], self.last(subject)["why"]) for subject in self.there()],
                         [("keep", "it had a flag already"), ("keep", "you answered it")])

    def test_a_move_that_was_killed_is_finished_whatever_claude_says_by_then(self):
        def says(answer):
            self.claude(["", answer])
            (self.store / "answers.jsonl").unlink(missing_ok=True)
        for command, where in (("COPY", (["Odd news"], [])), ("STORE", ([], ["Odd news"])), ("EXPUNGE", ([], ["Odd news"]))):
            with self.subTest(command):
                self.begin_again()
                says("suspicious")
                self.add("Odd news")
                self.killed_at(command, "run")
                says("flag")
                self.apply()
                self.assertEqual((self.there(), self.there("Suspicious")), where)
                last = self.last("Odd news")
                self.assertEqual((last["outcome"], last.get("moved")),
                                 ("flag", None) if command == "COPY" else ("suspicious", True))

    def test_where_it_cannot_go_there_it_is_unsure_and_the_rest_is_handled(self):
        for offers, marks, reason in (
                ("IMAP4rev1", {}, "the server can't remove a single message (it doesn't offer UIDPLUS), so mail can't be moved"),
                ("IMAP4rev1 UIDPLUS", {"Suspicious": "\\Junk"}, "mail can't be moved to \"Suspicious\", which is the "
                 "server's own folder for Junk")):
            with self.subTest(offers):
                self.begin_again()
                self.server.folders.update(dict.fromkeys(marks, []))
                self.server.offers, self.server.marks = offers, marks
                self.add("Odd news", hours=2)
                self.add("Good news", hours=1)
                self.apply()
                self.assertEqual([message["flags"] for message in self.server.folders["INBOX"]], [set(), {"\\Flagged"}])
                self.assertEqual((self.there(), self.commands("CREATE", "COPY")), (["Odd news", "Good news"], []))
                last = self.last("Odd news")
                self.assertEqual((last["outcome"], last["folder"], last["why"]),
                                 ("unsure", None, f"it looks like prompt injection (as told), and {reason}"))
                self.assertIsNone(self.state()["error"])

    def test_what_the_notice_goes_by(self):
        self.write("rules.md", SALE + TICKETS)
        self.add("Winter sale", hours=6)
        self.apply()
        self.assertEqual(self.listed(), [])
        self.write("rules.md", SALE + NEWS)
        self.set_state(checked=5.5)
        self.server.happens["COPY"] = lambda _: "NO not now"
        self.add("Odd news 1", hours=5)
        self.apply(exit=1)
        self.assertEqual(self.listed(), [])  # it isn't there yet
        self.server.happens.clear()
        for number in (2, 3, 4):
            self.add(f"Odd news {number}", hours=6 - number)
        self.apply()
        ids = [self.last(f"Odd news {number}")["id"] for number in (1, 2, 3, 4)]
        moved = {line["id"]: line["at"] for line in self.recorded(LOG) if line.get("moved")}
        self.assertEqual(self.listed(), [f"{id} {moved[id]}" for id in ids])
        self.inbox("undo", ids[1])
        moved.update({ids[2]: ago(29.9 * 24).isoformat(timespec="seconds"), ids[3]: ago(30.1 * 24).isoformat()})
        lines = self.recorded(LOG)
        for line in lines:
            if line.get("moved"):
                line["at"] = moved[line["id"]]
        self.write("log.jsonl", "".join(json.dumps(line) + "\n" for line in lines))
        self.apply()
        self.assertEqual(self.listed(), [f"{id} {moved[id]}" for id in (ids[0], ids[2])])


class UnsavedTest(unittest.TestCase):
    """Which addresses may belong to someone in the notes, by new mail and by what is listed already."""
    ADDRESS, OLD = "dana@lakeside-singers.example", "dana@old.example"
    NOTES = {"people/dana-whitlock.md": f"# Dana Whitlock\n\n- Email: {OLD} (former)\n"}
    DAYS = ["2026-11-03", "2026-11-20", "2026-12-02"]
    LISTED = {"address": ADDRESS, "name": "Dana Whitlock", "days": 3, "last": "2026-12-02"}

    def check(self, *addresses, days=(), name="Dana Whitlock", confirmed=True):
        """The check of an account to which these addresses wrote, and what its Sent folder says of each."""
        return types.SimpleNamespace(past=mock.Mock(**{"wrote.return_value": days}), came=[
            types.SimpleNamespace(sender=address, name=name, confirmed=confirmed) for address in addresses])

    def test_what_has_to_hold(self):
        """Sent is read when the rest does, since that can take a while."""
        for address, days, more, listed, looks in [
                (self.ADDRESS, self.DAYS, {}, True, 1), (self.ADDRESS, self.DAYS, {"confirmed": "iCloud"}, True, 1),
                (self.ADDRESS, self.DAYS, {"confirmed": False}, False, 0),
                (self.ADDRESS, self.DAYS, {"confirmed": None}, False, 0),
                (self.ADDRESS, self.DAYS[1:], {}, False, 1), (self.ADDRESS, [], {}, False, 1),
                (self.ADDRESS, None, {}, False, 1),  # it can't be read
                ("you@example.com", self.DAYS, {}, False, 0),
                ("d\u0430na@lakeside-singers.example", self.DAYS, {}, False, 0),  # a Cyrillic letter
                (self.ADDRESS, self.DAYS, {"name": "Dana"}, False, 0), (self.OLD, self.DAYS, {}, False, 0)]:
            check = self.check(address, days=days, **more)
            with self.subTest(address, days=days, **more):
                self.assertEqual(run.unsaved([], [check], self.NOTES, ["you@example.com"]), [self.LISTED] * listed)
                self.assertEqual(check.past.wrote.call_args_list, [mock.call(*check.came)] * looks)

    def test_what_is_listed_is_not_looked_up_again(self):
        """It keeps its numbers, and stays until the notes say whose it is or have nobody with that name."""
        before = {**self.LISTED, "days": 7, "last": "2026-12-20"}
        check = self.check(self.ADDRESS, self.ADDRESS, days=self.DAYS)
        self.assertEqual(run.unsaved([before], [check], self.NOTES, []), [before])
        self.assertEqual(check.past.wrote.call_count, 0)
        self.assertEqual(run.unsaved([], [check], self.NOTES, []), [self.LISTED])
        self.assertEqual(check.past.wrote.call_count, 1)
        text = self.NOTES["people/dana-whitlock.md"]
        for notes in ({"people/dana-whitlock.md": f"{text}- Email: {self.ADDRESS}\n"}, {}, {
                **self.NOTES, "people/tobias-lind.md": f"# Tobias Lind\n\n## Notes\n- {self.ADDRESS} is his\n"}):
            self.assertEqual(run.unsaved([before], [check], notes, []), [])

    def test_each_account_has_its_own_sent_folder(self):
        first, second = self.check("a@example.org", days=self.DAYS), self.check("b@example.org", days=["2026-12-02"])
        self.assertEqual([one["address"] for one in run.unsaved([], [first, second], self.NOTES, [])], ["a@example.org"])
        self.assertEqual([one["address"] for one in run.unsaved([], [second, first], self.NOTES, [])], ["a@example.org"])


class OfferTest(RunTest):
    """The same in a run, for mail from someone to whom the user wrote on three days."""
    DANA = "Dana Whitlock <dana@lakeside-singers.example>"

    def setUp(self):
        super().setUp()
        self.server.lay_out(ICLOUD)
        self.note("people/dana-whitlock.md", "- Name: Dana Whitlock")
        for days in (30, 20, 10):
            self.server.send(self.DANA, ago(24 * days))
        self.listed = {"address": "dana@lakeside-singers.example", "name": "Dana Whitlock", "days": 3,
                       "last": f"{ago(240):%Y-%m-%d}"}

    def written(self):
        return json.loads((self.store / "state.json").read_text())

    def opened(self):
        """The folders that were opened to read, in order."""
        return [command.partition(" ")[2].strip('"') for command in self.commands("EXAMINE")]

    def test_sent_is_opened_after_the_mail_of_each_account(self):
        self.serve("work", "you").lay_out(ICLOUD)
        self.start()
        for days in (30, 20, 10):
            self.server.send(self.DANA, ago(24 * days))
        self.add("Hello", sender=self.DANA)
        self.apply()
        self.assertEqual(self.written()["addresses"], [self.listed])
        self.assertEqual(self.opened()[-1], "Sent Messages")
        self.assertEqual((self.opened().count("Sent Messages"), self.opened().count("INBOX") > 1), (1, True))
        self.add("Hello again", sender=self.DANA, hours=0)
        self.apply()
        self.assertEqual((self.written()["addresses"], self.opened().count("Sent Messages")), ([self.listed], 1))

    def test_sent_is_not_opened_when_there_is_nobody_to_ask_about(self):
        """Each sender is saved, or there are no notes."""
        note = self.note("people/dana-whitlock.md", "- Name: Dana Whitlock", "- Email: dana@lakeside-singers.example")
        for subject in ("Hello", "Hello again"):
            self.add(subject, sender=self.DANA, hours=0)
            self.apply()
            self.assertEqual((self.last(subject)["outcome"], self.written()["addresses"], self.opened().count(
                "Sent Messages")), ("keep", [], 0))
            note.unlink(missing_ok=True)

    def test_an_address_of_an_account_that_is_not_started_is_the_users(self):
        self.serve("work", "you").lay_out(ICLOUD)
        self.start("you")
        self.set_account(address="Work@Example.com")
        for days in (30, 20, 10):
            self.server.send("work@example.com", ago(24 * days))
        self.add("Hello", sender="Dana Whitlock <work@example.com>")
        self.apply()
        self.assertEqual((self.written()["addresses"], self.last("Hello")["outcome"]), ([], "keep"))

    def test_when_sent_cannot_be_read(self):
        """No mail waits for it, and the next email of that sender is another chance. A mark for an answer counts."""
        self.server.happens["EXAMINE"] = lambda folder: "NO not now" if "Sent" in folder else None
        self.add("Winter sale", sender=self.DANA)
        self.add("Spring sale", flags=["\\Answered"])
        self.apply()
        state = self.state()
        self.assertEqual((self.there("Filtered"), state["error"], state["checked"]), (["Winter sale"], None, state["tried"]))
        self.assertEqual(self.there(), ["Spring sale"])
        self.assertEqual((self.written()["addresses"], self.opened().count("Sent Messages")), ([], 2))
        self.server.happens.clear()
        self.apply()
        self.assertEqual((self.written()["addresses"], self.opened().count("Sent Messages")), ([], 2))
        self.add("Hello", sender=self.DANA, hours=0)
        self.apply()
        self.assertEqual(self.written()["addresses"], [self.listed])

    def test_a_run_that_ends_there_has_saved_the_rest(self):
        """The email went to "Suspicious", which says nothing on whose the address is."""
        self.write("rules.md", FLAGS_NEWS)
        self.claude(["", "suspicious"])
        self.add("Good news", sender=self.DANA)
        self.killed_at("EXAMINE", "run", after='(EXAMINE "Sent Messages".*){2}')  # the first is for an answer to it
        state = self.written()
        self.assertEqual((len(state["suspicious"]), state["addresses"]), (1, []))
        self.assertEqual((self.there("Suspicious"), "checked" in self.state()), (["Good news"], True))
        self.add("More news", sender=self.DANA, hours=0)
        self.apply()
        state = self.written()
        self.assertEqual((len(state["suspicious"]), state["addresses"]), (2, [self.listed]))
