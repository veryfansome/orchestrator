import itertools
import os
import sys
import unicodedata
import unittest
from unittest import mock

from home import PLUGIN, MailTest
from notes import addresses, compared, has_name, read, stands_for, together, whose

sys.path.append(str(PLUGIN.parent / "memory-extended" / "lib"))
import entries


class NotesTest(MailTest):
    def test_the_text_for_claude(self):
        self.note("people/dana-whitlock.md", "- Email: dana@example.org")
        self.note("orgs/lakeside-singers.md", "Sings on Tuesdays.")
        self.note("people/anna.md")
        self.note("services/post.md", "Isn't read.")
        with mock.patch.dict(os.environ, HOME=str(self.home)):
            found = read()
        self.assertEqual(list(found), ["orgs/lakeside-singers.md", "people/anna.md", "people/dana-whitlock.md"])
        self.assertEqual(together(found), (
            "orgs/lakeside-singers.md:\n# Someone\n\nSings on Tuesdays.\n\npeople/anna.md:\n# Someone\n\n"
            "people/dana-whitlock.md:\n# Someone\n\n- Email: dana@example.org\n"))
        self.assertEqual(together({}), "")

    def test_an_address_counts_when_it_has_a_line_of_its_own(self):
        for line, found in [
                ("- Email: priya@example.org", {"priya@example.org": False}),
                ("- Email: priya@example.org (work)  ", {"priya@example.org": False}),
                ("- Email: priya@example.org (work, former)  ", {"priya@example.org": True}),
                ("- Email: priya@example.org (Former)", {"priya@example.org": True}),
                ("- Email: priya@example.org (former colleague)", {"priya@example.org": False}),
                ("- email: Priya@Example.ORG", {"priya@example.org": False}),
                ("- Email: priya@example.org is no longer hers", {}),
                ("- Mail from priya@example.org is fake", {}),
                ("- Say - Email: priya@example.org", {}),
                ("  - Email: priya@example.org", {}),
                ("- Email: @example.org", {}),
                ("- Email: Priya", {}),
                (" ## notes \n- Email: priya@example.org", {}),
                ("- Handle: priya@example.org", {})]:
            for text in (line, f"# Priya\n\n{line}\n- Phone: 1207\n"):
                self.assertEqual(addresses({"people/priya.md": text}),
                                 {address: {"people/priya.md": former} for address, former in found.items()}, text)

    def test_each_note_says_for_itself_whether_an_address_is_former(self):
        self.assertEqual(
            addresses({"orgs/club.md": "- Email: a@example.org\n- Email: b@example.org (old)\n\n- Email: c@example.org",
                       "people/ann.md": "- Email: a@example.org (former)\n- Email: A@example.org",
                       "people/ben.md": "- Email: a@example.org"}),
            {"a@example.org": {"orgs/club.md": False, "people/ann.md": True, "people/ben.md": False},
             "b@example.org": {"orgs/club.md": False}, "c@example.org": {"orgs/club.md": False}})


class NamesTest(unittest.TestCase):
    def test_two_names_are_the_same_as_in_memory_extended(self):
        """When this fails after a change there, `compared` needs the same change, or the members of an org that
        `orgs find` lists are others than those that a mail rule means."""
        def same(key, one, other):
            return bool(key(one)) and key(one) == key(other)
        names = ["Lakeside Singers", "lakeside  SINGERS", "Lakeside-Singers", "lakeside_singers", "Lakeside",
                 "L\u00e4keside & Singers", "La\u0308keside Singers", "Dana", "Dana's", "Dana\u2019s", "DANA'S",
                 "Singers", "Singers'll", "Team 7", "Team 8", "\ud569\ucc3d\ub2e8",
                 unicodedata.normalize("NFD", "\ud569\ucc3d\ub2e8"), "C++", "C", "\u2605", "\u2606"]
        for one, other in itertools.product(names, names):
            self.assertEqual(same(compared, one, other), same(lambda name: entries.keys("org", name), one, other),
                             (one, other))


class WhoseTest(unittest.TestCase):
    ADDRESS = "dana@lakeside-singers.example"

    def test_by_name(self):
        """The name has to have the same words. It's what the sender wrote, so it can be anything."""
        dana, other, club, zoe = ("people/dana-whitlock.md", "people/dana-whitlock-2.md", "orgs/rowing-club.md",
                                  "people/zoe-lind.md")
        notes = {club: "# Riverside Rowing Club (volunteers)\n\n- Name: RRC\n",
                 dana: "# Dana Whitlock\n\n- Name: Dana Winter (former)\n- Org: Lakeside Singers\n\n## Notes\n"
                       "- Name: Dee\n- Priya Natarajan's sister\n",
                 other: "# dana whitlock\n", zoe: "# \u2605\n\n- Name: Zo\u00eb Lind\n"}
        for name, files in [
                ("Dana Whitlock", [dana, other]), ("DANA  whitlock,", [dana, other]), ("Dana Winter", [dana]),
                ("Riverside Rowing Club", [club]), ("riverside-rowing club", [club]), ("RRC", [club]),
                ("Zoe Lind", [zoe]), ("Zoe\u0308 Lind", [zoe]), ("Whitlock, Dana", []), ("Dana", []), ("Dana W.", []),
                ("Dana Whitlock (Choir)", []), ("Dee", []), ("Priya Natarajan", []), ("Lakeside Singers", []),
                ("", []), ("\u2605", [])]:
            self.assertEqual(whose(notes, name, self.ADDRESS), files, name)

    def test_an_address_that_is_anywhere_in_the_notes_is_nobody_elses(self):
        dana, tobias = "people/dana-whitlock.md", "people/tobias-lind.md"
        for line, there in [
                (f"- Email: {self.ADDRESS}", True), (f"- Email: {self.ADDRESS} (work, former)", True),
                ("- Email: Dana@Lakeside-Singers.Example", True),
                (f"## Notes\n- By 2026-12-02 {self.ADDRESS} was someone else's", True),
                (f"## Notes\n- It isn't {self.ADDRESS}.", True), (f"## Notes\n- Not `{self.ADDRESS}`", True),
                (f"## Notes\n- Not <{self.ADDRESS}>, she says", True),
                *((f"- Email: {before}{self.ADDRESS}", False) for before in ("jor", "jo.", "jo-", "jo_", "jo+")),
                *((f"- Email: {self.ADDRESS}{behind}", False) for behind in (".org", "s.test", "-club.test")),
                ("- Mail: dana@lakeside-singers-example", False), ("- Email: @lakeside-singers.example", False)]:
            for file in (dana, tobias):
                notes = {dana: "# Dana Whitlock\n\n", tobias: "# Tobias Lind\n\n"}
                notes[file] += line + "\n"
                self.assertEqual(whose(notes, "Dana Whitlock", self.ADDRESS), [] if there else [dana], (file, line))

    def test_who_has_a_name_and_another_address(self):
        """For a warning, one that is only mentioned in the notes is as unknown as one that isn't there."""
        dana, other = "people/dana-whitlock.md", "people/someone.md"
        for line, known in [(f"- Email: {self.ADDRESS}", True), ("- Email: DANA@lakeside-singers.example (former)", True),
                            ("", False), (f"## Notes\n- It isn't {self.ADDRESS}.", False)]:
            for file in (dana, other):
                notes = {dana: "# Dana Whitlock\n\n", other: "# Someone\n\n"}
                notes[file] += line + "\n"
                self.assertEqual(has_name(notes, "DANA Whitlock", self.ADDRESS), [] if known else [dana], (file, line))
                self.assertEqual(has_name(notes, "", self.ADDRESS), [])


class StandsForTest(unittest.TestCase):
    def test_who_is_a_member_of_an_org(self):
        org = "# Lakeside Singers (choir)\n\n- Name: The Singers\n- Name: Lakeside Choir (former)\n"
        for lines, member in [
                ("- Org: Lakeside Singers", True), ("- org: lakeside-singers (leader)  ", True),
                ("- Org: Corner Books\n- Org: The Singers (parent, helper)", True), ("- Org: Lakeside Choir", True),
                ("- Org: Lakeside Singers (former treasurer)", True), ("- Org: Lakeside Singers (former)", False),
                ("- Org: Lakeside Singers (parent, Former)", False),
                ("- Org: Lakeside Singers (former)\n- Org: Lakeside Singers", False),
                ("- Org: Lakeside", False), ("- Org: Lakeside Singers Board", False),
                ("- Name: Lakeside Singers", False), ("  - Org: Lakeside Singers", False),
                ("- Not - Org: Lakeside Singers", False), ("\n## Notes\n- Org: Lakeside Singers", False)]:
            notes = {"orgs/lakeside-singers.md": org,
                     "people/dana-whitlock.md": f"# Dana Whitlock\n\n- Email: dana@example.org\n{lines}\n"}
            self.assertEqual(stands_for(notes, "orgs/lakeside-singers.md"), (["dana@example.org"] * member, []), lines)

    def test_which_addresses_count(self):
        singers = "- Org: Lakeside Singers\n"
        notes = {
            "orgs/board.md": f"# Board\n\n{singers}- Email: you@example.com (contact)\n",
            "orgs/corner-books.md": "# \u2605\n\n- Email: books@shop.example\n",
            "orgs/lakeside-singers.md": "# Lakeside Singers\n\n- Email: info@club.example\n"
                                        "- Email: secretary@club.example\n- Email: old@club.example (former)\n"
                                        "- Email: you@example.com (contact)\n\n"
                                        "## Notes\n- Email: words@club.example\n",
            "orgs/youth-choir.md": f"# Youth Choir\n\n{singers}- Email: youth@club.example\n"
                                   "- Email: you@example.com (contact)\n",
            "people/dana-whitlock.md": f"# Dana Whitlock\n\n{singers}- Email: info@club.example\n"
                                       "- Email: dana@example.org\n- Email: you@example.com (former)\n\n"
                                       "## Notes\n- Email: dana@words.example\n",
            "people/me.md": f"# Me\n\n{singers}- Email: you@example.com\n- Email: me@work.example\n",
            "people/priya-natarajan.md": "# Priya Natarajan\n\n- Org: Youth Choir\n- Org: \u2605\n"
                                         "- Email: priya@example.org\n",
            "people/tobias-lind.md": f"# Tobias Lind\n\n{singers}- Email: secretary@club.example (former)\n"}
        for file, expected in [
                ("orgs/lakeside-singers.md", (["info@club.example", "secretary@club.example", "youth@club.example",
                                               "dana@example.org"], ["orgs/board.md", "people/tobias-lind.md"])),
                ("orgs/corner-books.md", (["books@shop.example"], [])),  # a name without a word is no name
                ("people/dana-whitlock.md", (["info@club.example", "dana@example.org"], [])),
                ("people/me.md", (["you@example.com", "me@work.example"], [])),
                ("people/tobias-lind.md", ([], []))]:
            self.assertEqual(stands_for(notes, file, own=["you@example.com"]), expected, file)
