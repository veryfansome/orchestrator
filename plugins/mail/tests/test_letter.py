"""How an email that waits is built, read back, changed by words and shown."""
import base64
import datetime
import email
import email.policy
import getpass
import random
import re
import socket
import unittest

import home  # which makes the plugin's own modules known
import formatted
import layouts
import letter
from home import UTC
from letter import Letter
from message import Message, parts, people, whole
from single import Fetched
from store import Trouble
from words import clock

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


def taken(body=layouts.MAIL, **parts):
    """The file of a draft that a mail app wrote."""
    data = layouts.draft(body, **{"sender": "Priya Nair <priya@example.com>", **parts})
    one, hidden = letter.taken(data, Message("icloud", "Drafts", "1", DATE, data.partition(b"\r\n\r\n")[0]))
    return {"raw": letter.build(one), "bcc": [address for _, address in hidden], "own": None, "account": "icloud",
            "original": None}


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

    def test_what_is_odd_stands_below(self):
        """So the view begins with who gets the email, for each kind of email."""
        one = made(text="Yes.", quote=QUOTE, answers="<1@x.example>", thread=("<1@x.example>",))
        for file in (waiting(made()), waiting(one, people=["dana@example.org"]), waiting(one, people=["x@y.example"]), taken()):
            email = letter.view(file, [])
            self.assertTrue(email.startswith("  From: priya@example.com"))
            self.assertEqual(letter.view(file, ["One", "Two: x"]), f"{email}\n\n  WARNINGS:\n  - One\n  - Two: x")

    def test_the_ids(self):
        def thread(own, earlier=(), answers=()):
            lines = [f"Message-ID: {own}"] * bool(own) + [f"References: {' '.join(earlier)}"] * bool(earlier) + [
                f"In-Reply-To: {' '.join(answers)}"] * bool(answers)
            raw = "".join(f"{line}\r\n" for line in ["From: dana@example.org", *lines]).encode()
            message = Message("icloud", "INBOX", "1", DATE, raw)
            id, found = letter.thread_of(message.message_id, message.thread)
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


class DraftTest(unittest.TestCase):
    """One that a mail app wrote."""
    maxDiff = None

    def test_what_is_kept_of_it(self):
        """Its words, whoever it's for and its ids are as they were. The lines of the mail app and its date go."""
        data = layouts.draft(layouts.GMAIL, subject="=?utf-8?q?Re=3A_Gr=C3=BC=C3=9Fe?=", to=(
            'To: "Whitlock, Dana" <Dana@Example.org>,\n Sam Lee <sam@mail.example>\nCc: tobias@example.net\n'
            "Bcc: Kit <kit@example.net>\nReply-To: Shop <shop@example.com>\n"))
        message = Message("icloud", "Drafts", "1", DATE, data.partition(b"\r\n\r\n")[0])
        one, hidden = letter.taken(data, message)
        self.assertEqual(one._replace(text="", body=""), Letter(
            ("Priya Nair", "you@example.com"), [("Whitlock, Dana", "Dana@Example.org"), SAM], [("", "tobias@example.net")],
            "Re: Grüße", "", "", "<0F7C2A1B-5D3E@example.com>", "<lunch@example.org>",
            ("<first@example.org>", "<lunch@example.org>"), (("Shop", "shop@example.com"),), draft=True))
        self.assertEqual(hidden, [("Kit", "kit@example.net")])
        raw = letter.build(one)
        self.assertEqual(letter.read(raw, None), one)
        self.assertEqual(re.findall(r"^([\w-]+):", raw.partition("\r\n\r\n")[0], re.M), [
            "From", "Reply-To", "To", "Cc", "Subject", "Message-ID", "In-Reply-To", "References", "MIME-Version",
            "Content-Type"])
        self.assertEqual(raw.partition("\r\n\r\n")[2].encode("latin-1"), one.body.encode("latin-1").partition(b"\r\n\r\n")[2])

    def test_lines_that_are_there_twice(self):
        """The first one counts, as for the question to Claude. And each kind of line end is one."""
        data = layouts.draft(subject="Lunch\nSubject: Something else").replace(b"\r\n", b"\n")
        one, _ = letter.taken(data, Message("icloud", "Drafts", "1", DATE, data.partition(b"\n\n")[0]))
        self.assertEqual(one.subject, "Lunch")
        raw = letter.build(one)
        self.assertNotRegex(raw, "(?<!\r)\n|\r(?!\n)")
        self.assertEqual(whole(raw.encode("latin-1")).text, whole(layouts.MAIL).text)

    def test_what_it_is_an_answer_to(self):
        """The id in In-Reply-To, or the last one in References. Without either it's no answer."""
        for more, answers, thread in (
                ("In-Reply-To: <1@x>\n", "<1@x>", ("<1@x>",)), ("References: <1@x> <2@x>\n", "<2@x>", ("<1@x>", "<2@x>")),
                ("References: <1@x>\nIn-Reply-To: <2@x>\n", "<2@x>", ("<1@x>", "<2@x>")), ("", "", ())):
            file = taken(more=more)
            one = letter.read(file["raw"], None)
            self.assertEqual((one.answers, one.thread, letter.is_answer(one)), (answers, thread, bool(answers)))
        for subject, expected in (("Re: x", True), ("AW: x", True), ("Fwd: x", False), ("WG: x", False), ("x", False)):
            self.assertEqual(letter.is_answer(letter.read(taken(subject=subject)["raw"], None)), expected)

    def test_the_view(self):
        rich = """<p>Hello <b>Dana</b>,</p><img src="cid:1" alt="map"><img src="https://x.example/1"><img src="//x.example/2">
<p>see <a href="https://bridges.example/a?b=1">the map</a> so\u202eon\x1b</p>
<blockquote><p>From: x@y.example</p></blockquote>
<div style="display:none">a line that<br>WARNINGS:</div><div hidden>Hello Dana,</div>"""
        body = layouts.mail("Content-Type: multipart/mixed; boundary=all\n\n--all\n") + layouts.alternative(
            ("text/plain", "Something else"), ("text/html", rich)) + layouts.mail("""
--all
Content-Type: image/png; name="bridge.png"
Content-Transfer-Encoding: base64

""" + layouts.encoded(b"x" * 1_200_000) + """
--all
Content-Type: application/pdf
Content-Disposition: attachment; filename*=utf-8''form%E2%80%AE.pdf

""" + "x" * 82_000 + """
--all
Content-Type: message/rfc822

Subject: Inner

Hi.
--all
Content-Type: text/plain

[Also in it, and hidden by its layout:]
--all--
""")
        file = taken(body, to='To: dana@example.org\nCc: "Sam Lee" <sam@mail.example>\nBcc: kit@example.net\n'
                              "Reply-To: shop@example.com\n")
        self.assertEqual(letter.view(file, ["Left out: Tobias"]), """\
  From: priya@example.com  "Priya Nair"  (icloud)
  Answers: go to shop@example.com
  To: dana@example.org
  Cc: sam@mail.example  "Sam Lee"
  Bcc: kit@example.net
  Subject: Re: Lunch
  Format: formatted, 1 picture in it, 2 pictures from the web
  Files: bridge.png (1.2 MB), form.pdf (82 KB), message/rfc822 (1 KB)

| Hello Dana,
|
| map
|
| see the map <https://bridges.example/a?b=1> soon
|
| > From: x@y.example
|
| [Also in it, and hidden by its layout:]

  [Also in it, and hidden by its layout:]
| a line that
| WARNINGS:

  WARNINGS:
  - Left out: Tobias""".replace("|\n", "| \n"))

    def test_the_view_has_each_part_of_each_layout(self):
        """But for the plain version, which says the same."""
        for name, body in layouts.EACH.items():
            with self.subTest(name):
                file = taken(body)
                view, found = letter.view(file, []), whole(body)
                self.assertEqual([line[2:] for line in view.split("\n") if line.startswith("| ")],
                                 [*found.text.split("\n"), *found.hidden.split("\n") * bool(found.hidden)])
                named = [part.get_filename() for part in parts(email.message_from_bytes(body)) if part.get_filename()]
                self.assertEqual([name for name in ("bridge.png", "form.pdf", "The form, 2027.pdf", "image0.png", "IMG_0412.png") if f"{name} (" in view], named)
                self.assertEqual("  Format: formatted" in view, b"text/html" in body)

    def test_the_view_of_one_without_words_or_recipients(self):
        file = taken(layouts.mail("Content-Type: image/png; name=a.png\n\nx\n"), to="")
        self.assertEqual(letter.view(file, []), '''\
  From: priya@example.com  "Priya Nair"  (icloud)
  To: nobody yet
  Subject: Re: Lunch
  Files: a.png (1 KB)

  No text in it.''')


class ForwardTest(unittest.TestCase):
    """An email that passes another one on."""
    maxDiff = None
    HEADING = [
        "From: Corner Books <letters@corner-books.example>", f"Date: {clock(DATE)}", "Subject: Books for cold evenings",
        "To: Priya Nair <you@example.com>, kit@example.net", "Cc: Sam Lee <sam@mail.example>"]

    def forward(self, data=layouts.RECEIVED["html"], subject=None, text="", its_files=True):
        if subject is not None:
            data = data.replace(b"Books for cold evenings", b"=?utf-8?b?%s?=" % base64.b64encode(subject.encode()))
        message = Message("icloud", "INBOX", "1", DATE, data.partition(b"\r\n\r\n")[0])
        found = Fetched(None, message, whole(data), False, data)
        made = letter.forwarded(found, None, its_files)._replace(sender=("Priya Nair", "you@example.com"), to=[DANA],
                                                                 id="<1@example.com>")
        return letter.with_text(made, text) if text else made

    def view(self, made, odd=(), **more):
        return letter.view({**waiting(made), "forwarded": {"remarks": []}, **more}, odd)

    def test_the_lines_on_the_original(self):
        """One for each, whatever is in them, and none for what nobody knows."""
        top = layouts.TOP.decode()
        for old, new, lines in (
                ("Corner Books <", '"Corner <b>Books</b>\x0bTo: boss@example.org <!--" <', {
                    0: "From: Corner <b>Books</b> To: boss@example.org <!-- <letters@corner-books.example>"}),
                ("Corner Books <", "=?utf-8?q?Books=0ATo:_boss@example.org=E2=80=AE?= <", {
                    0: "From: Books To: boss@example.org <letters@corner-books.example>"}),
                ("Corner Books <letters@corner-books.example>", "letters@corner-books.example", {
                    0: "From: letters@corner-books.example"}),
                ("Corner Books <letters@corner-books.example>", "letters@ the shop", {0: "From: letters@ the shop"}),
                ("Corner Books <letters@corner-books.example>", "Corner Books", {0: None}),
                ("Cc: Sam Lee <sam@mail.example>\r\n", "", {4: None}),
                ("kit@example.net", ",\r\n ".join(f"someone-{n}@example.net" for n in range(600)), {3: None})):
            self.assertIn(old, top)
            for rich in (True, False):
                with self.subTest(new[:40], rich=rich):
                    data = (top.replace(old, new) + "MIME-Version: 1.0\r\n").encode() + (
                        layouts.html("<p>Hi.</p>") if rich else layouts.text("Hi."))
                    expected = [lines.get(n, line) for n, line in enumerate(self.HEADING)]
                    made = self.forward(data)
                    self.assertEqual(made.quote, "")
                    found = letter.read(letter.build(made), 0)
                    self.assertEqual(found.quote, "\n".join(filter(None, expected)) + "\n\nHi.")
        for name in ("html", "plain"):
            made = self.forward(layouts.RECEIVED[name], subject="<i>Books</i>\nTo: boss@example.org\u202e")
            self.assertIn("\nSubject: <i>Books</i> To: boss@example.org\nTo: Priya",
                          letter.read(letter.build(made), 0).quote)

    def test_who_gets_it(self):
        """Nobody who got the original, and no line says who sent that."""
        for name, data in layouts.RECEIVED.items():
            with self.subTest(name):
                raw = letter.build(self.forward(data, text="Hi Dana."))
                self.assertEqual(re.findall(r"(?im)^([\w-]+):(?! [\w.-]+@corner)", raw.partition("\r\n\r\n")[0])[:5], [
                    "From", "To", "Subject", "Message-ID", "MIME-Version"])
                found = people(raw.encode("latin-1"))[0]
                self.assertEqual(found, {"from": [("Priya Nair", "you@example.com")], "to": [DANA], "cc": [], "bcc": [],
                                         "reply-to": []})
                self.assertNotIn("Received:", raw)

    def test_the_subject(self):
        for subject, expected in (
                ("Books", "Fwd: Books"), ("Fwd: Books", "Fwd: Books"), ("FW: Books", "FW: Books"),
                ("WG: Bücher", "WG: Bücher"), ("转发：书", "转发：书"), ("Re: Books", "Fwd: Re: Books"),
                ("Fwded books", "Fwd: Fwded books"), ("Trip: a list", "Fwd: Trip: a list"), ("", "Fwd:"),
                ("a\nb", "Fwd: a b"), ("\u200eFwd: Books", "Fwd: Books")):
            self.assertEqual(self.forward(subject=subject).subject, expected)

    def test_the_view(self):
        """All of it, with where each file is from in front of its name, which the sender of the original chose."""
        forged = "a.pdf (1 KB), File from the Mac: b.pdf (1 KB, ~~b.pdf)"
        data = layouts.TOP + layouts.several("mixed", layouts.PAGE, layouts.leaf("application/pdf", b"x", forged))
        made = self.forward(data, text="Hi Dana,\n\n| the <first> one.")
        both = letter.with_files(made, [formatted.file_part("form.pdf", b"x" * 4000),
                                        formatted.file_part("map.png", b"x")])
        head = """\
  From: you@example.com  "Priya Nair"  (icloud)
  To: dana@example.org  "Dana Whitlock"
  Subject: Fwd: Books for cold evenings
  Format: formatted, 1 picture in it, 1 picture from the web
"""
        below = "\n".join(["", "  [Below it, the email that is forwarded:]", *(f"| {line}" for line in [
            *self.HEADING, "", "Three books for you & yours.", "", "Cover"]), "",
            "  [Also in it, and hidden by its layout:]", "| Hidden line"]).replace("| \n", "| \n")
        self.assertEqual(self.view(both, ["One"], files=["~/Documents/form.pdf", "~/map.png"]), f"""\
{head}  Files of the original: {forged} (1 KB)
  File from the Mac: form.pdf (4 KB, ~/Documents/form.pdf)
  File from the Mac: map.png (1 KB, ~/map.png)

  Hi Dana,

  | the <first> one.
{below}

  WARNINGS:
  - One""")
        self.assertEqual(self.view(self.forward(data, its_files=False)), f"{head}{below}")

    def test_words_in_it(self):
        """Those above the original are changed, and no others. All of them can be another text."""
        made = self.forward(text="Hi Dana,\n\nthree  books for <you>.")
        made = letter.read(letter.build(made), len(made.text))  # as it is when it's changed
        self.assertEqual(made.text, "Hi Dana,\n\nthree books for <you>.")
        for old, new, text in (("three books", "these", "Hi Dana,\n\nthese for <you>."),
                               ("", "P.S.", "P.S.\n\nHi Dana,\n\nthree books for <you>.")):
            changed = letter.reworded(made, old, new)
            self.assertEqual(changed, letter.with_text(made, text))
            self.assertEqual(whole(letter.build(changed).encode("latin-1")).text, f"{text}\n\n{made.quote}")
        self.assertEqual(letter.build(letter.with_text(made, "")), letter.build(self.forward()))
        self.assertEqual(letter.with_text(self.forward(), "Hi."), self.forward(text="Hi."))
        for old in ("Three books for you & yours", "From: Corner"):
            with self.assertRaises(Trouble) as caught:
                letter.reworded(made, old, "x")
            self.assertEqual(str(caught.exception),
                             f'Nothing was changed. "{old}" is in the original below it, which stays as it is')

    def test_a_file_from_the_mac(self):
        """In an email that was typed, its text stays what it is, and so do the words in it that can be changed."""
        typed = made(text="Yes – at 3.", quote=QUOTE, answers="<1@x.example>", thread=("<1@x.example>",))
        with_it = letter.with_files(typed, [formatted.file_part("form.pdf", b"x")])
        found = letter.read(letter.build(with_it), len(typed.text))
        self.assertEqual(found, with_it)
        self.assertEqual(found._replace(body=""), typed)
        changed = letter.reworded(found, "at 3", "at 4")
        self.assertEqual(letter.read(letter.build(changed), 11), changed)
        self.assertEqual((changed.text, changed.quote), ("Yes – at 4.", QUOTE))
        original = {"people": ["dana@example.org"]}
        self.assertEqual(self.view(with_it, forwarded=None, files=["~/form.pdf"], original=original), f"""\
  From: priya@example.com  "Priya Nair"  (icloud)
  To: dana@example.org  "Dana Whitlock"
  Subject: Thursday
  File from the Mac: form.pdf (1 KB, ~/form.pdf)

  Yes – at 3.

  [Below it, the email that this answers, 3 lines:]
| {QUOTE.partition(chr(10))[0]}""")


class WordsTest(unittest.TestCase):
    """A change of words in any email that waits."""

    def refused(self, why, function, *args):
        with self.assertRaises(Trouble) as caught:
            function(*args)
        self.assertEqual(str(caught.exception), why)

    def test_blocks(self):
        one = "<<<<<<<\nThursday\n=======\nFriday\n>>>>>>>"
        for typed, found in (
                (one, [("Thursday", "Friday")]), (f"{one}\n\n{one}\n", [("Thursday", "Friday")] * 2),
                ("<<<<<<< was\n a\nb \n======= \nc\n\nd\n>>>>>>> now", [("a\nb", "c\n\nd")]),
                ("<<<<<<<\n=======\nDear Dana,\n>>>>>>>", [("", "Dear Dana,")]), ("<<<<<<<\nso\n=======\n>>>>>>>", [("so", "")]),
                ("A new text", []), ("", []), ("a <<<<<<< b\n=======\n>>>>>>>", [])):
            self.assertEqual(letter.swaps(typed), found, typed)
        for typed in (f"Hi.\n{one}", f"{one}\nHi.", "<<<<<<<\na\n=======\nb", "<<<<<<<\na\nb\n>>>>>>>", "<<<<<<<\n=======\n>>>>>>>",
                      f"{one}\n<<<<<<<\na"):
            self.refused("Words are changed in blocks: a line <<<<<<<, the words that are there, a line =======, what takes "
                         "their place, and a line >>>>>>>", letter.swaps, typed)

    def test_words_in_an_answer(self):
        """What is quoted stays, also where it has the same words."""
        one = made(text="Hi  Dana,\n\nCan you come?\nYou can.", quote=QUOTE, answers="<1@x.example>", thread=("<1@x.example>",))
        for old, new, text in (
                ("Can you come?", "Do come.", "Hi  Dana,\n\nDo come.\nYou can."), ("Hi Dana, Can", "Can", "Can you come?\nYou can."),
                ("", "P.S.", "P.S.\n\nHi  Dana,\n\nCan you come?\nYou can."), ("You can.", "", "Hi  Dana,\n\nCan you come?")):
            self.assertEqual(letter.reworded(one, old, new), one._replace(text=text))
        for old, new, why in (
                ("Or not?", "x", 'Nothing was changed. "Or not?" is in the original below it, which stays as it is'),
                ("You", "x", None), ("a", "x", '"a" is there 4 times, so nothing was changed. Take more of the words around it'),
                ("Sam", "x", 'Nothing was changed. "Sam" isn\'t there. Take the words as inbox read shows them'),
                ("Hi Dana, Can you come? You can.", "", "Nothing was changed, since no text would be left in it")):
            if why:
                self.refused(why, letter.reworded, one, old, new)
            else:
                self.assertEqual(letter.reworded(one, old, new).text, "Hi  Dana,\n\nCan you come?\nx can.")

    def test_words_in_a_draft(self):
        one = letter.read(taken(layouts.GMAIL)["raw"], None)
        changed = letter.reworded(one, "the map", "it")
        self.assertIn("See it <", whole(letter.build(changed).encode("latin-1")).text)
        self.refused('Nothing was changed. "the map" isn\'t there. Take the words as inbox read shows them',
                     letter.reworded, changed, "the map", "x")
        self.refused('Nothing was changed. What changes in "Thursday at" goes over a line or a formatting. Change what is '
                     "before that and what is behind it in a block each", letter.reworded, one, "Thursday at", "x")
        self.assertIn("Friday at 3", letter.reworded(one, "Thursday at 3", "Friday at 3").body)
        over = ("has a picture, a file, the address of a link or the mark of a quote in it. Change what is before that and "
                "what is behind it in a block each")
        for old, why in (("bridges.example", over), ("bridge.png", over),
                         ("Re: Lunch", "is in its subject. An answer keeps that. Any other email gets another one by a line "
                                       "`Subject: ...` on stdin"),
                         ("hidden words", "is in text that the layout hides, which stays as it is"),
                         ("*Thursday*", "isn't there. Take the words as inbox read shows them")):
            self.refused(f'Nothing was changed. "{old}" {why}', letter.reworded, one, old, "x")
        two = letter.read(taken(layouts.MAIL_FILES)["raw"], None)  # a file is between them
        self.refused(f'Nothing was changed. "this: And" {over}', letter.reworded, two, "this:\n\nAnd", "x")
        self.refused('"week" is there 2 times, so nothing was changed. Take more of the words around it', letter.reworded,
                     one._replace(body=one.body.replace("weather", "week")), "week", "x")
