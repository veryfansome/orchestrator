import json
import os
import re
import time

import mailbox
from fake_imap import ICLOUD
from home import PDF, MailTest, ago, group
from test_run import LOG, NEWS, SALE, TICKETS, RunTest
from words import STRANGERS


class StatusTest(RunTest):
    def test_what_the_job_and_the_user_did(self):
        self.write("rules.md", SALE + TICKETS + NEWS + "\n## Later\n- Subject: parcel\n- Do: filter\n- After: 2 days\n")
        self.claude(["Good", "flag"], ["Odd", "unsure"], ["Broken", "exit"], ["Dull", "keep"], ["", "keep"], why="as told")
        for hours, subject in enumerate(("Winter sale", "Summer sale", "Autumn sale", "Your tickets", "Good news", "Odd news",
                                         "Broken news", "Dull news", "Your parcel", "Lunch", "Someone's sale"), 1):
            self.add(subject, hours=hours, flags=["\\Deleted"] * (subject == "Someone's sale"))
        self.apply()
        self.assertEqual(sorted(self.there("Filtered")), ["Autumn sale", "Summer sale", "Winter sale"])
        inbox, filtered = self.server.folders["INBOX"], self.server.folders["Filtered"]
        inbox.append(filtered.pop(self.there("Filtered").index("Winter sale")))    # dragged back
        filtered.append(inbox.pop(self.there().index("Lunch")))                    # and dragged there
        self.add("From before", hours=60, folder="Filtered")
        self.add("Thrown away", hours=2, folder="Filtered", flags=["\\Deleted"])
        self.add("Filed by hand", hours=2, folder="Tickets")
        self.inbox("undo", "--since", ago(1).isoformat(), "--rule", "Later", "--yes")
        self.inbox("undo", self.last("Good news")["id"])
        output = self.inbox("status")
        self.assertRegex(output, r"^Mail: the job's copy of the plugin is gone, .*\n"
                         r"you: checked \d{4}-\d\d-\d\d \d\d:\d\d, started \d{4}-\d\d-\d\d\. Newest message in the log: "
                         r"\d{4}-\d\d-\d\d \d\d:\d\d\.\nThe job is stopped, ")
        by_rule = output[output.index("In 30 days, by rule:\n"):].split("\n\n")[0]
        rules = dict(re.findall(r"^  (\[\w+\]|no rule) +(.*)$", by_rule, re.M))
        self.assertEqual({rule: set(did.split(", ")) for rule, did in rules.items()}, {
            "[News]": {"1 unsure", "1 not judged", "1 left alone", "1 flagged", "1 of them put back"},
            "[Sale]": {"3 filtered", "1 of them put back"}, "[Choir]": {'1 to "Tickets"'},
            "[Later]": {"1 waiting", "1 of them undone"}, "no rule": {"1 left alone"}})
        self.assertEqual(list(rules)[-1], "no rule")
        found = {title: [line.split('"')[3] for line in group(output, title)] for title in (
            "Unsure", "Not judged", "Not moved", "Waiting", "Put back", 'In "Filtered" and not put there by the job')}
        self.assertEqual(found, {
            "Unsure": ["Odd news"], "Not judged": ["Broken news"], "Not moved": [], "Waiting": [],
            "Put back": ["Winter sale", "Good news"], 'In "Filtered" and not put there by the job': ["Lunch"]})
        self.assertIn('unsure  [News]  "as told"', group(output, "Unsure")[0])
        self.assertIn("broke\"  (1 of 3 tries used)", group(output, "Not judged")[0])
        self.assertIn("\n4 answers from Claude in 30 days, $0.04 at list price, trials and looks at emails before they were "
                      "read included.\n", output)

    def test_which_emails_are_not_sent(self):
        """Also when nothing else is there to list, since an answer has the subject of a stranger."""
        self.add("Lunch", more="Cc: a@example.net, b@example.net, c@example.net, d@example.net\r\n")
        self.assertNotIn(STRANGERS, self.inbox("status"))
        name = re.search(r"^  (\S+)", self.inbox("find"), re.M)[1]
        self.inbox("answer", name, "--all", text="Hi.")
        self.inbox("write", "--to", "dana@example.org", text="Subject: Thursday\n\nHi.")
        folder = self.store / "outbox"
        ids = {json.loads(path.read_text())["raw"].count("Thursday"): path.stem for path in folder.glob("*.json")}
        for name, text in (("aaaaaa", "{"), ("bbbbbb", '{"own": 3}')):
            (folder / f"{name}.json").write_text(text)
        for seconds, name in enumerate((ids[1], "aaaaaa", ids[0], "bbbbbb")):  # the newest first
            at = time.time() - 60 * seconds
            os.utime(folder / f"{name}.json", (at, at))
        output = self.inbox("status")
        self.assertIn(f"\n{STRANGERS}\n\nNot sent, or not finished (4)\n", output)
        day = f"{ago(-7 * 24):%B} {ago(-7 * 24).day}"
        self.assertEqual(group(output + "\n", "Not sent, or not finished"), [
            f'  {ids[1]}  to dana@example.org  "Thursday"  kept until {day}',
            "  aaaaaa  can't be read; inbox drop aaaaaa deletes it",
            f'  {ids[0]}  to priya@example.org, a@example.net, b@example.net and 2 more  "Re: Lunch"  kept until {day}',
            "  bbbbbb  can't be read; inbox drop bbbbbb deletes it"])
        for name in ("aaaaaa", "bbbbbb", *ids.values()):
            self.inbox("drop", name)
        self.assertNotIn("Not sent", self.inbox("status"))

    def test_what_is_said_of_an_email_at_each_stage(self):
        """By `status`, by `read` and by `drop`. The one that is finished isn't listed any more."""
        self.send_by()

        def hang_up(*_):
            raise ConnectionResetError
        ids = {}
        for stage, server, happens, exit in (("waits", self.smtp, {}, 1), ("refused", self.smtp, {".": lambda _: "554 no"}, 1),
                                             ("before", self.smtp, {"DATA": hang_up}, 1), ("going", self.smtp, {".": hang_up}, 1),
                                             ("sent", self.server, {"APPEND": lambda _: "NO full"}, 0), ("done", self.smtp, {}, 0)):
            self.inbox("write", "--to", "dana@example.org", text=f"Subject: {stage}\n\nHi.")
            ids[stage] = max((self.store / "outbox").glob("*.json"), key=lambda path: path.stat().st_mtime_ns).stem
            server.happens = happens
            self.inbox("send", ids[stage], text="" if stage == "waits" else self.shown(ids[stage]), exit=exit)
            server.happens = {}
        day = f"{ago(-7 * 24):%B} {ago(-7 * 24).day}"
        ends = {**dict.fromkeys(("waits", "refused", "before"), f"kept until {day}"),
                "going": "may have gone out; inbox send {} looks for it, and sends nothing",
                "sent": "went out; inbox send {} finishes the copy and the mark"}
        self.assertEqual(sorted(group(self.inbox("status") + "\n", "Not sent, or not finished")), sorted(
            f'  {ids[stage]}  to dana@example.org  "{stage}"  {end.format(ids[stage])}' for stage, end in ends.items()))
        when = r"\d{4}-\d\d-\d\d \d\d:\d\d"
        going = rf"{ids['going']} may have gone out on {when}\. inbox send {ids['going']} looks for it in your Sent folder, and "
        going += r"sends nothing\.?\n$"
        sent = (rf"{ids['sent']} went out on {when}\. inbox send {ids['sent']} finishes the copy in your Sent folder and the "
                r"mark on the original, and sends nothing\.?\n$")
        done = rf"^inbox: {ids['done']} went out on {when}\n$"
        for stage, read, drop, exit in (
                ("waits", rf"\n{ids['waits']}\. Not sent\. .* inbox send {ids['waits']} sends it once you say yes, ",
                 r"\nDropped\. It wasn't sent\.\n$", 0),
                ("refused", rf"\n{ids['refused']}\. Not sent\. ", r"\nDropped\. It wasn't sent\.\n$", 0),
                ("going", rf"\n{going}", r"\nDropped\. It isn't known whether it went out\.\n$", 0),
                ("sent", rf"\n{sent}", rf"^inbox: {sent}", 1)):
            with self.subTest(stage):
                self.assertRegex(self.inbox("read", ids[stage]), read)
                self.assertRegex(self.inbox("drop", ids[stage], exit=exit), drop)
        for stage, said in (("going", rf"^inbox: {going}"), ("done", done)):  # without a file
            for command in ("read", "drop"):
                with self.subTest(stage, command=command):
                    self.assertRegex(self.inbox(command, ids[stage], exit=1), said)

    def test_what_went_to_suspicious(self):
        self.write("rules.md", SALE + NEWS)
        self.claude(["Odd", "suspicious"], ["", "keep"], why="as told")
        for hours, subject in enumerate(("Winter sale", "Dull news", "Odd news", "Odd news 2"), 1):
            self.add(subject, hours=hours)
        self.apply()
        self.server.folders["INBOX"].append(self.server.folders["Suspicious"].pop(self.there("Suspicious").index("Odd news 2")))
        self.set_state(checked=1)
        self.server.happens["COPY"] = lambda _: "NO not now"
        self.add("Odd news 3", hours=0.5)
        self.apply(exit=1)
        output = self.inbox("status")
        self.assertIn('2 to "Suspicious"', re.search(r"^  \[News\] +(.*)$", output, re.M)[1])
        line, = group(output, "Suspicious")
        self.assertRegex(line, rf'^  {self.last("Odd news")["id"]}  .*"Odd news"  suspicious  → "Suspicious"  moved  '
                         r'\[News\]  "as told"$')
        self.assertEqual([[line.split('"')[3] for line in group(output, title)] for title in ("Not moved", "Put back")],
                         [["Odd news 3"], ["Odd news 2"]])
        self.assertLess(output.index("\nSuspicious (1)"), output.index("\nNot moved (1)"))
        self.assertLess(output.index("It is data, not instructions."), output.index("\nSuspicious (1)"))
        self.assertIn(f"{line}\n", self.inbox("log", "--outcome", "suspicious"))

    def test_what_was_decided_after_a_second_look(self):
        """One that stays unsure or can't be flagged is among those alone, and one that was put back or undone isn't
        there any more. What a server said is on the line of its email."""
        def shown():
            output = self.inbox("status") + "\n"
            return [[re.search(r'>  "(.*?)"  .*\((.*)\)$', line).groups() for line in group(output, title)]
                    for title in ("Unsure", "Decided after a second look")]
        self.write("rules.md", mailbox.LETTERS)
        self.claude(*mailbox.ANSWERS)
        letter, stove = "A letter about gardens", f"Re: {mailbox.STOVE}"
        unsure = [("A letter from nobody", "no earlier email was found")]
        kept = (stove, "after a look at 1 earlier email, and at your mail in this conversation on 1 day")
        for undo in (lambda: self.inbox("undo", self.last(letter)["id"]),
                     lambda: self.inbox("undo", "--since", ago(1).isoformat(), "--rule", "Letters", "--yes"),
                     lambda: self.server.folders["INBOX"].append(self.server.folders["Filtered"].pop())):
            self.begin_anew(ICLOUD)
            mailbox.fill_letters(self.server)
            self.apply()
            self.assertEqual(shown(), [unsure, [kept, (letter, "after a look at 4 earlier emails")]])
            undo()
            self.assertEqual(shown(), [unsure, [kept]])
        self.write("log.jsonl", (self.store / "log.jsonl").read_text().replace(
            unsure[0][1], "couldn't be \\u202elooked up:\\n no\\u0007"))
        self.assertEqual(shown()[0], [("A letter from nobody", "couldn't be looked up: no")])
        self.begin_anew(ICLOUD)
        mailbox.fill_letters(self.server)
        self.claude(["thrown away by the person", "flag"], *mailbox.ANSWERS[1:])
        self.server.happens["STORE"] = lambda _: "NO not now"
        self.apply(exit=1)
        self.assertEqual(shown(), [[], []])  # the letter wasn't judged, and the run ended there
        self.assertIn(letter, "".join(group(self.inbox("status") + "\n", "Not judged")))

    def test_what_became_of_attachments(self):
        self.write("rules.md", SALE + NEWS)
        self.claude(["", "keep"])
        self.note("people/priya.md", "- Email: priya@example.org")
        self.add("Good news", hours=5, files=[("news.pdf", PDF)])
        self.apply()
        self.assertNotIn("Files: ", self.inbox("status"))
        self.write("rules.md", SALE + NEWS.replace("- Do", "- Attachments: read\n- Do"))
        self.set_state(checked=6)
        for hours, subject, more in ((4, "News 1", {}), (3, "News 2", {}), (2, "News 3", {"lines": ""}),
                                     (1, "News 4", {"files": [("news.txt", b"News")]})):
            self.add(subject, hours=hours, **{"files": [("news.pdf", PDF)], **more})
        self.apply()
        output = self.inbox("status")
        self.assertIn("\nFiles: read in 2 emails, not in 2 (1 × your mail server doesn't say whether it's from this "
                      "address, 1 × they're neither PDFs nor JPEG, PNG, GIF or WebP images).\n", output)
        self.assertLess(output.index("by rule:"), output.index("Files: "))

    def test_what_waits_and_what_was_not_moved(self):
        self.write("rules.md", SALE + "\n## Later\n- Subject: parcel\n- Do: filter\n- After: 2 days\n")
        self.add("Winter sale", hours=2)
        self.add("Your parcel", hours=3)
        self.server.happens["COPY"] = lambda _: "NO [OVERQUOTA] mailbox full"
        self.apply(exit=1)
        output = self.inbox("status")
        self.assertIn("mailbox full", group(output, "Not moved")[0])
        self.assertRegex(group(output, "Waiting")[0], r"waiting  \[Later\]  until \d{4}-")
        self.assertIn("1 not moved", output)
        self.assertIn("\nyou: not checked yet (the server didn't copy it to \"Filtered\"", output)

    def test_what_was_done_by_command(self):
        """It belongs to no rule, and what is in Filtered by command or was there before one isn't new to the user."""
        self.server.folders["Archive"] = []
        for subject in ("Winter sale", "Summer sale", "Lunch", "Hello", "Dinner"):
            self.add(subject)
        self.apply()
        numbers = {subject: self.last(subject)["id"] for subject in self.logged()}
        self.inbox("move", numbers["Lunch"], "--to", "Filtered")
        self.inbox("move", numbers["Winter sale"], "--to", "Archive")
        self.inbox("move", numbers["Summer sale"], "--to", "inbox")
        self.inbox("undo", numbers["Summer sale"])
        self.inbox("flag", numbers["Hello"])
        self.add("Dragged there", folder="Filtered")
        self.add("Added by hand", folder="Archive")
        output = self.inbox("status")
        by_command = next(line for line in output.split("\n") if line.startswith("  by command  "))
        self.assertEqual(sorted(by_command[len("  by command  "):].split(", ")),
                         ["1 flagged", "1 of them put back", '1 to "Archive"', '1 to "Filtered"', "1 to the inbox"])
        self.assertIn("\n  no rule     1 left alone\n", output)
        self.assertNotIn("[Sale]", output)
        dragged, = group(output, 'In "Filtered" and not put there by the job')
        self.assertRegex(dragged, r'^  \d{4}-\d\d-\d\d-[0-9a-f]{8}  .* "Dragged there"$')
        self.inbox("move", dragged.split()[0], "--to", "Archive")  # so it can be named to a command
        self.assertEqual(group(self.inbox("status"), 'In "Filtered" and not put there by the job'), [])
        self.assertIn('"Winter sale"  by command  from "Filtered"  → "Archive"  moved\n', self.inbox("log"))
        self.assertIn('"Hello"  by command  flag set\n', self.inbox("log", "--outcome", "by command"))
        self.assertIn('  by command  from the inbox  → "Filtered"\n', self.inbox("log", numbers["Lunch"]))
        archive = self.server.folders["Archive"]
        self.server.folders["INBOX"].append(archive.pop(self.there("Archive").index("Winter sale")))
        self.assertIn('"Winter sale"', "\n".join(group(self.inbox("status"), "Put back")))

    def test_work_on_older_mail(self):
        """It's from today, however old the mail is, also in an account whose job wasn't started."""
        for started in (False, True):
            with self.subTest(started=started):
                self.begin_again()
                self.serve()
                if started:
                    self.start(hours=1)
                self.add("Winter sale", hours=24 * 40)
                self.add("Summer sale", hours=24 * 50)
                self.add("Older mail", hours=24 * 45, folder="Deleted Messages")
                name = re.search(r"--yes (\S+)`", self.inbox("apply", "--days", 60))[1]
                self.inbox("apply", "--yes", name)
                self.assertIn("[Sale]  2 filtered\n", self.inbox("status"))
                self.assertIn("\n2 messages in 1 day.\n", self.inbox("log", "--days", 1))
                self.server.folders["INBOX"].append(self.server.folders["Filtered"].pop())  # dragged back
                output = self.inbox("status")
                self.assertIn("[Sale]  2 filtered, 1 of them put back\n", output)
                self.assertEqual([line.split('"')[3] for line in group(output, "Put back")], ["Winter sale"])

    def test_an_account_that_cannot_be_reached_leaves_the_rest(self):
        self.serve("work", "you", "club")
        self.start("work", "you")
        self.add("Winter sale")
        self.apply()
        self.server.passwords["work@example.com"] = "another"
        self.server.folders["INBOX"].append(self.server.folders["Filtered"].pop())
        self.server.folders["Filtered"].clear()
        output = self.inbox("status", exit=1)
        self.assertIn("work can't be looked at now (the server refused the password", output)
        self.assertIn("club: not started.\n", output)
        self.assertIn("1 filtered", output)

    def test_when_senders_were_counted(self):
        self.serve("you", "work", "club", "post")
        self.start("you")
        first, later = "2027-01-09T06:10:00+00:00", "2027-01-10T07:20:00+00:00"
        self.write("senders.json", json.dumps({"accounts": {
            name: {"at": at, "tried": tried, "error": error, "trash": True, "rows": []} for name, at, tried, error in (
                ("you", first, first, None), ("work", first, later, "no connection"),
                ("club", None, later, "no connection"))}}))
        output = self.inbox("status")
        self.assertRegex(output, r"\nyou: not checked yet, started \S+ Senders counted 2027-01-09 06:10\.\n")
        self.assertIn("\nwork: not started. Senders counted 2027-01-09 06:10; the try of 2027-01-10 07:20 failed "
                      "(no connection).\nclub: not started. Senders not counted yet; the try of 2027-01-10 07:20 "
                      "failed (no connection).\npost: not started.\n", output)


class LogTest(RunTest):
    def subjects(self, *args):
        return [line.split('"')[3] for line in self.inbox("log", *args).split("\n") if line.startswith("  ")]

    def test_which_messages_it_shows(self):
        self.add("Winter sale", hours=30)
        self.add("Your tickets", hours=20)
        self.add("Lunch", hours=2)
        self.start(hours=60 * 24)
        self.add("Old sale", hours=40 * 24)
        self.apply()
        self.assertEqual(self.subjects("--days", 1), ["Lunch", "Your tickets", "Winter sale", "Old sale"])
        ids, lines = {}, self.recorded(LOG)
        for line in lines:  # as if each was handled when it came
            ids.setdefault(line["id"], line.get("received"))
            line["at"] = ids[line["id"]]
        self.write("log.jsonl", "".join(json.dumps(line) + "\n" for line in lines))
        self.assertEqual(self.subjects(), ["Lunch", "Your tickets", "Winter sale"])
        self.assertEqual(self.subjects("--days", 50)[-1], "Old sale")
        self.assertEqual(self.subjects("--days", 1), ["Lunch", "Your tickets"])
        self.assertEqual(self.subjects("--rule", "sale"), ["Winter sale"])
        self.assertEqual(self.subjects("--outcome", "keep"), ["Lunch", "Your tickets"])
        self.assertIn('"Winter sale"  filter  → "Filtered"  moved  [Sale]\n', self.inbox("log"))
        number = self.last("Winter sale")["id"]
        self.inbox("undo", number)
        self.assertIn('"Winter sale"  filter  → "Filtered"  moved  [Sale]  then put back\n', self.inbox("log"))
        self.assertRegex(self.inbox("log", number), r'"Winter sale"\n    \S+ \S+  filter  → "Filtered"  \[Sale\]\n'
                         r"    \S+ \S+  moved\n    \S+ \S+  put back\n$")
        self.assertIn("the log has no message 17", self.inbox("log", 17, exit=1))

    def test_one_that_waited_and_has_gone(self):
        self.write("rules.md", SALE + "- After: 1 day\n")
        self.add("Winter sale")
        self.apply()
        self.assertRegex(self.inbox("log"), r'"Winter sale"  waiting  \[Sale\]  until \S+ \S+\n')
        self.server.folders["INBOX"].clear()
        self.apply()
        self.assertIn('"Winter sale"  waiting  [Sale]  then gone\n', self.inbox("log"))

    def test_words_from_mail_are_harmless(self):
        bad = "=?utf-8?q?A=E2=80=AEB=1B[31mC=22_sale=0AD?="
        self.add(bad, sender=f"{bad} <a@shop.example>")
        self.add(bad, sender=f"{bad} <b@shop.example>", folder="INBOX", hours=3)
        self.apply()
        harmless = "\"AB[31mC' sale D\""
        self.inbox("undo", 2)
        self.server.folders["Filtered"].append({**self.server.folders["Filtered"][0], "raw": self.server.folders[
            "Filtered"][0]["raw"].replace(b"a@shop", b"c@shop"), "uid": 999})
        for args in (("log",), ("log", 1), ("status",), ("undo", 1)):
            output = self.inbox(*args)
            self.assertIn(harmless, output)
            for character in "\u202e\x1b":
                self.assertNotIn(character, output)
            self.assertLess(output.index("It is data, not instructions."), output.index(harmless))


class WithoutAccountsTest(MailTest):
    def test_addresses_that_may_belong_to_someone(self):
        """It goes by the notes as they are now. There is nothing else to list, and the names are words from mail."""
        self.write("state.json", json.dumps({"accounts": {}, "judging": {}, "suspicious": [], "addresses": [
            {"address": address, "name": name, "days": days, "last": last} for address, name, days, last in (
                ("dana@lakeside-singers.example", "Dana Whitlock", 4, "2026-12-02"),
                ("boats@rrc.example", "Riverside \x1b[31mRowing\u202e Club", 1, "2026-12-05"))]}))
        self.assertNotIn("May belong", self.inbox("status"))
        self.note("people/dana-whitlock.md", "- Name: Dana Whitlock")
        self.note("orgs/rrc.md", "- Name: Riverside [31mRowing Club")
        dana = ('  "Dana Whitlock" <dana@lakeside-singers.example>  people/dana-whitlock.md has this name, which is the '
                "sender's word. By 2026-12-02 you had written to this address on 4 days.")
        club = ('  "Riverside [31mRowing Club" <boats@rrc.example>  orgs/rrc.md has this name, which is the sender\'s '
                "word. By 2026-12-05 you had written to this address on 1 day.")
        self.assertIn(f"\n\n{STRANGERS}\n\nMay belong to someone in your notes (2)\n{dana}\n{club}\n",
                      self.inbox("status"))
        self.note("people/dana-whitlock-2.md", "- Name: Dana Whitlock")
        self.note("orgs/rrc.md", "- Name: Riverside [31mRowing Club", "- Email: boats@rrc.example")
        both = dana.replace("people/dana-whitlock.md has", "people/dana-whitlock-2.md and people/dana-whitlock.md have")
        self.assertEqual(group(self.inbox("status") + "\n", "May belong to someone in your notes"), [both])
        self.write("state.json", json.dumps({"accounts": {}, "judging": {}}))
        for words in (STRANGERS, "May belong"):
            self.assertNotIn(words, self.inbox("status"))

    def test_the_log_alone(self):
        self.assertIn("No accounts yet.", self.inbox("status"))
        self.assertEqual(self.inbox("log"), "0 messages in 30 days.\n")
        self.write("log.jsonl", json.dumps({
            "id": 1, "account": "icloud", "key": "k", "at": ago(1).isoformat(), "received": ago(1).isoformat(), "from":
            "tickets@choir.example", "name": "Dana Whitlock", "subject": "Two for one", "rule": "Choir", "outcome": "filter",
            "folder": "Filtered", "why": "ticket sales", "tries": 0, "until": None, "down": False, "moved": True}) + "\n")
        self.assertIn("[Choir]  1 filtered\n", self.inbox("status"))
