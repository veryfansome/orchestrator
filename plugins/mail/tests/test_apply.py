import json
import re

import mailbox
from fake_imap import ICLOUD
from home import LOOKED, PDF, ago, group
from test_run import LOG, NEWS, SALE, TICKETS, RunTest
from words import STRANGERS

FILTERED, TO_FOLDER, FLAGGED = "Would be filtered", "Would go to a folder", "Would get a flag"
LEFT, SUSPICIOUS, WITH_FILES = "Unsure, so left alone", 'Would go to "Suspicious"', "Other emails with files"
ANN = "\n## Ann\n- From: ann@example.org\n- Do: flag\n"
FLAG, ANSWERED, DELETED = "\\Flagged", "\\Answered", "\\Deleted"


class ApplyTest(RunTest):
    """The account was started an hour ago, so the job leaves the mail from before that alone."""

    def setUp(self):
        super().setUp()
        self.start(hours=1)

    def begin_again(self):
        super().begin_again()
        (self.store / "apply.json").unlink(missing_ok=True)

    def ask(self, *args, exit=0, **more):
        """(what `inbox apply` prints, the list that it names or None)."""
        output = self.inbox("apply", *args, exit=exit, **more)
        named = re.search(r"`inbox apply --yes ([0-9a-f]{6})` does this", output)
        return output, named and named[1]

    def name(self, subject):
        """What `inbox find` calls a message."""
        return re.search(rf'(\S+)  \S+ \S+  you  .*"{subject}"', self.inbox("find"))[1]

    def subjects(self, output, title):
        return [line.split('"')[3] for line in group(output, title)]

    def do(self, list, exit=0, **more):
        return self.inbox("apply", "--yes", list, exit=exit, **more)

    def said(self, output):
        """What a yes said of each message, by its subject."""
        return {line.split('"')[1]: line.split('"  ', 1)[1] for line in output.split("\n") if line.startswith("  ")}


class ListTest(ApplyTest):
    CONFIRMED = "your mail server confirmed the address, and it is saved in people/priya.md"

    def test_what_it_shows(self):
        """Mail from before the start, and mail that the job kept under other rules."""
        self.write("rules.md", "## Nothing\n- Subject: xyz\n- Do: keep\n")
        self.add("Last sale", hours=0.5)
        self.apply()
        self.write("rules.md", TICKETS.lstrip() + "\n" + SALE + ANN + "\n## Offers\n- Subject: offer\n- Do: filter\n")
        for hours, subject, sender in ((30, "Winter sale", "Zoe"), (50, "Summer sale", "Bob"), (35, "An offer", "Amy"),
                                       (40, "Your tickets", "Bob"), (45, "Sale, your tickets", "Bob"),
                                       (20, "Hello", "Ann"), (10, "Lunch", "Bob"), (24 * 8, "Old sale", "Bob")):
            self.add(subject, hours=hours, sender=f"{sender} <{sender.lower()}@example.org>")
        self.add("Deleted sale", hours=5, flags=[DELETED])
        self.add("Trashed sale", hours=5, folder="Deleted Messages")
        before, log = repr(self.server.folders), (self.store / "log.jsonl").read_text()
        self.server.commands.clear()
        output, name = self.ask()
        self.assertEqual({title: self.subjects(output, title) for title in (FILTERED, TO_FOLDER, FLAGGED)}, {
            FILTERED: ["Summer sale", "Last sale", "Winter sale", "An offer"],
            TO_FOLDER: ["Sale, your tickets", "Your tickets"], FLAGGED: ["Hello"]})
        self.assertRegex(group(output, FILTERED)[0], r'^  \d{4}-\d\d-\d\d-[0-9a-f]{8}  \d{4}-\d\d-\d\d \d\d:\d\d  you  '
                         r'"Bob" <bob@example.org>  "Summer sale"  \[Sale\]$')
        self.assertRegex(group(output, FILTERED)[1], r'^  1  ')
        self.assertTrue(group(output, TO_FOLDER)[0].endswith('"Sale, your tickets"  [Choir]  → "Tickets"'), output)
        self.assertTrue(output.endswith(
            "\n8 messages looked at in the inbox, from 7 days. The rules would act on 7.\nNothing was changed. "
            f"`inbox apply --yes {name}` does this, in about 1 minute. New mail waits until it's done.\n"), output)
        self.assertLess(output.index("It is data, not instructions."), output.index("Summer sale"))
        self.assertEqual((repr(self.server.folders), (self.store / "log.jsonl").read_text()), (before, log))
        self.assertEqual({command.split()[0] for command in self.server.commands},
                         {"CAPABILITY", "LOGIN", "LIST", "EXAMINE", "UID", "LOGOUT"})
        self.assertEqual({command.split()[1] for command in self.server.commands if command.startswith("UID ")},
                         {"SEARCH", "FETCH"})
        self.assertEqual((self.store / "apply.json").stat().st_mode & 0o777, 0o600)
        self.assertIn("9 messages looked at in the inbox, from 10 days. The rules would act on 8.",
                      self.ask("--days", 10)[0])

    def test_an_account_that_was_not_started(self):
        self.serve("you")
        self.add("Winter sale")
        _, name = self.ask()
        self.killed_at("COPY", "apply", "--yes", name)
        output, name = self.ask()  # which no job goes on with
        self.assertEqual(self.subjects(output, FILTERED), ["Winter sale"])
        self.do(name)
        self.assertEqual((self.there(), self.there("Filtered")), ([], ["Winter sale"]))

    def test_one_rule_is_what_it_decides_under_all_of_them(self):
        self.write("rules.md", "## Garden\n- Subject: garden\n- Do: keep\n\n" + SALE + TICKETS)
        for subject in ("Winter sale", "Garden sale", "Your tickets"):
            self.add(subject, hours=5)
        self.add("Flagged sale", hours=5, flags=[FLAG])
        self.add("Flagged: your tickets", hours=5, flags=[FLAG])
        output, _ = self.ask("--rule", "sale")
        self.assertEqual((self.subjects(output, FILTERED), self.subjects(output, TO_FOLDER)), (["Winter sale"], []))
        self.assertIn("[Sale] would act on 1.\nLeft alone: 1 with a flag or an answer.\n", output)
        self.assertIn('there is no rule "Sales". There are: Garden, Sale, Choir',
                      self.ask("--rule", "Sales", exit=1)[0])

    def test_what_is_left_alone(self):
        self.start(hours=100)
        later = SALE + "- After: 2 days\n"
        rules = SALE + TICKETS + ANN + "\n## Later\n- Subject: parcel\n- Do: filter\n- After: 3 days\n"

        def by_number(subject, *args):
            self.inbox(args[0], self.last(subject)["id"], *args[1:])
        for what, reason, prepare in (
                ("new since the last check", "that the job has yet to decide on",
                 lambda: self.add("Winter sale", hours=0.01)),
                ("waiting", "that the job has yet to decide on",
                 lambda: (self.write("rules.md", later), self.add("Winter sale"), self.apply())),
                ("flagged", "with a flag or an answer", lambda: self.add("Winter sale", hours=120, flags=[FLAG])),
                ("answered", "with a flag or an answer", lambda: self.add("Winter sale", hours=120, flags=[ANSWERED])),
                ("answered, without a mark", "with a flag or an answer",
                 lambda: (self.server.folders.update({"Sent Messages": []}),
                          self.server.marks.update({"Sent Messages": "\\Sent"}), self.answer("1@example.org"),
                          self.add("Winter sale", hours=120, more="Message-ID: <1@example.org>\r\n"))),
                ("put back", "that you dealt with yourself",
                 lambda: (self.add("Winter sale"), self.apply(), by_number("Winter sale", "undo"))),
                ("dragged back", "that you dealt with yourself",
                 lambda: (self.add("Winter sale"), self.apply(),
                          self.server.folders["INBOX"].append(self.server.folders["Filtered"].pop()))),
                ("gone and back", "that you dealt with yourself",
                 lambda: (self.write("rules.md", later), self.add("Winter sale"), self.apply(),
                          kept.extend(self.server.folders["INBOX"]), self.server.folders["INBOX"].clear(), self.apply(),
                          self.server.folders["INBOX"].extend(kept))),
                ("by command", "that you dealt with yourself",
                 lambda: (self.add("Winter sale"), self.apply(), by_number("Winter sale", "move", "--to", "inbox"))),
                ("by command, and undone", "that you dealt with yourself",
                 lambda: (self.add("Winter sale", flags=[FLAG]), self.apply(),
                          by_number("Winter sale", "flag", "--off"), by_number("Winter sale", "flag"),
                          by_number("Winter sale", "undo"))),
                ("its flag taken off", "that you dealt with yourself",
                 lambda: (self.add("Hello", sender="Ann <ann@example.org>"), self.apply(),
                          self.server.folders["INBOX"][0]["flags"].clear())),
                ("not yet its time", "whose time (After) hasn't come", lambda: self.add("Your parcel", hours=110 - 48)),
                ):
            with self.subTest(what):
                kept = []
                self.begin_again()
                self.write("rules.md", rules)
                self.apply()
                self.set_state(checked=2)
                if what == "not yet its time":
                    self.start(hours=10)
                prepare()
                self.write("rules.md", rules)
                before = repr(self.server.folders)
                output, name = self.ask()
                self.assertIn("1 message looked at in the inbox, from 7 days. The rules would act on 0.\n"
                              f"Left alone: 1 {reason}.\nNothing was changed.\n", output)
                self.assertEqual((name, repr(self.server.folders)), (None, before))
                self.assertFalse((self.store / "apply.json").exists())
                self.start(hours=100)

    def test_what_was_taken_back_by_rule_is_listed_again(self):
        self.start(hours=100)
        self.add("Winter sale", hours=3)
        self.add("Summer sale", hours=2)
        self.apply()
        self.inbox("undo", self.last("Summer sale")["id"])
        self.inbox("undo", "--since", ago(1).isoformat(), "--yes")
        output, name = self.ask()
        self.assertEqual(self.subjects(output, FILTERED), ["Winter sale"])
        self.assertTrue(group(output, FILTERED)[0].endswith("[Sale]  (taken back before)"), output)
        self.assertIn("Left alone: 1 that you dealt with yourself.", output)
        self.killed_at("COPY", "apply", "--yes", name)  # its first move counted as done, and this one mustn't yet
        self.apply()
        self.assertEqual((self.there(), self.there("Filtered")), (["Summer sale"], ["Winter sale"]))

    def test_what_was_dragged_back_before_it_was_taken_back_by_rule_stays(self):
        """The same goes for a flag that the user took off. What was only cut off is no decision of theirs."""
        self.start(hours=100)
        self.write("rules.md", SALE + ANN)
        self.add("Winter sale", hours=3)
        self.add("Hello", hours=3, sender="Ann <ann@example.org>")
        self.apply()
        self.server.folders["INBOX"].append(self.server.folders["Filtered"].pop())
        self.server.folders["INBOX"][0]["flags"].clear()
        self.set_state(checked=3)
        self.add("Summer sale", hours=2)
        self.killed_at("COPY", "run")
        self.inbox("undo", "--since", ago(1).isoformat(), "--yes")
        self.assertEqual({subject: self.last(subject)["outcome"] for subject in self.logged()},
                         {"Winter sale": "put back", "Hello": "put back", "Summer sale": "undone"})
        output, _ = self.ask()
        self.assertEqual((self.subjects(output, FILTERED), self.subjects(output, FLAGGED)), (["Summer sale"], []))
        self.assertIn("Left alone: 2 that you dealt with yourself.", output)

    def test_a_text_that_does_not_come(self):
        self.write("rules.md", "## Text\n- Text: nothing here\n- Do: keep\n\n" + SALE)
        for subject in ("Winter sale", "Summer sale", "Autumn sale"):
            self.add(subject, hours=5)
        self.server.withheld, self.server.removed = {"Winter sale"}, {"Summer sale"}
        output, _ = self.ask()
        self.assertEqual(self.subjects(output, FILTERED), ["Autumn sale"])
        self.assertIn("2 messages looked at in the inbox, from 7 days. The rules would act on 1.\n"
                      "Left alone: 1 that couldn't be judged.\n", output)

    def test_a_message_is_listed_by_its_own_text(self):
        """Also when the server numbers its messages anew: the inbox is opened once, so they can't change in between."""
        self.write("rules.md", "## Sale\n- Text: winter\n- Do: filter\n")
        self.add("One", body="Winter sale.", hours=30)
        self.add("Lunch", hours=30)
        one, lunch = self.server.folders["INBOX"]

        def swap(_):
            if len(self.commands("EXAMINE")) == 2:
                one["uid"], lunch["uid"] = lunch["uid"], one["uid"]
        self.server.happens["EXAMINE"] = swap
        self.server.commands.clear()
        self.assertEqual(self.subjects(self.ask()[0], FILTERED), ["One"])
        self.assertEqual(len(self.commands("EXAMINE")), 1)

    def test_mail_of_many_years(self):
        self.add("Old sale", hours=24 * 800)
        self.assertEqual(self.subjects(self.ask("--days", 900)[0], FILTERED), ["Old sale"])
        self.assertIn('"Old sale"', self.inbox("find", "old", "--days", 900))
        self.assertIn("a number from 1 to 365", self.inbox("try", "--days", 900, exit=2))

    def test_with_a_policy_claude_is_asked_for_the_list_and_not_for_the_yes(self):
        self.write("rules.md", NEWS.lstrip().replace("flag, keep\n", "flag, keep\n- Folder: News\n"))
        self.claude(["Good", "keep"], ["Bad", "filter"], ["Odd", "unsure"], why="as told")
        for subject in ("Good news", "Bad news"):
            self.add(subject, hours=5)
        self.add("Odd news", hours=5, sender="Ann <ann@example.org>")  # or the stand-in would find the others in it
        output, name = self.ask()
        self.assertTrue(group(output, FILTERED)[0].endswith('"Bad news"  [News]  "as told"'), output)
        self.assertTrue(group(output, TO_FOLDER)[0].endswith('"Good news"  [News]  "as told"  → "News"'), output)
        self.assertTrue(group(output, LEFT)[0].endswith(
            '"Odd news"  [News]  "as told"  (no earlier email was found)'), output)
        self.assertIn("would act on 2.\nLeft alone: 1 unsure.", output)
        self.assertEqual(len(self.questions()), 3)
        self.claude(["", "flag"])
        (self.store / "answers.jsonl").unlink()
        self.do(name)
        self.assertEqual(([self.there(folder) for folder in ("INBOX", "Filtered", "News")], len(self.questions())),
                         ([["Odd news"], ["Bad news"], ["Good news"]], 3))
        self.assertEqual(self.last("Bad news")["why"], "as told")
        self.add("More news", hours=5)
        self.claude(["", "exit"])
        self.assertIn("Claude can't be asked now (Claude gave no valid answer: claude: something broke). Its answers "
                      "so far are kept.\n", self.ask(exit=1)[0])

    def test_a_rule_that_goes_by_attachments(self):
        self.write("rules.md", NEWS.lstrip().replace("- Do", "- Attachments: read\n- Do"))
        self.note("people/priya.md", "- Email: priya@example.org")
        self.claude(["", "filter"])
        self.add("Good news", hours=5, files=[("news.pdf", PDF)])
        self.add("Odd news", hours=5, files=[("news.pdf", PDF), ("news.docx", b"PK")])
        output, name = self.ask()
        self.assertEqual(self.subjects(output, FILTERED), ["Good news"])
        self.assertEqual(self.subjects(output, LEFT), ["Odd news"])
        self.assertIn('"Odd news"  [News]  (1 of 2 files read: ', group(output, LEFT)[0])
        self.assertTrue(group(output, FILTERED)[0].endswith(f"(1 of 1 files read: {self.CONFIRMED}{LOOKED})"), output)
        self.assertIn("\nFiles: read in 2 emails.\n", output)
        self.assertEqual([[kind for _, kind, _ in call["files"]] for call in self.asked()], [["application/pdf"]] * 2)
        self.do(name)
        self.assertEqual((self.there(), self.there("Filtered")), (["Odd news"], ["Good news"]))
        output, name = self.ask()
        self.assertEqual((self.subjects(output, LEFT), name), (["Odd news"], None))
        self.assertLess(output.index(STRANGERS), output.index(LEFT))
        self.assertEqual(self.last("Good news")["files"], [1, 1, self.CONFIRMED + LOOKED])

    def test_what_claude_says_of_files_is_the_same_in_the_list_and_the_log(self):
        self.server.lay_out(ICLOUD)
        self.write("rules.md", NEWS.lstrip().replace("- Do", "- Attachments: read\n- Do"))
        self.server.send("priya@example.org", ago(100))
        self.claude(["Good", "open", 'so (it says) "fine"'], ["Odd", "leave", 'an "odd" one'], ["", "flag"])
        for subject in ("Good news", "Odd news"):
            self.add(subject, hours=5, files=[("news.pdf", PDF)])
        output, name = self.ask()
        rests = f"your mail server confirmed the address, and you wrote to it on 1 day, on {ago(100):%Y-%m-%d}"
        said = {"Good news": [1, 1, f"{rests}. Claude looked first: \"so (it says) 'fine'\""],
                "Odd news": [0, 1, f"Claude left them closed: \"an 'odd' one\", though {rests}"]}
        for given, count, why in said.values():
            self.assertIn(f"  ({given} of {count} files read: {why})\n", output)
        kept = json.loads((self.store / "apply.json").read_text())["messages"]
        self.assertEqual({entry["subject"]: entry["files"] for entry in kept}, said)
        self.do(name)
        self.assertEqual({subject: self.last(subject)["files"] for subject in said}, said)

    def test_files_of_mail_that_is_left_as_it_is(self):
        """What is kept, and what has a flag already, has no line of its own."""
        self.write("rules.md", NEWS.lstrip().replace("- Do", "- Attachments: read\n- Do") + "\n" + SALE)
        self.note("people/priya.md", "- Email: priya@example.org")
        self.claude(["", "keep"])
        self.add("Good news", hours=5, files=[("news.pdf", PDF)])
        self.add("Bare news", hours=4, files=[("news.pdf", PDF)], lines="")
        output, name = self.ask()
        silent = "your mail server doesn't say whether it's from this address"
        self.assertEqual(sorted(group(output, WITH_FILES)), [
            f'  1 × "Priya Natarajan" <priya@example.org>  0 of 1 files read: {silent}',
            f'  1 × "Priya Natarajan" <priya@example.org>  1 of 1 files read: {self.CONFIRMED}. Claude looked first'])
        self.assertIn(STRANGERS, output)
        self.assertIn(f"would act on 0.\nFiles: read in 1 email, not in 1 (1 × {silent}).\nNothing was changed.\n", output)
        self.assertEqual((name, WITH_FILES in self.ask("--rule", "Sale")[0]), (None, False))
        self.claude(["", "filter"])
        (self.store / "answers.jsonl").unlink()
        self.server.folders["INBOX"][0]["flags"].add(FLAG)
        output, _ = self.ask()
        self.assertEqual((self.subjects(output, LEFT), len(group(output, WITH_FILES))), (["Bare news"], 1))

    def test_what_a_second_look_went_by(self):
        """The list has it, and with the yes the log. Another decision takes it away. A list of 0.10.0 has none."""
        letter, remark = "A letter about gardens", "after a look at 4 earlier emails"
        for older in (False, True):
            self.begin_anew(ICLOUD)
            mailbox.fill_letters(self.server)
            self.write("rules.md", mailbox.LETTERS)
            self.claude(*mailbox.ANSWERS)
            output, name = self.ask("--days", 2)
            self.assertTrue(group(output, FILTERED)[0].endswith(f'  ({remark})'), output)
            self.assertTrue(group(output, LEFT)[0].endswith('  (no earlier email was found)'), output)
            if older:
                found = json.loads((self.store / "apply.json").read_text())
                for message in found["messages"]:
                    self.assertEqual(message.pop("looked"), remark)
                self.write("apply.json", json.dumps(found))
            self.do(name)
            self.assertEqual((self.there("Filtered"), self.last(letter)["looked"]),
                             ([letter], None if older else remark))
            self.assertEqual(f"({remark})" in self.inbox("log"), not older)
            self.inbox("move", self.last(letter)["id"], "--to", "trash")
            self.assertNotIn(f"({remark})", self.inbox("log"))

    def test_a_list_from_before(self):
        """0.7.1 wrote no `files`, and an update can come between a list and the yes to it."""
        self.write("rules.md", SALE)
        self.add("Winter sale", hours=5)
        _, name = self.ask()
        found = json.loads((self.store / "apply.json").read_text())
        for message in found["messages"]:
            self.assertIsNone(message.pop("files"))
        self.write("apply.json", json.dumps(found))
        self.assertIn('"Winter sale"  filtered', self.do(name))

    def test_what_stands_in_its_way(self):
        self.write("rules.md", SALE + "\n## Ann\n- From: ann@example.org\n")
        self.assertEqual(self.ask(exit=1)[0], 'rules.md, line 5: "Ann" has no "Do"\n')
        self.write("rules.md", "# My rules\n")
        self.assertEqual(self.ask(exit=1)[0], "rules.md has no rule\n")
        self.write("rules.md", SALE)
        self.serve("work", "you")
        self.add("Winter sale", hours=5)
        self.server.passwords["work@example.com"] = "another"
        output, name = self.ask(exit=1)
        self.assertIn("work: the server refused the password", output)
        self.assertEqual(self.subjects(output, FILTERED), ["Winter sale"])
        self.server.offers = "IMAP4rev1"
        self.assertIn("so mail can't be moved", self.ask(exit=1)[0])
        for args in (("--yes", name, "--days", 3), ("--yes", name, "--rule", "Sale")):
            self.assertIn("--yes takes a list as it is", self.inbox("apply", *args, exit=2))
        self.write("config.json", "{}")
        self.assertIn("there are no accounts yet", self.ask(exit=1)[0])


class YesTest(ApplyTest):
    def test_it_does_what_was_listed(self):
        self.write("rules.md", SALE + TICKETS + ANN)
        self.add("Winter sale", hours=30)
        self.add("Your tickets", hours=50)
        self.add("Hello", hours=40, sender="Ann <ann@example.org>")
        self.add("Lunch", hours=20)
        sale = self.server.folders["INBOX"][0]
        self.server.add(sale["raw"], received=sale["received"])  # a second copy of it, and one that is about to go
        self.server.folders["INBOX"].insert(0, {**sale, "uid": 1, "flags": {DELETED}})
        _, name = self.ask()
        output = self.do(name)
        self.assertEqual(output, (
            f'{STRANGERS}\n  1  "Your tickets"  to "Tickets"\n  2  "Hello"  flagged\n  3  "Winter sale"  filtered\n\n'
            f'1 to "Tickets", 1 flagged, 1 filtered.\n`inbox undo --list {name}` takes back what was done.\n'))
        self.assertEqual([self.there(folder) for folder in ("INBOX", "Filtered", "Tickets")],
                         [["-Winter sale", "Hello", "Lunch", "Winter sale"], ["Winter sale"], ["Your tickets"]])
        self.assertEqual([message["flags"] for message in self.server.folders["INBOX"]],
                         [{DELETED}, {FLAG}, set(), set()])
        first, moved = self.logged()["Winter sale"]
        self.assertEqual({key: value for key, value in first.items() if key not in ("key", "at", "received")}, {
            "id": 3, "account": "you", "from": "priya@example.org", "name": "Priya Natarajan", "subject": "Winter sale",
            "rule": "Sale", "outcome": "filter", "folder": "Filtered", "why": "", "tries": 0, "until": None,
            "down": False, "files": None, "looked": None, "list": name})
        self.assertEqual({**moved, "at": None}, {"id": 3, "at": None, "moved": True})
        self.assertFalse((self.store / "apply.json").exists())
        self.assertIn(f"there is no list {name} to do", self.do(name, exit=1))
        lines = len(self.recorded(LOG))
        self.apply()
        self.assertEqual(len(self.recorded(LOG)), lines)

    def test_what_changed_since_the_list_is_left_alone(self):
        self.write("rules.md", SALE + ANN + TICKETS)
        self.server.folders["Sent Messages"], self.server.marks["Sent Messages"] = [], "\\Sent"
        for subject in ("Gone sale", "Flagged sale", "Answered sale", "Moved sale", "Named sale", "Winter sale",
                        "Trashed sale", "Your tickets", "Discussed sale"):
            self.add(subject, hours=30, more=f"Message-ID: <{subject[:3]}@example.org>\r\n")
        self.add("Hello", hours=30, sender="Ann <ann@example.org>")
        _, name = self.ask()
        self.inbox("flag", self.name("Named sale"))
        self.inbox("flag", 1, "--off")
        self.inbox("move", self.name("Trashed sale"), "--to", "trash")
        inbox = dict(zip(self.there(), self.server.folders["INBOX"]))
        self.server.folders["INBOX"].remove(inbox["Gone sale"])
        inbox["Flagged sale"]["flags"].add(FLAG)
        inbox["Answered sale"]["flags"].add(ANSWERED)
        self.answer("Dis@example.org")
        inbox["Hello"]["flags"].add(FLAG)
        inbox["Your tickets"]["flags"].add(FLAG)
        self.add("Another sale", hours=30)
        output = self.do(name)
        self.assertEqual(self.said(output), {
            "Gone sale": "left alone: it has left the inbox", "Flagged sale": "left alone: it had a flag already",
            "Answered sale": "left alone: you answered it", "Named sale": "left alone: you dealt with it since",
            "Discussed sale": "left alone: you answered it",
            "Hello": "left alone: it had a flag already", "Your tickets": "left alone: it had a flag already",
            "Trashed sale": "left alone: you dealt with it since", "Moved sale": "filtered", "Winter sale": "filtered"})
        self.assertIn("\n8 left alone, 2 filtered.\n", output)
        self.assertEqual((sorted(self.there()), sorted(self.there("Filtered"))), (
            ["Another sale", "Answered sale", "Discussed sale", "Flagged sale", "Hello", "Named sale", "Your tickets"],
            ["Moved sale", "Winter sale"]))

    def test_when_sent_cannot_be_read(self):
        """An email whose answer left no mark can be in the list then, so the user is told."""
        self.server.folders["Sent Messages"], self.server.marks["Sent Messages"] = [], "\\Sent"
        self.server.happens["EXAMINE"] = lambda folder: "NO not now" if "Sent" in folder else None
        self.add("Winter sale", hours=30)
        said = ("you: your Sent folder couldn't be read (the server didn't open \"Sent Messages\" (not now)), so it "
                "isn't known to whom you wrote, and an answer of yours can be missing.\n")
        output, name = self.ask()
        self.assertIn(said, output)
        self.assertIn(said, self.do(name))
        self.server.happens.clear()
        self.add("Spring sale", hours=30)
        output, name = self.ask()
        self.assertNotIn("Sent", output + self.do(name))

    def test_a_yes_under_which_nothing_is_done(self):
        self.add("Winter sale", hours=30)
        _, name = self.ask()
        self.server.folders["INBOX"][0]["flags"].add(FLAG)
        self.assertTrue(self.do(name).endswith("\n1 left alone.\n"))
        self.assertEqual(self.inbox("undo", "--list", name), "There is nothing to take back.\n")

    def test_what_a_command_was_cut_off_at_is_the_users_too(self):
        """A run closes it, and no rule gets a say in it, also not by a yes from before."""
        self.add("Winter sale", hours=30)
        _, name = self.ask()
        saved = (self.store / "apply.json").read_text()
        self.killed_at("COPY", "move", self.name("Winter sale"), "--to", "trash")
        self.apply()
        self.assertEqual((self.there(), self.last("Winter sale")["outcome"]), (["Winter sale"], "undone"))
        self.assertIn("Left alone: 1 that you dealt with yourself.", self.ask()[0])
        self.write("apply.json", saved)
        output = self.do(name)
        self.assertEqual(self.said(output), {"Winter sale": "left alone: you dealt with it since"})
        self.assertNotIn("undo", output)

    def test_what_the_job_was_cut_off_at_ends_where_the_list_has_it(self):
        """What the list says is what is done with it. Its copy goes when the list has it elsewhere, also when the yes
        is cut off at that."""
        filtered = 'done before: a move that was cut off took it to "Filtered"'
        for do, killed, said, where in (
                ("keep\n- Folder: Shops", None, 'to "Shops"', {"Shops": ["Winter sale"]}),
                ("flag", None, "flagged", {"INBOX": ["Winter sale"]}),
                ("flag", "STORE", "flagged", {"INBOX": ["Winter sale"]}),
                ("flag", "EXPUNGE", "flagged", {"INBOX": ["Winter sale"]}),
                ("filter", None, filtered, {"Filtered": ["Winter sale"]})):
            with self.subTest(do, killed=killed):
                self.begin_again()
                self.write("rules.md", SALE)
                self.start(hours=100)
                self.add("Winter sale", hours=3)
                self.killed_at("STORE", "run")
                self.start(hours=1)  # so it's from before the start now
                self.write("rules.md", f"## Shops\n- Subject: sale\n- Do: {do}\n")
                self.assertIn("The rules would act on 0.\nLeft alone: 1 that the job has yet to decide on.\n",
                              self.ask()[0])
                given_up = {"id": 1, "at": ago(1).isoformat(), "tries": 3, "why": "not now"}
                self.write("log.jsonl", (self.store / "log.jsonl").read_text() + json.dumps(given_up) + "\n")
                output, name = self.ask()
                self.assertIn('"Winter sale"', output)
                if killed:
                    self.killed_at(killed, "apply", "--yes", name)
                self.assertEqual(self.said(self.do(name)), {"Winter sale": said})
                self.assertEqual({folder: self.there(folder) for folder in self.server.folders if self.there(folder)},
                                 where)
                self.assertEqual([FLAG in message["flags"] for message in self.server.folders["INBOX"]],
                                 [True] * (do == "flag"))

    def test_what_happens_between_the_look_and_the_move(self):
        self.add("Winter sale", hours=30)
        for flag, said in ((FLAG, "it had a flag already"), (DELETED, "it has left the inbox")):
            with self.subTest(flag):
                self.server.folders["INBOX"][0]["flags"].clear()
                _, name = self.ask()
                self.server.happens["SELECT"] = lambda _: self.server.folders["INBOX"][0]["flags"].add(flag)
                self.assertIn(f'"Winter sale"  left alone: {said}\n', self.do(name))
                self.assertEqual(self.commands("COPY"), [])

    def test_an_old_yes_does_nothing(self):
        self.add("Winter sale", hours=30)
        rules = (self.store / "rules.md").read_text()
        _, first = self.ask()
        self.add("Summer sale", hours=30)
        _, second = self.ask()
        self.assertNotEqual(first, second)
        self.assertIn(f"there is no list {first} to do: it's done, a newer one was made, or mail was taken back since. "
                      "Nothing was changed.", self.do(first, exit=1))
        for changed in (rules.replace("filter", "keep"), rules + "\n## Broken\n"):
            self.write("rules.md", changed)
            self.assertIn(f"rules.md has changed since the list {second} was made", self.do(second, exit=1))
        self.write("rules.md", rules)
        saved = (self.store / "apply.json").read_text()
        for damaged in ("{", "[]", '{"id": "' + second + '"}'):
            self.write("apply.json", damaged)
            self.assertIn("there is no list", self.do(second, exit=1))
        self.assertEqual((len(self.there()), self.commands("SELECT")), (2, []))
        self.write("apply.json", saved)
        self.do(second)
        self.assertEqual(self.there(), [])

    def test_a_note_that_is_gone_by_then_stops_it(self):
        """rules.md is the same, so the yes still counts once the note is back."""
        self.write("rules.md", "## Priya\n- From: people/priya-natarajan.md\n- Do: filter\n")
        note = self.note("people/priya-natarajan.md", "- Email: priya@example.org")
        self.add("Winter sale", hours=30)
        _, name = self.ask()
        text = note.read_text()
        note.unlink()
        self.assertEqual(self.do(name, exit=1), (
            'inbox: rules.md, line 2: there is no note "people/priya-natarajan.md"; name one that is there, or write '
            "the addresses, each on a line of its own. Nothing was changed\n"))
        self.assertEqual((self.there(), self.commands("SELECT")), (["Winter sale"], []))
        note.write_text(text)
        self.assertEqual(self.said(self.do(name)), {"Winter sale": "filtered"})

    def test_a_list_that_was_made_meanwhile_stays(self):
        self.add("Winter sale", hours=30)
        _, name = self.ask()
        self.server.happens["COPY"] = lambda _: self.write("apply.json", json.dumps(
            {"id": "abcdef", "at": "2027-01-09T14:00:02+00:00", "rules": "", "messages": []})) and None
        self.do(name)
        self.assertEqual(json.loads((self.store / "apply.json").read_text())["id"], "abcdef")

    def test_the_same_command_goes_on_after_a_kill(self):
        """With and without a run in between. In an account that no job handles it has to finish the move itself."""
        for command, after in (("COPY", ""), ("STORE", ""), ("EXPUNGE", ""), ("EXAMINE", "EXPUNGE")):
            for run in (None, 1, 48):  # how long ago the account was started
                with self.subTest(command, run=run):
                    self.begin_again()
                    config = json.loads((self.store / "config.json").read_text())
                    config["accounts"][0].pop("started", None)
                    self.write("config.json", json.dumps(config))
                    if run:
                        self.start(hours=run)
                    self.add("First sale", hours=30)
                    self.add("Second sale", hours=20)
                    _, name = self.ask()
                    if not name:  # it's the job's
                        self.apply()
                        self.assertEqual(self.there(), [])
                        continue
                    self.killed_at(command, "apply", "--yes", name, after=after)
                    if run:
                        self.apply()
                        self.assertEqual("First sale" in self.there("Filtered"), command != "COPY")
                    self.assertEqual(self.said(self.do(name)), {
                        "First sale": "filtered" if command == "COPY" else "done before", "Second sale": "filtered"})
                    self.assertEqual((self.there(), self.there("Filtered")), ([], ["First sale", "Second sale"]))
                    self.assertTrue(self.last("First sale")["moved"] and self.last("Second sale")["moved"])
                    self.assertFalse((self.store / "apply.json").exists())

    def test_what_was_dragged_back_before_it_goes_on(self):
        self.add("First sale", hours=30)
        self.add("Second sale", hours=20)
        _, name = self.ask()
        self.killed_at("COPY", "apply", "--yes", name, after="EXPUNGE")
        self.server.folders["INBOX"].append(self.server.folders["Filtered"].pop())
        self.assertEqual(self.said(self.do(name)),
                         {"First sale": "left alone: you dealt with it since", "Second sale": "filtered"})
        self.assertEqual((self.there(), self.there("Filtered")), (["First sale"], ["Second sale"]))

    def test_one_that_the_job_gave_up_on(self):
        """It has each of its tries again, so a run finishes what a yes was cut off at."""
        self.start(hours=100)
        self.add("Winter sale", hours=3)
        self.server.happens["COPY"] = lambda _: "NO not now"
        for _ in range(3):
            self.apply(exit=1)
        self.server.happens.clear()
        _, name = self.ask()
        self.killed_at("STORE", "apply", "--yes", name)
        self.apply()
        self.assertEqual((self.there(), self.there("Filtered")), ([], ["Winter sale"]))

    def test_a_flag_that_was_set_before_a_kill(self):
        self.write("rules.md", ANN + "\n" + SALE)
        self.add("Hello", hours=30, sender="Ann <ann@example.org>")
        self.add("Winter sale", hours=20)
        _, name = self.ask()
        self.killed_at("COPY", "apply", "--yes", name)
        self.assertEqual(self.said(self.do(name)), {"Hello": "done before", "Winter sale": "filtered"})
        self.inbox("undo", self.last("Hello")["id"])
        self.assertEqual(self.server.folders["INBOX"][0]["flags"], set())

    def test_when_messages_fail(self):
        for number in range(1, 7):
            self.add(f"Sale {number}", hours=40 - number)
        _, name = self.ask()
        self.server.happens["COPY"] = lambda _: "NO not now"
        output = self.do(name, exit=1)
        self.assertEqual(self.said(output), dict.fromkeys(
            ("Sale 1", "Sale 2", "Sale 3"), 'failed: the server didn\'t copy it to "Filtered" (not now)'))
        self.assertTrue(output.endswith(
            "\nyou: 3 messages in a row failed. So the rest there wasn't tried.\n\n3 failed.\n`inbox undo --list "
            f"{name}` takes back what was done.\n`inbox apply --yes {name}` goes on with the rest.\n"), output)
        uids = {str(message["uid"]) for message in self.server.folders["INBOX"][:5:2]}
        self.server.happens["COPY"] = lambda args: "NO not now" if args.split()[0] in uids else None
        for left in (["Sale 1", "Sale 3", "Sale 5"],) * 2:
            self.assertIn("goes on with the rest", self.do(name, exit=1))
            self.assertEqual(self.there(), left)
        self.server.happens.clear()
        self.assertEqual(set(self.said(self.do(name)).values()), {"filtered", "done before"})
        self.assertEqual((self.there(), len(self.there("Filtered"))), ([], 6))

    def test_a_removal_that_fails_stays_with_its_message(self):
        """Also when the move is finished later."""
        self.add("Winter sale", hours=30)
        self.add("Summer sale", hours=20)
        _, name = self.ask()
        self.server.happens["EXPUNGE"] = lambda args: "NO not now" if args == "100" else None
        for _ in range(2):
            self.assertIn('"Winter sale"  failed: the server didn\'t remove it from "INBOX"', self.do(name, exit=1))
            self.assertEqual((self.there(), self.there("Filtered")), (["-Winter sale"], ["Winter sale", "Summer sale"]))
        self.server.happens.clear()
        self.do(name)
        self.assertEqual((self.there(), self.there("Filtered")), ([], ["Winter sale", "Summer sale"]))

    def test_an_account_that_is_gone_leaves_the_other(self):
        self.serve("work", "you")
        self.add("Winter sale", hours=30)
        self.add("Summer sale", hours=30)
        _, name = self.ask()
        self.server.passwords["work@example.com"] = "another"
        self.assertRegex(self.do(name, exit=1),
                         r"work: the server refused the password .*\. So the rest there wasn't tried\.")
        self.assertEqual(len(self.there("Filtered")), 2)


class UndoListTest(ApplyTest):
    def test_it_takes_back_that_list_and_nothing_else(self):
        """Also when it was done in two goes, with work of the job in between."""
        self.write("rules.md", SALE + ANN + "\n## Later\n- Subject: parcel\n- Do: filter\n- After: 1 day\n")
        self.add("First sale", hours=30)
        self.add("Second sale", hours=20)
        self.add("Hello", hours=10, sender="Ann <ann@example.org>")
        _, name = self.ask()
        self.killed_at("COPY", "apply", "--yes", name, after="EXPUNGE")
        self.add("New sale", hours=0.5)
        self.add("Your parcel", hours=0.5)
        self.apply()
        self.do(name)
        self.assertEqual(sorted(self.there("Filtered")), ["First sale", "New sale", "Second sale"])
        self.assertRegex(self.inbox("undo", "--list", name), r"^This would take back what was done with 3 messages "
                         r"\(2 moved, 1 flagged\), from .*\. With --yes it does\.\n$")
        self.assertIn("with 1 message (1 flagged)", self.inbox("undo", "--list", name, "--rule", "ann"))
        self.assertEqual({line.split('"')[3] for line in self.inbox("log").split("\n") if f"(list {name})" in line},
                         {"First sale", "Second sale", "Hello"})
        for yes in ((), ("--yes",)):
            self.assertEqual(self.inbox("undo", "--list", "abcdef", *yes), "There is nothing to take back.\n")
        self.inbox("undo", "--list", name, "--yes")
        self.assertEqual((sorted(self.there()), self.there("Filtered")),
                         (["First sale", "Hello", "Second sale", "Your parcel"], ["New sale"]))
        self.assertEqual([message["flags"] for message in self.server.folders["INBOX"]], [set()] * 4)
        self.assertEqual({subject: self.last(subject)["outcome"] for subject in self.logged()}, {
            "First sale": "undone", "Second sale": "undone", "Hello": "undone", "New sale": "filter",
            "Your parcel": "waiting"})
        self.apply()
        self.assertEqual(self.there("Filtered"), ["New sale"])
        self.assertIn("undo takes the numbers", self.inbox("undo", "--list", name, "--since", "2027-01-09", exit=2))
        self.assertIn("go with --since or --list", self.inbox("undo", 1, "--yes", exit=2))

    def test_what_was_taken_back_is_not_done_again_by_the_old_yes(self):
        for how in (lambda name: ("--list", name), lambda name: ("--since", ago(1).isoformat())):
            with self.subTest(how("x")[0]):
                self.begin_again()
                self.add("First sale", hours=30)
                self.add("Second sale", hours=20)
                _, name = self.ask()
                self.killed_at("COPY", "apply", "--yes", name, after="EXPUNGE")
                self.inbox("undo", *how(name))
                self.assertTrue((self.store / "apply.json").exists())
                self.inbox("undo", *how(name), "--yes")
                self.assertIn("mail was taken back since", self.do(name, exit=1))
                self.assertEqual((sorted(self.there()), self.there("Filtered")), (["First sale", "Second sale"], []))

    def test_what_the_job_took_on_since_is_the_jobs(self):
        """A message that failed under a list, and that the next run moved by other rules."""
        self.start(hours=48)
        self.write("rules.md", SALE.replace("filter", "keep"))
        self.add("Winter sale", hours=30)
        self.apply()
        self.write("rules.md", SALE)
        _, name = self.ask()
        self.server.happens["SELECT"] = lambda _: "NO not now"
        self.do(name, exit=1)
        self.server.happens.clear()
        self.write("rules.md", SALE.replace("filter", "keep\n- Folder: Sales"))
        self.apply()
        self.assertEqual(self.there("Sales"), ["Winter sale"])
        self.assertEqual(self.inbox("undo", "--list", name), "There is nothing to take back.\n")


class SuspiciousTest(ApplyTest):
    def test_it_comes_first_and_goes_with_the_yes_and_back_with_an_undo(self):
        """Also under a rule whose `After` hasn't come yet."""
        self.write("rules.md", SALE + "\n## News\n- Subject: news\n- Do: filter, flag\n- After: 3 days\n\nNewsletters.\n")
        self.claude(["Odd", "suspicious"], ["", "filter"], why="as told")
        self.add("Winter sale", hours=30)
        self.add("Odd news", hours=20)
        self.add("Odd news with a flag", hours=20, flags=[FLAG])
        self.add("Dull news", hours=20)
        output, name = self.ask()
        titles = [line.rpartition(" (")[0] for line in output.split("\n") if line.endswith(" (1)")]
        self.assertEqual(titles, [SUSPICIOUS, FILTERED])
        self.assertEqual((self.subjects(output, SUSPICIOUS), self.subjects(output, FILTERED)),
                         (["Odd news"], ["Winter sale"]))
        self.assertTrue(group(output, SUSPICIOUS)[0].endswith('"Odd news"  [News]  "as told"'), output)
        self.assertIn("The rules would act on 2.\nLeft alone: 1 with a flag or an answer, 1 whose time (After) hasn't "
                      "come.\n", output)
        output = self.do(name)
        self.assertEqual(self.said(output), {"Winter sale": "filtered", "Odd news": 'to "Suspicious"'})
        self.assertEqual((self.there(), self.there("Suspicious")), (["Odd news with a flag", "Dull news"], ["Odd news"]))
        self.assertIn('(2 moved, 1 of them from "Suspicious")', self.inbox("undo", "--list", name))
        self.inbox("undo", "--list", name, "--yes")
        self.assertEqual((sorted(self.there()), self.there("Suspicious")),
                         (["Dull news", "Odd news", "Odd news with a flag", "Winter sale"], []))

    def test_where_it_cannot_go_there_it_is_left_alone(self):
        self.write("rules.md", "## News\n- Subject: news\n- Do: flag\n\nNewsletters.\n")
        self.claude(["Odd", "suspicious"], ["", "flag"])
        self.server.offers = "IMAP4rev1"
        self.add("Odd news", hours=20)
        self.add("Good news", hours=10)
        _, name = self.ask()
        self.assertEqual(self.said(self.do(name)), {
            "Odd news": "left alone: it looks like prompt injection (as the stand-in was told), and the server can't "
            "remove a single message (it doesn't offer UIDPLUS), so mail can't be moved", "Good news": "flagged"})
        self.assertEqual((self.there(), self.commands("COPY")), (["Odd news", "Good news"], []))
