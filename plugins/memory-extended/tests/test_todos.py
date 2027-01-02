import collections
import datetime
import json
import re
import sys
import unittest

from test_people import PLUGIN, StoreTest, code_blocks

TODAY = datetime.date.today()

# The scopes of the open todos, as the index has them.
SCOPES_IN_THE_INDEX = """
import entries, json, todos
with entries.synced() as db:
    print(json.dumps([scope for todo in todos.open_todos(db) for scope, in db.execute(
        "SELECT key FROM key WHERE file = ? AND kind = 'scope'", (todo,))]))
"""


def day(offset):
    return (TODAY + datetime.timedelta(days=offset)).isoformat()


class TodosTest(StoreTest):
    def setUp(self):
        super().setUp()
        self.env.pop("CLAUDE_PROJECT_DIR", None)
        self.work, self.club = self.home / "work", self.home / "club"
        for folder in (self.work, self.club):
            folder.mkdir()
        self.here = self.work
        self.list = self.home / ".orchestrator" / "scopes.json"

    def run_command(self, command, ok=True, **options):
        return super().run_command(command, ok, **{"cwd": self.here, **options})

    def todos(self, *args, ok=True):
        return self.run_command([sys.executable, str(PLUGIN / "bin" / "todos"), *args], ok)

    def scopes(self, *args):
        return self.run_command([sys.executable, str(PLUGIN / "bin" / "scopes"), *args])

    def orgs(self, *args):
        return self.run_command([sys.executable, str(PLUGIN / "bin" / "orgs"), *args])

    def todo(self, name):
        return self.store / "todos" / name

    def folder_named(self, name, repo=False):
        self.here = self.home / name
        self.here.mkdir(parents=True)
        if repo:
            self.run_command(["git", "init", "-q"])
        return self.here

    def started(self, source="startup", **fields):
        """What a session start shows the user, and the todos that it gives Claude."""
        output = self.raw_hook("SessionStart", source=source, **fields)
        output = json.loads(output) if output else {}
        context = output.get("hookSpecificOutput", {}).get("additionalContext", "")
        return output.get("systemMessage"), [line for line in context.split("\n") if line.startswith("- ")]

    def later(self, days):
        """What a session start shows the user when that many days have passed: each day that is kept moves back."""
        self.database().execute("UPDATE shown SET day = date(day, ?)", (f"-{days} days",))
        for path in self.store.glob("todos/*.md"):
            path.write_text(re.sub(r"(?<=- Due: )\S+", lambda date: (
                datetime.date.fromisoformat(date[0]) - datetime.timedelta(days=days)).isoformat(), path.read_text()))
        return self.started()[0]

    def shown_on(self, sessions, *lines):
        """Of these days before the due date, those on which a todo is shown when there's a session on each of them."""
        self.write_todo("pay.md", f"- Due: {day(sessions[0])}", *lines)
        self.started("compact")  # which updates the index and shows the user nothing
        self.database().execute("DELETE FROM shown")
        return [days for before, days in zip([sessions[0], *sessions], sessions) if self.later(before - days)]

    def write_todo(self, name, *lines):
        """Puts a todo of this project there by hand."""
        self.todo(name).parent.mkdir(parents=True, exist_ok=True)
        self.todo(name).write_text("\n".join([f"# {name[:-3].capitalize()}", f"- Scope: {self.work}", *lines, ""]))

    # The command

    def test_add_writes_the_file(self):
        self.people("add", "Priya Natarajan")
        self.orgs("add", "Harbour 4-B")
        output = self.todos("add", "Ask  about the\nschedule", "--about", "priya-natarajan", "--about", "harbour 4-b",
                            "--due", day(60), "--scope", "Club", "--note", "Before the 5th")
        text = ("# Ask about the schedule\n\n- Scope: Club\n- About: people/priya-natarajan.md\n"
                f"- About: orgs/harbour-4-b.md\n- Due: {day(60)}\n\n## Notes\n- Before the 5th\n")
        path = self.todo("ask-about-the-schedule.md")
        self.assertEqual(path.read_text(), text)
        self.assertEqual(output, f"Saved {path}\n\n{text}"
                                 'No project covers "Club" yet, so this scope doesn\'t bring it up anywhere. '
                                 "Run `scopes cover Club` in a project where it should, "
                                 "or `scopes` to see those in use.\n"
                                 f"Where it can come up, it does so on {day(60)}, and from then on about once a week "
                                 "until it's done.\n"
                                 "Before then, a mention of the person or org it's about doesn't bring it up.\n"
                                 "If much depends on it or it takes time, have it come up earlier and more often: "
                                 '`todos update ask-about-the-schedule --remind "3 weeks"`\n')
        self.assertEqual(path.parent.stat().st_mode & 0o777, 0o700)

    def test_add_says_which_projects_cover_the_scope(self):
        self.scopes("cover", "club")
        self.here = self.club
        self.scopes("cover", "office")
        self.here = self.work
        here = f"is covered by {self.work}\n"
        self.assertIn(f'\n"CLUB" {here}', self.todos("add", "Buy paint", "--scope", "CLUB"))
        self.assertIn(f'\n"club" {here}', self.todos("add", "Buy brushes", "--scope", "club (mine)"))
        self.assertIn(f'\n"club" {here}', self.todos("add", "Buy tape", "--scope", " club\n (mine) "))
        self.assertIn(f'\n"Office" is covered by {self.club}, and not by this project. `scopes cover Office` changes '
                      "that, if it should come up here too.\n", self.todos("add", "Buy a desk", "--scope", "Office"))
        self.assertIn('No project covers "clubs" yet', self.todos("add", "Buy wood", "--scope", "clubs"))
        self.assertIn("Run `scopes cover 'r&d'`", self.todos("add", "Buy a lamp", "--scope", "r&d"))
        self.assertIn(f"It can come up in {self.work}\n", self.todos("add", "Buy nails"))

    def test_what_older_versions_called_it(self):
        for args in (["cover", "club"], ["uncover", "club"], ["cover"]):
            with self.subTest(args):
                self.assertEqual(self.todos(*args, ok=False),
                                 "todos: scopes have a command of their own now: `scopes cover <scope>`, "
                                 "`scopes uncover <scope>`, and `scopes` for those in use\n")
        self.assertFalse((self.home / ".orchestrator").exists())

    def test_update_gives_it_another_date(self):
        self.todos("add", "Buy paint", "--due", "2027-03-01")
        self.todos("update", "buy-paint", "--due", "2027-04-01", "--note", "Blue")
        self.assertEqual(self.todo("buy-paint.md").read_text(),
                         f"# Buy paint\n\n- Scope: {self.work}\n- Due: 2027-04-01\n\n## Notes\n- Blue\n")

    def test_a_pace_is_replaced_and_kept(self):
        self.todos("add", "File the tax return", "--due", "2027-04-15", "--remind", "3 weeks")
        path = self.todo("file-the-tax-return.md")
        first = "weekly from 3 weeks before, every 3 days from 7 days before, every session from 2 days before"
        self.assertEqual(path.read_text(), f"# File the tax return\n\n- Scope: {self.work}\n- Due: 2027-04-15\n"
                                           f"- Remind: {first}\n")
        self.todos("update", "file-the-tax-return", "--due", "2028-04-15")
        self.assertIn(f"- Remind: {first}\n", path.read_text())
        self.todos("done", "file-the-tax-return")
        self.todos("update", "file-the-tax-return", "--remind", "every  session")
        self.assertEqual(re.findall("- Remind: (.*)", path.read_text()), ["every session"])
        self.assertIn(f"- Done: {day(0)}\n", path.read_text())
        self.todos("update", "file-the-tax-return", "--due", "2029-04-15")
        self.assertNotIn("- Done: ", path.read_text())

    def test_what_a_length_stands_for(self):
        self.todos("add", "Pay", "--due", "2027-04-15")
        for length, steps in (
            ("6 weeks", "weekly from 6 weeks before, every 3 days from 14 days before, every session from 5 days before"),
            ("1 Week", "weekly from 1 week before, every 3 days from 2 days before, every session from 1 day before"),
            ("2 days", "weekly from 2 days before, every 3 days from 1 day before, every session"),
            ("1 day", "weekly from 1 day before, every session"),
        ):
            with self.subTest(length):
                self.assertIn(f"\n- Remind: {steps}\n", self.todos("update", "pay", "--remind", length))

    def test_the_command_says_when_it_comes_up(self):
        self.people("add", "Priya Natarajan")
        self.todos("add", "Pay")

        def said(*lines):
            self.write_todo("pay.md", *lines)
            output = self.todos("update", "pay", "--note", "Soon")
            return output.partition("## Notes\n- Soon\n")[2].splitlines()

        until, about = " until it's done.", "- About: people/priya-natarajan.md"
        not_before = "Before then, a mention of the person or org it's about doesn't bring it up."
        earlier = ("If much depends on it or it takes time, have it come up earlier and more often: "
                   '`todos update pay --remind "3 weeks"`')
        three_weeks = "- Remind: 3 weeks"
        self.assertEqual(said(f"- Due: {day(9)}", "- Done: 2026-12-01"),
                         ["It's marked as done, so it doesn't come up. A new --due opens it again."])
        self.assertEqual(said(three_weeks), [])
        self.assertEqual(said(f"- Due: {day(1)}"), [
            f"Where it can come up, it does so on {day(1)}, and from then on about once a week{until}", earlier])
        for date in (day(0), day(-3)):
            self.assertEqual(said(f"- Due: {date}", about), [
                f"Where it can come up, it does so from now on, about once a week{until}", earlier])
        self.assertEqual(said(f"- Due: {day(30)}", three_weeks, about), [
            f"Where it can come up, it does so weekly from {day(9)}, every 3 days from {day(23)}, and in every session "
            f"from {day(28)}{until}", not_before])
        self.assertEqual(said(f"- Due: {day(7)}", three_weeks, about), [
            f"Where it can come up, it does so every 3 days from now on, and in every session from {day(5)}{until}"])
        self.assertEqual(said(f"- Due: {day(2)}", three_weeks), [
            f"Where it can come up, it does so in every session from now on{until}"])
        # Of two that begin on one day the more frequent one counts.
        self.assertEqual(said(f"- Due: {day(2)}", "- Remind: every session, weekly"), [
            f"Where it can come up, it does so in every session from {day(2)}{until}"])
        [line] = said(f"- Due: {day(300)}", "- Remind: soon", about)
        self.assertRegex(line, '^Its line "Remind: soon" can\'t be read, so it comes up weekly from now on. .*"3 weeks"')

    def test_what_is_refused(self):
        self.people("add", "Priya Natarajan")
        self.people("add", "Priya Shah")
        self.todos("add", "Buy paint")
        before = self.todo("buy-paint.md").read_text()
        needs_a_date = "todos: --remind counts back from a date, so it needs a --due\n"
        no_pace = ('doesn\'t look like a length or pace, as in "3 weeks" or "weekly from 3 weeks before, '
                   'every 3 days from 1 week before, every session from 2 days before"\n')
        for args, message in (
            (["add", "buy PAINT"], f"todos: already saved, in {self.store}/:\n"
                                   '- "buy PAINT" matched todo: todos/buy-paint.md\n'
                                   "Use `todos update <file>` if this is the same one, or add --new if it isn't.\n"),
            (["add", "Call", "--due", "tomorrow"], 'todos: "tomorrow" doesn\'t look like a date, as in 2027-03-01\n'),
            (["add", "Call", "--due", "2027-02-30"],
             'todos: "2027-02-30" doesn\'t look like a date, as in 2027-03-01\n'),
            (["add", "Call", "--due", "20270301"], 'todos: "20270301" doesn\'t look like a date, as in 2027-03-01\n'),
            (["add", "Call", "--about", "Nobody"], 'todos: no person or org is saved as "Nobody"\n'),
            (["add", "Call", "--scope", "two words"], 'todos: "two words" doesn\'t look like a scope\n'),
            (["add", "?"], 'todos: "?" doesn\'t look like a todo\n'),
            (["add", "Call", "--remind", "3 weeks"], needs_a_date),
            (["update", "buy-paint", "--remind", "3 weeks"], needs_a_date),
            (["update", "buy-wood", "--remind", "3 weeks"], "todos: no such file: buy-wood\n"),
            *((["add", "Call", "--due", "2027-03-01", "--remind", text], f'todos: "{text}" {no_pace}') for text in (
                "soon", "0 days", "3 months", "weekly from 3 weeks", "every 0 days", "every 100 days",
                "weekly from 3 weeks before, soon", "weekly,")),
            (["done", "buy-wood"], "todos: no such file: buy-wood\n"),
        ):
            with self.subTest(args):
                self.assertEqual(self.todos(*args, ok=False), message)
        self.assertEqual([path.name for path in self.store.glob("todos/*")], ["buy-paint.md"])
        self.assertEqual(self.todo("buy-paint.md").read_text(), before)

    def test_about_a_name_that_two_have(self):
        self.people("add", "Sam Lee")
        self.people("add", "Sam Lee", "--new")
        self.assertEqual(self.todos("add", "Call", "--about", "Sam Lee", ok=False),
                         'todos: "Sam Lee" could be people/sam-lee-2.md, people/sam-lee.md\n')
        self.todos("add", "Call", "--about", "people/sam-lee-2.md")
        self.assertIn("- About: people/sam-lee-2.md\n", self.todo("call.md").read_text())

    def test_done(self):
        self.todos("add", "Buy paint", "--due", day(-1))
        self.todos("add", "Buy wood")
        self.todos("done", "buy-paint", "todos/buy-wood.md")
        self.assertIn(f"- Done: {day(0)}\n", self.todo("buy-paint.md").read_text())
        self.assertEqual(self.todos("list"), "no open todos that can come up in this project\n")
        self.assertEqual(self.todos("list", "--all"), "no open todos\n")
        self.assertEqual(self.started(), (None, []))
        self.assertEqual(self.found("paint"), [f"- todos/buy-paint.md: Buy paint (due {day(-1)}; done {day(0)})"])
        # The same thing may have to be done again.
        self.todos("add", "Buy paint")
        self.assertEqual(self.todos("list"), f"In {self.store}/:\n- todos/buy-paint-2.md: Buy paint\n")

    def test_long_titles_have_short_file_names(self):
        self.todos("add", "Ask the committee whether the summer party can be moved to the big hall next door")
        [path] = self.store.glob("todos/*.md")
        self.assertEqual(path.name, "ask-the-committee-whether-the-summer-party-can-be-moved-to.md")

    def test_list_has_the_earliest_date_first(self):
        self.assertEqual(self.todos("list"), "no open todos\n")
        self.assertFalse(self.store.exists())
        self.todos("add", "Buy paint")
        self.todos("add", "Buy wood", "--due", "2027-04-01")
        self.todos("add", "Buy nails", "--due", "2027-03-01")
        self.todos("add", "Buy cake", "--scope", "club")
        self.assertEqual(self.todos("list"),
                         f"In {self.store}/:\n- todos/buy-nails.md: Buy nails (due 2027-03-01)\n"
                         "- todos/buy-wood.md: Buy wood (due 2027-04-01)\n- todos/buy-paint.md: Buy paint\n"
                         "1 in other scopes, see `todos list --all`\n")
        self.assertIn("- todos/buy-cake.md: Buy cake (scope club)\n", self.todos("list", "--all"))

    def test_the_examples_in_the_memory_and_the_readme(self):
        self.people("add", "Priya Natarajan")
        for file in ("templates/todos.md", "README.md"):
            with self.subTest(file):
                [commands] = [block for block in code_blocks(PLUGIN / file) if block.startswith("todos add ")]
                for command in commands.splitlines():
                    self.run_command(["sh", "-c", command])
                self.assertIn(f"- Done: {day(0)}\n", self.todo("renew-the-car-registration.md").read_text())
                for todo in self.store.glob("todos/*.md"):
                    todo.unlink()
        [commands] = [block for block in code_blocks(PLUGIN / "README.md") if block.startswith("scopes")]
        for command in commands.splitlines():
            self.run_command(["sh", "-c", command])
        self.assertEqual(json.loads(self.list.read_text()), {str(self.work): ["personal"]})

    # Scopes

    def test_a_todo_comes_up_only_where_its_scope_is_covered(self):
        self.todos("add", "Fix the build")
        self.todos("add", "Buy cake", "--scope", "Club")
        self.todos("add", "Buy stamps", "--scope", "club", "--scope", "office")
        fix, cake, stamps = ("- todos/fix-the-build.md: Fix the build", "- todos/buy-cake.md: Buy cake",
                             "- todos/buy-stamps.md: Buy stamps")
        self.assertEqual(self.started(), (None, [fix]))
        self.here = self.club
        self.assertEqual(self.started(), (None, []))
        self.assertEqual(self.scopes("cover", "Office"), f"{self.club} covers: its own, office\n"
                                                         "In use, and no project covers them: club (2 todos)\n")
        self.assertEqual(self.started(), (None, [stamps]))
        self.assertEqual(self.scopes("cover", "club"), f"{self.club} covers: its own, club, office\n")
        self.assertEqual(set(self.started()[1]), {cake, stamps})
        self.assertEqual(self.scopes("uncover", "club"), f"{self.club} covers: its own, office\n"
                                                         "In use, and no project covers them: club (2 todos)\n")
        self.scopes("uncover", "office")
        self.assertEqual(self.started(), (None, []))
        self.here = self.work
        self.assertEqual(self.started(), (None, [fix]))

    def test_a_project_is_its_repo_wherever_claude_is_in_it(self):
        git = ["git", "-c", "user.name=t", "-c", "user.email=t@t"]
        self.run_command([*git, "init"])
        self.run_command([*git, "commit", "--allow-empty", "-m", "first"])
        self.run_command([*git, "worktree", "add", str(self.home / "tree")])
        self.todos("add", "Fix the build")
        inside = self.work / "src"
        inside.mkdir()
        for self.here in (inside, self.home / "tree"):
            self.assertEqual(self.started()[1], ["- todos/fix-the-build.md: Fix the build"])

    def test_a_hook_uses_the_folder_that_the_session_started_in(self):
        self.todos("add", "Fix the build")
        self.here = self.work / "src"
        self.here.mkdir()
        self.assertEqual(self.started()[1], [])
        self.env["CLAUDE_PROJECT_DIR"] = str(self.work)
        self.assertEqual(self.started()[1], ["- todos/fix-the-build.md: Fix the build"])

    def test_with_damaged_scopes_a_projects_own_todos_still_come_up(self):
        self.people("add", "Priya Natarajan")
        self.todos("add", "Fix the build")
        self.todos("add", "Buy cake", "--scope", "club", "--about", "priya-natarajan")
        for text in ("{", "[]", '{"/x": "club"}', '{"/x": [1]}', '{"/x": ["a, b"]}', '{"x": ["club"]}'):
            with self.subTest(text):
                self.list.write_text(text)
                shown, lines = self.started(session=text)
                self.assertRegex(shown, f"^can't read {self.list} .*, so only a project's own todos come up$")
                self.assertEqual(lines, ["- todos/fix-the-build.md: Fix the build"])
                self.assertEqual(self.prompt("ask Priya", session=text),
                                 ['- "Priya" matched name: people/priya-natarajan.md'])
                self.assertIn(f"todos: can't read {self.list} (", self.todos("list", ok=False))

    def test_a_moved_project_can_take_its_todos_along(self):
        old = self.folder_named("old place")
        self.todos("add", "Fix the build")
        self.here = old.rename(self.home / "new place")
        self.assertEqual(self.todos("list"),
                         "no open todos that can come up in this project\n1 in other scopes, see `todos list --all`\n"
                         f"{old} is gone. If it was moved, run `scopes cover '{old}'` in the new folder "
                         "to have its todos come up there.\n")
        self.scopes("cover", str(old))
        self.assertEqual(self.todos("list"), f"In {self.store}/:\n- todos/fix-the-build.md: Fix the build\n")
        self.assertEqual(self.started()[1], ["- todos/fix-the-build.md: Fix the build"])

    def test_scopes_counts_the_todos_that_the_index_has(self):
        """The command reads the files itself, so the two could disagree."""
        self.todo("").mkdir(parents=True)
        for name, text in {
            "weed.md": b"# Weed the beds\n\n- Scope: garden\n",
            "prune.md": b"- scope: Garden (shared)\r\n- Scope: orchard \r\n",
            "mow.md": b"# Mow the lawn\n- Scope: garden\n- Done: 2026-11-02\n",
            "rake.md": b"# Rake the leaves\n- Scope: garden\n- done: 2026-11-02 (with Priya)\n",
            "fence.md": b"# Mend the fence\n- Scope: garden\n- Done: 2026-11-02, nearly\n",
            "x-ray.md": b"# Fetch the x-ray\n- Scope: clinic\n- Done: no\n\n ## notes \n- Scope: attic\n- Done: 2026-11-02\n",
            "till.md": b"# Count the till\n- Scope: /somewhere\n",
            "comma.md": b"# Ask around\n- Scope: a, b\n- Scope:  \n * Scope: shed\n",
            "bread.md": b"# Caf\xe9 order\n- Scope: bakery\n",  # not UTF-8
            ".draft.md": b"# Sweep\n- Scope: cellar\n",
        }.items():
            self.todo(name).write_bytes(text)
        self.todo("gone.md").symlink_to(self.home / "nothing")
        self.env["PYTHONPATH"] = str(PLUGIN / "lib")
        known = json.loads(self.run_command([sys.executable, "-c", SCOPES_IN_THE_INDEX]))
        known = collections.Counter(scope for scope in known if not scope.startswith("/"))
        self.assertEqual(known, {"bakery": 1, "clinic": 1, "garden": 3, "orchard": 1})
        listed = ", ".join(f"{scope} ({n} todo{'s' * (n > 1)})" for scope, n in sorted(known.items()))
        self.assertEqual(self.scopes(), f"{self.work} covers: its own\nIn use, and no project covers them: {listed}\n")

    def test_a_scope_that_is_left_empty(self):
        self.people("add", "Priya Natarajan")
        self.todos("add", "Fix the build")
        self.todo("odd.md").write_text("# Odd\n- Scope:  \n")
        fix = "- todos/fix-the-build.md: Fix the build"
        self.assertEqual(self.started(), (None, [fix]))
        self.assertEqual(self.todos("find", "build"), f"In {self.store}/:\n{fix}\n")
        self.assertEqual(self.found("Priya"), ["- people/priya-natarajan.md: matched name"])
        self.assertIn("- todos/odd.md: Odd (scope \"\", which can't be read; never comes up without a scope)\n",
                      self.todos("list", "--all"))

    # When they come up

    def test_due_todos_are_shown_to_the_user_too(self):
        self.todos("add", "Buy paint", "--due", day(-3), "--note", "Blue")
        self.todos("add", "Buy wood", "--due", day(0))
        self.todos("add", "Buy nails", "--due", day(1))
        lines = [f"- todos/buy-paint.md: Buy paint (due {day(-3)})", f"- todos/buy-wood.md: Buy wood (due {day(0)})"]
        shown = f"Todos that are due:\n- Buy paint (due {day(-3)})\n- Buy wood (due {day(0)})"
        for source in ("startup", "resume", "clear"):
            self.assertEqual(self.started(source), (shown, lines))
        self.assertEqual(self.started("compact"), (None, lines))

    def test_a_todo_about_someone_comes_up_when_they_do(self):
        self.people("add", "Priya Natarajan")
        self.orgs("add", "Harbour 4-B")
        self.todos("add", "Ask about the schedule", "--about", "priya-natarajan")
        self.todos("add", "Send the budget", "--about", "harbour-4-b", "--due", day(9))
        self.todos("add", "Buy cake", "--about", "priya-natarajan", "--scope", "club")
        self.assertEqual(self.started(), (None, []))
        self.assertEqual(self.tool("minutes of Harbour 4-B"), ['- "Harbour 4-B" matched name: orgs/harbour-4-b.md'])
        self.todos("update", "send-the-budget", "--remind", "2 weeks")
        self.assertEqual(self.prompt("write to Priya"), [
            '- "Priya" matched name: people/priya-natarajan.md', "The collaborator has open todos about them:",
            "- todos/ask-about-the-schedule.md: Ask about the schedule (about people/priya-natarajan.md)"])
        self.assertEqual(self.prompt("write to Priya Natarajan"),
                         ['- "Priya Natarajan" matched name: people/priya-natarajan.md'])
        # Once it has begun to come up by its date, a mention brings it up too, once in each session.
        budget = f"- todos/send-the-budget.md: Send the budget (due {day(9)}; about orgs/harbour-4-b.md)"
        self.assertEqual(self.tool("minutes of Harbour 4-B", session="2")[-1], budget)
        self.assertEqual(self.tool("minutes of Harbour 4-B", session="2"), [])

    def test_a_todo_comes_up_when_the_notes_are_already_read(self):
        path = self.write("priya-natarajan.md", "# Priya Natarajan\n")
        self.todos("add", "Ask about the schedule", "--about", "priya-natarajan")
        self.assertEqual(self.tool("# Priya Natarajan\n", command=f"cat {path}"), [
            "- todos/ask-about-the-schedule.md: Ask about the schedule (about people/priya-natarajan.md)"])

    def test_what_claude_says_brings_a_todo_up_with_the_next_hook(self):
        self.people("add", "Priya Natarajan")
        self.todos("add", "Ask about the schedule", "--about", "priya-natarajan")
        self.says("I'll ask Priya.\n")
        self.assertIn("- todos/ask-about-the-schedule.md: Ask about the schedule (about people/priya-natarajan.md)",
                      self.tool("ok"))

    def test_after_compaction_it_comes_up_again(self):
        self.people("add", "Priya Natarajan")
        self.todos("add", "Ask about the schedule", "--about", "priya-natarajan")
        first = self.prompt("write to Priya")
        self.assertEqual(self.prompt("write to Priya"), [])
        self.started("compact")
        self.assertEqual(self.prompt("write to Priya"), first)

    def test_a_todo_about_a_removed_file_comes_up_at_the_start(self):
        self.people("add", "Priya Natarajan")
        self.todos("add", "Ask about the schedule", "--about", "priya-natarajan")
        (self.folder / "priya-natarajan.md").unlink()
        self.assertEqual(self.started()[1], ["- todos/ask-about-the-schedule.md: Ask about the schedule"])

    def test_no_more_than_ten_at_once(self):
        for number in range(12):
            self.write_todo(f"job-{number:02}.md", f"- Due: 2026-01-{number + 1:02}")
        shown, lines = self.started()
        self.assertEqual((len(shown.split("\n")), len(lines)), (12, 11))
        self.assertEqual((shown.split("\n")[-1], lines[-1]), ("- and 2 more", "- and 2 more, see `todos list`"))
        self.write_todo("taxes.md", f"- Due: {day(9)}", "- Remind: 3 weeks")
        self.assertEqual(self.started()[0], f"{shown}\nTodos that are coming up:\n- Taxes (due {day(9)})")
        # Those that were left out weren't shown, so they come on the next day.
        self.assertEqual(self.later(1), f"Todos that are due:\n- Job-10 (due 2026-01-10)\n- Job-11 (due 2026-01-11)")

    def test_a_todo_with_little_at_stake_comes_up_one_day_a_week(self):
        self.assertEqual(self.shown_on([1, 1, 0, 0, -1, -1, -6, -6, -7, -7, -8, -13, -14]), [0, 0, -7, -7, -14])

    def test_a_todo_with_much_at_stake_comes_up_more_and_more_often(self):
        pace = "- Remind: 3 weeks"
        self.assertEqual(self.shown_on(range(22, -4, -1), pace), [21, 14, 7, 4, 2, 1, 0, -1, -2, -3])
        self.assertEqual(self.shown_on([days for days in range(22, -2, -1) if days % 7 not in (4, 5)], pace),  # weekdays
                         [21, 14, 7, 3, 2, 1, 0, -1])
        self.assertEqual(self.shown_on([8, 7], pace), [8, 7])  # a new step begins with a showing

    def test_steps_of_ones_own(self):
        for steps, sessions, shown in (
            ("every session from 1 day before, weekly from 1 week before", [8, 7, 6, 1, 0, -1], [7, 1, 0, -1]),
            ("every session from 3 days before, weekly from 3 days before", [4, 3, 2, 1], [3, 2, 1]),
            ("every session", [1, 0, -1, -2], [0, -1, -2]),
            ("Every 40 Days", [0, -31, -39, -40], [0, -40]),
            # A date that has come is shown, though none of these has a step on that day.
            ("weekly from 6 days before", [6, 5, 0, -1], [6, 0]),
            ("every 3 days from 1 week before", [7, 5, 4, 1, 0, -1], [7, 4, 1, 0]),
            ("soon", [3, 2, 0, -1], [3, 0]),
        ):
            with self.subTest(steps):
                self.assertEqual(self.shown_on(sessions, f"- Remind: {steps}"), shown)

    def test_a_new_date_shows_on_its_day(self):
        self.write_todo("pay.md", f"- Due: {day(0)}")
        self.assertIsNotNone(self.started()[0])
        self.todos("update", "pay", "--due", day(3))
        self.assertIsNone(self.started()[0])
        self.assertEqual(self.later(3), f"Todos that are due:\n- Pay (due {day(0)})")

    def test_a_last_day_that_is_still_to_come(self):
        # As after a flight west, or when the clock was wrong.
        self.write_todo("pay.md", f"- Due: {day(-3)}")
        self.started()
        self.database().execute("UPDATE shown SET day = ?", (day(1),))
        self.assertIsNotNone(self.started()[0])
        self.assertEqual(self.database().execute("SELECT day FROM shown").fetchall(), [(day(0),)])

    def test_a_list_after_a_compaction_does_not_count(self):
        self.write_todo("pay.md", f"- Due: {day(0)}")
        self.assertEqual(self.started("compact"), (None, [f"- todos/pay.md: Pay (due {day(0)})"]))
        self.assertIsNotNone(self.later(1))
        self.assertIsNone(self.later(1))

    def test_what_is_known_about_a_todo_goes_with_its_file(self):
        self.write_todo("pay.md", f"- Due: {day(0)}")
        self.started()
        self.todo("pay.md").unlink()
        self.started()
        self.assertEqual(self.database().execute("SELECT * FROM shown").fetchall(), [])

    def test_the_index_of_version_0_8(self):
        self.write_todo("pay.md", f"- Due: {day(0)}")
        self.started()
        db = self.database()
        for statement in ("DROP TABLE shown", "DROP TABLE changed", "PRAGMA user_version = 3"):
            db.execute(statement)
        self.assertEqual(self.started()[0], f"Todos that are due:\n- Pay (due {day(0)})")

    def test_a_pace_written_by_hand(self):
        steps = "weekly from 3 weeks before"
        unread = 'which can\'t be read'
        for lines, shown, listed in (  # what the user's list has, if it's there, and Claude's
            ([f"- due: {day(21)}", "- remind: 3 weeks"], f"(due {day(21)})", f"(due {day(21)}; remind 3 weeks)"),
            ([f"- Due: {day(22)}", "- Remind: 3 weeks"], None, f"(due {day(22)}; remind 3 weeks)"),
            ([f"- Due: {day(22)}", "- Remind: \uff13 weeks"], None, f"(due {day(22)}; remind \uff13 weeks)"),
            ([f"- Due: {day(21)}", "- Remind: 3 weeks (taxes)"], f"(due {day(21)})", f"(due {day(21)}; remind 3 weeks)"),
            ([f"- Due: {day(300)}", "- Remind: soon"], *[f'(due {day(300)}; remind "soon", {unread})'] * 2),
            ([f"- Due: {day(9)}", "- Remind: every session", f"- Remind: {steps}"], f"(due {day(9)})",
             f"(due {day(9)}; remind every session; remind {steps})"),
            ([f"- Due: {day(9)}", "", "## Notes", "- Remind: 3 weeks"], None, f"(due {day(9)})"),
            (["- Due: 0001-01-05", "- Remind: 3 weeks"], "(due 0001-01-05)", "(due 0001-01-05; remind 3 weeks)"),
            (["- Due: \uff12\uff10\uff12\uff16-01-05"], *["(due \uff12\uff10\uff12\uff16-01-05)"] * 2),
            ([f"- Remind: {steps}"], None, f"(remind {steps})"),
            (["- Due: May", f"- Remind: {steps}"], None, f'(remind {steps}; due "May", {unread})'),
        ):
            with self.subTest(lines):
                self.write_todo("good.md", f"- Due: {day(-1)}")
                self.write_todo("odd.md", *lines)
                message, for_claude = self.started()
                self.assertIn(f"- Good (due {day(-1)})", message.split("\n"))
                self.assertEqual([line for line in message.split("\n") if line.startswith("- Odd")],
                                 [f"- Odd {shown}"] if shown else [])
                self.assertIn(f"- todos/odd.md: Odd {listed}\n", self.todos("list"))
                # Without a date that can be read, nothing else brings it up, so Claude gets it at each start.
                there = shown or listed.startswith("(remind")
                self.assertEqual([line for line in for_claude if "odd.md" in line],
                                 [f"- todos/odd.md: Odd {listed}"] if there else [])

    def test_the_words_of_a_todo_cause_no_hint(self):
        self.todos("add", "Paint", "--due", day(5))
        self.assertEqual(self.prompt("Paint the Paint"), [])

    def test_a_contact_in_a_todo_is_not_the_todo_s_own(self):
        self.todos("add", "Send the budget")
        with open(self.todo("send-the-budget.md"), "a") as f:
            f.write("- Email: board@club.example\n")
        self.started()  # which updates the index
        self.assertEqual(self.prompt("I wrote to board@club.example"), [])
        self.assertEqual(self.todos("find", "board@club.example"),
                         f"In {self.store}/:\n- todos/send-the-budget.md: Send the budget\n")

    def test_a_todo_that_was_just_read_is_not_repeated(self):
        self.people("add", "Priya Natarajan")
        self.todos("add", "Ask Priya about the schedule", "--about", "priya-natarajan")
        path = self.todo("ask-priya-about-the-schedule.md")
        # It names the file of the person too.
        self.assertEqual(self.tool(path.read_text(), command=f"cat {path}"), [])

    def test_a_file_written_by_hand(self):
        self.todo("x").parent.mkdir(parents=True)
        self.todo("paint.md").write_text(f"# Buy paint\n- scope: {self.work}\n- due: soon\n- Done: no\n")
        self.assertEqual(self.started(), (None, ["- todos/paint.md: Buy paint (due \"soon\", which can't be read; "
                                                 "done \"no\", which can't be read)"]))
        self.todo("paint.md").write_text(f"# Buy paint\n- scope: {self.work}\n- due: {day(-1)}\n")
        self.assertEqual(self.started()[1], [f"- todos/paint.md: Buy paint (due {day(-1)})"])

    # Search and the page

    def test_find(self):
        self.people("add", "Priya Natarajan")
        self.todos("add", "Ask about the schedule", "--about", "priya-natarajan")
        self.todos("add", "Buy cake", "--about", "priya-natarajan", "--scope", "club")
        about = "(about people/priya-natarajan.md)"
        self.assertEqual(self.found("Priya"), [
            "- people/priya-natarajan.md: matched name",
            f"- todos/ask-about-the-schedule.md: Ask about the schedule {about}",
            "1 in other scopes, see `todos find --all`"])
        self.orgs("add", "Northgate Music School", "--name", "NMS")
        self.todos("add", "Pay the fee", "--about", "NMS")
        self.assertEqual(self.found("NMS"), [
            "- orgs/northgate-music-school.md: matched name",
            "- todos/pay-the-fee.md: Pay the fee (about orgs/northgate-music-school.md)"])
        self.assertEqual(self.todos("find", "cake"), "nothing matches\n1 in other scopes, see `todos find --all`\n")
        self.assertEqual(self.todos("find", "cake", "--all"),
                         f"In {self.store}/:\n- todos/buy-cake.md: Buy cake {about}\n")

    def test_the_page_has_the_open_todos_of_this_project(self):
        self.people("add", "Priya Natarajan")
        self.todos("add", "Ask about the schedule", "--about", "priya-natarajan", "--due", "2027-03-01", "--note", "Soon")
        self.todos("add", "Fix the build")
        self.todos("add", "Buy cake", "--scope", "club")
        self.todos("add", "Buy paint")
        self.todos("done", "buy-paint")
        self.env["BROWSER"] = "/usr/bin/true"
        self.assertIn("2 open todos", self.run_command([sys.executable, str(PLUGIN / "bin" / "memory-browse")]))
        page = (self.store / "browse.html").read_text()
        [data] = [line for line in page.split("\n") if line.startswith("const { project, made, records } = ")]
        records = {r["title"]: r for r in json.loads(data.partition(" = ")[2].rstrip(";"))["records"]}
        self.assertEqual({title for title, r in records.items() if r["kind"] != "Usage"},
                         {"Priya Natarajan", "Ask about the schedule", "Fix the build"})
        todo = records["Ask about the schedule"]
        self.assertEqual((todo["kind"], todo["about"]), ("Todos", "Due 2027-03-01 · Soon"))
        self.assertEqual(todo["links"], {"- About: people/priya-natarajan.md": ["people/priya-natarajan.md"] * 2})
        self.assertIn("people/priya-natarajan.md", records["Priya Natarajan"]["names"])
        self.assertNotIn("Buy cake", page)

    # Unusual folders, scopes, titles and files

    def test_folder_with_brackets_or_double_spaces(self):
        for name in ("app (1)", "two  spaces"):
            with self.subTest(name):
                self.folder_named(name)
                self.todos("add", "Fix the login of " + name)
                self.assertIn("- todos/fix-the-login", self.todos("list"))
                self.assertEqual(len(self.started()[1]), 1)
        self.folder_named("app")
        self.assertEqual(self.started()[1], [])

    def test_cd_into_another_repo(self):
        self.people("add", "Priya Natarajan")
        self.folder_named("b", repo=True)
        self.todos("add", "B asks", "--about", "priya-natarajan")
        a = self.folder_named("a", repo=True)
        self.todos("add", "A asks", "--about", "priya-natarajan")
        (a / "src").mkdir()
        self.here, self.env["CLAUDE_PROJECT_DIR"] = self.home / "b", str(a / "src")
        hint = " ".join(self.prompt("write to Priya"))
        self.assertIn("a-asks", hint)
        self.assertNotIn("b-asks", hint)

    def test_same_words_in_two_projects(self):
        self.todos("add", "Update the README")
        self.here = self.club
        self.todos("add", "Update the README")
        self.assertIn("Update the README", self.todos("list"))
        self.todos("add", "Update the README", ok=False)

    def test_accents(self):
        self.folder_named("Présentation")
        self.env["BROWSER"] = "/usr/bin/true"
        self.todos("add", "Fix the slides")
        self.scopes("cover", "café")
        self.assertIn("is covered by", self.todos("add", "Buy beans", "--scope", "Café"))
        self.assertIn("2 open todos", self.run_command([sys.executable, str(PLUGIN / "bin" / "memory-browse")]))
        self.assertIn("is covered by", self.todos("add", "Buy milk", "--scope", "cafe\u0301"))  # as macOS writes it
        self.scopes("uncover", "CAFÉ")
        self.assertNotIn("covers: its own, ", self.scopes())

    def test_unreadable_scope_and_date(self):
        self.todos("add", "Buy paint")
        for name, lines in (("none", ""), ("comma", "- Scope: a, b\n"), ("date", f"- Scope: {self.work}\n- Due: 5 January\n")):
            self.todo(name + ".md").write_text(f"# {name}\n{lines}")
        out = self.todos("list", "--all")
        self.assertRegex(out, r"none\.md: none \(.*never")
        self.assertRegex(out, r"comma\.md: comma \(.*never")
        out = self.todos("list")
        self.assertRegex(out, r"date\.md: date \(.*5 January")
        self.assertIn("2 of these never come up, because they have no scope that can be read\n", out)
        self.todo("none.md").write_text(f"# None\n- Scope: {self.work}/\n")
        self.assertIn("todos/none.md: None\n", self.todos("list"))

    def test_update_of_a_done_todo(self):
        self.todos("add", "Buy paint")
        self.todos("done", "buy-paint")
        self.assertIn("marked as done", self.todos("update", "buy-paint", "--note", "Blue"))

    def test_scope_that_is_a_path(self):
        self.todos("add", "A thing", "--scope", str(self.club) + "/")
        self.assertIn(f"- Scope: {self.club}\n", self.todo("a-thing.md").read_text())
        self.todos("add", "B thing", "--scope", str(self.home / "clib"), ok=False)

    def test_subfolder_is_no_shared_memory(self):
        self.todos("add", "Secret plan", "--scope", "club")
        old = self.store / "todos/old"
        old.mkdir()
        self.todo("secret-plan.md").rename(old / "secret-plan.md")
        self.env["BROWSER"] = "/usr/bin/true"
        self.run_command([sys.executable, str(PLUGIN / "bin" / "memory-browse")])
        self.assertNotIn("Secret plan", (self.store / "browse.html").read_text())

    def test_title_with_a_number_sign_and_control_characters(self):
        self.todos("add", "#4512: answer the \x1b[31mreview", "--due", day(0))
        self.assertIn("- #4512: answer the [31mreview (due", self.started()[0])

    def test_the_list_counts_as_seen(self):
        self.people("add", "Priya Natarajan")
        self.todos("add", "Ask Priya about it", "--about", "priya-natarajan")
        self.assertEqual(self.tool(self.todos("list")), [])

    def test_what_claude_only_says_loses_no_todo(self):
        self.people("add", "Priya Natarajan")
        self.todos("add", "Ask about it", "--about", "priya-natarajan")
        self.says(f"I saved Priya's email in {self.store}/people/priya-natarajan.md\n")
        self.assertIn("ask-about-it", " ".join(self.prompt("now write to Priya")))

    def test_a_todo_title_has_no_label(self):
        self.todos("add", "Call the bank (mortgage)")
        self.todos("add", "Call the bank (lost card)")
        self.todos("add", "call the bank (Mortgage)", ok=False)

    def test_a_new_date_opens_a_done_todo_again(self):
        self.todos("add", "Renew the permit")
        self.todos("done", "renew-the-permit")
        self.assertIn("already done", self.todos("done", "renew-the-permit", ok=False))
        self.todos("update", "renew-the-permit", "--due", day(0))
        self.assertIn("Renew the permit", self.started()[0])

    def test_find_ignores_the_project_path(self):
        self.folder_named("github")
        self.todos("add", "Fix the build")
        self.assertEqual(self.todos("find", "github"), "nothing matches\n")
        self.todos("add", "Check the pages", "--note", "Scope: /login and /logout")
        self.assertIn("check-the-pages", self.todos("find", "logout"))

    def test_a_title_that_is_not_the_first_line(self):
        (self.store / "todos").mkdir(parents=True)
        self.todo("paint.md").write_text("Buy paint\n")
        self.todos("update", "paint", "--scope", str(self.work), "--due", day(-1))
        self.assertIn(f"- Buy paint (due {day(-1)})", self.started()[0])

    def test_about_before_anything_is_saved(self):
        self.assertIn('no person or org is saved as "Priya"', self.todos("add", "Call", "--about", "Priya", ok=False))

    def test_a_moved_project_takes_its_scopes_along(self):
        first = self.folder_named("life")
        self.scopes("cover", "personal")
        self.todos("add", "Renew passport", "--scope", "personal")
        self.todos("add", "Tidy up")
        second = self.here = first.rename(self.home / "life2")
        (second / "personal").mkdir()  # not the scope
        self.assertIn(f"{first} is gone", self.todos("list"))
        self.assertIn('No project covers "personal" yet', self.todos("add", "Buy stamps", "--scope", "personal"))
        self.assertIn("covers: its own, " + str(first) + ", personal\n", self.scopes("cover", str(first)))
        self.assertNotIn("is gone", self.todos("list"))
        self.here = second.rename(self.home / "life3")
        self.assertIn(f"{second} is gone", self.todos("list"))
        self.scopes("cover", str(second))
        self.assertEqual(list(json.loads(self.list.read_text())), [str(self.here)])
        self.assertEqual(len(self.started()[1]), 3)
        self.assertNotIn("is gone", self.todos("list"))

    def test_a_deleted_project_is_only_mentioned_when_a_todo_needs_it(self):
        self.folder_named("life")
        self.scopes("cover", "personal")
        self.todos("add", "Renew passport", "--scope", "personal")
        self.here = self.work
        (self.work / "personal").mkdir()  # not the scope
        (self.home / "life").rmdir()
        self.assertIn(f"{self.home / 'life'} is gone", self.todos("list"))
        self.scopes("cover", "personal")
        self.assertNotIn("is gone", self.todos("list"))

    def test_done_goes_on_after_one_that_was_done(self):
        for name in ("One", "Two", "Three"):
            self.todos("add", name)
        self.todos("done", "one")
        self.assertEqual(self.todos("done", "one", "two", "three", ok=False), f"todos: one was already done on {day(0)}\n")
        self.assertEqual(self.todos("list"), "no open todos that can come up in this project\n")

    def test_cover_takes_a_folder_as_its_project(self):
        repo = self.folder_named("app", repo=True)
        self.scopes("cover", "office")
        self.todos("add", "Fix the build")
        (repo / "src").mkdir()
        self.here = self.club
        self.scopes("cover", str(repo / "src"))
        self.assertEqual(json.loads(self.list.read_text()), {str(repo): ["office"], str(self.club): [str(repo)]})
        self.assertEqual(self.started()[1], ["- todos/fix-the-build.md: Fix the build"])

    def test_the_same_todo_in_a_scope_that_is_covered_here(self):
        self.scopes("cover", "personal")
        self.todos("add", "Renew passport", "--scope", "personal")
        self.assertIn("already saved", self.todos("add", "renew passport", ok=False))
        self.todos("add", "Buy cake", "--scope", "club")
        self.assertIn("already saved", self.todos("add", "Buy cake", "--scope", "club", ok=False))

    def test_find_and_the_page_tell_about_damaged_scopes(self):
        self.todos("add", "Buy cake", "--scope", "club")
        self.list.write_text("{")
        self.env["BROWSER"] = "/usr/bin/true"
        self.assertIn("can't read", self.todos("find", "cake"))
        self.assertIn("can't read", self.run_command([sys.executable, str(PLUGIN / "bin" / "memory-browse")]))

    def test_a_folder_with_a_slash_at_the_end_in_the_scopes_file(self):
        self.todos("add", "Buy cake", "--scope", "club")
        self.list.write_text(json.dumps({f"{self.work}/": ["Club"]}))
        self.assertEqual(self.started()[1], ["- todos/buy-cake.md: Buy cake"])

    def test_a_heading_in_the_notes_is_not_the_title(self):
        (self.store / "todos").mkdir(parents=True)
        self.todo("paint.md").write_text(f"Buy paint\n- Scope: {self.work}\n- Done: yes\n\n## Notes\n# Colours\n")
        self.assertEqual(self.started()[1], ['- todos/paint.md: Buy paint (done "yes", which can\'t be read)'])


if __name__ == "__main__":
    unittest.main()
