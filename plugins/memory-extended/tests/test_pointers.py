import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
COMMAND = PLUGIN / "bin" / "session-pointers"
SESSION = "11111111-aaaa"
START = datetime.now(timezone.utc) - timedelta(hours=1)


def at(minutes):
    """A transcript timestamp, in Claude Code's format."""
    return (START + timedelta(minutes=minutes)).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def said(role, content, minutes=0, **fields):
    return {"type": role, "timestamp": at(minutes), "message": {"role": role, "content": content}, **fields}


def queued(prompt, minutes=0, **fields):
    return {"type": "attachment", "timestamp": at(minutes),
            "attachment": {"type": "queued_command", "prompt": prompt, **fields}}


class PointersTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()  # macOS temp directories are symlinks
        self.pointers = self.home / ".orchestrator" / "memory-extended" / "session-pointers"
        self.env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CONFIG_DIR"}
        self.env.update(HOME=str(self.home), CLAUDE_CODE_SESSION_ID=SESSION, PYTHONDONTWRITEBYTECODE="1")
        self.repo = self.make_repo("repo")

    def git(self, cwd, *args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
                       cwd=cwd, env=self.env, check=True, capture_output=True)

    def make_repo(self, name):
        repo = self.home / name
        repo.mkdir()
        self.git(repo, "init")
        self.git(repo, "commit", "--allow-empty", "-m", "first")
        return repo

    def run_command(self, *args, cwd=None, ok=True):
        result = subprocess.run([sys.executable, str(COMMAND), *args], cwd=cwd or self.repo, env=self.env,
                                capture_output=True, text=True)
        self.assertEqual(result.returncode == 0, ok, result.stdout + result.stderr)
        return result

    def add(self, note, *options, cwd=None):
        """Leaves a pointer and returns its ID."""
        return self.run_command("add", note, *options, cwd=cwd).stdout.split()[2]

    def listed(self, cwd=None):
        """The list without its header."""
        return [line for line in self.run_command("list", cwd=cwd).stdout.splitlines() if line.startswith("- ")]

    def write_transcript(self, entries=(), session=SESSION, claude=None):
        path = (claude or self.home / ".claude") / "projects" / "-some-directory" / f"{session}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(entry) + "\n" for entry in entries))
        return path

    def write_pointers(self, *pointers, session=SESSION):
        """Stores pointers given as (id, time, note)."""
        self.pointers.mkdir(parents=True, exist_ok=True)
        path = self.pointers / f"{session}.jsonl"
        path.write_text("".join(
            json.dumps({"id": id, "time": time.isoformat(), "project": str(self.repo), "note": note}) + "\n"
            for id, time, note in pointers))
        return path

    def test_a_pointer_reaches_the_next_session(self):
        self.write_transcript()
        added = self.run_command("add", "Moved auth;\n  the  CLI", "is next").stdout
        pointer = added.split()[2]
        self.assertEqual(added, f"Left pointer {pointer} for {self.repo}: Moved auth; the CLI is next\n")
        hooks = json.loads((PLUGIN / "hooks" / "hooks.json").read_text())
        [hook] = hooks["hooks"]["SessionStart"][0]["hooks"]
        shown = subprocess.run(hook["command"], shell=True, cwd=self.repo, capture_output=True, text=True,
                               env={**self.env, "CLAUDE_PLUGIN_ROOT": str(PLUGIN)}).stdout
        header, blank, line = shown.splitlines()
        self.assertIn("`session-pointers read <id>`", header)
        self.assertEqual((blank, line), ("", f"- {datetime.now():%Y-%m-%d} {pointer}: Moved auth; the CLI is next"))

    def test_a_repo_is_one_project(self):
        self.write_transcript()
        subdirectory, worktree = self.repo / "a" / "b", self.home / "worktree"
        subdirectory.mkdir(parents=True)
        self.git(self.repo, "worktree", "add", str(worktree))
        other = self.make_repo("other")
        pointer = self.add("from below", cwd=subdirectory)
        self.assertEqual(len(self.listed(cwd=worktree)), 1)
        self.assertEqual(self.run_command("list", cwd=other).stdout, "")
        self.assertIn(f"no recent pointer {pointer} in this project",
                      self.run_command("read", pointer, cwd=other, ok=False).stderr)

    def test_outside_a_repo_the_directory_is_the_project(self):
        self.write_transcript()
        here, sibling, no_git = self.home / "here", self.home / "sibling", self.home / "empty"
        for directory in (here, sibling, no_git):
            directory.mkdir()
        for path in (self.env["PATH"], str(no_git)):
            with self.subTest(PATH=path):
                self.env["PATH"] = path
                before = len(self.listed(cwd=here))
                self.assertIn(f" for {here}: note", self.run_command("add", "note", cwd=here).stdout)
                self.assertEqual(len(self.listed(cwd=here)), before + 1)
                self.assertEqual(self.listed(cwd=sibling), [])

    def test_old_pointers_and_missing_transcripts_are_left_out(self):
        now = datetime.now(timezone.utc)
        self.write_transcript()
        self.write_pointers(("aaaaaa", now - timedelta(days=31), "old"), ("bbbbbb", now - timedelta(days=29), "kept"))
        self.write_pointers(("cccccc", now, "no transcript"), session="22222222-bbbb")
        self.assertEqual([line.split(": ")[1] for line in self.listed()], ["kept"])

    def test_the_list_is_newest_first_and_fits_in_a_hook(self):
        now = datetime.now(timezone.utc)
        self.write_transcript()
        # Before version 0.12.0 a pointer could have 300 characters.
        self.write_pointers(*((f"{i:06}", now - timedelta(minutes=35 - i), "x" * 300) for i in range(35)))
        self.assertEqual([line.split()[2] for line in self.listed()], [f"{i:06}:" for i in range(34, 4, -1)])
        self.assertLess(len(self.run_command("list").stdout), 10_000)

    def test_nothing_to_show_prints_nothing(self):
        def files():
            return sorted(p for p in self.home.rglob("*") if ".git" not in p.parts)

        before = files()
        self.assertEqual(self.run_command("list").stdout, "")
        self.assertEqual(files(), before)

    def test_add_refuses_what_it_cannot_point_to(self):
        self.write_transcript()
        no_transcript = "this session has no transcript to point to"
        length = "the line has to be 1 to 140 characters, this one has "
        cases = [
            ("no session ID", None, "note", no_transcript),
            ("no transcript", "22222222-bbbb", "note", no_transcript),
            ("blank note", SESSION, " \n ", length + "0"),
            ("long note", SESSION, "x" * 141, length + "141"),
        ]
        for name, session, note, message in cases:
            with self.subTest(name):
                self.env.pop("CLAUDE_CODE_SESSION_ID", None)
                if session:
                    self.env["CLAUDE_CODE_SESSION_ID"] = session
                self.assertEqual(self.run_command("add", note, ok=False).stderr, f"session-pointers: {message}\n")
                self.assertFalse(self.pointers.exists())
        self.add("x" * 140)
        self.assertEqual(len(self.listed()), 1)

    def test_read_covers_the_turns_since_the_previous_pointer(self):
        self.write_transcript([entry for i, turn in enumerate("ABCD") for entry in (
            said("user", f"question {turn}", 10 * i),
            said("assistant", f"answer {turn}", 10 * i + 1),
            said("assistant", f"closing {turn}", 10 * i + 5),
        )])
        self.write_pointers(*((id, START + timedelta(minutes=minutes), "note")
                              for id, minutes in (("aaaaaa", 2), ("cccccc", 22), ("dddddd", 23))))
        for id, expected in (("aaaaaa", "A"), ("cccccc", "BC"), ("dddddd", "BC")):
            with self.subTest(id):
                conversation = self.run_command("read", id).stdout.split("\n\n", 1)[1]
                self.assertEqual(conversation.rstrip("\n").split("\n\n"), [
                    text for turn in expected
                    for text in (f"User: question {turn}", f"Claude: answer {turn}", f"Claude: closing {turn}")])

    def write_turns(self, *turns):
        """A transcript of turns given as (minutes after START, what the user says), each with an answer."""
        self.write_transcript([entry for minutes, text in turns for entry in (
            said("user", text, minutes), said("assistant", f"answer to {text}", minutes + 0.01))])

    def local(self, minutes, form="%Y-%m-%d %H:%M:%S"):
        return f"{(START + timedelta(minutes=minutes)).astimezone():{form}}"

    def test_a_pointer_to_an_earlier_turn(self):
        self.write_turns((0, "design"), (10, "build"), (20, "docs"), (30, "pointers please"))
        docs = self.add("Docs", "--to", self.local(20))
        added = self.run_command("add", "--to", self.local(0), "Design").stdout.splitlines()
        design = added[0].split()[2]
        self.assertEqual(added[1:], [f"It ends with this turn: {self.local(0)}  User: design"])
        now = self.add("All of it")
        for id, expected in ((design, ["design"]), (docs, ["build", "docs"]), (now, ["pointers please"])):
            with self.subTest(expected):
                conversation = self.run_command("read", id).stdout.split("\n\n", 1)[1]
                self.assertEqual(re.findall("^User: (.*)$", conversation, re.M), expected)
        self.assertEqual([line.split()[2] for line in self.listed()], [f"{now}:", f"{docs}:", f"{design}:"])

    def test_a_pointer_to_an_exact_part(self):
        self.write_turns((0, "design"), (10, "build"), (20, "docs"), (30, "release"), (40, "pointers please"))
        self.add("Everything so far", "--to", self.local(30))
        added = self.run_command("add", "--from", self.local(10), "--to", self.local(20), "Build").stdout.splitlines()
        self.assertEqual(added[1:], [f"It begins with this turn: {self.local(10)}  User: build",
                                     f"It ends with this turn: {self.local(20)}  User: docs"])
        one = self.add("Docs alone", "--from", self.local(20), "--to", self.local(20))
        since = self.run_command("add", "--from", self.local(30.5), "Release").stdout.splitlines()
        self.assertEqual(since[1:], [f"It begins with this turn: {self.local(30)}  User: release"])
        for id, expected in ((added[0].split()[2], ["build", "docs"]), (one, ["docs"]),
                             (since[0].split()[2], ["release", "pointers please"])):
            with self.subTest(expected):
                conversation = self.run_command("read", id).stdout.split("\n\n", 1)[1]
                self.assertEqual(re.findall("^User: (.*)$", conversation, re.M), expected)
        self.assertIn(f"    pointer {one}, from {self.local(20)}: Docs alone\n", self.run_command("turns").stdout)

    def test_an_exact_part_does_not_cut_what_others_cover(self):
        def covered(id):
            return "".join(re.findall("^User: (.*)$", self.run_command("read", id).stdout, re.M))

        def exact(first, last):
            return self.add("Part", "--from", self.local(10 * first), "--to", self.local(10 * last))

        self.write_turns(*((10 * i, letter) for i, letter in enumerate("abcdef")))
        first = self.add("First", "--to", self.local(30))
        self.assertEqual(covered(exact(1, 1)), "b")
        self.assertEqual(covered(first), "abcd")
        exact(5, 5)
        self.assertEqual(covered(self.add("Rest")), "ef")
        (self.pointers / f"{SESSION}.jsonl").unlink()
        for part in ((2, 3), (0, 1), (1, 1)):  # as when work from earlier gets its pointers, in any order
            exact(*part)
        rest = self.add("Rest")
        self.assertEqual(covered(rest), "ef")
        exact(4, 4)
        self.assertEqual(covered(rest), "ef")
        for part in ((2, 3), (0, 5)):  # one with turns before it that have no pointer, and one up to the same end
            (self.pointers / f"{SESSION}.jsonl").unlink()
            exact(*part)
            self.assertEqual(covered(self.add("All")), "abcdef")

    def test_read_begins_with_what_came_before_the_first_message(self):
        self.write_transcript([said("assistant", "welcome"), said("user", "design", 1)])
        shown = self.run_command("read", self.add("note")).stdout
        self.assertTrue(shown.endswith("\n\nClaude: welcome\n\nUser: design\n"), shown)

    def test_from_takes_the_first_turn_of_its_minute(self):
        minute = START.replace(second=0, microsecond=0)
        self.write_transcript([{**said("user", text), "timestamp": (minute + timedelta(seconds=s)).isoformat()}
                               for s, text in ((0, "first"), (100.9, "second"), (110, "third"), (400, "fourth"))])
        for given, expected in (
            ((60, "%H:%M"), "second"), ((100, "%H:%M:%S"), "second"), ((101, "%H:%M:%S"), "second"),
            ((110, "%H:%M:%S"), "third"), ((300, "%H:%M"), "third"),
        ):
            seconds, form = given
            time = f"{(minute + timedelta(seconds=seconds)).astimezone():%Y-%m-%d {form}}"
            with self.subTest(time, expected=expected):
                added = self.run_command("add", "note", "--from", time).stdout
                self.assertTrue(added.endswith(f"  User: {expected}\n"), added)

    def test_to_takes_the_turn_that_was_going_on(self):
        minute = START.replace(second=0, microsecond=0)
        self.write_transcript([{**said("user", text), "timestamp": (minute + timedelta(seconds=s)).isoformat()}
                               for s, text in ((0, "first"), (100.9, "second"), (110, "third"), (400, "fourth"))])
        for given, expected in (
            ((0, "%H:%M"), "first"), ((99, "%H:%M:%S"), "first"), ((100, "%H:%M:%S"), "second"),
            ((60, "%H:%M"), "third"), ((300, "%H:%M"), "third"), ((399, "%H:%M:%S"), "third"),
        ):
            seconds, form = given
            time = f"{(minute + timedelta(seconds=seconds)).astimezone():%Y-%m-%d {form}}"
            with self.subTest(time, expected=expected):
                self.assertTrue(self.run_command("add", "note", "--to", time).stdout.endswith(f"  User: {expected}\n"))

    def test_a_time_when_the_clocks_go_back(self):
        # A time zone made up so that summer time, an hour ahead, ended at noon UTC two days ago.
        change = (datetime.now(timezone.utc) - timedelta(days=2)).replace(hour=12, minute=0, second=0, microsecond=0)
        day = change.timetuple().tm_yday - 1
        self.env["TZ"] = f"AAA0BBB-1,{(day - 30) % 365}/0,{day}/13"
        turns = ((-90, "before"), (-30, "summer time"), (30, "winter time"), (90, "after"))
        self.write_transcript([{**said("user", text), "timestamp": (change + timedelta(minutes=m)).isoformat()}
                               for m, text in turns])
        printed = [line.split("  User: ") for line in self.run_command("turns").stdout.splitlines()]
        self.assertEqual([time[11:] for time, _ in printed], ["11:30:00", "12:30:00", "12:30:00", "13:30:00"])
        added = self.run_command("add", "note", "--to", f"{printed[0][0][:10]} 12:20:00").stdout
        self.assertTrue(added.endswith("  User: summer time\n"), added)  # no turn began then, so the later of the two
        self.write_transcript([{**said("user", text), "timestamp": (change + timedelta(minutes=m)).isoformat()}
                               for m, text in turns if text != "summer time"])
        for time, text in printed:
            if text != "summer time":
                with self.subTest(text):
                    self.assertEqual(self.run_command("add", "note", "--from", time, "--to", time).stdout.count(
                        f"  User: {text}\n"), 2)

    def test_the_current_minute_is_not_in_the_future(self):
        self.write_turns((0, "only"))
        pointer = self.add("note", "--to", f"{datetime.now():%Y-%m-%d %H:%M}")
        [stored] = [json.loads(line) for line in (self.pointers / f"{SESSION}.jsonl").read_text().split("\n") if line]
        self.assertEqual(stored["id"], pointer)
        self.assertLessEqual(datetime.fromisoformat(stored["time"]), datetime.now().astimezone())

    def test_add_refuses_a_time_it_cannot_point_to(self):
        self.write_turns((-60 * 24 * 40, "long ago"), (0, "today"))
        day = 60 * 24
        for time, message in (
            ("yesterday", "--to takes a time such as"),
            ("2026-03-14", "--to takes a time such as"),
            (self.local(3 * day), "is still to come"),
            (self.local(-31 * day), "is too long ago, since a pointer is listed for 30 days"),
        ):
            with self.subTest(time):
                self.assertIn(message, self.run_command("add", "note", "--to", time, ok=False).stderr)
        self.write_turns((0, "today"), (10, "later"))
        for options, message in (
            (("--from", "yesterday"), "--from takes a time such as"),
            (("--from", self.local(3 * day)), "is still to come"),
            (("--from", self.local(10), "--to", self.local(0)), "comes after --to"),
            (("--from", self.local(-5)), "this session began after"),
            (("--to", self.local(-5)), "this session began after"),
        ):
            with self.subTest(options):
                self.assertIn(message, self.run_command("add", "note", *options, ok=False).stderr)
        self.write_transcript([{"kind": "message", "body": "hello"}])
        self.assertIn("transcript format may have changed",
                      self.run_command("add", "note", "--to", self.local(0), ok=False).stderr)
        self.assertFalse(self.pointers.exists())

    def test_turns_shows_where_the_pointers_are(self):
        self.write_turns((0, "design\nthis"), (10, "x" * 200), (20, "docs"))
        first, last = self.add("Designed", "--to", self.local(0)), self.add("y" * 130)
        self.assertEqual(self.run_command("turns").stdout.splitlines(), [
            f"{self.local(0)}  User: design this",
            f"    pointer {first}: Designed",
            f"{self.local(10)}  User: {'x' * 113}…",
            f"{self.local(20)}  User: docs",
            f"    pointer {last}: {'y' * 119}…",
        ])
        self.env["CLAUDE_CODE_SESSION_ID"] = "22222222-bbbb"
        self.assertIn("this session has no transcript", self.run_command("turns", ok=False).stderr)

    def test_read_prints_the_conversation_alone(self):
        human, notification = {"kind": "human"}, {"kind": "task-notification"}
        path = self.write_transcript([
            {"type": "system", "timestamp": at(0), "content": "SYSTEM"},
            said("user", "META", isMeta=True),
            said("user", "please\nfix it", origin=human),
            said("assistant", [{"type": "thinking", "thinking": "THINKING"}, {"type": "text", "text": "On it."},
                               {"type": "text", "text": "Looking now."}]),
            said("assistant", [{"type": "tool_use", "name": "Bash", "input": {"command": "TOOL CALL"}}]),
            said("user", [{"type": "tool_result", "content": [{"type": "text", "text": "TOOL RESULT"}]}]),
            queued("also the docs", origin=human),
            queued("QUEUED WITHOUT ORIGIN"),
            queued("QUEUED NOTIFICATION", origin=notification),
            {"type": "attachment", "timestamp": at(0),
             "attachment": {"type": "other", "prompt": "OTHER ATTACHMENT", "origin": human}},
            said("user", "NOTIFICATION", origin=notification),
            said("user", "SUMMARY", isCompactSummary=True),
            said("user", [{"type": "text", "text": "and the tests"}, {"type": "image", "source": {}}]),
            said("assistant", [{"type": "text", "text": "Done."}]),
        ])
        with path.open("a") as f:
            f.write('{"type": "assistant", "message": {"content": "CUT O')
        pointer = self.add("the note")
        first, second, rest = self.run_command("read", pointer).stdout.split("\n", 2)
        self.assertRegex(first, r"^\d{4}-\d\d-\d\d \d\d:\d\d, left in the last turn below: the note$")
        self.assertEqual(second, f"Full transcript, tool calls included: {path}")
        self.assertEqual(rest, "\nUser: please\nfix it\n\nClaude: On it.\n\nLooking now.\n\nUser: also the docs\n\n"
                               "User: and the tests\n\nClaude: Done.\n")

    def test_read_can_be_piped_into_head(self):
        self.write_transcript([said("user", "x" * 1_000_000)])
        command = f'"{sys.executable}" "{COMMAND}" read {self.add("note")} | head -n 1'
        shown = subprocess.run(command, shell=True, cwd=self.repo, env=self.env, capture_output=True, text=True)
        self.assertEqual((len(shown.stdout.splitlines()), shown.stderr), (1, ""))

    def test_read_says_when_it_cannot_follow_a_transcript(self):
        cases = {
            "unknown entries": [{"kind": "message", "from": "user", "body": "hello"}],
            "changed message": [{"type": "user", "timestamp": at(0), "message": "hello"}],
        }
        for name, entries in cases.items():
            with self.subTest(name):
                path = self.write_transcript(entries)
                self.assertEqual(self.run_command("read", self.add("note"), ok=False).stderr,
                                 f"session-pointers: can't find the conversation in {path}; "
                                 "Claude Code's transcript format may have changed\n")

    def test_a_damaged_line_does_not_hide_the_others(self):
        self.write_transcript()
        path = self.write_pointers(("aaaaaa", datetime.now(timezone.utc), "stored"))
        path.write_text("garbage\n" + path.read_text().rstrip("\n"))
        self.add("added")
        self.assertEqual([line.split(": ")[1] for line in self.listed()], ["added", "stored"])

    def test_add_deletes_expired_files(self):
        self.write_transcript()
        now = datetime.now(timezone.utc)
        for days, session in ((31, "expired"), (29, "kept")):
            path = self.write_pointers(session=session)
            modified = (now - timedelta(days=days)).timestamp()
            os.utime(path, (modified, modified))
        self.add("note")
        self.assertEqual({p.stem for p in self.pointers.iterdir()}, {"kept", SESSION})

    def test_a_moved_config_directory_is_used(self):
        moved = self.home / "moved"
        self.write_transcript(claude=moved)
        self.env["CLAUDE_CONFIG_DIR"] = str(moved)
        self.add("note")
        self.assertEqual(len(self.listed()), 1)

    def used(self, tokens, minutes=0, **fields):
        """An answer whose request had this many tokens."""
        entry = said("assistant", [{"type": "text", "text": "Done."}], minutes, **fields)
        entry["message"]["usage"] = {"input_tokens": 2, "cache_creation_input_tokens": 1000,
                                     "cache_read_input_tokens": tokens - 1002, "output_tokens": 9000}
        return entry

    def remind(self, name="UserPromptSubmit", **fields):
        """What the hook that runs on an event tells Claude, or None."""
        event = {"session_id": SESSION, "transcript_path": str(self.transcript), "hook_event_name": name, **fields}
        hooks = json.loads((PLUGIN / "hooks" / "hooks.json").read_text())["hooks"]
        [command] = [hook["command"] for group in hooks[name] for hook in group["hooks"]
                     if "session-pointers" in hook["command"]]
        result = subprocess.run(command, shell=True, cwd=self.repo, input=json.dumps(event), capture_output=True,
                                text=True, env={**self.env, "CLAUDE_PLUGIN_ROOT": str(PLUGIN)})
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        if not result.stdout:
            return None
        output = json.loads(result.stdout)["hookSpecificOutput"]
        self.assertEqual(output.pop("hookEventName"), name)
        return output.pop("additionalContext")

    def uses(self, *entries):
        """A transcript whose first request had 30,000 tokens, for what a session starts with."""
        self.transcript = self.write_transcript([said("user", "design"), self.used(30_000), *entries])

    def want_pointers(self):
        self.pointers.parent.mkdir(parents=True, exist_ok=True)
        (self.pointers.parent / "prefer-session-pointer.md").write_text("Set them.")

    def test_a_reminder_with_the_users_message_or_later_at_work(self):
        self.want_pointers()
        for name, new, command in (("UserPromptSubmit", 60_000, "add --to "), ("PostToolBatch", 80_000, 'add "<')):
            with self.subTest(name):
                self.uses(self.used(30_000 + new - 1))
                self.assertIsNone(self.remind(name))
                self.assertFalse((self.pointers / f"{SESSION}.jsonl").exists())
                self.uses(self.used(30_000 + new))
                told = self.remind(name)
                self.assertIn(f"About {new:,} tokens", told)
                self.assertIn(f"`session-pointers {command}", told)
                self.assertIsNone(self.remind(name))  # once
                self.assertEqual(self.listed(), [])
                self.uses(self.used(30_000 + 2 * new - 1))
                self.assertIsNone(self.remind(name))
                self.uses(self.used(30_000 + 2 * new))
                self.assertIsNotNone(self.remind(name))
                (self.pointers / f"{SESSION}.jsonl").unlink()

    def test_what_the_reminder_says_to_run_leaves_the_new_message_out(self):
        self.want_pointers()
        self.uses(self.used(90_000))
        time = re.search(r'`session-pointers add --to "([^"]+)" "<subject>"`', self.remind())[1]
        with self.transcript.open("a") as f:
            f.write(json.dumps({**said("user", "next"), "timestamp": datetime.now(timezone.utc).isoformat()}) + "\n")
        pointer = self.add("Design", "--to", time)
        self.assertEqual(re.findall("^User: (.*)$", self.run_command("read", pointer).stdout, re.M), ["design"])

    def test_a_pointer_starts_the_count_again(self):
        self.want_pointers()
        self.uses(self.used(70_000))
        self.add("Design")
        self.uses(self.used(129_999))
        self.assertIsNone(self.remind())
        self.uses(self.used(130_000))
        self.assertIsNotNone(self.remind())

    def test_the_count_goes_by_what_the_pointers_cover(self):
        self.want_pointers()
        turns = [said("user", "build", 10), self.used(60_000, 11), said("user", "docs", 20), self.used(90_000, 21),
                 said("user", "release", 30)]

        def counted(*pointers, after=()):
            """The most tokens at which no reminder comes, given the pointers' first and last turn, in minutes."""
            self.uses(*turns, *after, self.used(100_000, 31))
            (self.pointers / f"{SESSION}.jsonl").unlink(missing_ok=True)
            for first, last in pointers:
                self.add("note", *(["--from", self.local(first)] if first is not None else []),
                         *(["--to", self.local(last)] if last is not None else []))
            stored = (self.pointers / f"{SESSION}.jsonl").read_text().split("\n")
            return [json.loads(line).get("tokens") for line in stored if line]

        self.assertEqual(counted((None, 10)), [60_000])
        self.assertEqual(counted((None, 20), (None, 0)), [90_000, 90_000])  # the later one covers both
        self.assertEqual(counted((0, 0), (10, 10)), [30_000, 60_000])
        self.assertEqual(counted((0, 0), (20, 20)), [30_000, 30_000])  # nothing points to what lies between
        self.assertEqual(counted((0, 0), (20, 20), (30, None)), [30_000, 30_000, 30_000])
        self.assertEqual(counted((0, 0), (20, None), (10, 10)), [30_000, 30_000, 100_000])
        self.assertEqual(counted((30, None)), [None])
        self.assertIsNotNone(self.remind())  # an exchange alone doesn't stand for all that came before it
        compacted = {"type": "system", "subtype": "compact_boundary", "timestamp": at(30.5)}
        self.assertEqual(counted((None, 20), after=[compacted, said("user", "more", 30.6)]), [None])

    def test_exact_pointers_count_after_what_was_settled(self):
        self.want_pointers()
        path = self.pointers / f"{SESSION}.jsonl"
        compacted = {"type": "system", "subtype": "compact_boundary", "timestamp": at(8)}
        for name, before, after, left in (("reminded", 90_000, [], 90_000),
                                          ("compacted", 390_000, [compacted], 80_000)):
            with self.subTest(name):
                talk = [said("user", "chat", 5), self.used(before, 6)]
                self.uses(*talk)
                self.assertIsNotNone(self.remind())  # and nothing in there is worth a pointer
                talk += [*after, self.used(left, 9)]
                self.uses(*talk)
                self.assertIsNone(self.remind())
                # That was in the turn that began at minute 5. The next work gets a pointer to its exact part.
                marks = [json.loads(line) for line in path.read_text().split("\n") if line]
                self.assertEqual(marks[-1]["mark"], name)
                then = at(9).replace("Z", "+00:00")
                path.write_text("".join(json.dumps({**mark, "time": then}) + "\n" for mark in marks))
                work = [said("user", "build", 10), self.used(left + 50_000, 11)]
                self.uses(*talk, *work)
                self.add("Build", "--from", self.local(10), "--to", self.local(10))
                for tokens, reminded in ((left + 109_999, False), (left + 110_000, True)):
                    self.uses(*talk, *work, said("user", "docs", 20), self.used(tokens, 21))
                    self.assertEqual(self.remind() is not None, reminded, tokens)
                path.unlink()

    def test_text_before_the_first_message_has_no_pointer_either(self):
        self.want_pointers()
        self.transcript = self.write_transcript([said("assistant", "welcome"), said("user", "design", 1),
                                                 self.used(30_000, 2), said("user", "build", 3), self.used(100_000, 4)])
        self.add("Build", "--from", self.local(3))
        self.assertIsNotNone(self.remind())

    def test_an_earlier_pointer_does_not_turn_the_count_back(self):
        self.want_pointers()
        self.uses(said("user", "build", 10), self.used(90_000, 11))
        self.assertIsNotNone(self.remind())
        self.add("Design", "--to", self.local(0))
        self.assertIsNone(self.remind())

    def test_the_count_after_compaction(self):
        self.want_pointers()
        compacted = {"type": "system", "subtype": "compact_boundary", "timestamp": at(2)}
        self.uses(self.used(300_000))
        self.assertIsNotNone(self.remind())
        self.uses(self.used(390_000), compacted, said("user", "SUMMARY", isCompactSummary=True))
        self.assertIsNone(self.remind())
        for tokens, reminded in ((100_000, False), (159_999, False), (160_000, True)):
            self.uses(self.used(390_000), compacted, self.used(tokens, 3))
            self.assertEqual(self.remind() is not None, reminded, tokens)

    def test_the_count_is_that_of_the_last_request(self):
        self.want_pointers()
        long = said("user", [{"type": "tool_result", "content": 'x "usage" ' * 200_000}])
        empty = said("assistant", "No response.")
        empty["message"]["usage"] = {"input_tokens": 0}
        self.uses(self.used(500_000), self.used(123_456), long, self.used(300_000, isSidechain=True), empty)
        self.assertIn("About 90,000 tokens", self.remind())

    def test_when_no_reminder_comes(self):
        self.uses(self.used(200_000))
        self.assertIsNone(self.remind())  # the user has no guidance on pointers in the store
        self.want_pointers()
        self.assertIsNone(self.remind(agent_id="a1"))
        for entries in ([], [said("user", "design")], [{"type": "assistant", "message": {"usage": [3]}}],
                        [{"type": "assistant", "message": "usage"}, ["usage"]]):
            with self.subTest(entries):
                self.transcript = self.write_transcript(entries)
                self.assertIsNone(self.remind())
        self.transcript.unlink()
        self.assertIsNone(self.remind())
        self.assertFalse(self.pointers.exists())

    def test_the_guidance_names_real_commands(self):
        for name in ("MEMORY.md", "prefer-session-pointer.md"):
            with self.subTest(name):
                named = re.findall(r"session-pointers ([a-z]+)", (PLUGIN / "templates" / name).read_text())
                self.assertTrue(named)
                for subcommand in named:
                    self.run_command(subcommand, "--help")


if __name__ == "__main__":
    unittest.main()
