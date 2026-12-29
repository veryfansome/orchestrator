"""A temporary home directory, and ways to run the command and the hooks in it.

Import this before anything of the plugin. It sets HOME as its first act, so that test code can't reach the files of the
person who runs it, however it was started.
"""
import atexit
import os
import tempfile

nobody = tempfile.TemporaryDirectory()
atexit.register(nobody.cleanup)
os.environ.update(HOME=nobody.name, CLAUDE_PLUGIN_DATA=os.path.join(nobody.name, "data"))

import json
import pwd
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

REAL = Path(pwd.getpwuid(os.getuid()).pw_dir) / ".orchestrator"
if sys.platform == "darwin" and os.access(REAL, os.W_OK):
    sys.exit(f"{REAL} can be written to from here. Start the tests with plugins/history/tests/run")

PLUGIN = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLUGIN / "lib"))
import repo

HOOKS = json.loads((PLUGIN / "hooks" / "hooks.json").read_text())["hooks"]
MAIL_LOG = '{"id": 1, "subject": "The ladder"}\n{"id": 2, "subject": "Winter raffle"}\n'


class HistoryTest(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.store = self.home / ".orchestrator"
        self.history = self.home / ".local" / "share" / "orchestrator-history"
        self.data = self.home / "data"
        self.front = self.home / "bin"  # what comes first on the PATH
        self.front.mkdir()
        self.script("python3", f'exec "{sys.executable}" "$@"')  # so that the hooks run the Python of the tests
        environment = mock.patch.dict(os.environ, {
            "HOME": str(self.home), "CLAUDE_PLUGIN_DATA": str(self.data), "CLAUDE_PLUGIN_ROOT": str(PLUGIN),
            "PATH": f"{self.front}:{os.environ['PATH']}", "TZ": "Asia/Tokyo", "PYTHONDONTWRITEBYTECODE": "1"})
        environment.start()
        self.addCleanup(environment.stop)
        time.tzset()
        self.addCleanup(os.umask, os.umask(0o022))

    def script(self, name, text):
        path = self.front / name
        path.write_text(f"#!/bin/sh\n{text}\n")
        path.chmod(0o755)

    def git_that(self, does, command):
        """Put a git first on the PATH that does this for one of its commands, and the usual for the others."""
        real = subprocess.run(["/bin/sh", "-c", "command -v git"], capture_output=True, text=True,
                              env={**os.environ, "PATH": os.environ["PATH"].partition(":")[2]}).stdout.strip()
        self.script("git", f'for word in "$@"; do\n    if [ "$word" = {command} ]; then\n        {does}\n    fi\ndone\n'
                           f'exec "{real}" "$@"')

    def write(self, path, content):
        """Write files below ~/.orchestrator/ the way other programs do, with their own modes."""
        path = self.store / path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content if isinstance(content, bytes) else content.encode())
        return path

    def fill(self):
        """A store with something of everything."""
        for path, content in {
                "mail/rules.md": "## Parcels\n- Do: filter\n", "mail/config.json": '{"accounts": []}\n',
                "mail/log.jsonl": MAIL_LOG, "mail/state.json": "{}", "memory-extended/MEMORY.md": "- [One](one.md)\n",
                "memory-extended/one.md": "One\n", "memory-extended/people/dana-whitlock.md": "# Dana Whitlock\n",
                "memory-extended/people/priya-natarajan.md": "# Priya Natarajan\n",
                "memory-extended/todos/ladder.md": "# Return the ladder\n"}.items():
            self.write(path, content)

    def there(self):
        """What is on the disk: path to bytes."""
        return {str(path.relative_to(self.store)): path.read_bytes()
                for path in self.store.rglob("*") if path.is_file()}

    def versions(self, *args, exit=0, **variables):
        """What `versions` prints, or fails with."""
        done = subprocess.run([sys.executable, str(PLUGIN / "bin" / "versions"), *map(str, args)], cwd=self.home,
                              env={**os.environ, **variables}, capture_output=True, timeout=60)
        printed = (done.stdout + done.stderr).decode("utf-8", "surrogateescape")
        self.assertEqual(done.returncode, exit, printed)
        return printed

    def run_hooks(self, name, session="a", fields=(), **variables):
        """What the commands that hooks.json has for an event end with and print."""
        event = json.dumps({"session_id": session, "hook_event_name": name, **dict(fields)})
        return [subprocess.run(["/bin/sh", "-c", hook["command"]], input=event, text=True, capture_output=True,
                               timeout=60, cwd=self.home, env={**os.environ, **variables})
                for entry in HOOKS.get(name, []) for hook in entry["hooks"]]

    def event(self, name="UserPromptSubmit", session="a", fields=(), **variables):
        """What a session is told at an event: the JSON, or {}."""
        said = {}
        for done in self.run_hooks(name, session, fields, **variables):
            self.assertEqual((done.returncode, done.stderr), (0, ""))
            said.update(json.loads(done.stdout or "{}"))
        return said

    def said(self, *args, **more):
        """What the user is told at an event."""
        return self.event(*args, **more).get("systemMessage", "")

    def saved(self, days_ago=0.0):
        """Save in this process, as if it were so many days ago."""
        with mock.patch("time.time", return_value=time.time() - days_ago * 86400):
            return repo.save()

    def newest(self):
        return repo.newest().id
