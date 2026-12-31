import os
from unittest import mock

from home import MailTest
from notes import addresses, read, together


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
