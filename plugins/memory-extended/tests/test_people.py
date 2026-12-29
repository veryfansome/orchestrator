import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
COMMAND = PLUGIN / "bin" / "people"
HOOKS = json.loads((PLUGIN / "hooks" / "hooks.json").read_text())["hooks"]
SURNAMES = "Abel Bauer Cruz Diaz Evans Fry Gomez Huber Ito Jensen Kaya".split()
FIRST_NAMES = "Amit Bruno Carla Dario Elena Farid Gita Hanna Ivan Jonas Kenji".split()

PRIYA = """# Priya Natarajan

- Name: Priya Shah (former)
- Email: priya@example.com (work)
- Email: priya@old-company.example (former)
- Phone: +1 415 555 0134
- Handle: pnat (GitHub)
- Address: 42 Harbour Street, Springfield

## Notes
- Owns billing.
"""

NO_FTS5 = """
import sqlite3

class Connection(sqlite3.Connection):
    def execute(self, statement, *args):
        if "fts5" in statement:
            raise sqlite3.OperationalError("no such module: fts5")
        return super().execute(statement, *args)

connect = sqlite3.connect
sqlite3.connect = lambda *args, **kwargs: connect(*args, factory=Connection, **kwargs)
"""


def hook_commands(event):
    return [hook["command"] for entry in HOOKS[event] for hook in entry["hooks"] if "/recall" in hook["command"]]


def code_blocks(path):
    return re.findall(r"^```\n(.*?)^```$", path.read_text(encoding="utf-8"), re.S | re.M)


class StoreTest(unittest.TestCase):
    """A temporary home directory, and ways to run the commands and the hooks in it."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()  # macOS temp directories are symlinks
        self.store = self.home / ".orchestrator" / "memory-extended"
        self.folder = self.store / "people"
        self.index = self.store / ".index.sqlite3"
        # The commands run in the session of the hooks, and not in the one that runs the tests.
        self.env = {**os.environ, "HOME": str(self.home), "CLAUDE_PLUGIN_ROOT": str(PLUGIN), "CLAUDE_CODE_SESSION_ID": "s",
                    "PATH": f"{PLUGIN / 'bin'}{os.pathsep}{os.environ['PATH']}", "PYTHONDONTWRITEBYTECODE": "1"}

    def run_command(self, command, ok=True, **options):
        """Returns what the command printed, or its error message when it should fail."""
        result = subprocess.run(command, env=self.env, capture_output=True, encoding="utf-8", **options)
        self.assertNotIn("Traceback", result.stderr)
        self.assertEqual(result.returncode == 0, ok, result.stdout + result.stderr)
        return result.stdout if ok else result.stderr

    def people(self, *args, ok=True, **options):
        return self.run_command([sys.executable, str(COMMAND), *args], ok, **options)

    def at_once(self, *commands):
        """Runs `people` with each list of arguments at the same time. Returns the exit codes."""
        db = self.database()
        db.execute("BEGIN IMMEDIATE")
        running = [subprocess.Popen([sys.executable, str(COMMAND), *args], env=self.env,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) for args in commands]
        time.sleep(1)  # by now each has done what it does before it takes the lock
        db.execute("COMMIT")
        return [process.wait() for process in running]

    def write(self, file, text):
        """Puts a file in the folder by hand."""
        self.folder.mkdir(parents=True, exist_ok=True)
        path = self.folder / file
        path.write_text(text, encoding="utf-8")
        return path

    def write_people(self, *names, rest=""):
        for name in names:
            self.write(name.lower().replace(" ", "-") + ".md", f"# {name}\n{rest}")

    def files(self):
        """The people's files, and whatever else is in the home directory except the index."""
        return {str(p.relative_to(self.home)): p.read_bytes() for p in self.home.rglob("*")
                if p.is_file() and p != self.index}

    def database(self):
        db = sqlite3.connect(str(self.index), isolation_level=None)
        self.addCleanup(db.close)
        return db

    def raw_hook(self, event, session="s", ok=True, **fields):
        [command] = hook_commands(event)
        event = {"hook_event_name": event, "session_id": session, **fields}
        return self.run_command(["sh", "-c", command], ok, input=json.dumps(event))

    def hook(self, event, **fields):
        """The lines of the hint, without the first."""
        output = self.raw_hook(event, **fields)
        return json.loads(output)["hookSpecificOutput"]["additionalContext"].split("\n")[1:] if output else []

    def start(self, source="startup", **fields):
        return self.hook("SessionStart", source=source, **fields)

    def prompt(self, text, **fields):
        return self.hook("UserPromptSubmit", prompt=text, **fields)

    def says(self, text, **fields):
        self.assertEqual(self.hook("MessageDisplay", delta=text, **fields), [])

    def tool(self, response, command="ls", **fields):
        call = {"tool_name": "Bash", "tool_input": {"command": command}, "tool_response": response}
        return self.hook("PostToolBatch", tool_calls=[call], **fields)

    def found(self, *words):
        header, *lines = self.people("find", *words).splitlines()
        self.assertEqual(header, f"In {self.store}/:")
        return lines


class PeopleTest(StoreTest):

    # Saving

    def test_add_writes_the_file(self):
        output = self.people(
            "add", "Priya  Natarajan", "--note", "Owns\nbilling.", "--name", "Priya Shah (former)",
            "--email", "priya@example.com (work)", "--email", "priya@old-company.example (former)",
            "--phone", "+1 415 555 0134", "--handle", "pnat (GitHub)", "--address", "42 Harbour Street, Springfield")
        path = self.folder / "priya-natarajan.md"
        self.assertEqual(path.read_text(), PRIYA)
        self.assertEqual(output, f"Saved {path}\n\n{PRIYA}")
        self.assertEqual(self.folder.stat().st_mode & 0o777, 0o700)

    def test_add_stops_when_the_person_is_there(self):
        self.write("priya-natarajan.md", PRIYA)
        self.write_people("Ana Maria del Carmen Ruiz", "Sam Lee Jones")
        before = self.files()
        cases = [
            (["PRIYA NATARAJAN", "--email", "priya@example.com"],
             '- "PRIYA NATARAJAN" matched name, "priya@example.com" matched email: people/priya-natarajan.md'),
            (["Ana Maria del Carmen Ruiz"],
             '- "Ana Maria del Carmen Ruiz" matched name: people/ana-maria-del-carmen-ruiz.md'),
            (["Someone Else", "--name", "priya shah"], '- "priya shah" matched name: people/priya-natarajan.md'),
            (["Someone Else", "--email", "Priya@Example.com"],
             '- "Priya@Example.com" matched email: people/priya-natarajan.md'),
            (["Someone Else", "--handle", "@PNat"], '- "@PNat" matched handle: people/priya-natarajan.md'),
        ]
        for args, line in cases:
            with self.subTest(args):
                self.assertEqual(self.people("add", *args, ok=False), (
                    f"people: already saved, in {self.store}/:\n{line}\n"
                    "Use `people update <file>` if this is the same one, or add --new if it isn't.\n"))
        self.assertEqual(self.files(), before)
        self.people("add", "Sam Lee")
        self.people("add", "Sam Lee", "--new")
        self.assertEqual({p.name for p in self.folder.glob("sam*")}, {"sam-lee-jones.md", "sam-lee.md", "sam-lee-2.md"})

    def test_the_file_name_comes_from_the_name(self):
        for name, file in (("José Núñez", "jose-nunez"), ("Sean O'Brien", "sean-o-brien"), ("Ana/../Ruiz", "ana-ruiz"),
                           ("김민수", "김민수")):
            with self.subTest(name):
                self.assertTrue(self.people("add", name).startswith(f"Saved {self.folder}/{file}.md\n"))
                self.people("update", file, "--note", "Likes tea")

    def test_people_can_share_a_phone_and_an_address(self):
        shared = ["--phone", "+1 415 555 0134", "--address", "42 Harbour Street"]
        self.people("add", "Priya Natarajan", *shared)
        self.people("add", "Sam Lee", *shared)

    def test_a_refused_add_does_not_create_the_folder(self):
        for args in (["42"], ["Sam Lee", "--email", "sam"]):
            with self.subTest(args):
                self.people("add", *args, ok=False)
                self.assertFalse(self.folder.exists())

    def test_several_adds_at_once(self):
        self.folder.mkdir(parents=True)
        names = [f"Sam {surname}" for surname in SURNAMES[:8]]
        self.assertEqual(self.at_once(*(["add", name] for name in names)), [0] * 8)
        for name in names:
            self.assertIn(": matched name\n", self.people("find", name))
        self.assertEqual(sorted(self.at_once(*[["add", "Priya Natarajan"]] * 8)), [0] + [1] * 7)
        self.assertEqual([p.name for p in self.folder.glob("priya*")], ["priya-natarajan.md"])

    def test_several_updates_at_once(self):
        path = self.write("sam-lee.md", "# Sam Lee\n")
        self.start()
        notes = [f"Knows topic {i}" for i in range(8)]
        self.assertEqual(self.at_once(*(["update", "sam-lee", "--note", note] for note in notes)), [0] * 8)
        self.assertEqual(sorted(path.read_text().split("\n")[3:-1]), [f"- {note}" for note in notes])

    def test_update_keeps_the_rest_of_the_file(self):
        path = self.write("priya-natarajan.md", """# Priya Natarajan

- Slack: pnat
- email: priya@example.com (work)\x20
* Phone: to ask
- Handle: pnat (GitHub)

Met in Lisbon.

## Notes
- Owns billing.

Email: see above.
""")
        output = self.people("update", str(path), "--email", "Priya@example.com (former)", "--note", "Prefers chat",
                             "--email", "priya@new.example", "--phone", "+1 415 555 0134")
        expected = """# Priya Natarajan

- Slack: pnat
- Email: Priya@example.com (work, former)
- Email: priya@new.example
* Phone: to ask
- Handle: pnat (GitHub)
- Phone: +1 415 555 0134

Met in Lisbon.

## Notes
- Owns billing.

Email: see above.
- Prefers chat
"""
        self.assertEqual(path.read_text(), expected)
        self.assertEqual(output, f"Saved {path}\n\n{expected}")

    def test_a_second_label_joins_the_first(self):
        self.people("add", "Priya Natarajan", "--handle", "pnat (GitHub)", "--handle", "pnat (Slack)",
                    "--phone", "4155550134")
        update = ["update", "priya-natarajan", "--handle", "pnat (Slack, former)", "--handle", "pnat_ (Mastodon)",
                  "--phone", "+1 415 555 0134 (mobile)"]
        for _ in range(2):
            self.people(*update)
            self.assertEqual((self.folder / "priya-natarajan.md").read_text(), """# Priya Natarajan

- Phone: +1 415 555 0134 (mobile)
- Handle: pnat (GitHub, Slack, former)
- Handle: pnat_ (Mastodon)
""")

    def test_update_reads_an_unusual_file_as_the_index_does(self):
        cases = [
            ("\n# Sam Lee\nMet in Lisbon.\n\n## Notes  \n- Likes tea\n",
             "\n# Sam Lee\n\n- Email: sam@example.com\nMet in Lisbon.\n\n## Notes  \n- Likes tea\n- Likes chess\n"),
            ("Met in Lisbon.\n", "- Email: sam@example.com\n\nMet in Lisbon.\n\n## Notes\n- Likes chess\n"),
            # A form feed isn't the end of a line.
            ("# Sam Lee\nA\fB\n- Email: sam@old.example\nC\n",
             "# Sam Lee\nA\fB\n- Email: sam@old.example\n- Email: sam@example.com\nC\n\n## Notes\n- Likes chess\n"),
        ]
        for text, expected in cases:
            with self.subTest(text):
                path = self.write("sam-lee.md", text)
                self.people("update", "sam-lee", "--email", "sam@example.com", "--note", "Likes chess")
                self.assertEqual(path.read_text(), expected)

    def test_update_never_changes_the_heading(self):
        path = self.write("priya-natarajan.md", "# Priya Natarajan\n")
        self.people("update", "priya-natarajan.md", "--name", "Priya Natarajan")
        self.assertEqual(path.read_text(), "# Priya Natarajan\n")
        self.people("update", "priya-natarajan.md", "--name", "Priya Natarajan (former)")
        self.assertEqual(path.read_text(), "# Priya Natarajan\n\n- Name: Priya Natarajan (former)\n")

    def test_repeating_an_update_changes_nothing(self):
        path = self.write("priya-natarajan.md", PRIYA)
        update = ["update", "priya-natarajan", "--email", "priya@example.com", "--email", "priya@new.example (home)",
                  "--note", "Prefers chat"]
        self.people(*update)
        once = path.read_text()
        self.assertIn("\n- Email: priya@example.com (work)\n", once)
        self.people(*update)
        self.assertEqual(path.read_text(), once)

    def test_what_update_refuses(self):
        self.write("priya-natarajan.md", PRIYA)
        self.write("latin.md", "").write_bytes("# José Ruiz\n".encode("latin-1"))
        (self.store / "MEMORY.md").write_text("# Shared memory index\n")
        elsewhere = self.home / "project" / "people" / "priya-natarajan.md"
        elsewhere.parent.mkdir(parents=True)
        elsewhere.write_text("# Priya Natarajan\n")
        before = self.files()
        cases = [
            (["sam-lee", "--note", "x"], "no such file: sam-lee"),
            (["../MEMORY.md", "--note", "x"], "no such file: ../MEMORY.md"),
            ([str(elsewhere), "--note", "x"], f"no such file: {elsewhere}"),
            (["latin", "--note", "x"], "people/latin.md isn't UTF-8"),
            (["priya-natarajan", "--name", "42"], '"42" doesn\'t look like a name'),
            (["priya-natarajan", "--email", "priya"], '"priya" doesn\'t look like an email'),
            (["priya-natarajan", "--phone", "555-013"], '"555-013" doesn\'t look like a phone number'),
            (["priya-natarajan", "--phone", "+1 415 555 0134 ext 22"],
             '"+1 415 555 0134 ext 22" doesn\'t look like a phone number'),
            (["priya-natarajan", "--handle", "@"], '"@" doesn\'t look like a handle'),
            (["priya-natarajan", "--address", " "], '" " doesn\'t look like an address'),
        ]
        for args, message in cases:
            with self.subTest(args):
                self.assertEqual(self.people("update", *args, ok=False, cwd=self.folder), f"people: {message}\n")
                self.assertEqual(self.files(), before)

    # Finding

    def test_find_lists_who_has_it_before_who_mentions_it(self):
        self.write("nathan-lane.md", "# Nathan Lane\n- Phone: +1 415 555 0134\n- Handle: nlane\n"
                                     "- Address: 9 Mill Road\n- Email: nathan@example.com\n")
        self.write("sam-lee.md", "# Sam Lee\n## Notes\n- Lane, @nlane, 9 Mill Rd, (415) 555-0134, nathan@example.com\n")
        for text, kind in (("Lane", "name"), ("(415) 555-0134", "phone"), ("@nlane", "handle"),
                           ("9 Mill Rd", "address"), ("NATHAN@example.com", "email")):
            with self.subTest(text):
                owner, mention = self.found(text)
                self.assertEqual(owner, f"- people/nathan-lane.md: matched {kind}")
                self.assertTrue(mention.startswith("- people/sam-lee.md: "), mention)

    def test_find_takes_a_name_whole(self):
        self.write_people("Maria del Carmen Ruiz", "Ana Maria del Carmen Ruiz", "Wei Li", "Zoe Li",
                          *(f"Natalie {a}{b}" for a in SURNAMES for b in "abcdef"))
        self.assertEqual(self.found("Wei Li"), ["- people/wei-li.md: matched name"])
        self.assertEqual(self.found("Li"), ["- people/wei-li.md: matched name", "- people/zoe-li.md: matched name"])
        self.assertEqual(self.found("Ana Maria del Carmen Ruiz"), ["- people/ana-maria-del-carmen-ruiz.md: matched name"])
        self.assertEqual(self.found("Li, Wei"), ["- people/wei-li.md: # Wei Li"])

    def test_find_searches_the_words_of_the_files(self):
        self.write("ana-ruiz.md", "# Ana Ruiz\n\n- Slack: aruiz\n\nMet in Lisbon.\n\n## Notes\n- Owns search, the wiki "
                                  "and the style guide, and once helped when someone else deployed on a Friday\n")
        self.write("sam-lee.md", "# Sam Lee\n\n- Email: sam@corp.example\n\n## Notes\n- Sam deploys, and reviews deploys\n")
        cases = [
            (["deploy"], ["sam-lee.md", "ana-ruiz.md"]),
            (["deploy*"], ["sam-lee.md", "ana-ruiz.md"]),
            (['"deploy'], ["sam-lee.md", "ana-ruiz.md"]),
            (["Lee", "Sam"], ["sam-lee.md"]),
            (["sam"], ["sam-lee.md"]),
            (["corp.example"], ["sam-lee.md"]),
            (["aruiz"], ["ana-ruiz.md"]),
            (["Lisbon"], ["ana-ruiz.md"]),
        ]
        for words, files in cases:
            with self.subTest(words):
                self.assertEqual([line[2:].split(": ")[0] for line in self.found(*words)], [f"people/{f}" for f in files])
        [line] = self.found("lisbon")
        self.assertRegex(line, r"^- people/ana-ruiz\.md: .*Met in Lisbon\. ## Notes .*…$")
        self.assertEqual(self.people("find", "depl*"), "nothing matches\n")
        self.assertEqual(self.people("find", "sam", "wiki"), "nothing matches all of these words\n")
        for text in ("", "_", '"'):
            self.assertEqual(self.people("find", text), "nothing matches\n")

    def test_find_stops_at_fifty(self):
        self.write_people(*(f"{first} {last}" for first in FIRST_NAMES[:6] for last in SURNAMES[:10]),
                          rest="\n## Notes\n- Owns billing\n")
        lines = self.found("billing")
        self.assertEqual((len(lines), lines[-1]), (51, "- and 10 more"))

    def test_without_the_folder(self):
        self.assertEqual(self.people("find", "Sam", "Lee"), "nothing matches\n")
        self.assertEqual(self.people("update", "sam-lee", "--note", "x", ok=False), "people: no such file: sam-lee\n")
        self.assertEqual(list(self.home.iterdir()), [])

    def test_without_text_search(self):
        (self.home / "python").mkdir()
        (self.home / "python" / "sitecustomize.py").write_text(NO_FTS5)
        self.env["PYTHONPATH"] = str(self.home / "python")
        self.people("add", "Priya Natarajan", "--note", "Owns billing")
        self.assertEqual(self.prompt("ask Priya"), ['- "Priya" matched name: people/priya-natarajan.md'])
        limit = "only whole names and contact details were searched (no such module: fts5)"
        self.assertEqual(self.found("Priya"), ["- people/priya-natarajan.md: matched name", limit])
        self.assertEqual(self.people("find", "billing"), f"nothing matches\n{limit}\n")

    # Matching

    def test_what_matches_in_a_message(self):
        self.write("priya-natarajan.md", PRIYA)
        self.write_people("José Núñez", "Anais Weber", "Sean O'Brien", "प्रिया शर्मा")
        self.write_people("Jan Abel", rest="- Address: 120 8 Avenue\n")
        self.start()
        cases = [
            ("write to PRIYA@Example.COM.", "PRIYA@Example.COM", "email", "priya-natarajan.md"),
            ("call (415) 555-0134 today", "(415) 555-0134", "phone", "priya-natarajan.md"),
            ("thanks @pnat.", "@pnat", "handle", "priya-natarajan.md"),
            ("see https://github.example/PNat/repo", "PNat", "handle", "priya-natarajan.md"),
            ("send it to 42 Harbour St please", "42 Harbour St", "address", "priya-natarajan.md"),
            ("on Dec 5 at 42 Harbour Street", "42 Harbour Street", "address", "priya-natarajan.md"),
            ("meet at 120 8 Ave", "120 8 Ave", "address", "jan-abel.md"),
            ("ask priya", "priya", "name", "priya-natarajan.md"),
            ("Priya Natarajan's review", "Priya Natarajan", "name", "priya-natarajan.md"),
            ("Priya K. Natarajan wrote it", "Priya Natarajan", "name", "priya-natarajan.md"),
            ("Priya Shah wrote it", "Priya Shah", "name", "priya-natarajan.md"),
            ("jose nunez wrote it", "jose nunez", "name", "josé-núñez.md"),
            ("Anaïs Weber wrote it", "Anais Weber", "name", "anais-weber.md"),
            ("Sean O’Brien wrote it", "Sean O'Brien", "name", "sean-o'brien.md"),
            # Without its vowel signs, which are marks like accents, but still as whole words.
            ("प्रिया शर्मा", "परय शरम", "name", "प्रिया-शर्मा.md"),
        ]
        for text, value, kind, file in cases:
            with self.subTest(text):
                self.assertEqual(self.prompt(text, session=text), [f'- "{value}" matched {kind}: people/{file}'])

    def test_names_that_are_ordinary_words(self):
        self.people("add", "Will Chen", "--handle", "will")
        self.people("add", "Can Demir", "--handle", "can")
        for text in ("will you take a look?", "Can you check?"):
            with self.subTest(text):
                self.assertEqual(self.prompt(text, session=text), [])
        for text in ("ask Will", "Will owns it", "- Will: fix login", "will chen", "@will", "Can Demir", "@can"):
            with self.subTest(text):
                self.assertEqual(len(self.prompt(text, session=text)), 1)

    def test_what_matches_in_a_tool_result(self):
        self.write_people("Priya Natarajan", "Mark Abel", "Will Chen", "Jan van der Berg")
        self.start()
        for text in ("priya", "Mark said", "Will retry", "Mon Jan 5"):
            with self.subTest(text):
                self.assertEqual(self.tool(text, session=text), [])
        cases = [
            ("Ask Priya", "Priya", "priya-natarajan.md"),
            ("by Mark Abel", "Mark Abel", "mark-abel.md"),
            ("by Jan van der Berg", "Jan van der Berg", "jan-van-der-berg.md"),
            ([{"type": "text", "text": "Ask Priya"}, {"type": "image", "source": {"data": "Berg"}}],
             "Priya", "priya-natarajan.md"),
            (json.dumps({"body": "Reviewed by\nPriya"}), "Priya", "priya-natarajan.md"),
        ]
        for response, value, file in cases:
            with self.subTest(response):
                self.assertEqual(self.tool(response, session=str(response)), [f'- "{value}" matched name: people/{file}'])

    def test_the_longest_name_wins(self):
        self.write_people("Priya Natarajan", "Priya Shah", "Sam Lee")
        self.write("sam-lee-2.md", "# Sam Lee\n")
        self.start()
        self.assertEqual(self.prompt("Priya Natarajan is away. Priya is back on Monday."),
                         ['- "Priya Natarajan" matched name: people/priya-natarajan.md'])
        self.assertEqual(self.prompt("ask Sam Lee"), ['- "Sam Lee" matched name: people/sam-lee-2.md, people/sam-lee.md'])

    def test_notes_and_labels_are_not_matched(self):
        self.write("sam-lee.md", "# Sam Lee\n\n# Kenji\n\n## Notes  \n- Email: kenji@example.com\n- Name: Kenji\n")
        self.assertEqual(self.prompt("Kenji uses kenji@example.com"), [])
        output = self.people("add", "Priya Shah (she/her)", "--email", "priya@example.com (Kenji)")
        self.assertEqual(output.split("\n")[0::2][:2], [f"Saved {self.folder}/priya-shah.md", "# Priya Shah (she/her)"])
        self.assertEqual(self.prompt("tell her Kenji is right"), [])
        self.assertEqual(self.prompt("priya shah"), ['- "priya shah" matched name: people/priya-shah.md'])
        self.assertIn('"Priya Shah" matched name: people/priya-shah.md', self.people("add", "Priya Shah", ok=False))

    def test_punctuation_around_a_handle(self):
        self.people("add", "Jon Doe", "--handle", "jdoe_")
        self.people("add", "Kim Lind", "--handle", "_kim-l")
        self.assertEqual(self.prompt("ask @jdoe_"), ['- "@jdoe" matched handle: people/jon-doe.md'])
        self.assertEqual(self.prompt("ask @_kim-l"), ['- "kim-l" matched handle: people/kim-lind.md'])

    def test_a_long_text_without_a_break(self):
        self.write("priya-natarajan.md", PRIYA)
        self.start()
        for unbroken in ("a", "1", "a@", "a'"):
            with self.subTest(unbroken):
                event = {"hook_event_name": "UserPromptSubmit", "session_id": unbroken,
                         "prompt": f"Priya {self.folder} " + unbroken * (200_000 // len(unbroken))}
                # Without sh, because a timeout would leave its child running.
                self.assertIn("priya-natarajan.md", self.people("recall", input=json.dumps(event), timeout=5))

    # Telling Claude

    def test_what_claude_receives(self):
        self.write("priya-natarajan.md", PRIYA)
        self.write_people("Sam Abel", "Sam Bauer", *(f"Mark {surname}" for surname in SURNAMES))
        self.start()
        text = "Mark asked Sam Abel and Priya, @pnat."
        self.assertEqual(json.loads(self.raw_hook("UserPromptSubmit", prompt=text)), {"hookSpecificOutput": {
            "hookEventName": "UserPromptSubmit",
            "additionalContext": f"Text here matched notes on people and orgs, in {self.store}/:\n"
                                 '- "Priya" matched name, "@pnat" matched handle: people/priya-natarajan.md\n'
                                 '- "Sam Abel" matched name: people/sam-abel.md\n'
                                 '- "Mark" matched name: 11 files, listed by `people find Mark`'}})
        call = {"tool_name": "Read", "tool_input": {"file_path": "/x"}, "tool_response": "Reviewed by Sam"}
        calls = [{"tool_name": "Read", "tool_input": {}}, call]  # the first has no response
        self.assertEqual(json.loads(self.raw_hook("PostToolBatch", tool_calls=calls)), {"hookSpecificOutput": {
            "hookEventName": "PostToolBatch",
            "additionalContext": f"Text here matched notes on people and orgs, in {self.store}/:\n"
                                 '- "Sam" matched name: people/sam-abel.md, people/sam-bauer.md'}})
        self.assertEqual(self.raw_hook("MessageDisplay", session="new", delta=text), "")
        self.assertEqual(self.raw_hook("SessionStart", session="new", source="startup"), "")

    def test_a_query_is_reported_once_per_session(self):
        self.write("priya-natarajan.md", PRIYA)
        self.start()
        priya = ['- "Priya" matched name: people/priya-natarajan.md']
        self.assertEqual(self.prompt("ask Priya"), priya)
        self.assertEqual(self.prompt("it is priya's"), [])
        self.assertEqual(self.prompt("Priya Natarajan"), ['- "Priya Natarajan" matched name: people/priya-natarajan.md'])
        self.assertEqual(self.prompt("priya@example.com"), ['- "priya@example.com" matched email: people/priya-natarajan.md'])
        self.assertEqual(self.prompt("ask Priya", session="other"), priya)
        self.assertEqual(self.tool("ask Priya", agent_id="a"), priya)
        self.assertEqual(self.tool("ask Priya", agent_id="b"), priya)
        self.start("resume")
        self.assertEqual(self.prompt("ask Priya"), [])
        self.start("compact")
        self.assertEqual(self.prompt("ask Priya"), priya)
        self.assertEqual(self.prompt("ask Priya", session="other"), [])

    def test_old_reports_are_forgotten(self):
        self.write("priya-natarajan.md", PRIYA)
        self.start()
        for days, expected in ((29, 0), (31, 1)):
            with self.subTest(days=days):
                self.prompt("ask Priya", session=str(days))
                self.database().execute("UPDATE hint SET day = date('now', ?)", (f"-{days} days",))
                self.start("resume", session=str(days))
                self.assertEqual(len(self.prompt("ask Priya", session=str(days))), expected)

    def test_more_people_than_a_line_lists(self):
        self.write_people(*(f"Mark {surname}" for surname in SURNAMES), rest="\n- Phone: +1 415 555 0134\n")
        self.start()
        for value in ("Mark", "(415) 555-0134"):
            with self.subTest(value):
                [line] = self.prompt(f"ask {value} about it")
                self.assertIn(f'- "{value}" matched ', line)
                self.assertIn(": 11 files, listed by `people find ", line)
                listed = self.run_command(["sh", "-c", line.split("`")[1]])
                self.assertEqual(listed.count(": matched "), 11)

    def test_more_matches_than_a_hint_lists(self):
        authors = [f"{first} {last}" for first, last in zip(FIRST_NAMES, SURNAMES)]
        self.write_people(*authors)
        self.start()
        *lines, rest = self.tool("".join(f"Author: {author}\n" for author in authors))
        self.assertEqual((len(lines), rest), (8, "- and 3 more matches"))
        listed = [line.split('"')[1] for line in lines]
        self.assertEqual(self.prompt(listed[0]), [])
        [unlisted, *_] = [author for author in authors if author not in listed]
        self.assertEqual(len(self.prompt(unlisted)), 1)

    def test_a_person_whose_file_claude_has_seen_is_left_out(self):
        self.people("add", "Priya Natarajan")
        added = self.people("add", "Ana Ruiz")
        self.write("sam-lee.md", "# Sam Lee\n\n## Notes\n- Reports to Priya Natarajan\n")
        self.write("sam-lee-2.md", "# Sam Lee\n")
        self.start()
        priya = (self.folder / "priya-natarajan.md").read_text()

        self.assertEqual(self.tool(priya, f"cat {self.folder}/priya-natarajan.md", session="path"), [])
        self.assertEqual(self.prompt("Priya Natarajan", session="path"), [])
        self.assertEqual(self.tool(priya, "cd ~/.orchestrator/memory-extended/people && cat \\\npriya-natarajan.md"), [])
        self.assertEqual(self.tool(added, "people add 'Ana Ruiz'"), [])
        self.assertEqual(self.prompt("Priya Natarajan and Ana Ruiz"), [])

        self.says("I'll ask Priya Natarajan.", session="waiting")
        self.assertEqual(self.tool("", f"cat {self.folder}/priya-natarajan.md", session="waiting"), [])
        self.assertEqual(self.prompt("Priya Natarajan", session="waiting"), [])

        self.assertEqual(self.tool((self.folder / "sam-lee.md").read_text(), f"cat {self.folder}/sam-lee.md",
                                   session="others"),
                         ['- "Priya Natarajan" matched name: people/priya-natarajan.md', '- "Sam Lee" matched name: people/sam-lee-2.md'])
        self.assertEqual(self.tool(priya, "cat /project/people/priya-natarajan.md", session="project"),
                         ['- "Priya Natarajan" matched name: people/priya-natarajan.md'])

    def test_claudes_text_is_reported_with_the_next_tool_result(self):
        self.write_people("Priya Natarajan", "Sam Lee")
        self.start()
        self.says("I'll ask Priya.")
        self.assertEqual(self.tool("done"), ['- "Priya" matched name: people/priya-natarajan.md'])
        self.assertEqual(self.tool("done"), [])
        self.says("I'll ask Priya.", session="full name")
        self.assertEqual(self.tool("by Priya Natarajan", session="full name"),
                         ['- "Priya Natarajan" matched name: people/priya-natarajan.md'])
        self.says("Then I'll ask Priya and Sam.")
        self.start("compact")
        self.assertEqual(self.prompt("go on"), ['- "Sam" matched name: people/sam-lee.md'])

    def test_a_match_saved_while_a_hook_waits_is_not_lost(self):
        self.write_people("Priya Natarajan", "Sam Lee")
        self.start()
        self.says("I'll ask Priya.")
        db = self.database()
        db.execute("BEGIN IMMEDIATE")
        [command] = hook_commands("PostToolBatch")
        hook = subprocess.Popen(["sh", "-c", command], env=self.env, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        hook.stdin.write(json.dumps({"hook_event_name": "PostToolBatch", "session_id": "s", "tool_calls": []}).encode())
        hook.stdin.close()
        time.sleep(1)  # by now it has read what waits, and wants the lock
        db.execute("INSERT INTO hint VALUES ('s', 'name', 'sam', 'Sam', 0, date('now'))")
        db.execute("COMMIT")
        with hook.stdout:
            first = hook.stdout.read().decode()
        self.assertEqual(hook.wait(), 0)
        self.assertIn("priya-natarajan.md", first)
        self.assertEqual((first + "".join(self.tool("done"))).count("sam-lee.md"), 1)

    # The hooks and the index

    def test_without_the_folder_the_hooks_do_nothing(self):
        stub = self.home / "stub"
        stub.mkdir()
        (stub / "python3").write_text(f"#!/bin/sh\ntouch '{self.home}/started'\n")
        (stub / "python3").chmod(0o755)
        self.env["PATH"] = f"{stub}{os.pathsep}{self.env['PATH']}"
        commands = [(event, command) for event in HOOKS for command in hook_commands(event)]
        self.assertEqual([event for event, _ in commands],
                         ["SessionStart", "UserPromptSubmit", "PostToolBatch", "MessageDisplay"])
        for event, command in commands:
            with self.subTest(event):
                self.assertEqual(self.run_command(["sh", "-c", command], input="{}"), "")
                self.assertFalse((self.home / "started").exists())

    def test_a_session_start_picks_up_hand_edits(self):
        self.write_people("Priya Natarajan", "Sam Lee")
        self.start()
        self.write("priya-natarajan.md", "# Priya Natarajan\n- Handle: pnat\n")
        (self.folder / "sam-lee.md").unlink()
        self.write_people("Ana Ruiz")
        self.write(".#ana-ruiz.md", "# Kenji Sato\n")
        (self.folder / "gone.md").symlink_to(self.folder / "nowhere.md")
        self.start()
        for text, count in (("@pnat", 1), ("Sam Lee", 0), ("Ana Ruiz", 1), ("Kenji Sato", 0)):
            with self.subTest(text):
                self.assertEqual(len(self.prompt(text)), count)

    def test_claudes_own_edits_count_at_once(self):
        self.write_people("Priya Natarajan")
        self.start()
        for i, command in enumerate((f"sed -i '' {self.folder}/priya-natarajan.md",
                                     "cd ~/.orchestrator/memory-extended/people && sed -i '' priya-natarajan.md")):
            with self.subTest(command):
                self.write("priya-natarajan.md", f"# Priya Natarajan\n- Handle: priya{i:02}\n" + "\n" * i)
                self.tool("", command)
                self.assertEqual(len(self.prompt(f"@priya{i:02}")), 1)
        self.write("priya-natarajan.md", "# Priya Natarajan\n- Handle: in-an-editor\n")
        self.assertEqual(self.prompt("@in-an-editor"), [])
        self.people("find", "anything")
        self.assertEqual(len(self.prompt("@in-an-editor")), 1)

    def test_the_index_is_built_again(self):
        self.write("priya-natarajan.md", PRIYA)
        self.start()

        self.index.unlink()
        self.assertEqual(len(self.prompt("Priya")), 1)

        db = self.database()
        db.execute("DROP TABLE key")
        db.execute("CREATE TABLE key (other TEXT)")
        db.execute("PRAGMA user_version = 99")
        self.assertEqual(len(self.prompt("Priya")), 1)

        self.index.write_text("not a database, and long enough to have a header " * 20)
        self.assertEqual(self.raw_hook("UserPromptSubmit", prompt="Priya", ok=False),
                         "people: the index was damaged and has been deleted; it's built again on the next use\n")
        self.assertEqual(len(self.prompt("Priya")), 1)

    def test_a_file_that_cannot_be_read_is_named(self):
        (self.folder / "sam-lee.md").mkdir(parents=True)
        for error in (self.people("find", "Sam", ok=False), self.raw_hook("SessionStart", source="startup", ok=False)):
            self.assertRegex(error, r"^people: .*/people/sam-lee\.md'\n$")

    # What the docs say

    def test_the_commands_in_the_starter_memory_work(self):
        [commands] = code_blocks(PLUGIN / "templates" / "notes-on-people.md")
        for command in commands.splitlines():
            output = self.run_command(["sh", "-c", command])
        self.assertIn("- people/priya-natarajan.md: Org: Storage team (lead)", output)
        for option in re.findall(r"--[a-z]+", (PLUGIN / "templates" / "notes-on-people.md").read_text()):
            self.assertIn(option, self.people("update", "--help"))

    def test_the_example_in_the_readme(self):
        blocks = code_blocks(PLUGIN / "README.md")
        [commands] = [block for block in blocks if block.startswith("people add ")]
        [text] = [block for block in blocks if block.startswith("# Priya Natarajan\n")]
        for command in commands.splitlines():
            self.run_command(["sh", "-c", command])
        self.assertEqual((self.folder / "priya-natarajan.md").read_text(), text)

    def test_home_with_a_space(self):
        home = self.home / "my home"
        home.mkdir()
        self.env["HOME"] = str(home)
        self.people("add", "Priya Natarajan")
        self.assertEqual(len(self.prompt("ask Priya")), 1)

    def test_other_endings_and_tabs(self):
        self.people("add", "Priya Natarajan")
        self.assertTrue(self.prompt("Priya'll know", session="1"))
        self.assertTrue(self.prompt("Priya'd know", session="2"))
        self.assertTrue(self.tool('{"row": "Name\\tPriya"}', session="3"))
        self.people("add", "Frank Dean")
        self.people("add", "Min Seo")
        self.assertEqual(self.prompt("to be frank, the dean said 5 min", session="4"), [])
        self.people("add", "Sa'd Haddad")
        self.assertEqual(self.prompt("in the sa region", session="5"), [])

    def test_other_tool_responses(self):
        self.people("add", "Priya Natarajan")
        for number, response in enumerate(({"a": 1}, ["x"], [{"type": "text", "text": None}])):
            call = {"tool_name": "X", "tool_input": {}}
            out = self.hook("PostToolBatch", session=str(number), tool_calls=[
                {**call, "tool_response": response}, {**call, "tool_response": "ask Priya"}])
            self.assertEqual(len(out), 1)

    def test_national_and_international_numbers(self):
        for number, (saved, other) in enumerate((("+33 6 12 34 56 78", "06 12 34 56 78"), ("+61 412 345 678", "0412 345 678"),
                                  ("+49 30 1234567", "030 1234567"), ("+1 415 555 0134", "(415) 555-0134"))):
            with self.subTest(saved):
                self.people("add", "Person " + "ABCD"[number] * 3, "--phone", saved)
                self.assertEqual(len(self.found(other)), 1)
                self.assertEqual(len(self.prompt("call " + other)), 1)

    def test_a_symlinked_file_stays_one(self):
        real = self.home / "hanna.md"
        real.write_text("# Hanna Huber\n")
        real.chmod(0o600)
        (self.store / "people").mkdir(parents=True)
        (self.store / "people/hanna-huber.md").symlink_to(real)
        self.people("update", "hanna-huber", "--note", "Prefers chat")
        self.assertIn("Prefers chat", real.read_text())
        self.assertEqual(real.stat().st_mode & 0o777, 0o600)

    def test_numbers_that_are_alike_are_all_kept(self):
        for name, first, second, saved in (
                ("Dan Zed", "212-555-0100 (NY)", "312-555-0100 (Chicago)", ["212-555-0100 (NY)", "312-555-0100 (Chicago)"]),
                ("Bo Lund", "138 1234 5678", "158 1234 5678", ["138 1234 5678", "158 1234 5678"]),
                ("Al Kim", "+1 415 555 0134", "555-0134", ["+1 415 555 0134", "555-0134"]),
                # One number, of which the country code is kept.
                ("Ida Roux", "+33 6 12 34 56 78", "06 12 34 56 78 (mobile)", ["+33 6 12 34 56 78 (mobile)"]),
                ("Max Roux", "06 12 34 56 79 (home)", "+33 6 12 34 56 79", ["+33 6 12 34 56 79 (home)"]),
                ("Pia Roux", "06 12 34 56 70 (home)", "+33 6 12 34 56 70 (old)", ["+33 6 12 34 56 70 (home, old)"])):
            with self.subTest(name):
                self.people("add", name, "--phone", first)
                out = self.people("update", name.lower().replace(" ", "-"), "--phone", second)
                self.assertEqual([line[9:] for line in out.split("\n") if line.startswith("- Phone: ")], saved)

    def test_a_label_goes_to_the_number_as_it_was_given(self):
        self.write("ana-cruz.md", "# Ana Cruz\n\n- Phone: 415-555-0134\n- Phone: +1 415 555 0134\n")
        self.assertIn("- Phone: 415-555-0134\n- Phone: +1 415 555 0134 (former)\n",
                      self.people("update", "ana-cruz", "--phone", "+1 415 555 0134 (former)"))

    def test_an_email_with_an_apostrophe(self):
        self.people("add", "Sean O'Brien", "--email", "sean.o'brien@example.com")
        self.assertEqual(len(self.prompt("write to sean.o'brien@example.com")), 1)
        self.people("add", "Ana Cruz", "--email", "ana@example.com")
        self.assertEqual(len(self.prompt("write to 'ana@example.com'")), 1)

    def test_notes_in_lower_case(self):
        self.write("sam-lee.md", "# Sam Lee\n\n## notes\n- Runs billing\n")
        self.assertNotIn("## Notes", self.people("update", "sam-lee", "--note", "Likes tea"))


if __name__ == "__main__":
    unittest.main()
