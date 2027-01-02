"""Files from the Mac for an email: which one is meant, how the user sees it, what goes along, and what can't."""
import os
import tempfile
import unicodedata
import unittest
from pathlib import Path
from unittest import mock

import home  # which makes the plugin's own modules known
import files
from message import whole
from store import Trouble

NO_LIMIT = float("inf")


class FilesTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        patch = mock.patch.dict(os.environ, HOME=str(self.home))
        patch.start()
        self.addCleanup(patch.stop)

    def file(self, name, data=b"x"):
        path = self.home / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return str(path)

    def refused(self, why, *names, most=NO_LIMIT):
        with self.assertRaises(Trouble) as caught:
            files.read(names, most)
        self.assertEqual(str(caught.exception), why)

    def names(self, parts):
        return [name for part in parts for name, _ in whole(part.as_bytes()).files]

    def test_what_goes_along(self):
        """Each file once, as it is, and where it really is for the user."""
        data = bytes(range(256)) * 9
        one, other = self.file("Documents/form.pdf", data), self.file("Downloads/form.pdf", b"another")
        (self.home / "the form").symlink_to(one)
        with tempfile.TemporaryDirectory(prefix=self.home.name, dir=self.home.parent) as tmp:
            outside = Path(tmp).resolve() / "map.png"
            outside.write_bytes(b"png")
            said, parts = files.read(["~/Documents/form.pdf", other, one, "~/the form", "~/x/../Downloads/form.pdf",
                                      str(outside)], NO_LIMIT)
            self.assertEqual(said, ["~/Documents/form.pdf", "~/Downloads/form.pdf", str(outside)])
        self.assertEqual(self.names(parts), ["form.pdf", "form.pdf", "map.png"])
        self.assertEqual([part.get_payload(decode=True) for part in parts], [data, b"another", b"png"])
        self.assertEqual(files.read([], 0), ([], []))

    def test_its_name(self):
        """On one line, with one character for a letter and its accent. Nothing in it can pass for more than a name."""
        for name, seen in (
                (unicodedata.normalize("NFD", "Café.pdf"), "Café.pdf"), ('a "b", c; d=.pdf', 'a "b", c; d=.pdf'),
                ("a\nFile from the Mac: b.pdf", "a File from the Mac: b.pdf"), ("a\u202efdp.exe", "afdp.exe"),
                ("請求書.pdf", "請求書.pdf"), ("é" * 100, "é" * 100)):
            path = self.file(name)
            said, parts = files.read([path], NO_LIMIT)
            self.assertEqual((said, self.names(parts)), ([f"~/{seen}"], [seen]))
            os.remove(path)

    def test_a_path_as_the_user_sees_it(self):
        """The space in front of "PM" is another character, and looks like any other. When it's one of two, nobody knows
        which."""
        for name in ("Screenshot 2027-01-01 at 5.28.03\u202fPM.png", "Invoice  2026.pdf",
                     unicodedata.normalize("NFD", "Café.txt"), "x y.txt", "x  y.txt"):
            self.file(f"Desktop/{name}")
        for name in ("Screenshot 2027-01-01 at 5.28.03 PM.png", "Invoice 2026.pdf", "Café.txt", "x y.txt"):
            self.assertEqual(files.read([f"~/Desktop/{name}"], NO_LIMIT)[0], [f"~/Desktop/{name}"])
        for name in ("Desktop/x   y.txt", "Desktop/none.txt", "nowhere/none.txt"):
            self.refused(f"~/{' '.join(name.split())} can't be read: No such file or directory", f"~/{name}")

    def test_what_cannot_go_along(self):
        """It's said before any of them is read."""
        self.file("form.pdf")
        self.file("empty.txt", b"")
        self.file("Photos/one.png")
        os.mkfifo(self.home / "pipe")
        os.chmod(self.file("locked.pdf"), 0)
        long = self.file("é" * 120 + ".pdf")
        longer = self.file("本" * 80 + "é" * 40)
        with mock.patch.object(files, "part", side_effect=AssertionError("read")):
            for name, why in (
                    ("gone.pdf", "~/gone.pdf can't be read: No such file or directory"),
                    ("Photos", "~/Photos is a folder. Compress it in the Finder, and attach the .zip"),
                    ("pipe", "~/pipe isn't a file"), ("empty.txt", "~/empty.txt is empty"),
                    (longer, f"The name of ~/{os.path.basename(longer)} is too long for an email. Give it a shorter "
                             "one")):
                self.refused(why, "~/form.pdf", os.path.join("~", name))
        self.refused("~/locked.pdf can't be read: Permission denied", "~/locked.pdf")
        self.assertEqual(len(files.read([long], NO_LIMIT)[1]), 1)

    def test_what_is_too_large(self):
        """It's known before the files are opened."""
        for name in ("one.zip", "two.zip"):
            os.chmod(self.file(name, b"x" * 2_000_000), 0)
        self.refused("~/one.zip and ~/two.zip would be 4.0 MB, and your mail server takes emails of 3.9 MB, in which "
                     "files take a third more. A link can go out instead", "~/one.zip", "~/two.zip", most=3_900_000)
        self.refused("~/one.zip can't be read: Permission denied", "~/one.zip", "~/two.zip", most=4_000_000)
