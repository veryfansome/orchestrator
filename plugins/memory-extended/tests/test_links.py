import json
import os
import re
import shutil
import sys
import unittest

from test_people import PLUGIN, StoreTest, code_blocks

DANA = "# Dana Whitlock\n\n## Notes\n- Rehearsals are in Studio 4\n"
MOVED = DANA.replace("Studio 4", "Studio 7")
LINK = "- Note: The studio is in people/dana-whitlock.md"
RULES = f"""Written by hand.

## Parcels
- From: @parcels.example
- Do: filter

## Lakeside Singers
- Text: Studio 4
- Do: flag
{LINK}

## Gym
- Text: Lakeshore
- Do: filter
"""


class LinksTest(StoreTest):
    def setUp(self):
        super().setUp()
        self.rules = self.home / ".orchestrator/mail/rules.md"
        self.rules.parent.mkdir(parents=True)
        self.rules.write_text(RULES)
        self.note = self.write("dana-whitlock.md", DANA)
        self.people("find", "Dana")  # so that the index has the note

    def context(self, text="go on", event="UserPromptSubmit", **fields):
        """All that Claude gets with a message."""
        output = self.raw_hook(event, **{"prompt": text, **fields})
        return json.loads(output)["hookSpecificOutput"]["additionalContext"] if output else ""

    def told(self, **fields):
        """What Claude is told about notes that changed."""
        return "".join(self.context(**fields).partition("Notes changed that something rests on")[1:])

    def change(self, note=MOVED):
        """Changes the note in session s: by hand, and then a command there reads it."""
        self.note.write_text(note)
        self.people("find", "Dana")

    def records(self):
        """What the page has, by title."""
        self.env["BROWSER"] = "/usr/bin/true"
        self.run_command([sys.executable, str(PLUGIN / "bin" / "memory-browse")])
        page = (self.store / "browse.html").read_text()
        data = json.loads(re.search(r"^const \{ project, made, records \} = (.*);$", page, re.M)[1])
        return {record["title"]: record for record in data["records"]}

    # When it's told

    def test_what_claude_gets(self):
        self.people("update", "dana-whitlock", "--phone", "+1 415 555 0142", "--note", "From May on it's in Studio 7")
        *lines, advice, about_rules = self.told().split("\n")
        self.assertEqual(lines, [
            f"Notes changed that something rests on, in {self.store}/:",
            "people/dana-whitlock.md:",
            "+- Phone: +1 415 555 0142",
            "+- From May on it's in Studio 7",
            f"This mail rule names it ({self.rules}, line 10):",
            "## Lakeside Singers",
            "- Text: Studio 4",
            "- Do: flag",
            LINK])
        self.assertIn("Make the edit after the user's yes.", advice)
        self.assertIn("mail:manage", about_rules)

    def test_each_change_is_told_once(self):
        def by_command():
            self.people("update", "dana-whitlock", "--note", "It moves to Studio 7 in May")

        def by_an_edit():
            self.note.write_text(DANA)

        def by_hand():
            self.note.write_text(MOVED)
            self.start(session="new")

        def by_hand_before_a_command():
            self.note.write_text(DANA)
            self.people("find", "anything")

        def deleted():
            self.note.unlink()
            self.start(session="newer")

        call = {"tool_name": "Edit", "tool_input": {"file_path": str(self.note)}, "tool_response": "done"}
        for change, event, line in (
            (by_command, {}, "+- It moves to Studio 7 in May"),
            # The hook tells whose edit it was, since it doesn't have to have the session of the commands.
            (by_an_edit, {"event": "PostToolBatch", "tool_calls": [call], "session": "editor"},
             "-- It moves to Studio 7 in May"),
            (by_hand, {}, "+- Rehearsals are in Studio 7"),
            (by_hand_before_a_command, {}, "+- Rehearsals are in Studio 4"),
            (deleted, {}, "people/dana-whitlock.md, which is gone:\n-# Dana Whitlock\n-## Notes\n"
                          "-- Rehearsals are in Studio 4\n"),
        ):
            with self.subTest(change.__name__):
                change()
                told = self.told(**event)
                self.assertIn(line, told)
                self.assertIn("## Lakeside Singers", told)
                self.assertEqual(self.told(**event), "")

    def test_what_is_not_told(self):
        def no_link():
            self.rules.write_text(RULES.replace(LINK, ""))
            self.change()

        def named_in_a_sentence():
            self.rules.write_text(RULES.replace(LINK, "\nThe studio is in people/dana-whitlock.md"))
            (self.store / "a-memory.md").write_text("Look there - note: people/dana-whitlock.md has it.\n")
            self.change()

        def a_sender():
            self.rules.write_text(RULES.replace(
                LINK, "- From: Dana Whitlock\n- From: dana@example.org\n- To: @people.example\n"
                      "- From: People/Dana-Whitlock"))
            self.change()

        def in_the_address_of_a_page():
            self.rules.write_text(RULES.replace(LINK, "- Note: Set at https://git.example/people/dana-whitlock/keys"))
            self.change()

        def new():
            self.note.unlink()
            self.start()
            self.told()
            self.change()

        def touched():
            os.utime(self.note, (1e9, 1e9))
            self.people("find", "Dana")

        def taken_back():
            self.change()
            self.change(DANA)

        def blank_lines():
            self.change(DANA.replace("\n\n", "\n \n\n") + "\n")

        for change in (no_link, named_in_a_sentence, a_sender, in_the_address_of_a_page, new, touched, taken_back,
                       blank_lines):
            with self.subTest(change.__name__):
                self.rules.write_text(RULES)
                self.change(DANA)
                self.told()
                change()
                self.assertEqual(self.told(), "")
                # The same note is told when it does change.
                self.rules.write_text(RULES)
                self.change(self.note.read_text() + "- She likes tea\n")
                self.assertIn("\n+- She likes tea\n", self.told())

    def test_a_touched_note_beside_one_that_changed(self):
        self.rules.write_text(RULES.replace(LINK, f"{LINK}\n- Note: people/renee-roux.md"))
        self.write("renee-roux.md", "# Renée Roux\n")
        self.people("find", "Renée")
        os.utime(self.note, (1e9, 1e9))
        self.people("update", "renee-roux", "--note", "Likes tea")
        self.assertEqual(re.findall("^people/.*", self.told(), re.M), ["people/renee-roux.md:"])

    def test_the_session_that_made_the_change_is_told(self):
        self.change()
        self.assertEqual(self.told(session="other"), "")
        self.assertIn("Studio 7", self.told())

    def test_of_two_sessions_the_last_one_is_told_of_both_changes(self):
        self.change()
        self.env["CLAUDE_CODE_SESSION_ID"] = "other"
        self.people("update", "dana-whitlock", "--note", "She likes tea")
        self.assertEqual(self.told(), "")
        told = self.told(session="other")
        self.assertIn("\n-- Rehearsals are in Studio 4\n+- Rehearsals are in Studio 7\n+- She likes tea\n", told)

    def test_a_subagent_is_not_told(self):
        self.change()
        self.assertEqual(self.told(agent_id="a"), "")
        self.says("I'll look at it")  # this hook can't tell Claude anything
        self.start(session="new")  # from now on any session can be told
        self.assertEqual(self.told(agent_id="a"), "")
        self.assertIn("Studio 7", self.told())
        # What it edits is told to the session that it belongs to.
        self.note.write_text(DANA)
        call = {"tool_name": "Edit", "tool_input": {"file_path": str(self.note)}, "tool_response": "done"}
        self.assertEqual(self.told(event="PostToolBatch", agent_id="a", tool_calls=[call]), "")
        self.assertEqual(self.told(session="other"), "")
        self.assertIn("Studio 4", self.told())

    def test_a_session_that_starts_tells_nothing(self):
        self.change()  # in a session that then ends
        for session in ("first", "second"):
            self.assertEqual(self.context(event="SessionStart", source="startup", session=session), "")
        self.assertIn("Studio 7", self.told(session="second"))
        self.assertEqual(self.told(session="first"), "")

    def test_a_compaction_leaves_the_changes_of_other_sessions(self):
        self.change()
        self.start("compact", session="other")
        self.assertEqual(self.told(session="other"), "")
        self.assertIn("Studio 7", self.told())
        self.note.write_text(DANA)  # by hand, so it's nobody's
        self.start("compact", session="other")
        self.assertIn("Studio 4", self.told(session="other"))

    # What is a link

    def test_how_a_note_can_be_named(self):
        self.write("renee-roux.md", "# Renée Roux\n")
        number = 0
        for line in (
            "- note: PEOPLE/Dana-Whitlock.md", "-Note: people/dana-whitlock", "  -  Note : see people/dana-whitlock.",
            f"- Note: {self.note}", "- Note: `people/dana-whitlock.md`", "- Note: It's in people/dana-whitlock.md.",
            "- Note: people/renée-roux.md, people/dana-whitlock.md", "- Note: people/rene\u0301e-roux",
        ):
            with self.subTest(line):
                number += 1
                self.rules.write_text(RULES.replace(LINK, line))
                for name in ("dana-whitlock", "renee-roux"):
                    self.people("update", name, "--note", f"Number {number}")
                told = self.told()
                self.assertIn(f"\n{line}\n", told)
                self.assertEqual("people/dana-whitlock.md:" in told, "ana" in line)
                self.assertEqual("people/renee-roux.md:" in told, "roux" in line)

    def test_a_rule_that_goes_by_the_addresses_in_a_note(self):
        for line in ("- From: people/dana-whitlock.md", '- to: "People/Dana-Whitlock.md"'):
            with self.subTest(line):
                self.note.write_text(DANA)
                self.start()
                self.told()
                self.rules.write_text(RULES.replace(LINK, line))
                self.people("update", "dana-whitlock", "--email", "dana@example.org")
                told = self.told()
                self.assertIn(f"\n+- Email: dana@example.org\nThis mail rule names it ({self.rules}, line 10):\n", told)
                self.assertIn("It follows a change by itself.", told)
                self.note.unlink()
                self.start()
                told = self.told()
                self.assertIn("people/dana-whitlock.md, which is gone:\n", told)
                self.assertIn("When a note that a `From` or `To` names is gone, no mail is sorted until", told)

    def test_a_memory_and_a_rule(self):
        memory = self.store / "rehearsal-days.md"
        memory.write_text(f"---\nname: rehearsal-days\n---\n\nNo calls before a rehearsal.\n\n{LINK}\n\nThe end.\n")
        self.change()
        told = self.told()
        self.assertIn(f"This shared memory names it ({memory}, line 7):\n{memory.read_text()}", told)
        self.assertIn("## Lakeside Singers", told)
        self.assertIn("mail:manage", told)
        self.assertIn("its line in MEMORY.md", told)
        self.rules.unlink()
        self.change(DANA)
        self.assertNotIn("mail:manage", self.told())

    def test_long_texts_are_cut(self):
        self.change(DANA + "- She likes tea\n" * 3 + f"- {'long ' * 100}\n")
        self.assertRegex(self.told(), r"\n\+- She likes tea\n\+- (long )+.*… \(cut here\)\n")
        policy = "Some words of a policy.\n" * 100
        rules = [f"## Rule {number}\n- Text: Studio 4\n{LINK}\n{policy}" for number in range(9)]
        self.rules.write_text("\n".join(rules))
        self.change(DANA + "".join(f"- Line {number} of a long note\n" for number in range(500)))
        context = self.context("ask Dana")
        self.assertTrue(context.startswith("Text here matched notes on people and orgs"))
        told = context[context.index("Notes changed that"):]
        self.assertLess(len(told), 6000)
        self.assertEqual(re.findall(r"^## Rule (\d)$", told, re.M), list("012345678"))
        self.assertEqual(told.count("\n… (cut here)\n"), 10)
        # When there are too many for that, each is still named.
        self.rules.write_text("\n".join(rules * 8))
        self.change()
        self.assertEqual(self.told().count("This mail rule names it"), 72)

    # What can be wrong with the files

    def test_a_place_that_cannot_be_read(self):
        (self.store / "a-memory.md").write_text(LINK + "\n")

        def places(note):
            self.change(note)
            return re.findall(r"^This (.*) names it", self.told(), re.M)

        self.rules.unlink()
        self.assertEqual(places(MOVED), ["shared memory"])
        self.rules.mkdir()
        self.assertEqual(places(DANA), ["shared memory"])
        self.rules.rmdir()
        self.rules.write_bytes(f"Café\n{LINK}\n".encode("latin-1"))
        self.assertEqual(places(MOVED), ["mail rule", "shared memory"])

    def test_when_links_fail_the_rest_still_comes(self):
        self.env["CLAUDE_PROJECT_DIR"] = str(self.home)
        self.run_command([sys.executable, str(PLUGIN / "bin" / "todos"), "add", "Pay", "--about", "Dana Whitlock"])
        copy = self.home / "plugin"
        shutil.copytree(PLUGIN, copy, ignore=shutil.ignore_patterns("tests", "__pycache__"))
        (copy / "lib/links.py").write_text('raise RuntimeError("no links today")\n')
        self.change()
        self.env["CLAUDE_PLUGIN_ROOT"] = str(copy)
        self.assertEqual(self.context("ask Dana").split("\n")[1:], [
            '- "Dana" matched name: people/dana-whitlock.md', "The collaborator has open todos about them:",
            "- todos/pay.md: Pay (about people/dana-whitlock.md)",
            "A note changed, and what rests on it can't be told (RuntimeError: no links today)."])
        self.assertEqual(self.context(), "")

    def test_the_page_lists_a_link_to_nothing(self):
        self.assertNotIn("Links", {record["kind"] for record in self.records().values()})
        self.rules.write_text(RULES.replace(LINK, f"{LINK}\n- From: People/Culture"))  # a sender's name
        self.assertNotIn("Links", {record["kind"] for record in self.records().values()})
        for line, note in (
                ("- Note: The studio is in people/dana-whitlok.md, see https://git.example/orgs/acme/settings",
                 "people/dana-whitlok.md"),
                ("- From: orgs/lakeside-singers.md", "orgs/lakeside-singers.md")):
            self.rules.write_text(RULES.replace(LINK, f"{LINK}\n{line}"))
            found = [record for record in self.records().values() if record["kind"] == "Links"]
            self.assertEqual([[record[name] for name in ("title", "path", "text", "problem")] for record in found], [
                [note, str(self.rules), line, "Line 11 names this note, but there is no such file."]])

    # What the docs say

    def test_the_starter_memories_have_no_link(self):
        self.rules.unlink()
        self.run_command([sys.executable, str(PLUGIN / "bin" / "memory-extended-init")])
        records = self.records()
        self.assertIn("notes-on-people", records)
        self.assertNotIn("Links", {record["kind"] for record in records.values()})

    def test_the_rule_in_the_readme(self):
        [rule] = [block for block in code_blocks(PLUGIN / "README.md") if block.startswith("## Lakeside Singers\n")]
        self.rules.write_text(rule)
        self.change()
        self.assertIn(rule, self.told())


if __name__ == "__main__":
    unittest.main()
