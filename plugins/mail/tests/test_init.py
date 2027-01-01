import json
import re

from home import PASSWORD, MailTest
from rules import parse


class InitTest(MailTest):
    def init(self, *args, exit=0, **more):
        done = self.run_command("mail-init", *args, **more)
        self.assertEqual(done.returncode, exit, done.stdout + done.stderr)
        return done.stdout + done.stderr

    def config(self):
        return json.loads((self.store / "config.json").read_text())

    def test_hosts_and_names(self):
        self.init("you@icloud.com", "you@me.com", "you@mac.com", "you@gmail.com")
        self.init("you@club.example", "--host", "imap.club.example:1993")
        self.assertEqual([(a["name"], a["address"], a["host"]) for a in self.config()["accounts"]], [
            ("icloud", "you@icloud.com", "imap.mail.me.com"), ("you@me.com", "you@me.com", "imap.mail.me.com"),
            ("you@mac.com", "you@mac.com", "imap.mail.me.com"), ("gmail", "you@gmail.com", "imap.gmail.com"),
            ("club.example", "you@club.example", "imap.club.example:1993")])

    def test_wrong_usage_writes_nothing(self):
        for args, error in [(["you@icloud.com", "you@club.example"], "the server of club.example isn't known"),
                            (["you@icloud.com", "you@gmail.com", "--host", "imap.example"], "one address at a time"),
                            (["you"], "isn't an email address"), ([], "one or more addresses"),
                            (["you@club.example", "--host", "imap.example:x"], "isn't a host"),
                            (["you@gmail.com", "--uninstall"], "--uninstall alone"),
                            (["you@gmail.com", "--stop"], "--stop or --uninstall alone"),
                            (["--start", "--stop"], "don't go together"),
                            (["you@gmail.com", "--start", "--host", "imap.example"], "don't go together")]:
            with self.subTest(args):
                self.assertIn(error, self.init(*args, exit=2))
                self.assertFalse(self.store.exists())

    def test_running_it_again_keeps_what_is_there(self):
        self.init("you@gmail.com")
        rules, errors = parse((self.store / "rules.md").read_text())
        self.assertEqual((errors, [(rule.name, rule.do) for rule in rules]), ([], [("Everything else", ("flag",))]))
        self.write("rules.md", "## Mine\n- From: @club.example\n- Do: keep\n")
        config = self.config()
        config["accounts"][0].update(name="post", started="2027-01-09")
        config.update(model="another", later="kept")
        self.write("config.json", json.dumps(config))
        self.init("You@Gmail.com", "you@icloud.com")
        config["accounts"].append({"name": "icloud", "address": "you@icloud.com", "host": "imap.mail.me.com"})
        self.assertEqual(self.config(), config)
        self.assertEqual((self.store / "rules.md").read_text(), "## Mine\n- From: @club.example\n- Do: keep\n")

    def test_a_server_can_be_corrected(self):
        self.init("you@club.example", "--host", "imap.clbu.example")
        self.assertIn("club.example (imap.club.example)", self.init("You@club.example", "--host", "imap.club.example"))
        self.assertIn("club.example (imap.club.example)", self.init("you@club.example"))
        self.assertEqual(self.config()["accounts"],
                         [{"name": "club.example", "address": "you@club.example", "host": "imap.club.example"}])

    def test_a_damaged_config_is_left_alone(self):
        for damaged in ("{", "[]", '{"accounts": [{"name": "post"}]}', '{"accounts": [], "model": 5}'):
            with self.subTest(damaged):
                self.write("config.json", damaged)
                self.assertIn("config.json", self.init("you@gmail.com", exit=1))
                self.assertEqual((self.store / "config.json").read_text(), damaged)
                self.assertFalse((self.store / "rules.md").exists())

    def test_others_cannot_read_the_files(self):
        self.store.mkdir(parents=True, mode=0o755)
        self.init("you@gmail.com")
        self.serve()
        self.write("rules.md", "## Rest\n- Do: flag\n\nAnything.\n")
        self.init("you@icloud.com")
        self.add()
        self.keychain(items={"you@example.com": PASSWORD})
        self.inbox("try", exit=1)
        self.assertEqual({path.name: oct(path.stat().st_mode & 0o777) for path in
                          (self.store, self.store / "config.json", self.store / "answers.jsonl")},
                         {"mail": "0o700", "config.json": "0o600", "answers.jsonl": "0o600"})

    def test_the_user_enters_the_password(self):
        output = self.init("o'neil@club.example", "--host", "imap.club.example")
        command = re.search(r"^ +(security .*)$", output, re.M)[1]
        self.assertEqual(command,
                         """security add-generic-password -U -s orchestrator-mail -a 'o'"'"'neil@club.example' -w""")
        self.assertIn("https://account.apple.com", self.init("you@icloud.com"))
        self.assertIn("https://myaccount.google.com/apppasswords", self.init("you@gmail.com"))
        self.assertEqual(self.recorded("security.jsonl"), [])

    def test_uninstall(self):
        self.init("you@gmail.com")
        for name in ("answers.jsonl", "draft.md", "mail.json", "mail.json.tmp", "senders.json", "senders.json.tmp",
                     "apply.json", "sent.jsonl", "log.jsonl"):
            self.write(name, "")
        self.write("outbox/4c1f9a.json", "{}")
        self.keychain(items={"you@gmail.com": PASSWORD, "gone@example.com": PASSWORD})
        self.assertIn("Removed 2 passwords from the keychain.\n", self.init("--uninstall"))
        self.assertEqual(json.loads((self.home / "keychain.json").read_text())["items"], {})
        self.assertEqual(sorted(path.name for path in self.store.iterdir()), ["log.jsonl", "rules.md"])

    def test_uninstall_when_the_keychain_refuses(self):
        self.init("you@gmail.com")
        self.keychain(items={"you@gmail.com": PASSWORD}, fail="locked")
        output = self.init("--uninstall", exit=1)
        self.assertIn('"orchestrator-mail"', output)
        self.assertIn("User interaction is not allowed", output)
        self.assertEqual([path.name for path in self.store.iterdir()], ["rules.md"])
