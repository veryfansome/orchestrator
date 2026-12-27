import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
INIT = PLUGIN / "bin" / "memory-extended-init"
RULES = ["Read(~/.orchestrator/memory-extended/**)", "Edit(~/.orchestrator/memory-extended/**)",
         "Bash(session-pointers *)"]
IMPORTS = ["@~/.orchestrator/memory-extended/MEMORY.md", "@~/.orchestrator/memory-extended/MEMORY.local.md"]


class InitTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.claude = self.home / ".claude"
        self.claude.mkdir()
        self.claude_md = self.claude / "CLAUDE.md"
        self.settings = self.claude / "settings.json"
        self.store = self.home / ".orchestrator" / "memory-extended"

    def init(self, *args, ok=True):
        env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CONFIG_DIR"}
        # Apple's Python 3.9 writes its bytecode cache under the home directory, which some tests compare.
        env.update(HOME=str(self.home), PYTHONDONTWRITEBYTECODE="1")
        result = subprocess.run([sys.executable, str(INIT), *args], env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode == 0, ok, result.stdout + result.stderr)
        return result

    def files(self):
        return {str(p.relative_to(self.home)): p.read_bytes() for p in self.home.rglob("*") if p.is_file()}

    def test_fresh_install(self):
        self.init()
        lines = self.claude_md.read_text().splitlines()
        self.assertEqual([line for line in lines if line.startswith("@")], IMPORTS)
        self.assertEqual(json.loads(self.settings.read_text()), {"permissions": {"allow": RULES}})
        self.assertEqual((self.store / ".gitignore").read_text().split(), ["MEMORY.local.md", "local/"])
        self.assertTrue((self.store / "MEMORY.local.md").exists())
        self.assertTrue((self.store / "local").is_dir())

    def test_index_and_starter_memories_match(self):
        self.init()
        linked = set(re.findall(r"\]\(([^)]+)\)", (self.store / "MEMORY.md").read_text()))
        present = {p.name for p in self.store.glob("*.md")} - {"MEMORY.md", "MEMORY.local.md"}
        self.assertEqual(linked, present)
        for name in present:
            self.assertIn(f"\nname: {name[:-3]}\n", (self.store / name).read_text())

    def test_rerun_changes_nothing(self):
        self.init()
        before = self.files()
        self.init()
        self.assertEqual(self.files(), before)

    def test_rerun_adds_a_rule_that_is_missing(self):
        self.settings.write_text(json.dumps({"permissions": {"allow": RULES[:2]}}))
        self.init()
        self.assertEqual(json.loads(self.settings.read_text()), {"permissions": {"allow": RULES}})

    def test_rerun_keeps_edits_and_deletions(self):
        self.init()
        (self.store / "MEMORY.md").write_text("mine\n")
        (self.store / "memory-gate.md").unlink()
        self.init()
        self.assertEqual((self.store / "MEMORY.md").read_text(), "mine\n")
        self.assertFalse((self.store / "memory-gate.md").exists())

    def test_cloned_store_gets_only_the_personal_files(self):
        self.store.mkdir(parents=True)
        (self.store / "MEMORY.md").write_text("theirs\n")
        self.init()
        self.assertEqual({p.name for p in self.store.iterdir()},
                         {"MEMORY.md", "MEMORY.local.md", ".gitignore", "local"})

    def test_install_then_uninstall_restores_config(self):
        text = "# Mine\n\n- a rule\n"
        settings = {"model": "x", "note": "dash — kept", "permissions": {"allow": ["Read(~/a/**)"], "deny": ["B"]}}
        self.claude_md.write_text(text)
        self.settings.write_text(json.dumps(settings))
        self.settings.chmod(0o600)
        self.init()
        self.assertTrue(self.claude_md.read_text().startswith(text))
        self.assertIn("dash — kept", self.settings.read_text())
        self.assertEqual(self.settings.stat().st_mode & 0o777, 0o600)
        self.assertEqual(len(list(self.claude.glob("*.bak.*"))), 2)
        self.init("--uninstall")
        self.assertEqual(self.claude_md.read_text(), text)
        self.assertEqual(json.loads(self.settings.read_text()), settings)
        self.assertTrue((self.store / "MEMORY.md").exists())

    def test_rerun_repairs_an_edited_block(self):
        self.init()
        good = self.claude_md.read_text()
        self.claude_md.write_text("above\n" + good.replace("MEMORY.md", "GONE.md") + "below\n")
        self.init()
        self.assertEqual(self.claude_md.read_text(), "above\n" + good + "below\n")

    def test_symlinked_config_stays_a_symlink(self):
        real = self.home / "dotfiles.md"
        real.write_text("mine\n")
        self.claude_md.symlink_to(real)
        self.init()
        self.assertTrue(self.claude_md.is_symlink())
        self.assertIn(IMPORTS[0], real.read_text())

    def test_bad_config_is_refused_before_any_change(self):
        cases = [
            (self.settings, "{not json"),
            (self.settings, "[]"),
            (self.settings, '{"permissions": {"allow": "x"}}'),
            (self.claude_md, "<!-- memory-extended:begin -->\nmine\n"),
        ]
        for path, content in cases:
            for args in ([], ["--uninstall"]):
                with self.subTest(content=content, args=args):
                    path.write_text(content)
                    before = self.files()
                    self.assertIn("nothing was changed", self.init(*args, ok=False).stderr)
                    self.assertEqual(self.files(), before)
                    path.unlink()

    def test_unknown_argument_changes_nothing(self):
        self.init("--unistall", ok=False)
        self.assertEqual(self.files(), {})


if __name__ == "__main__":
    unittest.main()
