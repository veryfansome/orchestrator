import fcntl
import json

from home import ago
from test_run import NEWS, SALE, TICKETS, RunTest


class UndoTest(RunTest):
    def where(self):
        """How often a message is in the inbox and in Filtered, those marked as deleted counted apart."""
        return self.there(), self.there("Filtered")

    def test_a_message_goes_back_and_stays_there(self):
        self.add("Winter sale", hours=30, flags=["\\Seen"])
        self.add("Your tickets", hours=2)
        received = [message["received"] for message in self.server.folders["INBOX"]]
        self.apply()
        self.write("rules.md", "## Rest\n- From: @shop.example\n- Do: filter\n")  # the log knows where they are
        output = self.inbox("undo", 1, 2)
        self.assertIn('  1  "Winter sale"  is back in the inbox\n  2  "Your tickets"  is back in the inbox\n', output)
        self.assertEqual([(message["received"], message["flags"]) for message in self.server.folders["INBOX"]],
                         list(zip(received, [{"\\Seen"}, set()])))
        self.assertEqual((self.there("Filtered"), self.there("Tickets")), ([], []))
        self.assertEqual([self.last(subject)["outcome"] for subject in self.there()], ["put back"] * 2)
        self.write("rules.md", SALE + TICKETS)
        self.apply()
        self.assertEqual(self.there(), ["Winter sale", "Your tickets"])
        self.assertIn("Message 1 has nothing to take back.", self.inbox("undo", 1))
        self.assertIn("The log has no message 17.", self.inbox("undo", 17, exit=1))

    def test_by_the_time_of_what_the_job_did(self):
        self.write("rules.md", SALE + "\n## Ann\n- From: ann@example.org\n- Do: flag\n")
        self.add("First sale", hours=40)
        self.apply()
        lines = self.recorded(".orchestrator/mail/log.jsonl")
        for line in lines:
            line["at"] = ago(20).isoformat()
        self.write("log.jsonl", "".join(json.dumps(line) + "\n" for line in lines))
        self.set_state(checked=41)
        self.add("Second sale", hours=30)  # it came before the time below, and was moved after it
        self.add("Third sale", hours=1)
        self.add("Hello", sender="Ann <ann@example.org>")
        self.apply()
        since = ago(10).isoformat()
        output = self.inbox("undo", "--since", since)
        self.assertRegex(output, r"This would take back what was done with 3 messages \(2 moved, 1 flagged\), from \d{4}-"
                         r"\d\d-\d\d \d\d:\d\d to \d{4}-\d\d-\d\d \d\d:\d\d\. With --yes it does\.\n")
        self.assertEqual((self.there(), len(self.there("Filtered"))), (["Hello"], 3))
        self.assertIn("with 1 message (1 flagged)", self.inbox("undo", "--since", since, "--rule", "ann"))
        self.assertIn("nothing to take back", self.inbox("undo", "--since", since, "--rule", "Bob"))
        self.inbox("undo", "--since", since, "--rule", "Sale", "--yes")
        self.assertEqual((sorted(self.there()), self.there("Filtered")), (["Hello", "Second sale", "Third sale"], ["First sale"]))
        self.assertEqual([self.last(subject)["outcome"] for subject in ("First sale", "Second sale", "Third sale", "Hello")],
                         ["filter", "undone", "undone", "flag"])
        for args, error in ((["--rule", "Sale"], "takes the numbers of messages, or --since"), ([], "takes the numbers"),
                            ([1, "--since", since], "takes the numbers"), ([1, "--rule", "Sale"], "go with --since"),
                            (["--since", "soon"], "isn't a date")):
            self.assertIn(error, self.inbox("undo", *args, exit=2))

    def test_what_was_not_moved(self):
        self.write("rules.md", SALE + "- After: 1 day\n\n## Ann\n- From: ann@example.org\n- Do: flag\n")
        self.add("Old sale", hours=30)
        self.add("Lost sale", hours=30)
        self.add("New sale", hours=1)
        self.add("Hello", sender="Ann <ann@example.org>", flags=["\\Seen"])
        self.add("Lunch")
        self.apply()
        filtered = self.server.folders["Filtered"]
        self.server.folders["INBOX"].append(filtered.pop(self.there("Filtered").index("Old sale")))  # dragged back
        filtered.clear()
        numbers = {subject: self.last(subject)["id"] for subject in ("Old sale", "Lost sale", "New sale", "Hello", "Lunch")}
        output = self.inbox("undo", *numbers.values(), 17, exit=1)
        for subject, said in (("Old sale", "is in the inbox already"), ("New sale", "stays in the inbox"),
                              ("Hello", "has no flag any more"),
                              ("Lost sale", 'not taken back: it is neither in the inbox nor in "Filtered"')):
            self.assertIn(f'  {numbers[subject]}  "{subject}"  {said}\n', output)
        self.assertIn(f"Message {numbers['Lunch']} has nothing to take back.\n", output)
        self.assertIn("The log has no message 17.\n", output)
        self.assertEqual({subject: self.last(subject)["outcome"] for subject in numbers}, {
            "Old sale": "put back", "Lost sale": "filter", "New sale": "put back", "Hello": "put back", "Lunch": "keep"})
        self.assertEqual(next(message["flags"] for message in self.server.folders["INBOX"] if b"ann@" in message["raw"]),
                         {"\\Seen"})
        self.write("rules.md", SALE)
        self.apply()
        self.assertIn("New sale", self.there())

    def test_a_move_that_was_cut_off(self):
        for command in ("COPY", "STORE", "EXPUNGE"):
            with self.subTest(command):
                self.begin_again()
                self.add("Winter sale")
                self.killed_at(command, "run")
                self.inbox("undo", 1)
                self.assertEqual(self.where(), (["Winter sale"], []))
                self.assertEqual(self.last("Winter sale")["outcome"], "put back")
                self.apply()
                self.assertEqual(self.where(), (["Winter sale"], []))

    def test_a_move_that_never_worked_is_not_counted_as_one(self):
        self.add("Winter sale", hours=2)
        self.apply()
        self.set_state(checked=2)
        self.server.happens["COPY"] = lambda _: "NO not now"
        self.add("Summer sale")
        self.apply(exit=1)
        since = ago(1).isoformat()
        self.assertIn("with 2 messages (1 moved, 1 not moved)", self.inbox("undo", "--since", since))
        self.server.happens.clear()
        self.inbox("undo", "--since", since, "--yes")
        self.assertEqual((sorted(self.there()), self.there("Filtered")), (["Summer sale", "Winter sale"], []))
        self.assertIn("[Sale]  1 filtered, 1 not moved, 2 of them undone\n", self.inbox("status"))

    def test_two_messages_that_look_the_same_are_two(self):
        """Such as a report that a device sends each day, without a date or an id."""
        def report(number):
            self.add("Backup sale", hours=2 - number, body=f"Day {number}.",
                     more=f"Received: from device.example by mx.example.com id {number}; Sat, 9 Jan 2027 07:48:3{number} +0000\r\n")

        def days(folder):
            return [message["raw"].split(b"\r\n")[-2] for message in self.server.folders.get(folder, [])]
        report(0)
        self.killed_at("EXAMINE", "run", after="EXPUNGE")
        report(1)
        self.apply()
        self.assertEqual((days("INBOX"), days("Filtered")), ([], [b"Day 0.", b"Day 1."]))
        self.inbox("undo", 1)
        self.assertEqual((days("INBOX"), days("Filtered")), ([b"Day 0."], [b"Day 1."]))

    def test_an_undo_that_was_cut_off(self):
        for command, left in (("STORE", ["Winter sale"]), ("EXPUNGE", ["-Winter sale"])):
            with self.subTest(command):
                self.begin_again()
                self.add("Winter sale")
                self.apply()
                self.killed_at(command, "undo", 1)
                self.assertEqual(self.where(), (["Winter sale"], left))
                self.inbox("undo", 1)
                self.assertEqual(self.where(), (["Winter sale"], []))

    def test_what_was_done_by_command(self):
        """A message goes back to where it was. By the time or the rule, it's left alone."""
        self.server.folders["Archive"] = []
        for subject in ("Winter sale", "Summer sale", "Autumn sale"):
            self.add(subject)
        self.apply()
        self.inbox("move", 1, "--to", "Archive")
        self.inbox("move", 2, "--to", "inbox")
        since = ago(1).isoformat()
        for args in ((), ("--rule", "Sale")):
            self.assertIn("with 1 message (1 moved)", self.inbox("undo", "--since", since, *args))
        self.inbox("undo", "--since", since, "--yes")
        self.assertEqual((sorted(self.there()), self.there("Filtered"), self.there("Archive")),
                         (["Autumn sale", "Summer sale"], [], ["Winter sale"]))
        self.assertIn('  1  "Winter sale"  is back in "Filtered"\n  2  "Summer sale"  is back in "Filtered"\n',
                      self.inbox("undo", 1, 2))
        self.assertEqual((self.there(), sorted(self.there("Filtered"))),
                         (["Autumn sale"], ["Summer sale", "Winter sale"]))
        self.server.folders["Filtered"].clear()
        self.inbox("flag", 3)
        self.server.folders["INBOX"].clear()
        self.assertIn('3  "Autumn sale"  not taken back: it isn\'t in the inbox\n', self.inbox("undo", 3, exit=1))

    def test_what_stands_in_its_way(self):
        self.add("Winter sale")
        self.apply()
        with open(self.store / "lock", "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.server.commands.clear()
            for args in (("undo", 1), ("undo", "--since", "2020-01-01", "--yes"), ("move", 1, "--to", "trash"),
                         ("flag", 1), ("apply", "--yes", "4c1f9a")):
                with self.subTest(args):
                    self.assertIn("the job or another command is at work",
                                  self.inbox(*args, exit=1, INBOX_LOCK_SECONDS="0.3"))
            self.assertEqual(self.server.commands, [])
        self.server.happens["COPY"] = lambda _: "NO not now"
        self.assertIn('1  "Winter sale"  not taken back: the server didn\'t copy it to "INBOX" (not now)',
                      self.inbox("undo", 1, exit=1))
        self.server.happens.clear()
        self.keychain()
        self.assertIn("So 1 message there can't be taken back now.", self.inbox("undo", 1, exit=1))
        self.assertEqual((self.last("Winter sale")["outcome"], self.where()), ("filter", ([], ["Winter sale"])))

    def test_a_flag_when_the_server_numbers_its_messages_anew(self):
        self.write("rules.md", "## Ann\n- From: ann@example.org\n- Do: flag\n")
        self.add("Hello", sender="Ann <ann@example.org>")
        self.add("Lunch", flags=["\\Flagged"])
        self.apply()
        hello, lunch = self.server.folders["INBOX"]

        def swap(_):
            hello["uid"], lunch["uid"] = lunch["uid"], hello["uid"]
        self.server.happens["SELECT"] = swap
        self.assertIn("not taken back: the server has given its messages new numbers", self.inbox("undo", 1, exit=1))
        self.assertEqual((hello["flags"], lunch["flags"]), ({"\\Flagged"}, {"\\Flagged"}))
        self.server.happens.clear()
        self.inbox("undo", 1)
        self.assertEqual((hello["flags"], lunch["flags"]), (set(), {"\\Flagged"}))

    def test_a_flag_that_a_policy_set(self):
        self.write("rules.md", SALE + NEWS)
        self.claude(["", "flag"])
        self.add("Good news")
        self.apply()
        self.inbox("undo", 1)
        self.apply()
        self.assertEqual(self.server.folders["INBOX"][0]["flags"], set())

    def test_what_went_to_suspicious(self):
        """The preview names it, since undoing a wrong rule puts it back too."""
        self.write("rules.md", SALE + NEWS)
        self.claude(["Odd", "suspicious"], ["Good", "flag"], ["", "filter"])
        for hours, subject in enumerate(("Winter sale", "Dull news", "Good news", "Odd news", "Odd news 2", "Odd news 3")):
            self.add(subject, hours=6 - hours)
        self.apply()
        since = ago(1).isoformat()
        self.assertIn('with 6 messages (5 moved, 3 of them from "Suspicious", 1 flagged), from ',
                      self.inbox("undo", "--since", since))
        self.assertIn("with 1 message (1 moved), from ", self.inbox("undo", "--since", since, "--rule", "Sale"))
        number = self.last("Odd news")["id"]
        self.assertIn(f'  {number}  "Odd news"  is back in the inbox\n', self.inbox("undo", number))
        self.assertIn('(3 moved, 2 of them from "Suspicious", 1 flagged)',
                      self.inbox("undo", "--since", since, "--rule", "News"))
        self.inbox("undo", "--since", since, "--rule", "News", "--yes")
        for _ in range(2):
            self.assertEqual((sorted(self.there()), self.there("Filtered"), self.there("Suspicious")), (
                ["Dull news", "Good news", "Odd news", "Odd news 2", "Odd news 3"], ["Winter sale"], []))
            self.apply()

    def test_a_move_to_suspicious_that_was_cut_off(self):
        self.write("rules.md", NEWS)
        self.claude(["", "suspicious"])
        for command in ("STORE", "EXPUNGE"):
            with self.subTest(command):
                self.begin_again()
                self.add("Odd news")
                self.killed_at(command, "run")
                self.assertEqual(self.there("Suspicious"), ["Odd news"])
                self.assertIn('  1  "Odd news"  is back in the inbox\n', self.inbox("undo", 1))
                self.assertEqual((self.there(), self.there("Suspicious")), (["Odd news"], []))
