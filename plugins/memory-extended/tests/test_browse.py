import datetime
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

BIN = Path(__file__).resolve().parent.parent / "bin"
SESSION = "11111111-aaaa"


class BrowseTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()  # macOS temp directories are symlinks
        self.store = self.home / ".orchestrator/memory-extended"
        self.claude = self.home / ".claude"
        self.env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CONFIG_DIR"}
        self.env.update(HOME=str(self.home), CLAUDE_CODE_SESSION_ID=SESSION, PYTHONDONTWRITEBYTECODE="1")
        # A browser that notes what it was asked to open.
        browser = self.home / "browser"
        browser.write_text(f'#!/bin/sh\necho "$1" >> "{self.home}/opened"\n')
        browser.chmod(0o755)
        self.env["BROWSER"] = str(browser)
        self.repo = self.home / "my.repo"
        self.repo.mkdir()
        self.run_in(self.repo, "git", "init")
        self.project = self.folder(self.repo)

    def run_in(self, cwd, *command):
        return subprocess.run(command, cwd=cwd, env=self.env, check=True, capture_output=True, text=True).stdout

    def folder(self, project):
        """Where Claude Code keeps a project's memories."""
        return self.claude / "projects" / re.sub("[^A-Za-z0-9]", "-", str(project)) / "memory"

    def save(self, folder, name, text="Text.", index=True, head="description: About it\nmetadata:\n  type: feedback"):
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{name}.md").write_text(f"---\nname: {name}\n{head}\n---\n\n{text}\n")
        if index:
            with open(folder / "MEMORY.md", "a") as f:
                f.write(f"- [A title]({name}.md) — about it\n")

    def browse(self, cwd=None):
        self.output = self.run_in(cwd or self.repo, sys.executable, str(BIN / "memory-browse"))
        self.page = (self.store / "browse.html").read_text()
        data = json.loads(re.search(r"^const \{ project, made, records \} = (.*);$", self.page, re.M)[1])
        self.assertEqual(data["project"], str(self.repo))
        return {r["title"]: r for r in data["records"] if r["kind"] != "Usage"}

    def test_every_kind_is_listed(self):
        self.save(self.store, "small-prs")
        self.save(self.project, "no-guest-checkout")
        self.run_in(self.repo, sys.executable, str(BIN / "people"), "add", "Priya Natarajan",
                    "--handle", "pnat (GitHub)", "--note", "Owns billing")
        self.run_in(self.repo, sys.executable, str(BIN / "orgs"), "add", "Storage team", "--note", "Runs the backup job")
        transcript = self.claude / "projects/-x" / f"{SESSION}.jsonl"
        transcript.parent.mkdir(parents=True)
        transcript.touch()
        self.run_in(self.repo, sys.executable, str(BIN / "session-pointers"), "add", "Moved the config")

        records = self.browse()
        self.assertEqual({t: r["kind"] for t, r in records.items()},
                         {"small-prs": "Shared", "no-guest-checkout": "Project",
                          "Priya Natarajan": "People", "Storage team": "Orgs", "Moved the config": "Pointers"})
        self.assertFalse(any(r["problem"] for r in records.values()))
        memory = records["no-guest-checkout"]
        self.assertEqual((memory["about"], memory["type"], memory["text"]), ("About it", "feedback", "Text."))
        self.assertEqual(memory["path"], str(self.project / "no-guest-checkout.md"))
        self.assertEqual(records["Priya Natarajan"]["about"], "Owns billing")
        self.assertIn("pnat (GitHub)", records["Priya Natarajan"]["text"])
        pointer = self.run_in(self.repo, sys.executable, str(BIN / "session-pointers"), "list").split()[-4][:-1]
        self.assertIn(f"session-pointers read {pointer}`", records["Moved the config"]["text"])
        self.assertIn("1 shared memories, 1 of this project, 1 session pointers, 1 people, 1 orgs", self.output)

    def test_how_often_a_pointer_was_followed(self):
        transcript = self.claude / "projects/-x" / f"{SESSION}.jsonl"
        transcript.parent.mkdir(parents=True)
        transcript.write_text(json.dumps({"type": "user", "timestamp": "2026-03-14T15:09:00.000Z",
                                          "message": {"content": "Hello"}}) + "\n")
        command, pointers = BIN / "session-pointers", self.store / "session-pointers"

        def run(line, session, cwd=self.repo):
            self.env["CLAUDE_CODE_SESSION_ID"] = session
            result = subprocess.run(["bash", "-c", line], cwd=cwd, env={**self.env, "X": str(command)},
                                    capture_output=True, text=True)
            return result.stdout + result.stderr

        def shown():
            records = self.browse()
            return [records[title]["usage"] for title in ("Moved the config", "Chose the client")]

        moved, chose = (run(f"$X add {note}", SESSION).split()[2] for note in ("Moved the config", "Chose the client"))
        run("$X list", "s1")
        run(f"$X add 'The plan is in an older one ($X read {moved})'; echo 'session-pointers read {moved}'", SESSION)
        self.assertIn("no recent pointer", run(f"$X read {moved}", "s1", self.home))  # another project
        self.assertEqual(shown(), ["Not followed yet."] * 2)

        self.assertIn("User: Hello", run(f"$X read {moved} | head -5; $X read {moved} | tail -1", "s1"))
        earlier = (pointers / "s1.jsonl").read_text()
        (pointers / "s1.jsonl").write_text(re.sub(r'"time": "[\d-]+', '"time": "2026-03-15', earlier))
        with open(pointers / "s1.jsonl", "a") as f:
            f.write('{"followed": 1}\n{"followed": [], "time": "x"}\n[]\ngarbage')
        self.assertEqual(shown(), ["Followed in 1 session, last on 2026-03-15.", "Not followed yet."])
        run(f"echo {moved} {chose} | xargs -n1 $X read", "s1")  # the garbage above doesn't damage these
        today = datetime.date.today()
        self.assertEqual(shown(), [f"Followed in 1 session, last on {today}."] * 2)
        run(f"ids='{moved}'; for id in $ids; do $X read $id; done", "s2")
        self.assertEqual(shown()[0], f"Followed in 2 sessions, last on {today}.")
        self.assertEqual(len(run("$X list", "s2").splitlines()), 5)  # still only the pointers

        run(f"$X read {moved}", "")  # not in a session
        pointers.chmod(0o500)
        self.addCleanup(pointers.chmod, 0o700)
        self.assertIn("User: Hello", run(f"$X read {moved}", "s3"))
        self.assertEqual(shown()[0], f"Followed in 2 sessions, last on {today}.")

    def test_other_projects_are_left_out(self):
        other = self.home / "other"
        other.mkdir()
        self.save(self.folder(other), "secret-of-another-project")
        self.assertEqual(self.browse(), {})
        self.assertNotIn("secret-of-another-project", self.page)

    def test_a_worktree_has_the_memories_of_its_repo(self):
        self.save(self.project, "no-guest-checkout")
        self.run_in(self.repo, "git", "-c", "user.name=t", "-c", "user.email=t@t",
                    "commit", "--allow-empty", "-m", "first")
        self.run_in(self.repo, "git", "worktree", "add", str(self.home / "tree"))
        self.assertIn("no-guest-checkout", self.browse(self.home / "tree"))

    def test_project_memory_in_another_folder(self):
        self.save(self.project, "not-used-any-more")
        self.save(self.home / "for-all", "from-user-settings")
        self.save(self.home / "for-me", "from-local-settings")
        self.claude.joinpath("settings.json").write_text('{"autoMemoryDirectory": "~/for-all"}')
        self.assertEqual(list(self.browse()), ["from-user-settings"])
        self.repo.joinpath(".claude").mkdir()
        self.repo.joinpath(".claude/settings.json").write_text("{}")
        self.repo.joinpath(".claude/settings.local.json").write_text('{"autoMemoryDirectory": "~/for-me"}')
        self.assertEqual(list(self.browse()), ["from-local-settings"])

    def test_problems_with_the_index(self):
        self.save(self.project, "listed")
        self.save(self.project, "not-listed", index=False)
        self.save(self.project / "deeper", "in-a-folder", index=False)
        with open(self.project / "MEMORY.md", "a") as f:
            f.write("- [Gone](gone.md) — was here\n- [Folder](deeper/in-a-folder.md)\n- [Web](https://example.com/a.md)\n")
        records = self.browse()
        self.assertEqual(set(records), {"listed", "not-listed", "in-a-folder", "gone"})
        problems = {t: r["problem"] for t, r in records.items() if r["problem"]}
        self.assertEqual(set(problems), {"not-listed", "gone"})
        self.assertIn("Not in MEMORY.md", problems["not-listed"])
        self.assertIn("no such file", problems["gone"])
        self.assertIn("2 with a problem", self.output)

    def test_values_are_read_without_their_quotes(self):
        self.save(self.project, "double", head=r'description: "Say \"no\": it\u2019s fine"')
        self.save(self.project, "single", head="description: 'It''s fine'")
        self.save(self.project, "broken", head='description: "Not closed')
        self.project.joinpath("plain.md").write_text("Only text\n---\nand a line")
        records = self.browse()
        self.assertEqual(records["double"]["about"], 'Say "no": it\u2019s fine')
        self.assertEqual(records["single"]["about"], "It's fine")
        self.assertEqual(records["broken"]["about"], '"Not closed')
        self.assertEqual(records["plain"]["text"], "Only text\n---\nand a line")

    def test_text_cannot_end_the_script(self):
        text = '</script><script>alert(1)</script> <!-- "DATA" \\u003c'
        self.save(self.project, "hostile", text)
        self.assertEqual(self.browse()["hostile"]["text"], text)
        self.assertEqual(self.page.count("<script"), 1)
        self.assertEqual(self.page.count("</script"), 1)

    def test_a_person_without_a_heading(self):
        self.store.joinpath("people").mkdir(parents=True)
        self.store.joinpath("people/sam-lee.md").write_text("Deploys staging")
        self.assertEqual(self.browse()["sam-lee"]["text"], "Deploys staging")

    def test_what_belongs_to_an_org(self):
        for command in (["orgs", "add", "Platform", "--name", "Infra (former)"],
                        ["orgs", "add", "Storage team", "--org", "infra"],
                        ["people", "add", "Ines Haddad", "--org", "Storage team (lead)", "--note", "Org: Platform"]):
            self.run_in(self.repo, sys.executable, str(BIN / command[0]), *command[1:])
        records = self.browse()
        self.assertEqual({t: (r["names"][1:], r["links"]) for t, r in records.items()}, {
            "Platform": (["platform", "infra"], {}),
            "Storage team": (["storage team"], {"- Org: infra": ["infra", "infra"]}),
            "Ines Haddad": ([], {"- Org: Storage team (lead)": ["Storage team", "storage team"]})})

    def test_newest_first(self):
        for age, name in enumerate(["newest", "middle", "oldest"]):
            self.save(self.project, name)
            os.utime(self.project / f"{name}.md", (1e9 - age * 1e5,) * 2)
        records = self.browse()
        self.assertEqual(list(records), ["newest", "middle", "oldest"])
        self.assertRegex(records["newest"]["date"], r"^2001-09-\d\d$")

    def test_only_the_user_can_read_the_page(self):
        self.browse()
        page = self.store / "browse.html"
        page.chmod(0o644)
        self.browse()
        self.assertEqual(page.stat().st_mode & 0o777, 0o600)

    def test_the_page_is_opened(self):
        self.browse()
        page = self.store / "browse.html"
        self.assertEqual((self.home / "opened").read_text().split(), [page.as_uri()])
        self.assertIn(f"Opened {page}", self.output)

    def test_links_that_editors_leave(self):
        self.run_in(self.repo, sys.executable, str(BIN / "people"), "add", "Priya Natarajan")
        for folder in (self.store, self.store / "people"):
            (folder / ".#x.md").symlink_to("nowhere")
        self.assertEqual(list(self.browse()), ["Priya Natarajan"])


if __name__ == "__main__":
    unittest.main()
