"""How an email that is written here is built, read back and shown."""
import datetime
import email
import email.policy
import getpass
import random
import re
import socket
import unittest

import home  # which makes the plugin's own modules known
import letter
from home import UTC
from letter import Letter
from message import Message

DATE = datetime.datetime(2027, 1, 9, 14, 20, tzinfo=UTC)
LINE = "Sat, 09 Jan 2027 14:20:00 +0000"  # the same in a header
DANA, SAM = ("Dana Whitlock", "dana@example.org"), ("Sam Lee", "sam@mail.example")
QUOTE = letter.quote("Dana", "dana@example.org", DATE, "Can you come?\n\n> Or not?")


def made(**parts):
    return Letter(**{**dict(sender=("Priya Nair", "priya@example.com"), to=[DANA], cc=[], subject="Thursday",
                            text="Hi Dana,\n\nsee you on Thursday.", quote="", id=letter.new_id("priya@example.com")),
                     **parts})


def waiting(one, bcc=(), people=None):
    return {"raw": letter.build(one), "bcc": list(bcc), "own": len(one.text), "account": "icloud",
            "original": people and {"people": people}}


class BuildTest(unittest.TestCase):
    maxDiff = None

    def same(self, one, bcc=()):
        """What goes out, for Python's own parser, against the view and against the letter. That parser puts a space where
        an encoded name is broken into two words, against the standard, so spaces in names are left to `letter.read`."""
        def names(people):
            return [("".join(name.split()), address) for name, address in people]
        file = waiting(one, bcc)
        data = letter.complete(file["raw"], list(bcc), LINE)
        data.decode("ascii")  # so that no server needs an extension
        self.assertLess(max(map(len, data.split(b"\r\n"))), 998)
        self.assertLessEqual(max(map(len, re.findall(rb"=\?utf-8\?\S*", data)), default=0), 75)
        self.assertLessEqual(max(map(len, re.findall(rb"(?m)^(?:\S+:)? =\?utf-8\?\S*", data)), default=0), 76)
        found = email.message_from_bytes(data, policy=email.policy.default)
        view = letter.view(file, [])
        for name, people in (("To", one.to), ("Cc", one.cc), ("Bcc", [("", address) for address in bcc])):
            addresses = [(one.display_name, one.addr_spec) for one in found[name].addresses] if found[name] else []
            self.assertEqual(names(addresses), names(people))
            self.assertEqual([line for line in view.split("\n") if line.startswith(f"  {name}: ")], [
                f"  {name}: {address}" + (f'''  "{who.replace('"', "'")}"''' if who else "") for who, address in people])
        self.assertEqual(found["Subject"], one.subject)
        self.assertIn(f"\n  Subject: {one.subject}\n\n", view)
        self.assertEqual(found.get_content().replace("\r\n", "\n"), one.text + "\n")
        self.assertEqual(view.partition("\n\n")[2], "\n".join(f"  {line}" if line else "" for line in one.text.split("\n")))
        self.assertEqual(letter.read(file["raw"], file["own"]), one)
        self.assertEqual(letter.build(letter.read(file["raw"], file["own"])), file["raw"])

    def test_what_goes_out_is_what_is_shown(self):
        for case, parts, bcc in (
                ("Cc and Bcc", dict(cc=[SAM, ("", "tobias@example.net")]), ["x@example.net", "y@example.net"]),
                ("umlauts", dict(subject="Grüße aus Köln", to=[("Zoë Müller", "zoe@example.org")], text="Schöne Grüße"), ()),
                ("names", dict(to=[('Lee, Sam "Sammy" (home)', SAM[1]), ("dana@example.org", "x@evil.example")]), ()),
                ("emoji", dict(subject="😀 👩‍👩‍👧", text="日本語 😀", sender=("Priya 😀", "priya@example.com")), ()),
                ("dots", dict(text=".\n..\n.x\nFrom here on"), ()),
                ("long lines", dict(text="word " * 480 + "end", subject="long words " * 30 + "end"), ()),
                ("long and encoded", dict(text="wörd " * 480 + "end", subject="a wörd" * 50), ()),
                ("no subject", dict(subject=""), ())):
            with self.subTest(case):
                self.same(made(**parts), bcc)

    def test_what_nobody_can_see_is_left_out(self):
        """And what would begin a header line of its own."""
        one = made(to=[("A\nBcc: x@y.example", "dana@example.org")], subject="A\u202eB\r\nBcc: x@y.example\u2028C\x1b",
                   text="one\u2028two\x85three\x0bfour\rfive \u200b\u202e\x1b👩‍👩‍👧\n\n")
        found = letter.read(letter.build(one), 1000)
        self.assertEqual(found.to, [("A Bcc: x@y.example", "dana@example.org")])
        self.assertEqual(found.subject, "AB Bcc: x@y.example C")
        self.assertEqual(found.text, "one\ntwo\nthree\nfour\nfive 👩‍👩‍👧")
        sent = email.message_from_bytes(letter.build(one).encode("latin-1"), policy=email.policy.default)
        self.assertEqual(sent.get_content().replace("\r\n", "\n"), found.text + "\n")
        self.same(found)
        self.assertNotIn("\nBcc", letter.build(one))
        self.assertNotIn("\nBcc", letter.build(made(subject="A\r\nBcc: x@y.example")))  # which isn't encoded

    def test_words_that_look_encoded_stay_as_they_are(self):
        """A mail app would decode them, after what can't be seen was taken out."""
        self.same(made(subject="=?utf-8?q?A=0AFrom:_x?=", to=[("=?utf-8?q?=E2=80=AE?=", DANA[1])]))

    def test_nobody_is_lost_among_many(self):
        """Where Python 3.9 breaks a long line at the comma between two people, it makes one of them, without an address."""
        some = random.Random(7)
        names = ["Søren", "Groß", "Dana", "Whitlock,", "日本", "😀", '"Sam"', "(home)", "O'Neil", ";", "\\"]
        for number in range(150):
            people = [(" ".join(some.choices(names, k=some.randint(1, 8))), f"singer{one}@choir.example")
                      for one in range(some.randint(20, 45))]
            self.same(made(to=people[:1], cc=people[1:]))
        self.same(made(), [f"singer{one}@lakeside-choir.example" for one in range(40)])

    def test_an_address_in_a_name_gets_nothing(self):
        """Python takes the quotes off a name that is longer than a line, and then a comma in it begins someone else."""
        for name in ("a, eve@evil.example, b", f"a{' b' * 500}, eve@evil.example, c", f"ü{' b' * 500}, eve@evil.example, c",
                     '"Dana" <eve@evil.example>, b', f'a\\", eve@evil.example, "{"b" * 190}'):
            self.same(made(to=[(name, "dana@example.org")]))

    def test_a_long_subject(self):
        """It's encoded, or its line would be longer than the 998 characters that a mail server has to take."""
        for words in ("Grüße aus Köln, 日本", "words in letters from a to z"):
            self.same(made(subject=" ".join([words] * 120)))

    def test_the_lines_that_are_too_long(self):
        people = [("A name that is long", f"{number}@long-name.example") for number in range(300)]
        for parts, bcc, name in ((dict(to=people), [], "to"), (dict(cc=people), [], "cc"),
                                 ({}, [address for _, address in people] * 2, "bcc"), (dict(subject="ä" * 9000), [], "subject")):
            self.assertEqual(letter.too_long(letter.complete(letter.build(made(**parts)), bcc, LINE)), [name])
        self.assertEqual(letter.too_long(letter.complete(letter.build(made(to=people[:100])), [], LINE)), [])

    def test_nothing_private_goes_along(self):
        """Python's own way to make an id has the name of the Mac in it."""
        data = letter.complete(letter.build(made()), [], LINE).decode()
        self.assertRegex(data, r"\nMessage-ID: <[0-9a-f]{32}@example\.com>\r\n")
        self.assertNotIn(socket.gethostname(), data)
        self.assertNotIn(getpass.getuser(), data)

    def test_apple_mail_takes_it_for_its_own_draft(self):
        """Or it would leave the old draft there when it sends a changed one. Each draft has an id of its own."""
        ids = set()
        for _ in range(2):
            found = email.message_from_bytes(letter.complete(letter.as_draft(letter.build(made())), [DANA[1]], LINE))
            self.assertEqual(found.get_all("X-Uniform-Type-Identifier"), ["com.apple.mail-draft"])
            ids.add(*found.get_all("X-Universally-Unique-Identifier"))
        self.assertEqual(len(ids), 2)
        for one in ids:
            self.assertRegex(one, r"^[0-9A-F]{8}-[0-9A-F]{4}-4[0-9A-F]{3}-[89AB][0-9A-F]{3}-[0-9A-F]{12}$")


class AnswerTest(unittest.TestCase):
    def test_the_quote(self):
        one = made(text="Yes.", quote=QUOTE, answers="<1@x.example>", thread=("<1@x.example>",))
        self.assertEqual(letter.read(letter.build(one), 4), one)
        self.assertEqual(QUOTE.split("\n")[1:], ["> Can you come?", ">", "> > Or not?"])
        self.assertRegex(QUOTE, r"^Dana <dana@example.org>, 2027-01-\d\d \d\d:\d\d:\n")
        self.assertRegex(letter.quote("", "dana@example.org", DATE, "x"), "^dana@example.org, ")
        self.assertEqual(letter.quote("Dana", "dana@example.org", DATE, ""), "")

    def test_the_view_of_a_quote(self):
        """A line of it, when each recipient has that email, and else all of it."""
        one = made(text="Yes.\n| From: x", quote=QUOTE, answers="<1@x.example>", thread=("<1@x.example>",))
        first, *below = QUOTE.split("\n")
        self.assertTrue(letter.view(waiting(one, people=["dana@example.org"]), []).endswith(
            f"\n\n  Yes.\n  | From: x\n\n  [Below it, the email that this answers, 3 lines:]\n| {first}"))
        for file in (waiting(one, people=["sam@mail.example"]), waiting(one, ["sam@mail.example"], ["dana@example.org"])):
            self.assertTrue(letter.view(file, []).endswith("\n\n  [Below it, the email that this answers:]\n" + "\n".join(
                f"| {line}" for line in [first, *below])))

    def test_forged_lines_in_a_quote(self):
        """Each line of it has the mark of someone else's words."""
        quote = letter.quote("A\nB", "x@y.example", DATE, "a\n  To:       x@y.example\n[Below it, x")
        text = letter.view(waiting(made(text="Yes.", quote=quote), people=["x@y.example"]), []).partition("answers:]\n")[2]
        self.assertEqual([line[:2] for line in text.splitlines()], ["| "] * 4)

    def test_the_subject(self):
        for subject, expected in (("Lunch", "Re: Lunch"), ("Re: Lunch", "Re: Lunch"), ("AW: Essen", "AW: Essen"),
                                  ("RE[2]: Lunch", "RE[2]: Lunch"), ("回复：午餐", "回复：午餐"), ("Antw : Essen", "Antw : Essen"),
                                  ("Reading: a list", "Re: Reading: a list"), ("Fwd: Lunch", "Re: Fwd: Lunch"), ("", "Re: ")):
            self.assertEqual(letter.subject_of(subject), expected)

    def test_what_is_odd_stands_on_top(self):
        one = waiting(made())
        below = letter.view(one, [])
        self.assertTrue(below.startswith("  From: priya@example.com"))
        self.assertEqual(letter.view(one, ["One", "Two: x"]), f"  LOOK AT THIS FIRST:\n  - One\n  - Two: x\n\n{below}")

    def test_the_ids(self):
        def thread(own, earlier=(), answers=()):
            lines = [f"Message-ID: {own}"] * bool(own) + [f"References: {' '.join(earlier)}"] * bool(earlier) + [
                f"In-Reply-To: {' '.join(answers)}"] * bool(answers)
            raw = "".join(f"{line}\r\n" for line in ["From: dana@example.org", *lines]).encode()
            id, found = letter.thread_of(Message("icloud", "INBOX", "1", DATE, raw))
            one = made(answers=id, thread=found)
            self.assertEqual(letter.read(letter.build(one), len(one.text)), one)
            data = letter.complete(letter.build(one), [], LINE)
            self.assertLess(max(map(len, data.split(b"\r\n"))), 998)
            parsed = email.message_from_bytes(data, policy=email.policy.default)
            self.assertEqual(((parsed["In-Reply-To"] or "").strip(), tuple((parsed["References"] or "").split())), (id, found))
            return found
        for length in (60, 77, 120, 200, 400):
            id = f"<{'i' * (length - 12)}@x.example>"
            self.assertEqual((len(id), thread(id)), (length, (id,)))
        many = [f"<{number}{'i' * 190}@x.example>" for number in range(30)]
        self.assertEqual(thread("<own@x.example>", many), (many[0], *many[10:], "<own@x.example>"))
        self.assertEqual(thread("<3@x>", ["<1@x>", "<2@x>"], ["<2@x>"]), ("<1@x>", "<2@x>", "<3@x>"))
        odd = ["<ü@x>", "<=?utf-8?q?a?=@x>", f"<{'i' * 400}@x>", "<\x01@x>"]
        self.assertEqual(thread("<3@x>", ["<1@x>", *odd, "<2@x>"]), ("<1@x>", "<2@x>", "<3@x>"))
        for own in ["", *odd]:
            self.assertEqual(thread(own, ["<1@x>"]), ())

    def test_which_addresses_it_writes_to(self):
        for address in ("dana@example.org", "O'Neil+x@mail.example", "a.b-c_d@sub.example.net"):
            self.assertEqual(letter.problem(address), "")
        for address in ("info.@phone.example", "a..b@c.example", "a@x.example,b@x.example", "<dana@example.org>", "",
                        "Dana <dana@example.org>", "dana", "dana@", "a b@c.example", "a@b@c.example", "a@c.example\n",
                        '"a b"@c.example', f"{'a' * 250}@example.org"):
            self.assertIn("isn't an address", letter.problem(address), address)
        for address in ("strauß@example.org", "dana@münchen.example"):
            self.assertIn("other letters than a to z", letter.problem(address))
