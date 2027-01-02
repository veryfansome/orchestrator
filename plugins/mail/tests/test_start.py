import fcntl
import json
import os
import plistlib
import shutil
import subprocess
from pathlib import Path

from home import CERTIFICATE, PASSWORD, PLUGIN, MailTest

SALE = "## Sale\n- Subject: sale\n- Do: filter\n"


class StartTest(MailTest):
    """In a small repo that has the plugin on `main`, and another version checked out on a branch."""

    def setUp(self):
        super().setUp()
        self.serve("work", "you")
        self.write("rules.md", SALE)
        self.repo = self.home / "clone"
        self.plugin = self.repo / "plugins" / "mail"
        for folder in ("mail/bin", "mail/lib", "shared"):
            shutil.copytree(PLUGIN.parent / folder, self.repo / "plugins" / folder, symlinks=True,
                            ignore=shutil.ignore_patterns("__pycache__"))
        (self.plugin / "README.md").write_text("Read me.\n")
        self.git("init", "--quiet", "--initial-branch=main")
        self.commit("First")
        self.git("checkout", "--quiet", "-b", "work")
        for name in ("lib/words.py", "../shared/job/folder.py"):
            self.change(name, "# checked out\n")
        self.app = self.store / "app"
        self.plist = self.home / "Library" / "LaunchAgents" / "io.github.veryfansome.orchestrator.mail.plist"

    def git(self, *args):
        subprocess.run(["/usr/bin/git", "-c", "user.name=Ann", "-c", "user.email=ann@example.org", *args], cwd=self.repo,
                       env=self.environment(), check=True, capture_output=True)

    def commit(self, message):
        self.git("add", ".")
        self.git("commit", "--quiet", "-m", message)

    def change(self, name, more):
        with open(self.plugin / name, "a") as f:
            f.write(more)

    def change_main(self, name, more):
        self.git("stash")
        self.git("checkout", "--quiet", "main")
        self.change(name, more)
        self.commit("Change")
        self.git("checkout", "--quiet", "work")
        self.git("stash", "pop")

    def init(self, *args, exit=0, **more):
        done = self.run_command("mail-init", *args, **more)
        self.assertEqual(done.returncode, exit, done.stdout + done.stderr)
        if "--start" in args and self.store.exists():
            with open(self.store / "lock", "a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)  # the job's first run can still be writing
        return done.stdout + done.stderr

    def launchd(self, **state):
        (self.home / "launchctl.json").write_text(json.dumps(state))

    def loaded(self):
        return json.loads((self.home / "launchctl.json").read_text())["loaded"]

    def started(self):
        return {account["name"]: account.get("started") for account in
                json.loads((self.store / "config.json").read_text())["accounts"]}

    def test_the_job_runs_what_is_on_main(self):
        self.add("Before the start sale", hours=0.1)
        output = self.init("--start", "You@example.com")
        self.assertRegex(output, r"Ready\. The job runs the plugin as it is on main \([0-9a-f]+ of \d{4}-\d\d-\d\d\)\.")
        self.assertIn("/reload-plugins", output)
        for name in ("words.py", "folder.py"):
            self.assertNotIn("# checked out", (self.app / "lib" / name).read_text())
        self.assertEqual([path.name for path in self.store.glob("app*")], ["app"])
        self.assertEqual((self.state()["checked"], self.state()["error"]), (self.state()["tried"], None))
        self.assertEqual((self.started()["work"], self.state("work"), self.there("Filtered")), (None, {}, []))
        with open(self.plist, "rb") as f:
            job = plistlib.load(f)
        self.assertEqual(job, {
            "Label": "io.github.veryfansome.orchestrator.mail", "StartInterval": 600, "RunAtLoad": True,
            "ProgramArguments": ["/usr/bin/python3", str(self.app / "bin" / "inbox"), "run"],
            "StandardErrorPath": str(self.store / "job.err"),
            "EnvironmentVariables": {"PATH": f"{PLUGIN / 'tests' / 'stand-ins'}:/usr/bin:/bin:/usr/sbin:/sbin",
                                     "SSL_CERT_FILE": str(CERTIFICATE)}})
        self.assertEqual(self.loaded(), job["Label"])

    def test_starting_again(self):
        self.init("--start", "you@example.com")
        self.server.passwords["work@example.com"] = "another"  # it isn't started, so that isn't in the way
        config = json.loads((self.store / "config.json").read_text())
        config["accounts"][1]["started"] = "2027-01-02T09:00:00+00:00"
        self.write("config.json", json.dumps(config))
        self.set_state(refused=True, tried=0.1)
        self.launchd(loaded="io.github.veryfansome.orchestrator.mail", refuse=1)
        self.change_main("lib/words.py", "# newer\n")
        self.assertIn("Ready.", self.init("--start"))
        self.assertEqual(self.started(), {"work": None, "you": "2027-01-02T09:00:00+00:00"})
        self.assertIn("# newer", (self.app / "lib" / "words.py").read_text())
        self.assertIs(self.state()["refused"], False)
        self.server.passwords["work@example.com"] = PASSWORD
        self.init("--start", "work@example.com")
        self.assertEqual(self.started()["you"], "2027-01-02T09:00:00+00:00")
        self.assertIsNotNone(self.started()["work"])
        self.assertIn("checked", self.state("work"))

    def test_a_new_copy_that_does_not_work_changes_nothing(self):
        self.init("--start", "you@example.com")

        def everything():
            return {str(path.relative_to(self.home)): path.read_bytes() for folder in (self.store, self.plist.parent)
                    for path in folder.rglob("*") if path.is_file() and path.suffix != ".pyc" and path.name != "lock"}
        before = everything()
        self.server.passwords["work@example.com"] = "another"
        output = self.init("--start", "work@example.com", exit=1)
        self.assertIn(f"work (localhost:{self.server.port}): the server refused the password", output)
        self.assertIn("Nothing was changed", output)
        self.assertIn('take its "started" out of', output)
        self.assertEqual(everything(), before)
        self.server.passwords["work@example.com"] = PASSWORD
        self.change_main("lib/judge.py", "raise SystemExit('broken')\n")
        self.assertIn("Nothing was changed", self.init("--start", "work@example.com", exit=1))
        self.assertEqual(everything(), before)

    def test_what_it_needs(self):
        self.assertIn("name one: mail-init --start <address>", self.init("--start", exit=1))
        self.assertIn("ann@example.org isn't set up", self.init("--start", "ann@example.org", exit=1))
        self.git("branch", "--move", "main", "trunk")
        self.assertIn("a branch called main", self.init("--start", "you@example.com", exit=1))
        shutil.rmtree(self.repo / ".git")
        self.assertIn("isn't in a clone", self.init("--start", "you@example.com", exit=1))
        self.assertEqual((self.started()["you"], self.recorded("launchctl.jsonl")), (None, []))

    def test_a_job_that_does_not_work(self):
        self.launchd(breaks=" ")
        output = self.init("--start", "you@example.com", exit=1, INBOX_START_SECONDS="0.5")
        self.assertIn("the first run isn't done yet. `inbox status` says later how it went", output)
        self.launchd(breaks="python3: can't open file 'inbox'")
        output = self.init("--start", "you@example.com", exit=1, INBOX_START_SECONDS="0.5")
        self.assertIn("the first run isn't done yet. It said: python3: can't open file 'inbox'", output)
        self.assertNotIn("Ready", output)
        self.launchd()
        # The check signs in, and the job then finds another password.
        self.server.happens["LOGIN"] = lambda _: "NO not again" if len(self.logins()) > 1 else None
        self.server.commands.clear()
        output = self.init("--start", exit=1)
        self.assertIn("the first run had trouble. you: the server refused the password (not again)", output)
        self.assertNotIn("Ready", output)

    def test_a_job_that_worked_before_and_does_not_any_more(self):
        self.init("--start", "you@example.com")
        self.launchd(loaded="io.github.veryfansome.orchestrator.mail", breaks="python3: can't open file 'inbox'")
        output = self.init("--start", exit=1, INBOX_START_SECONDS="0.5")
        self.assertIn("the first run isn't done yet. It said: python3: can't open file 'inbox'", output)
        self.assertNotIn("Ready", output)

    def test_the_job_finds_claude_by_its_link(self):
        links = self.home / "links"
        links.mkdir()
        for command in (PLUGIN / "tests" / "stand-ins").iterdir():
            (links / command.name).symlink_to(command)
        self.init("--start", "you@example.com", PATH=f"{links}:/usr/bin:/bin")
        with open(self.plist, "rb") as f:
            self.assertEqual(plistlib.load(f)["EnvironmentVariables"]["PATH"], f"{links}:/usr/bin:/bin:/usr/sbin:/sbin")

    def logins(self):
        return [command for command in self.server.commands if command.startswith("LOGIN")]

    def test_which_copy_answers(self):
        self.init("--start", "you@example.com")
        marker = 'import sys\nprint("the copy, with Python", sys.version_info[1])\n'
        words = self.app / "lib" / "words.py"
        words.write_text(marker + words.read_text())
        python = subprocess.run(["/usr/bin/python3", "-c", "import sys; print(sys.version_info[1])"], text=True,
                                capture_output=True).stdout
        self.assertIn(f"the copy, with Python {python}", self.inbox("log"))
        self.assertNotIn("the copy", self.inbox("log", INBOX_FROM_CLONE="1"))
        self.assertNotIn("the copy", self.inbox("notice"))

    def test_an_older_copy_is_noticed(self):
        self.init("--start", "you@example.com")
        self.assertEqual(self.inbox("notice"), "Nothing is wrong with mail.\n")
        for name in ("README.md", "../shared/scopes/scopes.py"):  # the job runs neither
            self.change_main(name, "# More.\n")
            self.assertEqual(self.inbox("notice"), "Nothing is wrong with mail.\n")
        for name in ("lib/words.py", "bin/inbox", "../shared/job/folder.py"):
            self.change_main(name, "# newer\n")
            for command in ("notice", "status"):  # `status` is answered by the job's copy, which is in no repo
                self.assertIn("Mail: the job runs an older copy of the plugin.", self.inbox(command))
            self.init("--start")
            self.assertEqual(self.inbox("notice"), "Nothing is wrong with mail.\n")
            self.assertNotIn("older copy", self.inbox("status"))

    def test_stop(self):
        self.init("--start", "you@example.com")
        with open(self.store / "lock", "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.assertIn("Stopped.", self.init("--stop", INBOX_LOCK_SECONDS="1"))
        self.assertEqual((self.loaded(), self.plist.exists(), self.app.exists()), (None, False, True))
        self.assertIn("The job is stopped, so nothing applies these rules. mail-init --start goes on.\n", self.inbox("try"))
        self.init("--start")
        self.assertIn("The job applies rules.md to new mail of you, and not of work.", self.inbox("try"))

    def test_uninstall(self):
        self.init("--start", "you@example.com")
        self.inbox("try")
        for name in ("log.jsonl", "my-draft.md", "noticed.json", "state.json.tmp", "app.old/old"):
            self.write(name, "")
        done = subprocess.run([str(self.app / "bin" / "mail-init"), "--uninstall"], env=self.environment(), text=True,
                              capture_output=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("Removed 2 passwords from the keychain.\n", done.stdout)
        self.assertEqual(sorted(os.listdir(self.store)), ["log.jsonl", "my-draft.md", "rules.md"])
        self.assertEqual((self.loaded(), self.plist.exists()), (None, False))
