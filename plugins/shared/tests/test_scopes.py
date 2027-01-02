import fcntl
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

SHARED = Path(__file__).resolve().parent.parent
# In front of the folder that the tests start in, where `scopes` is the folder of that name, which is empty to Python.
sys.path.insert(0, str(SHARED / "scopes"))
import scopes

COMMAND = SHARED / "bin" / "scopes"


class HomeTest(unittest.TestCase):
    """A temporary home directory with two projects, and a way to run commands in them."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve() / "home [1]"  # macOS temp directories are symlinks
        self.list = self.home / ".orchestrator" / "scopes.json"
        self.house, self.shop = self.home / "house", self.home / "shop"
        for folder in (self.home, self.house, self.shop):
            folder.mkdir()
        self.env = {**os.environ, "HOME": str(self.home), "PYTHONDONTWRITEBYTECODE": "1"}
        self.env.pop("CLAUDE_PROJECT_DIR", None)

    def run_command(self, *command, exit=0, cwd=None, **env):
        """What the command printed."""
        done = subprocess.run(command, env={**self.env, **env}, cwd=cwd or self.house, capture_output=True,
                              encoding="utf-8")
        self.assertNotIn("Traceback", done.stderr)
        self.assertEqual(done.returncode, exit, done.stdout + done.stderr)
        return done.stdout + done.stderr


class ScopesTest(HomeTest):
    def scopes(self, *args, **options):
        return self.run_command(sys.executable, str(COMMAND), *args, **options)

    def write(self, text):
        """Puts the list there by hand."""
        self.list.parent.mkdir(exist_ok=True)
        self.list.write_text(text)

    def test_what_a_scope_looks_like(self):
        for one, other in (("Club", "club"), ("cafe\u0301", "caf\u00e9"), ("/x/", "/x")):
            with self.subTest(one):
                self.assertEqual(scopes.key(one), scopes.key(other))
                self.assertIsNotNone(scopes.key(one))
        for text in ("a,b", "a/b", "-x", "two words", "(x)", "...", ""):
            with self.subTest(text):
                self.assertIsNone(scopes.key(text))

    def test_what_a_line_has(self):
        for text, parts in (("club", ("club", None)), ("club (mine)", ("club", "mine")), ("", ("", None)),
                            ("/app (1)", ("/app (1)", None))):
            with self.subTest(text):
                self.assertEqual(scopes.split(text), parts)

    def test_cover_and_uncover(self):
        self.assertEqual(self.scopes("cover", "Club", "garden"), f"{self.house} covers: its own, club, garden\n")
        self.assertEqual(self.scopes(cwd=self.shop),
                         f"{self.shop} covers: its own\nOther projects also cover: club, garden\n")
        self.assertEqual(self.scopes("uncover", "CLUB"), f"{self.house} covers: its own, garden\n")
        self.assertEqual(json.loads(self.list.read_text()), {str(self.house): ["garden"]})

    def test_the_scopes_in_use(self):
        self.scopes("cover", "personal")
        self.scopes("cover", "club", cwd=self.shop)
        todos = self.home / ".orchestrator" / "memory-extended" / "todos"
        todos.mkdir(parents=True)
        for name, text in {
            "weed.md": "# Weed the beds\n\n- Scope: garden\n",
            "prune.md": "# Prune the roses\n- scope: Garden (shared)\n- Scope: orchard\n",
            "mow.md": "# Mow the lawn\n- Scope: garden\n- Done: 2026-11-02\n",
            "x-ray.md": "# Fetch the x-ray\n- Scope: clinic\n- Done: no\n\n## Notes\n- Scope: attic\n- Done: 2026-11-02\n",
            "passport.md": "# Renew the passport\n- Scope: personal\n",
            "hall.md": "# Book the hall\n- Scope: club\n",
            "till.md": f"# Count the till\n- Scope: {self.shop}\n",
            "comma.md": "# Ask around\n- Scope: a, b\n",
            ".draft.md": "# Sweep\n- Scope: cellar\n",
        }.items():
            (todos / name).write_text(text)
        (todos / "bread.md").write_bytes(b"# Caf\xe9 order\n- Scope: bakery\n")  # not UTF-8
        (todos / "gone.md").symlink_to(self.home / "nothing")
        self.assertEqual(self.scopes(), (
            f"{self.house} covers: its own, personal\n"
            "Other projects also cover: club\n"
            "In use, and no project covers them: bakery (1 todo), clinic (1 todo), garden (2 todos), orchard (1 todo)\n"))

    def test_before_anything_is_saved(self):
        self.assertEqual(self.scopes(), f"{self.house} covers: its own\n")
        self.assertEqual(sorted(self.home.iterdir()), [self.house, self.shop])

    def test_only_the_user_can_read_the_list(self):
        self.scopes("cover", "club")
        self.assertEqual(self.list.stat().st_mode & 0o777, 0o600)
        self.list.chmod(0o644)
        self.scopes("cover", "garden")
        self.assertEqual(self.list.stat().st_mode & 0o777, 0o600)

    def test_a_damaged_list_is_reported_and_kept(self):
        for text in ("{", "[]", '{"/x": "club"}', '{"/x": [1]}', '{"/x": ["a, b"]}', '{"x": ["club"]}'):
            with self.subTest(text):
                self.write(text)
                for args in ([], ["cover", "garden"]):
                    self.assertIn(f"scopes: can't read {self.list} (", self.scopes(*args, exit=1))
                self.assertEqual(self.list.read_text(), text)

    def test_what_is_refused(self):
        self.write('{"/x": ["club"]}')
        for args, message in ((["cover", "garden", "two words"],
                               '"two words" doesn\'t look like a scope; use one word, such as club'),
                              (["uncover", "club", "garden"], "this project doesn't cover club, garden")):
            with self.subTest(args):
                self.assertEqual(self.scopes(*args, exit=1), f"scopes: {message}\n")
        self.assertEqual(self.list.read_text(), '{"/x": ["club"]}')
        self.scopes("cover", exit=2)

    def test_two_can_cover_at_once(self):
        self.list.parent.mkdir()
        folder = os.open(self.list.parent, os.O_RDONLY)
        self.addCleanup(os.close, folder)
        fcntl.flock(folder, fcntl.LOCK_EX)
        running = [subprocess.Popen([sys.executable, str(COMMAND), "cover", scope], env=self.env, cwd=self.house,
                                    stdout=subprocess.DEVNULL) for scope in ("garden", "office")]
        time.sleep(1)
        self.assertEqual([process.poll() for process in running], [None, None])
        fcntl.flock(folder, fcntl.LOCK_UN)
        self.assertEqual([process.wait() for process in running], [0, 0])
        self.assertEqual(self.scopes(), f"{self.house} covers: its own, garden, office\n")


if __name__ == "__main__":
    unittest.main()
