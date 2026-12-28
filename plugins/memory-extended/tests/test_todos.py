import datetime
import json
import subprocess
import sys
import time
import unittest

from test_people import PLUGIN, StoreTest, code_blocks

TODAY = datetime.date.today()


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

    def run_command(self, command, ok=True, **options):
        return super().run_command(command, ok, **{"cwd": self.here, **options})

    def todos(self, *args, ok=True):
        return self.run_command([sys.executable, str(PLUGIN / "bin" / "todos"), *args], ok)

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

    # The command

    def test_add_writes_the_file(self):
        self.people("add", "Priya Natarajan")
        self.orgs("add", "Harbour 4-B")
        output = self.todos("add", "Ask  about the\nschedule", "--about", "priya-natarajan", "--about", "harbour 4-b",
                            "--due", "2027-03-01", "--scope", "Club", "--note", "Before the 5th")
        text = ("# Ask about the schedule\n\n- Scope: Club\n- About: people/priya-natarajan.md\n"
                "- About: orgs/harbour-4-b.md\n- Due: 2027-03-01\n\n## Notes\n- Before the 5th\n")
        path = self.todo("ask-about-the-schedule.md")
        self.assertEqual(path.read_text(), text)
        self.assertEqual(output, f"Saved {path}\n\n{text}"
                                 'No project covers "Club" yet, so this scope doesn\'t bring it up anywhere. '
                                 "Run `todos cover Club` in a project where it should, "
                                 "or `todos cover` to see the scopes in use.\n")
        self.assertEqual(path.parent.stat().st_mode & 0o777, 0o700)

    def test_add_says_which_projects_cover_the_scope(self):
        self.todos("cover", "club")
        self.assertIn(f'"CLUB" is covered by {self.work}\n', self.todos("add", "Buy paint", "--scope", "CLUB"))
        self.assertIn('No project covers "clubs" yet', self.todos("add", "Buy wood", "--scope", "clubs"))
        self.assertIn("Run `todos cover 'r&d'`", self.todos("add", "Buy a lamp", "--scope", "r&d"))
        self.assertIn(f"It can come up in {self.work}\n", self.todos("add", "Buy nails"))

    def test_update_gives_it_another_date(self):
        self.todos("add", "Buy paint", "--due", "2027-03-01")
        self.todos("update", "buy-paint", "--due", "2027-04-01", "--note", "Blue")
        self.assertEqual(self.todo("buy-paint.md").read_text(),
                         f"# Buy paint\n\n- Scope: {self.work}\n- Due: 2027-04-01\n\n## Notes\n- Blue\n")

    def test_what_is_refused(self):
        self.people("add", "Priya Natarajan")
        self.people("add", "Priya Shah")
        self.todos("add", "Buy paint")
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
            (["done", "buy-wood"], "todos: no such file: buy-wood\n"),
            (["cover", "two words"], 'todos: "two words" doesn\'t look like a scope; use one word, such as club\n'),
        ):
            with self.subTest(args):
                self.assertEqual(self.todos(*args, ok=False), message)
        self.assertEqual([path.name for path in self.store.glob("todos/*")], ["buy-paint.md"])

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
        self.assertEqual(self.todos("cover", "Office"),
                         f"{self.club} covers: its own todos, office\n"
                         "Open todos also have these scopes, which no project covers: club\n")
        self.assertEqual(self.started(), (None, [stamps]))
        self.assertEqual(self.todos("cover", "club"), f"{self.club} covers: its own todos, club, office\n")
        self.assertEqual(set(self.started()[1]), {cake, stamps})
        self.assertEqual(self.todos("uncover", "club"),
                         f"{self.club} covers: its own todos, office\n"
                         "Open todos also have these scopes, which no project covers: club\n")
        self.todos("uncover", "office")
        self.assertEqual(self.started(), (None, []))
        self.here = self.work
        self.assertEqual(self.started(), (None, [fix]))

    def test_cover_lists_the_scopes_in_use(self):
        self.todos("cover", "club", "garden")
        self.here = self.club
        self.assertEqual(self.todos("cover"), f"{self.club} covers: its own todos\nOther projects also cover: club, garden\n")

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

    def test_a_damaged_scopes_file_is_reported_and_kept(self):
        self.people("add", "Priya Natarajan")
        self.todos("add", "Fix the build")
        self.todos("add", "Buy cake", "--scope", "club", "--about", "priya-natarajan")
        self.todos("cover", "club")
        scopes = self.todo("scopes.json")
        for text in ("{", "[]", '{"/x": "club"}', '{"/x": [1]}', '{"/x": ["a, b"]}', '{"x": ["club"]}'):
            with self.subTest(text):
                scopes.write_text(text)
                self.assertIn(f"todos: can't read {scopes}", self.todos("cover", "garden", ok=False))
                self.assertEqual(scopes.read_text(), text)
                # The rest goes on, and the user is told.
                shown, lines = self.started(session=text)
                self.assertRegex(shown, "^can't read .*, so only a project's own todos come up$")
                self.assertEqual(lines, ["- todos/fix-the-build.md: Fix the build"])
                self.assertEqual(self.prompt("ask Priya", session=text),
                                 ['- "Priya" matched name: people/priya-natarajan.md'])

    def test_two_can_cover_at_once(self):
        self.todos("cover", "club")
        db = self.database()
        db.execute("BEGIN IMMEDIATE")
        running = [subprocess.Popen([sys.executable, str(PLUGIN / "bin" / "todos"), "cover", scope], env=self.env,
                                    cwd=self.here, stdout=subprocess.DEVNULL) for scope in ("garden", "office")]
        time.sleep(1)
        db.execute("COMMIT")
        self.assertEqual([process.wait() for process in running], [0, 0])
        self.assertEqual(self.todos("cover"), f"{self.work} covers: its own todos, club, garden, office\n")

    def test_a_moved_project_can_take_its_todos_along(self):
        old = self.folder_named("old place")
        self.todos("add", "Fix the build")
        self.here = old.rename(self.home / "new place")
        self.assertEqual(self.todos("list"),
                         "no open todos that can come up in this project\n1 in other scopes, see `todos list --all`\n"
                         f"{old} is gone. If it was moved, run `todos cover '{old}'` in the new folder "
                         "to have its todos come up there.\n")
        self.todos("cover", str(old))
        self.assertEqual(self.todos("list"), f"In {self.store}/:\n- todos/fix-the-build.md: Fix the build\n")
        self.assertEqual(self.started()[1], ["- todos/fix-the-build.md: Fix the build"])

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
        self.assertEqual(self.prompt("write to Priya"), [
            '- "Priya" matched name: people/priya-natarajan.md', "The collaborator has open todos about them:",
            "- todos/ask-about-the-schedule.md: Ask about the schedule (about people/priya-natarajan.md)"])
        self.assertEqual(self.prompt("write to Priya Natarajan"),
                         ['- "Priya Natarajan" matched name: people/priya-natarajan.md'])
        self.assertEqual(self.tool("minutes of Harbour 4-B")[-1],
                         f"- todos/send-the-budget.md: Send the budget (due {day(9)}; about orgs/harbour-4-b.md)")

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
            self.todo("x").parent.mkdir(parents=True, exist_ok=True)
            self.todo(f"job-{number:02}.md").write_text(f"# Job {number}\n- Scope: {self.work}\n- Due: 2026-01-{number + 1:02}\n")
        shown, lines = self.started()
        self.assertEqual((len(shown.split("\n")), len(lines)), (12, 11))
        self.assertEqual((shown.split("\n")[-1], lines[-1]), ("- and 2 more", "- and 2 more, see `todos list`"))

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

    def test_uncover_tells(self):
        self.todos("cover", "personal")
        self.todos("add", "Renew passport", "--scope", "personal")
        self.assertIn("personal", self.todos("uncover", "personal"))
        self.assertIn("personal", self.todos("cover"))
        self.todos("uncover", "persnal", ok=False)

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
        self.todos("cover", "café")
        self.assertIn("is covered by", self.todos("add", "Buy beans", "--scope", "Café"))
        self.assertIn("2 open todos", self.run_command([sys.executable, str(PLUGIN / "bin" / "memory-browse")]))
        self.assertIn("is covered by", self.todos("add", "Buy milk", "--scope", "cafe\u0301"))  # as macOS writes it
        self.todos("uncover", "CAFÉ")
        self.assertNotIn("covers: its own todos, ", self.todos("cover"))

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
        self.todos("cover", "personal")
        self.todos("add", "Renew passport", "--scope", "personal")
        self.todos("add", "Tidy up")
        second = self.here = first.rename(self.home / "life2")
        (second / "personal").mkdir()  # not the scope
        self.assertIn(f"{first} is gone", self.todos("list"))
        self.assertIn('No project covers "personal" yet', self.todos("add", "Buy stamps", "--scope", "personal"))
        self.assertIn("covers: its own todos, " + str(first) + ", personal\n", self.todos("cover", str(first)))
        self.assertNotIn("is gone", self.todos("list"))
        self.here = second.rename(self.home / "life3")
        self.assertIn(f"{second} is gone", self.todos("list"))
        self.todos("cover", str(second))
        self.assertEqual(list(json.loads(self.todo("scopes.json").read_text())), [str(self.here)])
        self.assertEqual(len(self.started()[1]), 3)
        self.assertNotIn("is gone", self.todos("list"))

    def test_a_deleted_project_is_only_mentioned_when_a_todo_needs_it(self):
        self.folder_named("life")
        self.todos("cover", "personal")
        self.todos("add", "Renew passport", "--scope", "personal")
        self.here = self.work
        (self.work / "personal").mkdir()  # not the scope
        (self.home / "life").rmdir()
        self.assertIn(f"{self.home / 'life'} is gone", self.todos("list"))
        self.todos("cover", "personal")
        self.assertNotIn("is gone", self.todos("list"))

    def test_done_goes_on_after_one_that_was_done(self):
        for name in ("One", "Two", "Three"):
            self.todos("add", name)
        self.todos("done", "one")
        self.assertEqual(self.todos("done", "one", "two", "three", ok=False), f"todos: one was already done on {day(0)}\n")
        self.assertEqual(self.todos("list"), "no open todos that can come up in this project\n")

    def test_cover_takes_a_folder_as_its_project(self):
        repo = self.folder_named("app", repo=True)
        self.todos("cover", "office")
        self.todos("add", "Fix the build")
        (repo / "src").mkdir()
        self.here = self.club
        self.todos("cover", str(repo / "src"))
        self.assertEqual(json.loads(self.todo("scopes.json").read_text()), {str(repo): ["office"], str(self.club): [str(repo)]})
        self.assertEqual(self.started()[1], ["- todos/fix-the-build.md: Fix the build"])

    def test_the_same_todo_in_a_scope_that_is_covered_here(self):
        self.todos("cover", "personal")
        self.todos("add", "Renew passport", "--scope", "personal")
        self.assertIn("already saved", self.todos("add", "renew passport", ok=False))
        self.todos("add", "Buy cake", "--scope", "club")
        self.assertIn("already saved", self.todos("add", "Buy cake", "--scope", "club", ok=False))

    def test_find_and_the_page_tell_about_damaged_scopes(self):
        self.todos("add", "Buy cake", "--scope", "club")
        self.todo("scopes.json").write_text("{")
        self.env["BROWSER"] = "/usr/bin/true"
        self.assertIn("can't read", self.todos("find", "cake"))
        self.assertIn("can't read", self.run_command([sys.executable, str(PLUGIN / "bin" / "memory-browse")]))

    def test_a_folder_with_a_slash_at_the_end_in_the_scopes_file(self):
        self.todos("add", "Buy cake", "--scope", "club")
        self.todo("scopes.json").write_text(json.dumps({f"{self.work}/": ["Club"]}))
        self.assertEqual(self.started()[1], ["- todos/buy-cake.md: Buy cake"])

    def test_a_heading_in_the_notes_is_not_the_title(self):
        (self.store / "todos").mkdir(parents=True)
        self.todo("paint.md").write_text(f"Buy paint\n- Scope: {self.work}\n- Done: yes\n\n## Notes\n# Colours\n")
        self.assertEqual(self.started()[1], ['- todos/paint.md: Buy paint (done "yes", which can\'t be read)'])


if __name__ == "__main__":
    unittest.main()
