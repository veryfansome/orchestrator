import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import unittest

from test_people import PLUGIN, StoreTest

NOW = datetime.datetime.now(datetime.timezone.utc)
MONTHS = "January February March April May June July August September October November December".split()


def ago(days):
    return (NOW - datetime.timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S.123Z")


def local(days):
    return (NOW - datetime.timedelta(days=days)).astimezone().date().isoformat()


class Session:
    """A session's transcript, written as Claude Code writes it, with the output of the real hooks and commands."""

    def __init__(self, test, name="s1", path=None):
        self.test, self.name, self.calls = test, name, 0
        self.path = test.projects / "-secret-project" / (path or f"{name}.jsonl")
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def write(self, type, when, **fields):
        with open(self.path, "a") as f:
            f.write(json.dumps({"type": type, "timestamp": when, "uuid": "u", **fields}) + "\n")

    def hint(self, event, output, when):
        if output:
            context = json.loads(output)["hookSpecificOutput"]["additionalContext"]
            attachment = {"hookEvent": event, "hookName": event}
            self.write("attachment", when.replace("123Z", "122Z"),
                       attachment={**attachment, "type": "hook_success", "content": context, "stdout": output})
            self.write("attachment", when, attachment={**attachment, "type": "hook_additional_context",
                                                       "content": [context]})

    def prompt(self, text, days=0):
        self.write("user", ago(days), message={"role": "user", "content": text})
        self.hint("UserPromptSubmit", self.test.raw_hook("UserPromptSubmit", self.name, prompt=text), ago(days))

    def call(self, tool, result="ok", days=0, **given):
        self.calls += 1
        use = {"type": "tool_use", "id": f"t{self.calls}", "name": tool, "input": given}
        self.write("assistant", ago(days), message={"role": "assistant", "content": [use]})
        result = {"type": "tool_result", "tool_use_id": use["id"], "content": result}
        self.write("user", ago(days), message={"role": "user", "content": [result]})

    def run(self, command, days=0):
        self.call("Bash", self.test.run_command(["sh", "-c", command]), days, command=command)

    def opens(self, file, days=0):
        self.call("Read", days=days, file_path=str(self.test.store / file))


class UsageTest(StoreTest):
    def setUp(self):
        super().setUp()
        self.env.pop("CLAUDE_CONFIG_DIR", None)
        self.env.pop("CLAUDE_PROJECT_DIR", None)
        self.env["BROWSER"] = "true"
        self.projects = self.home / ".claude/projects"
        self.saved = self.store / "usage.json"
        self.write_people("Priya Natarajan", "Bo Lund")
        self.start()

    def run_command(self, command, ok=True, **options):
        return super().run_command(command, ok, **{"cwd": self.home, **options})

    def browse_all(self):
        self.output = self.run_command([sys.executable, str(PLUGIN / "bin/memory-browse")])
        page = (self.store / "browse.html").read_text()
        records = json.loads(re.search(r"^const \{ project, made, records \} = (.*);$", page, re.M)[1])["records"]
        return records

    def browse(self):
        self.records = {r["title"]: r for r in self.browse_all()}
        return self.records

    def about(self, title):
        return self.browse()[title]["usage"]

    def summary(self, title):
        return self.browse()[title]["about"], self.records[title]["text"]

    def test_a_hint_and_whether_it_was_used(self):
        s = Session(self)
        s.opens("people/bo-lund.md", 3)  # before the hint, so not because of it
        s.prompt("ask Priya or Bo", 2)
        self.assertEqual(self.about("Priya Natarajan"), f"1 hint since {local(2)}, 0 used. "
                                                        f"The last was on {local(2)}.")
        s.opens("people/priya-natarajan.md", 1)
        self.assertIn(", 1 used", self.about("Priya Natarajan"))
        self.assertIn(", 0 used", self.records["Bo Lund"]["usage"])
        self.assertEqual(self.records["Hints"]["about"], f"2 since {local(2)}, 1 used")
        self.assertTrue(self.records["Hints"]["text"].startswith(f"- {local(2)[:7]}: 2 hints, 1 used\n\n"))

    def test_ways_to_use_a_file(self):
        self.write_people("Billing")
        self.start()
        commands = ("cd ~/x; sed -i s/a/b/ $D/people/{bo-lund,priya-natarajan}.md", "cat -n \\\npriya-natarajan.md",
                    "people update priya-natarajan --note 'Likes tea'", 'people update "priya-natarajan" --note x',
                    "cat ~/.orchestrator/memory-extended/people/priya-natarajan.md")
        for number, command in enumerate(commands):
            with self.subTest(command):
                s = Session(self, f"s{number}")
                s.prompt("ask Priya", number / 1e4)  # at another moment, or it would be a copy
                s.call("Bash", command=command)
                self.assertIn(f", {number + 1} used", self.about("Priya Natarajan"))
        s = Session(self, "other")
        s.prompt("ask Priya about billing", 1e-3)
        s.call("Bash", command="cat not-priya-natarajan.md priya-natarajan.mdx people/priya-natarajan-2.md; "
                               "grep -r billing src")
        s.call("Edit", file_path="/x/docs/billing.md", new_string="Most people like billing.")
        s.run("people find billing")
        self.assertIn(", 5 used", self.about("Priya Natarajan"))
        self.assertIn(", 0 used", self.records["Billing"]["usage"])
        self.assertRegex(self.records["Hints"]["about"], "^7 since .*, 5 used$")

    def test_a_hint_with_several_names_and_files(self):
        self.write("priya-shah.md", "# Priya Shah\n\n- Email: priya@example.com\n")
        self.start()
        s = Session(self)
        s.prompt("Priya wrote, from priya@example.com")
        s.opens("people/priya-shah.md")
        self.assertIn("1 hint since ", self.about("Priya Natarajan"))
        self.assertIn(", 0 used", self.records["Priya Natarajan"]["usage"])
        self.assertIn("2 hints since ", self.records["Priya Shah"]["usage"])
        self.assertIn(", 2 used", self.records["Priya Shah"]["usage"])

    def test_a_person_and_an_org_with_one_name(self):
        self.write_people("Jordan")
        self.run_command(["orgs", "add", "Jordan"])
        self.start()
        s = Session(self)
        s.prompt("ask Jordan")
        s.opens("people/jordan.md")
        records = [r for r in self.browse_all() if r["title"] == "Jordan"]
        self.assertEqual({r["kind"]: r["usage"].split(". ")[0] for r in records},
                         {"People": f"1 hint since {local(0)}, 1 used", "Orgs": f"1 hint since {local(0)}, 0 used"})

    def test_a_name_of_many(self):
        for number in range(9):
            self.write(f"sam-{number}.md", f"# Sam {'ABCDEFGHI'[number] * 3}\n")
        self.start()
        for number in range(5):
            s = Session(self, f"s{number}")
            s.prompt("ask Sam", number)
        self.assertEqual(self.summary("Hints")[0], f"5 since {local(4)}, 0 used")
        self.assertIn('- "Sam" 5 times: more than 8 files\n', self.summary("Words that never helped")[1])
        s.run("people find Kim")
        s.run("echo Sam")
        self.assertEqual(self.summary("Hints")[0], f"5 since {local(4)}, 0 used")
        s.run("people find Sam")
        self.assertEqual(self.summary("Hints")[0], f"5 since {local(4)}, 1 used")
        self.assertEqual(self.records["Looked up without a hint"]["about"][0], "0")
        self.assertEqual(self.records["Words that never helped"]["about"][0], "0")

    def test_a_file_name_with_a_comma(self):
        self.write("Haddad, Ines.md", "# Ines Haddad\n")
        self.start()
        s = Session(self)
        s.prompt("ask Ines or Priya")
        s.opens("people/Haddad, Ines.md")
        s.opens("people/priya-natarajan.md")
        self.assertIn(", 1 used", self.about("Priya Natarajan"))
        self.assertIn(", 1 used", self.records["Ines Haddad"]["usage"])

    def test_counts_outlast_the_transcript(self):
        s = Session(self)
        s.prompt("ask Priya")
        self.about("Priya Natarajan")
        s.path.unlink()
        self.assertIn("1 hint since ", self.about("Priya Natarajan"))

    def test_only_new_and_changed_transcripts_are_read(self):
        old, new = Session(self, "old"), Session(self, "new")
        old.prompt("ask Priya")
        new.prompt("ask Priya", 1)
        self.browse()
        old.prompt("ask Bo")
        os.utime(old.path, (1e9, 1e9))  # so this would only be seen by reading everything
        new.prompt("ask Bo", 1)
        self.assertIn("1 hint since ", self.about("Bo Lund"))
        self.assertRegex(self.records["Priya Natarajan"]["usage"], f"^2 hints since .* The last was on {local(0)}.$")

    def test_each_config_folder_is_read_from_its_start(self):
        self.browse()
        Session(self).prompt("ask Priya")
        self.projects.parent.rename(self.home / "work [config]")
        for path in (self.home / "work [config]").rglob("*.jsonl"):
            os.utime(path, (1e9, 1e9))
        self.env["CLAUDE_CONFIG_DIR"] = str(self.home / "work [config]")
        self.assertIn("1 hint since ", self.about("Priya Natarajan"))

    def test_a_copied_session_counts_once(self):
        s = Session(self)
        s.prompt("ask Priya")
        copy = Session(self, "copy")
        shutil.copy(s.path, copy.path)
        copy.opens("people/priya-natarajan.md")
        self.assertIn("1 hint since ", self.about("Priya Natarajan"))
        self.assertIn(", 1 used", self.records["Priya Natarajan"]["usage"])

    def test_words_that_never_helped(self):
        for number in range(5):
            s = Session(self, f"s{number}")
            s.prompt("ask priya" if number else "ask Priya", number)
            if number < 4:
                s.prompt("ask Bo", number)
        about, text = self.summary("Words that never helped")
        self.assertEqual(about, f"1 since {local(4)}")
        self.assertRegex(text, r'^- "[Pp]riya" 5 times: \[\[people/priya-natarajan.md\]\]\n\n')
        self.folder.joinpath("priya-natarajan.md").unlink()
        self.assertEqual(self.summary("Words that never helped")[0], f"0 since {local(4)}")
        self.write_people("Priya Natarajan")
        self.assertEqual(self.summary("Words that never helped")[0], about)
        s.opens("people/priya-natarajan.md")
        self.assertEqual(self.summary("Words that never helped")[0], f"0 since {local(4)}")

    def test_old_hints_only_count_in_their_month(self):
        s = Session(self, "s1")
        s.prompt("ask Priya", 100)
        s.run("todos add 'Buy wood'", 100)
        s.run("people find bo lund", 100)
        Session(self, "s2").prompt("ask Priya", 80)
        about, text = self.summary("Hints")
        self.assertEqual(about, f"1 since {local(90)}, 0 used")
        self.assertEqual(sum(map(int, re.findall(r"^- \d{4}-\d\d: (\d)", text, re.M))), 2)
        self.assertIn(f"- {local(100)[:7]}: ", text)
        for title in ("Todos saved by Claude", "Looked up without a hint"):
            self.assertIn(f"0 since {local(90)}", self.records[title]["about"])

    def test_looked_up_without_a_hint(self):
        self.run_command(["people", "add", "Ines Haddad"])
        s = Session(self)
        s.prompt("ask Priya")
        for number, command in enumerate(("people find priya", "people find Bo Lund", "people find bo lund",
                                          "people find billing", "people add 'Ida Roux'", "people find ida roux")):
            s.run(command, number / 1e4)
        Session(self, "agent", "s1/subagents/agent-1.jsonl").run("people find ines")
        about, text = self.summary("Looked up without a hint")
        self.assertEqual(about, f"1 since {local(0)}")
        self.assertTrue(text.startswith(f"- {local(0)}: [[people/bo-lund.md]]\n\n"), text)
        s.opens("people/ines-haddad.md", 1e-3)  # which the hook doesn't mention then
        s.run("people find ines", 0)
        self.assertEqual(self.summary("Looked up without a hint")[0], about)
        self.folder.joinpath("bo-lund.md").unlink()
        self.assertEqual(self.summary("Looked up without a hint")[0], f"0 since {local(0)}")

    def test_a_subagents_hints_count(self):
        Session(self, "agent", "s1/subagents/agent-1.jsonl").prompt("ask Priya")
        self.assertIn("1 hint since ", self.about("Priya Natarajan"))

    def test_todos(self):
        s = Session(self)
        for days, todo in ((9, "Buy wood"), (8, "Buy paint --scope club"), (7, "Buy cake"), (6, "Buy nails")):
            words, _, scope = todo.partition(" --")
            s.run(f"people add '{words}er'; todos add '{words}'" + (f" --{scope}" if scope else ""), days)
        self.run_command(["todos", "add", "Added by hand"])
        s.run("todos done added-by-hand; todos add 'Buy glue'", 5)
        s.run("todos done buy-cake")
        s.run("todos update buy-wood --note Oak")
        (self.store / "todos/buy-nails.md").unlink()
        about, text = self.summary("Todos saved by Claude")
        self.assertEqual(about, f"5 since {local(9)}, 1 done")
        self.assertTrue(text.startswith("- Done: 1\n- Deleted: 1\n- Open: 3, the oldest for 9 days\n\n"), text)
        self.assertNotIn("Buy paint", self.records)

    def test_another_store_is_ignored(self):
        s = Session(self)
        s.prompt("ask Priya")
        s.run("people find bo lund")
        s.run("todos add 'Buy wood'")
        s.path.write_text(s.path.read_text().replace(str(self.store), "/x/.orchestrator/memory-extended"))
        self.assertIn("No hints since ", self.about("Priya Natarajan"))
        self.assertEqual([self.records[t]["about"][0] for t in ("Hints", "Looked up without a hint",
                                                                "Todos saved by Claude")], ["0", "0", "0"])

    def test_what_is_kept(self):
        s = Session(self)
        s.prompt("a secret about Priya")
        s.run("people find bo lund # secret")
        self.browse()
        self.assertEqual(self.saved.stat().st_mode & 0o777, 0o600)
        self.assertNotIn("secret", self.saved.read_text())
        self.assertNotIn("secret", (self.store / "browse.html").read_text())

    def test_other_lines_in_a_transcript(self):
        s = Session(self)
        s.prompt("ask Priya")
        copy = s.path.read_text().replace(ago(0), "soon")
        with open(s.path, "a") as f:
            f.write(copy)
            f.write('{"type": "attachment", "memory-extended/": 1}\n["memory-extended/"]\n"memory-extended/"\n\n')
            f.write('{"type": "user", "timestamp": "x", "message": {"content": [{"type": "text", "text": "tool_use"}, '
                    '{"type": "tool_result", "tool_use_id": "gone", "content": [{"type": "image"}]}]}}\n')
        s.opens("people/priya-natarajan.md")
        with open(s.path, "a") as f:
            f.write('{"type": "attachment", "attachment": {"content": ["memory-extended/')  # still being written
        self.assertIn(", 1 used", self.about("Priya Natarajan"))

    def test_damaged_counts_are_left_alone(self):
        rest = '"searched": [], "added": []}'
        for text in ('{"read": {}', "[]", '{"read": {}, "hints": [[1]], ' + rest, '{"read": [], "hints": [], ' + rest,
                     '{"read": {}, "hints": [[1, ["Priya"], ["people/priya-natarajan.md"], []]], ' + rest):
            with self.subTest(text):
                self.saved.write_text(text)
                self.assertIn("usage.json", self.browse()["Usage"]["problem"] + self.records["Usage"]["path"])
                self.assertIn("1 with a problem", self.output)
                self.assertEqual(self.saved.read_text(), text)
                self.assertNotIn("usage", self.records["Bo Lund"])

    def test_a_damaged_index(self):
        self.index.write_text("not a database" * 100)
        self.assertIn("not a database", self.browse()["Usage"]["problem"])
        self.assertIn("Bo Lund", self.records)

    def in_another_format(self, *names):
        for name in names:
            s = Session(self, name)
            s.prompt("ask Priya")
            s.path.write_text(s.path.read_text().replace('"attachment"', '"context"'))

    def test_another_transcript_format(self):
        self.in_another_format("s1", "s2", "s3", "s4")
        self.assertNotIn("Usage", self.browse())
        Session(self, "s5").write("user", ago(0), message={"content": "x"})
        self.raw_hook("UserPromptSubmit", "s5", prompt="ask Priya", agent_id="a1")  # a hint in a subagent of it
        self.assertIn("5 sessions had hints that can't be found", self.browse()["Usage"]["problem"])
        self.assertNotIn("Hints", self.records)
        # A version that knows the format reads them all again.
        for path in self.projects.rglob("*.jsonl"):
            path.write_text(path.read_text().replace('"context"', '"attachment"'))
            os.utime(path, (1e9, 1e9))
        saved = json.loads(self.saved.read_text())
        self.saved.write_text(json.dumps({**saved, "reader": 0}))
        self.assertEqual(self.summary("Hints")[0][:2], "1 ")  # all at the same moment

    def test_sessions_without_a_hint_are_no_sign_of_another_format(self):
        self.run_command(["todos", "add", "Ask for the plan", "--about", "priya-natarajan"])
        for number in range(6):
            s = Session(self, f"s{number}")
            s.write("user", ago(0), message={"role": "user", "content": "x"})
            path = str(self.folder / "priya-natarajan.md")
            told = self.tool("# Priya Natarajan", f"cat {path}", session=s.name)
            self.assertEqual(told, ["- todos/ask-for-the-plan.md: Ask for the plan (about people/priya-natarajan.md)"])
        self.assertIn("Hints", self.browse())

    def test_sessions_with_another_config_folder_or_without_a_transcript(self):
        self.in_another_format("s1", "s2", "s3", "s4", "s5", "s6")
        (self.home / ".claude").rename(self.home / "other")
        self.assertIn("Hints", self.browse())

    def test_two_at_once(self):
        Session(self).prompt("ask Priya")
        command = [sys.executable, str(PLUGIN / "bin/memory-browse")]
        for _ in range(4):
            running = [subprocess.Popen(command, env=self.env, cwd=self.home, stdout=subprocess.DEVNULL,
                                        stderr=subprocess.PIPE) for _ in range(4)]
            for process in running:
                self.assertEqual(process.communicate()[1], b"")
        self.assertIn("1 hint since ", self.about("Priya Natarajan"))
        self.assertEqual([path.name for path in self.store.glob("*usage*")], ["usage.json"])

    def test_days_are_local(self):
        for zone in ("Etc/GMT+12", "Etc/GMT-14"):  # one of them is in another day now
            self.env["TZ"] = zone
            self.saved.unlink() if self.saved.exists() else None
            Session(self).prompt("ask Priya")
            today = self.run_command(["date", "+%Y-%m-%d"]).strip()
            self.assertIn(f"since {today}, 0 used. The last was on {today}.", self.about("Priya Natarajan"))
            self.assertIn(f"- {today[:7]}: ", self.summary("Hints")[1])

    def test_nothing_to_count(self):
        shutil.rmtree(self.folder)
        Session(self).prompt("ask Priya")
        self.assertEqual(self.browse(), {})
        self.assertFalse(self.saved.exists())

    def test_a_date_that_has_passed(self):
        last_month = NOW.replace(day=1) - datetime.timedelta(days=1)
        month = f"{MONTHS[last_month.month - 1]} {last_month.year}"
        written = (NOW - datetime.timedelta(days=70)).timestamp()
        day = NOW - datetime.timedelta(days=40)
        in_words = f"{MONTHS[day.month - 1]} {day.day}, {day.year}"
        short = day.strftime("%b")
        for note, date in (
                (f"Contract until {local(40)}", local(40)), (f"Contract until {in_words}", in_words),
                (f"Away until {day.day} {short} {day.year}", f"{day.day} {short} {day.year}"),
                (f"Contract ends in {month}", month),
                (f"Joined {local(80)}, away until {local(40)}", local(40)),
                (f"Joined on {local(80)}", None), (f"True on {local(70)}", None), (f"Until {local(-9)}", None),
                (f"Until {local(0)}", None), (f"As of {MONTHS[NOW.month - 1]} {NOW.year}", None),
                (f"{month[:3]}ish {last_month.year}", None),
                (f"Out {local(40)} to {local(-9)}", None), (f"Out {local(40)} to {local(30)}", local(40)),
                (f"Out from {local(40)}T10:00", local(40)),
                ("Grade 2 in 2026-27, room 2025-13-01, maybe 2026", None)):
            with self.subTest(note):
                path = self.write("bo-lund.md", f"# Bo Lund\n\n## Notes\n- {note}\n")
                os.utime(path, (written, written))
                problem = f"Mentions {date}, which has passed since this was last changed." if date else ""
                self.assertEqual(self.browse()["Bo Lund"]["problem"], problem)

    def test_a_day_in_the_month_it_was_written(self):
        written = (NOW.replace(day=1) - datetime.timedelta(days=1)).replace(day=10)
        month, year = written.strftime("%b"), written.year
        for date in (f"{month} 20, {year}", f"{month}. 20 {year}", f"20 {month} {year}",
                     written.strftime("%B 20th, %Y"), written.strftime("%Y-%m-20")):
            with self.subTest(date):
                path = self.write("bo-lund.md", f"# Bo Lund\n\n## Notes\n- Away until {date}\n")
                os.utime(path, (written.timestamp(),) * 2)
                self.assertIn(f"Mentions {date}, ", self.browse()["Bo Lund"]["problem"])

    def test_a_date_in_a_shared_memory(self):
        path = self.store / "freeze.md"
        path.write_text(f"---\nname: freeze\ndescription: No deploys until {local(5)}\n---\n\nText.\n")
        (self.store / "MEMORY.md").write_text("- [Freeze](freeze.md)\n")
        os.utime(path, (NOW.timestamp() - 9e5,) * 2)
        self.assertIn(f"Mentions {local(5)}", self.browse()["freeze"]["problem"])


if __name__ == "__main__":
    unittest.main()
