"""Which files are kept."""
import os
import re
from unittest import mock

from home import PLUGIN, HistoryTest
import files

# Each file that the READMEs of the other plugins name below ~/.orchestrator/, and whether it's kept. When a README
# has a new one, decide in lib/files.py, and then add it here.
KEPT = {
    "mail/rules.md": True, "mail/draft.md": True, "mail/config.json": True, "mail/log.jsonl": True,
    "mail/mail.json": False, "mail/senders.json": False, "mail/answers.jsonl": False, "mail/apply.json": False,
    "mail/state.json": False, "mail/noticed.json": False, "mail/job.err": False, "mail/lock": False, "mail/app/": False,
    "mail/outbox/": False, "mail/sent.jsonl": False,
    "memory-extended/MEMORY.md": True, "memory-extended/<memory>.md": True, "memory-extended/people/": True,
    "memory-extended/orgs/": True, "memory-extended/todos/": True, "memory-extended/usage.json": True,
    "memory-extended/session-pointers/": False, "memory-extended/.index.sqlite3": False,
    "memory-extended/browse.html": False,
    "calendar/calendars.md": True, "scopes.json": True}


def in_trees(text):
    """The paths below ~/.orchestrator/ in the trees of a README."""
    found, folder = [], None
    for line in text.splitlines():
        if line.startswith(("│", "    ")):
            continue  # below a folder of the tree, which is kept or not as a whole
        if not line.startswith(("├── ", "└── ")):
            top = re.match(r"~/\.orchestrator/(\S+/)?$", line)
            folder = top and (top[1] or "")
        elif folder is not None:
            found.append(folder + line[4:].split()[0])
    return found


class KeptTest(HistoryTest):
    def test_a_tree_goes_on_after_what_is_below_a_folder(self):
        tree = "~/.orchestrator/x/\n├── days/   one each\n│   └── one.md\n└── x.db\n\n└── no\n"
        self.assertEqual(in_trees(tree), ["x/days/", "x/x.db"])
        self.assertEqual(in_trees("~/.orchestrator/\n└── list.json   one for all\n" + tree),
                         ["list.json", "x/days/", "x/x.db"])

    def test_what_the_readmes_name_is_sorted(self):
        named = [path for readme in PLUGIN.parent.glob("*/README.md")
                 for path in in_trees(readme.read_text(encoding="utf-8"))]
        self.assertGreater(len(named), 15)
        self.assertEqual(sorted(named), sorted(KEPT))
        for path in named:
            self.write(f"{path}something.md" if path.endswith("/") else path, "text")
        found = files.read()
        for path in named:
            with self.subTest(path):
                self.assertEqual(any(name == path or files.is_below(name, path.rstrip("/")) for name in found.contents),
                                 KEPT[path])
                self.assertEqual(path in found.left_out, not KEPT[path])

    def test_names(self):
        for path in ("mail/draft-2.md", "notes.md", "later/a/b.txt", "memory-extended/mail.md", "x/rules.md"):
            self.write(path, path)
        out = ["mail/notes.md", "x/.hidden", "x/a.md.tmp", "x/a.md~", "x/mail-old.json", "x/answers.jsonl.bak",
               "x/senders.json.bak", "x/sent.jsonl.bak", "x/outbox/"]
        for path in out:
            self.write(f"{path}4c1f9a.json" if path.endswith("/") else path, path)
        found = files.read()
        self.assertEqual(sorted(found.contents), [
            "later/a/b.txt", "mail/draft-2.md", "memory-extended/mail.md", "notes.md", "x/rules.md"])
        self.assertEqual(sorted(found.left_out), sorted(out))

    def test_links_are_followed_and_a_circle_ends(self):
        elsewhere = self.home / "dotfiles"
        (elsewhere / "orgs").mkdir(parents=True)
        (elsewhere / "note.md").write_text("elsewhere")
        (elsewhere / "orgs" / "gym.md").write_text("gym")
        self.write("mail/rules.md", "rules")
        self.write("mail/saved.txt", "text of a mail")
        self.write("memory-extended/people/dana.md", "dana")
        (self.store / "memory-extended" / "note.md").symlink_to(elsewhere / "note.md")
        (self.store / "memory-extended" / "orgs").symlink_to(elsewhere / "orgs")
        (self.store / "memory-extended" / "people" / "up").symlink_to(self.store)
        (self.store / "memory-extended" / "gone.md").symlink_to(self.home / "nothing")
        for name in ("a-link-to-mail", "z-link-to-mail"):  # one that sorts before mail/, and one after
            (self.store / name).symlink_to(self.store / "mail")
        found = files.read()
        self.assertEqual(found.contents, {
            "mail/rules.md": b"rules", "memory-extended/note.md": b"elsewhere", "memory-extended/orgs/gym.md": b"gym",
            "memory-extended/people/dana.md": b"dana"})
        self.assertEqual((found.unread, found.left_out), ({}, ["mail/saved.txt"]))

    def test_a_repo_is_kept_file_by_file_and_a_pipe_is_passed_over(self):
        self.write("memory-extended/.git/HEAD", "ref: refs/heads/main\n")
        self.write("memory-extended/one.md", "one")
        os.mkfifo(self.store / "memory-extended" / "pipe")
        with mock.patch.dict(os.environ, HISTORY_LIMIT_SECONDS="5"), files.limited():  # reading a pipe wouldn't end
            found = files.read()
        self.assertEqual(list(found.contents), ["memory-extended/one.md"])
        self.assertEqual(found.left_out, ["memory-extended/.git/", "memory-extended/pipe"])

    def test_what_cannot_be_kept_has_a_reason(self):
        self.write("a/fits.md", "12345")
        self.write("a/large.md", "123456")
        self.write("a/closed.md", "x").chmod(0)
        with mock.patch("files.LARGEST", 5):
            found = files.read()
        self.assertEqual(found.contents, {"a/fits.md": b"12345"})
        self.assertEqual(found.unread, {"a/large.md": "larger than 0 MB", "a/closed.md": "Permission denied"})

    def test_paths_as_typed(self):
        for text in ("mail/rules.md", "~/.orchestrator/mail/rules.md", str(self.store / "mail" / "rules.md"),
                     "./mail//rules.md", "mail/../mail/rules.md"):
            self.assertEqual(files.typed(text), "mail/rules.md", text)
        self.assertEqual(files.typed("memory-extended/people/"), "memory-extended/people")
        self.assertEqual([files.typed("~/.orchestrator/"), files.typed("."), files.typed("")], ["", "", ""])
        for text in ("../notes.md", "~/notes.md", "/etc/hosts", "~/.orchestrator-other/x"):
            with self.assertRaisesRegex(files.Trouble, r"isn't in ~/\.orchestrator/"):
                files.typed(text)
