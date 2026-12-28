import sys
import unittest

from test_people import PLUGIN, StoreTest


class OrgsTest(StoreTest):
    def orgs(self, *args, ok=True):
        return self.run_command([sys.executable, str(PLUGIN / "bin" / "orgs"), *args], ok)

    def add(self, *names):
        for name in names:
            self.orgs("add", name)

    def test_add_and_update_write_the_file(self):
        self.orgs("add", "Storage team", "--org", "Platform", "--name", "Team 7", "--email", "storage@corp.example")
        output = self.orgs("update", "storage-team", "--name", "Team 8", "--org", "platform (shared)",
                           "--org", "Research", "--note", "Runs the backup job")
        text = ("# Storage team\n\n- Name: Team 7\n- Name: Team 8\n- Org: platform (shared)\n- Org: Research\n"
                "- Email: storage@corp.example\n\n## Notes\n- Runs the backup job\n")
        self.assertEqual(output, f"Saved {self.store}/orgs/storage-team.md\n\n{text}")
        self.assertEqual(self.orgs("update", "orgs/storage-team.md", "--name", "team 7"), output)

    def test_what_is_refused(self):
        self.add("Crew 210")
        self.people("add", "Sam Lee")
        for args, message in (
            (["add", "CREW 210"], f"orgs: already saved, in {self.store}/:\n"
                                  '- "CREW 210" matched name: orgs/crew-210.md\n'
                                  "Use `orgs update <file>` if this is the same one, or add --new if it isn't.\n"),
            (["add", "Crew 211", "--org", "?"], 'orgs: "?" doesn\'t look like an org\'s name\n'),
            (["update", "sam-lee", "--note", "x"], "orgs: no such file: sam-lee\n"),
            (["update", "people/sam-lee.md", "--note", "x"], "orgs: no such file: people/sam-lee.md\n"),
        ):
            with self.subTest(args):
                self.assertEqual(self.orgs(*args, ok=False), message)
        self.orgs("add", "Crew 211", "--org", "Rowers")
        self.orgs("add", "Crew", "--org", "Rowers")

    def test_an_org_and_a_person_can_share_a_name_and_an_email(self):
        self.people("add", "Claude Monet", "--email", "claude@studio.example")
        self.people("add", "Priya Shah", "--name", "Acme")
        self.orgs("add", "Claude", "--email", "claude@studio.example")
        self.orgs("add", "Acme")
        self.assertEqual(self.prompt("ask claude@studio.example"),
                         ['- "claude@studio.example" matched email: orgs/claude.md, people/claude-monet.md'])
        self.assertEqual(self.prompt("ask Claude"), ['- "Claude" matched name: people/claude-monet.md',
                                                     '- "Claude" matched name: orgs/claude.md'])
        self.assertEqual(self.prompt("Claude Monet painted it, says Claude", session="both"),
                         ['- "Claude Monet" matched name: people/claude-monet.md'])

    def test_two_orgs_with_one_name(self):
        self.orgs("add", "Backup", "--org", "Acme")
        self.orgs("add", "Backup", "--org", "Globex", "--new")
        self.assertEqual(self.prompt("ask Backup"), ['- "Backup" matched name: orgs/backup-2.md, orgs/backup.md'])
        self.assertEqual(self.found("Globex"), ["- orgs/backup-2.md: Org: Globex"])

    # Matching

    def test_only_a_full_name_matches(self):
        self.orgs("add", "Northgate Music School", "--name", "NMS")
        self.add("Harbour 4-B", "River Rowers Crew 210", "backup-service", "St. Mary's Hospital", "Block",
                 "Center for Speech, Language and Behavior", "24 Hour Print", "AT&T")
        for text in ("Northgate", "a Music school", "speech and language", "Crew 21", "Crew 2100", "the backup", "Hospital",
                     "Mary", "a block of text", "24 hours", "River Rowers", "Center for Speech. Language and Behavior",
                     "Northgate Music: School", "xnms", "AT"):
            with self.subTest(text):
                self.assertEqual(self.prompt(text, session=text), [])
        for text, value, file in (
            ("write to northgate music school", "northgate music school", "northgate-music-school"),
            ("the nms newsletter", "nms", "northgate-music-school"),
            ("NMS's newsletter", "NMS", "northgate-music-school"),
            ("see https://nms.example", "nms", "northgate-music-school"),
            ("Northgate Music\n  School", "Northgate Music School", "northgate-music-school"),
            ("the Harbour 4-B club", "Harbour 4-B", "harbour-4-b"),
            ("River Rowers Crew-210", "River Rowers Crew-210", "river-rowers-crew-210"),
            ("restart backup_service", "backup_service", "backup-service"),
            ("at St Mary’s Hospital", "St Mary's Hospital", "st-mary-s-hospital"),
            ("ask Block", "Block", "block"),
            ("the center for speech, language and behavior", "center for speech, language and behavior",
             "center-for-speech-language-and-behavior"),
            ("24 Hour Print", "24 Hour Print", "24-hour-print"),
            ("my AT&T bill", "AT&T", "at-t"),
        ):
            with self.subTest(text):
                self.assertEqual(self.prompt(text, session=text), [f'- "{value}" matched name: orgs/{file}.md'])

    def test_a_tool_result_needs_the_capitals_of_the_name(self):
        self.add("Platform", "NMS", "backup-service", "Block", "Storage team")
        for text in ("the platform", "nms", "Block", "storage team"):
            with self.subTest(text):
                self.assertEqual(self.tool(text, session=text), [])
        for text in ("Platform", "NMS", "backup-service", "Storage Team", "STORAGE TEAM"):
            with self.subTest(text):
                self.assertEqual(len(self.tool(text, session=text)), 1)

    def test_the_longest_name_wins(self):
        self.add("Platform", "Platform Storage", "Nolan Brandt Property")
        self.people("add", "Nolan Brandt")
        self.assertEqual(self.prompt("Platform Storage is a part of Platform"),
                         ['- "Platform Storage" matched name: orgs/platform-storage.md'])
        self.assertEqual(self.prompt("a letter from Nolan Brandt Property"),
                         ['- "Nolan Brandt Property" matched name: orgs/nolan-brandt-property.md'])
        self.assertEqual(self.prompt("ask Platform and Nolan Brandt"),
                         ['- "Nolan Brandt" matched name: people/nolan-brandt.md',
                          '- "Platform" matched name: orgs/platform.md'])

    def test_what_belongs_to_an_org_is_not_matched(self):
        self.add("Platform")
        self.orgs("add", "Storage team", "--org", "Platform")
        self.people("add", "Priya Natarajan", "--org", "Platform", "--org", "Globex")
        self.assertEqual(self.prompt("Platform bought Globex"), ['- "Platform" matched name: orgs/platform.md'])

    # Finding

    def test_find_lists_what_belongs_to_the_org(self):
        self.orgs("add", "Platform", "--name", "Infra (former)", "--org", "Acme")
        self.orgs("add", "Storage team", "--org", "Infra")
        self.people("add", "Priya Natarajan", "--org", "platform (lead)", "--note", "Met at Acme")
        self.people("add", "Sam Lee", "--org", "Storage team")
        self.people("add", "Tobias Lund", "--note", "Wants to move to Platform")
        members = ["- orgs/storage-team.md: Org: Infra", "- people/priya-natarajan.md: Org: platform (lead)"]
        for name in ("Platform", "infra"):
            with self.subTest(name):
                first, *rest = self.found(name)
                self.assertEqual((first, sorted(rest[:2])), ("- orgs/platform.md: matched name", members))
        self.assertTrue(self.found("Platform")[3].startswith("- people/tobias-lund.md: # Tobias Lund"))
        # Acme has no file.
        self.assertEqual(self.found("Acme")[0], "- orgs/platform.md: Org: Acme")
        self.assertTrue(self.found("Acme")[1].startswith("- people/priya-natarajan.md: "))
        self.assertEqual(self.orgs("find", "lead"), self.people("find", "lead"))

    # The files

    def test_only_orgs_are_saved(self):
        self.add("NMS")
        self.assertFalse(self.folder.exists())
        self.start()
        self.assertEqual(len(self.prompt("NMS")), 1)
        self.assertEqual(self.people("find", "NMS"), f"In {self.store}/:\n- orgs/nms.md: matched name\n")
        self.assertEqual(self.people("update", "nms", "--note", "x", ok=False), "people: no such file: nms\n")

    def test_the_folder_says_what_it_is(self):
        self.people("add", "Northgate School")
        self.assertEqual(len(self.prompt("Northgate")), 1)
        (self.store / "orgs").mkdir()
        (self.folder / "northgate-school.md").rename(self.store / "orgs" / "northgate-school.md")
        self.start()
        self.assertEqual(self.prompt("Northgate", session="new"), [])
        self.assertEqual(len(self.prompt("Northgate School", session="new")), 1)

    def test_an_org_whose_file_claude_has_seen_is_left_out(self):
        self.add("NMS", "Platform")
        self.assertEqual(self.tool("# NMS", f"cat {self.store}/orgs/nms.md"), [])
        self.assertEqual(self.prompt("NMS and Platform"), ['- "Platform" matched name: orgs/platform.md'])

    def test_only_the_user_can_read_it(self):
        self.add("NMS")
        for path, mode in ((self.index, 0o600), (self.store / "orgs", 0o700)):
            with self.subTest(path):
                self.assertEqual(path.stat().st_mode & 0o777, mode)

    def test_a_person_and_an_org_with_one_file_name(self):
        self.people("add", "Acme Jones", "--name", "Acme")
        self.orgs("add", "Acme Jones")
        out = self.tool("# Acme Jones", command=f"cat {self.store}/people/acme-jones.md")
        self.assertIn("orgs/acme-jones.md", " ".join(out))
        self.assertNotIn("people/acme-jones.md", " ".join(out))

    def test_orgs_with_accents_and_curly_apostrophes(self):
        for name in ("Crédit Lisboa", "Müller GmbH", "St. Mary\u2019s Hospital", "\u2122"):
            self.orgs("add", name)
        for number, text in enumerate(("I wrote to Crédit Lisboa", "I wrote to Credit Lisboa", "ask Müller GmbH",
                                       "at St. Mary's Hospital", "at St. Mary\u2019s Hospital")):
            with self.subTest(text):
                self.assertTrue(self.prompt(text, session=str(number)))


if __name__ == "__main__":
    unittest.main()
