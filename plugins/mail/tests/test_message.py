import base64
import datetime
import os
import time
import unittest

from home import PDF, PNG, UTC, email
from message import LIMIT, Attachment, Message, mailbox, ref


def message(raw, size=0, **reading):
    raw = raw.encode() if isinstance(raw, str) else raw
    made = Message("you", "INBOX", "1", datetime.datetime.now(UTC), raw.partition(b"\n\n")[0] + b"\n", size=size)
    made.read(raw, **reading)
    return made


def sent(html=None, plain=None, more=""):
    """The text of a message with these parts."""
    parts = [f"Content-Type: text/{kind}; charset=utf-8\n\n{text}\n"
             for kind, text in (("plain", plain), ("html", html)) if text is not None]
    return message("From: a@example.com\nContent-Type: multipart/mixed; boundary=XX\n\n"
                   + "".join(f"--XX\n{part}" for part in [*parts, *([more] if more else [])]) + "--XX--\n")


class RefTest(unittest.TestCase):
    def test_it_is_the_same_for_each_copy_and_has_the_day_here(self):
        head, zone = b"From: a@example.com\r\nSubject: Hi\r\n", os.environ.get("TZ")

        def set_zone(name):
            os.environ.pop("TZ", None) if name is None else os.environ.update(TZ=name)
            time.tzset()
        self.addCleanup(set_zone, zone)
        received = datetime.datetime(2027, 1, 9, 23, 30, tzinfo=UTC)
        made = Message("you", "INBOX", "1", received, head)
        copy = Message("you", "Archive", "17", received, head.replace(b"From", b"FROM"), ["\\flagged"])
        for name, day in (("UTC", "2027-01-09"), ("Etc/GMT-1", "2027-01-10"), ("Etc/GMT+12", "2027-01-09")):
            set_zone(name)
            self.assertEqual((ref(made), ref(copy)), (f"{day}-{made.key[:8]}",) * 2)
        self.assertNotEqual(ref(made), ref(Message("you", "INBOX", "1", received, head + b"Received: later\r\n")))


class SenderTest(unittest.TestCase):
    def test_the_real_address_or_trouble(self):
        for line, address, name in [
                ("Priya <priya@example.com>", "priya@example.com", "Priya"),
                ("priya@example.com", "priya@example.com", ""),
                ("priya@example.com (Priya)", "priya@example.com", "Priya"),
                ('"Natarajan, Priya" <priya@example.com>', "priya@example.com", "Natarajan, Priya"),
                ("Lund, Tobias <tobias@example.com>", "tobias@example.com", "Lund, Tobias"),
                # Forged: the name looks like an address.
                ("priya@example.com <bad@evil.example>", "bad@evil.example", "priya@example.com"),
                ('"priya@example.com" <bad@evil.example>', "bad@evil.example", "priya@example.com"),
                ('"Priya <priya@example.com>" <bad@evil.example>', "bad@evil.example", "Priya <priya@example.com>"),
                ("(<priya@example.com>) bad@evil.example", "bad@evil.example", "(<priya@example.com>)"),
                ('"a \\" <priya@example.com>" <bad@evil.example>', "bad@evil.example", 'a " <priya@example.com>'),
                ("=?utf-8?q?=3Cpriya=40example=2Ecom=3E?= <bad@evil.example>", "bad@evil.example", "<priya@example.com>"),
                ("=?utf-8?q?priya=40example=2Ecom?= bad@evil.example", "bad@evil.example", "priya@example.com"),
                # No single address.
                ("<priya@example.com> <bad@evil.example>", None, None),
                ("<priya@example.com>, bad@evil.example", None, None),
                ("priya@example.com, bad@evil.example", None, None),
                ("Priya", None, None), ("<@>", None, None), ("", None, None),
                ('"Priya <priya@example.com>', None, None), ("<priya@example.com", None, None)]:
            with self.subTest(line):
                made = message(f"From: {line}\nSubject: Hi\n\nHi")
                if address is None:
                    self.assertEqual((made.trouble, made.sender), ("sender can't be read", ""))
                else:
                    self.assertEqual((made.trouble, made.sender), (None, address))
                    self.assertEqual(made.name.strip("()"), name.strip("()"))

    def test_a_long_from_line_never_gives_the_address_in_front(self):
        for line in (["priya@example.com" + " " * n + "\n <bad@evil.example>" for n in range(9_950, 10_050)]
                     + ["priya@example.com" + " " * 10_500 + "<bad@evil.example>",
                        "priya@example.com" + ("\n" + " " * 75) * 150 + "<bad@evil.example>"]):
            made = message(f"From: {line}\nSubject: Hi\n\nHi")
            self.assertIn((made.sender, made.trouble), [("bad@evil.example", None), ("", "sender can't be read")])
        self.assertEqual((made.sender, made.subject), ("", "Hi"))

    def test_two_from_lines_or_none_are_trouble(self):
        for raw in ("From: priya@example.com\nFrom: bad@evil.example\n\nHi", "Subject: Hi\n\nHi"):
            self.assertEqual(message(raw).trouble, "sender can't be read")

    def test_recipients_are_never_trouble(self):
        self.assertEqual(message("From: a@example.com\nTo: undisclosed-recipients:;\n\nHi").to, [])
        self.assertEqual(message("From: a@example.com\n\nHi").to, [])
        two = message('From: a@example.com\nTo: "Lund, Tobias" <tobias@example.com>, Priya\n <priya@example.com>\n\nHi')
        self.assertEqual(two.to, [("Lund, Tobias", "tobias@example.com"), ("Priya", "priya@example.com")])
        self.assertEqual([two.trouble, message("From: a@example.com\nTo: <@>, x\n\nHi").trouble], [None, None])


class HeaderTest(unittest.TestCase):
    def test_encoded_words(self):
        for line, text in [
                ("=?utf-8?q?Caf=C3=A9_menu?=", "Café menu"),
                ("=?iso-8859-1?q?Caf=E9?=", "Café"),
                ("=?utf-8?b?Q2Fmw6k=?= =?utf-8?b?IG1lbnU=?= today", "Café menu today"),
                ("=?utf-8?b?w?= =?utf-8?b?w6k=?=", "=?utf-8?b?w?= é"),
                ("=?utf-8?q?Caf=C3?= =?utf-8?q?=A9?=", "Café"),
                ("=?utf-8?q?un?= =?iso-8859-1?q?til?=", "until"),
                ("=?x-unknown?q?Caf=C3=A9?=", "Café"),
                ("=?x-unknown?q?Caf=E9?=", "Caf\ufffd"),
                ("=?utf-7?q?+2AA-?= sale", "? sale"),
                ("=?utf-8?q?two=0Alines?=", "two lines")]:
            with self.subTest(line):
                self.assertEqual(message(f"From: a@example.com\nSubject: {line}\n\nHi").subject, text)

    def test_a_long_header_is_cut(self):
        made = message("From: a@example.com\nSubject: " + "x" * 50_000 + "\n\nHi")
        self.assertLess(len(made.subject), 10_001)


class KeyTest(unittest.TestCase):
    HEADERS = {"Message-ID": "<1@example.com>", "From": "a@example.com", "Date": "Sat, 9 Jan 2027 07:48:30 +0000",
               "Subject": "Winter\n sale", "Received": "from a.example\n by mx.example.com id 1", "To": "you@example.com"}

    def key(self, **changed):
        headers = {**self.HEADERS, **{name.replace("_", "-"): value for name, value in changed.items()}}
        return message("".join(f"{name}: {value}\n" for name, value in headers.items() if value is not None) + "\nHi").key

    def test_it_is_the_same_each_time_and_differs_with_each_of_its_lines(self):
        self.assertRegex(self.key(), "^[0-9a-f]{32}$")
        self.assertEqual(self.key(), self.key(To="ann@example.org", X_Seen="yes"))
        as_asked = "".join(f"{name.upper()}: {value}\n" for name, value in self.HEADERS.items())
        self.assertEqual(self.key(), message(as_asked + "\nHi").key)
        others = [self.key(**changed) for changed in (
            {}, {"Message_ID": "<2@example.com>"}, {"From": "b@example.com"}, {"Date": "Sat, 9 Jan 2027 07:48:31 +0000"},
            {"Subject": "Winter\n tale"}, {"Subject": None}, {"Received": "from a.example\n by mx.example.com id 2"})]
        self.assertEqual(len(set(others)), 7)

    def test_what_is_malformed_has_one_too(self):
        broken = {"Message_ID": "<@>", "From": "<a@example.com> <b@example.com>", "Date": "soon", "Subject": "=?x?q?=FF?="}
        self.assertEqual(self.key(**broken), self.key(**broken))
        self.assertNotEqual(self.key(**broken), self.key(**{**broken, "Subject": "=?x?q?=FE?="}))
        odd = [message(b"From: a@example.com\nSubject: \xff" + end + b"\n\nHi").key for end in (b"\xfe", b"\xfd")]
        self.assertNotEqual(*odd)


class TextTest(unittest.TestCase):
    def test_takes_the_html_when_it_says_much_more(self):
        html = "<p>The hall is closed on Friday, and the <b>raffle</b> moves to the gym.</p>"
        self.assertEqual(sent(html, "See the web version.").text,
                         "The hall is closed on Friday, and the raffle moves to the gym.")
        self.assertEqual(sent("<p>Hi there, Ann. (web)</p>", "Hi there, Ann.").text, "Hi there, Ann.")

    def test_a_flyer_gives_what_its_images_say(self):
        self.assertEqual(sent('<img src="a.png" alt="Winter raffle"><br><img src="b.png">').text, "Winter raffle")

    def test_attachments_are_named_and_not_read(self):
        made = sent(plain="Attached.", more="Content-Type: text/plain; name=\"notes.txt\"\n\nSECRET\n"
                    "--XX\nContent-Type: application/pdf\n\nSECRET\n"
                    "--XX\nContent-Type: message/rfc822\n\nSubject: SECRET\n\nSECRET\n")
        self.assertEqual((made.text, made.attachments, made.opened), ("Attached.", [
            Attachment("notes.txt"), Attachment("application/pdf"), Attachment("message/rfc822")], False))
        self.assertEqual(message(email(files=[("menu.pdf", PDF)])).attachments, [Attachment("menu.pdf")])

    def test_leaves_out_what_the_html_hides(self):
        for html, text in [
                ('<div style="display:none">HIDDEN</div>Seen', "Seen"),
                ('<div style="color:red; DISPLAY : none !important">HIDDEN <b>HIDDEN</b></div>Seen', "Seen"),
                ('<div style="max-height:0px;overflow:hidden">HIDDEN</div>Seen', "Seen"),
                ("<div hidden>HIDDEN</div>Seen", "Seen"),
                ('<div style="display:none" style="">HIDDEN</div>Seen', "Seen"),
                ("<head><title>HIDDEN</title><body>Seen", "Seen"),
                ("<style>HIDDEN</style><script>HIDDEN</script>Seen", "Seen"),
                ('<div><span style="display:none">HIDDEN<p>HIDDEN</div>Seen', "Seen"),
                ('<div><img style="display:none" src="pixel.gif" alt="HIDDEN">Seen</div>', "Seen"),
                ('<div style="font-size:0"><p>Seen</p></div>', "Seen"),
                ('<div style="max-height:0.5em">Seen</div>', "Seen")]:
            with self.subTest(html):
                self.assertEqual(sent(html).text, text)

    def test_conditional_comments_take_no_text_with_them(self):
        for html, text in [
                ("<!--[if !mso]><!-- --><p>Hello Ann,</p><![endif]--> <p>Your invoice is due on Friday.</p>"
                 "<!--[if mso]><table><tr><td><![endif]--><p>Unsubscribe</p>"
                 "<!--[if mso]></td></tr></table><![endif]-->",
                 "Hello Ann,\nYour invoice is due on Friday.\nUnsubscribe"),
                ("<!--[if !mso]><!--><p>One</p><!--<![endif]--><p>Two</p>", "One\nTwo"),
                ("<!--[if mso]><p>HIDDEN</p><![endif]--><p>Seen</p>", "Seen"),
                ("<![if !mso]>One<![endif]><p>Two</p>", "One\nTwo"),
                ("<![unknown]><p>One</p><![ endif]--><p>Two</p>", "One\nTwo")]:
            with self.subTest(html):
                made = sent(html)
                self.assertEqual((made.text, made.trouble), (text, None))

    def test_blocks_are_lines_and_inline_elements_are_not(self):
        self.assertEqual(sent("<table><tr><td>One</td><td>Two</td></table>Th<b>re</b>e<br>Four").text,
                         "One\nTwo\nThree\nFour")

    def test_an_unknown_charset_gives_text(self):
        made = message(b"From: a@example.com\nContent-Type: text/plain; charset=x-unknown\n\nCaf\xc3\xa9 \xff")
        self.assertEqual((made.text, made.trouble), ("Café \ufffd", None))

    def test_a_container_without_parts_is_shown_as_text(self):
        self.assertEqual(message("From: a@example.com\nContent-Type: multipart/mixed\n\nHi there").text, "Hi there")


class AttachmentTest(unittest.TestCase):
    def opened(self, *files, **more):
        return message(email(files=files, **more), wanted=lambda _: True)

    def test_its_first_bytes_say_what_it_is(self):
        found = {b"%PDF-1.7\n": "application/pdf", b"\x89PNG\r\n\x1a\n\0": "image/png",
                 b"\xff\xd8\xff\xe0": "image/jpeg", b"GIF87a..": "image/gif", b"GIF89a..": "image/gif",
                 b"RIFF\n\r\n\0WEBPVP8 ": "image/webp"}
        files = [(name, start + bytes(range(256)) * 9) for name, start in zip(
            ("menu.docx", "menu.pdf", "menu", "menu.txt", "menu.png", "menu.jpg"), found)]
        made = self.opened(*files)
        self.assertEqual([(one.name, one.kind) for one in made.attachments],
                         [(name, kind) for (name, _), kind in zip(files, found.values())])
        self.assertEqual([base64.b64decode(one.data) for one in made.attachments], [data for _, data in files])
        self.assertTrue(made.opened)

    def test_what_claude_cannot_read_stays_a_name(self):
        for name, data in [("menu.pdf", b"PK\x03\x04 %PDF-1.4"), ("menu.pdf", b" %PDF-1.4"), ("menu.png", b"PNG"),
                           ("menu.webp", b"RIFF....WAVEfmt "), ("menu.pdf", b"The menu"), ("menu.pdf", b"")]:
            self.assertEqual(self.opened((name, data)).attachments, [Attachment(name)], data)
        made = message("From: a@example.com\nContent-Type: multipart/mixed; boundary=XX\n\n--XX\n"
                       "Content-Type: message/rfc822\n\nContent-Type: application/pdf\n\n%PDF-1.4\n--XX--\n",
                       wanted=lambda _: True)
        self.assertEqual((made.attachments, made.trouble), ([Attachment("message/rfc822")], None))

    def test_a_message_over_the_limit_gives_none(self):
        for size, given in ((LIMIT, True), (LIMIT + 1, False)):
            made = message(email(files=[("menu.pdf", PDF), ("hall.png", PNG)]), size=size, wanted=lambda _: True)
            self.assertEqual([one.name for one in made.attachments], ["menu.pdf", "hall.png"])
            self.assertEqual([bool(one.data) for one in made.attachments], [given] * 2)
            self.assertEqual((made.cut, made.opened), (not given, True))

    def test_what_wants_them_sees_the_text(self):
        for text, given in (("The menu.", True), ("The bill.", False)):
            made = message(email(body=text, files=[("menu.pdf", PDF)]), wanted=lambda made: made.text == "The menu.")
            self.assertEqual((made.opened, bool(made.attachments[0].data)), (given, given))
