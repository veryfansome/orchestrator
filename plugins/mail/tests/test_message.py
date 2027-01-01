import base64
import datetime
import os
import time
import unittest

from fake_imap import CONFIRMS, line_each, one_line, server_lines
from home import PDF, PNG, UTC, email
from message import HEADER_LIMIT, LIMIT, SERVERS, Attachment, Message, Server, confirmed, mailbox, ref, whole


def message(raw, size=0, opened=False):
    raw = raw.encode() if isinstance(raw, str) else raw
    made = Message("you", "INBOX", "1", datetime.datetime.now(UTC), raw.partition(b"\n\n")[0] + b"\n", size=size)
    attached = made.read(raw)
    if opened:
        made.open(attached)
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

    def test_who_is_in_to_alone(self):
        made = message("From: a@example.com\nCc: One <One@example.com>\nTo: Two <Two@example.com>, x\n"
                       "To: three@example.com\nCc: four@example.com\n\nHi")
        self.assertEqual(made.direct, ["two@example.com", "three@example.com"])
        self.assertEqual([address for _, address in made.to],
                         ["one@example.com", "two@example.com", "three@example.com", "four@example.com"])


class ConfirmedTest(unittest.TestCase):
    """What the server says on an email from dana.example, and what a sender can do about it."""
    LAYOUTS = ((one_line, "google.com", SERVERS["imap.gmail.com"]),
               (line_each, "icloud.com", SERVERS["imap.mail.me.com"]),
               (lambda said, name: one_line(said, name).replace(";", " 1;", 1), CONFIRMS, Server(CONFIRMS)))
    OWN, OTHER = "spf=pass smtp.mailfrom=x@dana.example", "spf=pass smtp.mailfrom=x@host.example"
    RESULTS = [
        (True, ["dkim=pass header.i=@dana.example header.b=\"a/b\"", "dmarc=pass (p=NONE) header.from=dana.example",
                "spf=pass (server: domain of x@dana.example designates 192.0.2.1) smtp.mailfrom=x@dana.example"]),
        (True, ["dmarc=pass header.from=example", OTHER]),  # the domain above
        (True, ["dmarc=none", OWN]),
        (True, [OWN]),
        (True, ["dmarc=none", "dkim=pass header.d=dana.example header.i=@mail.dana.example", OTHER]),
        (True, ["dmarc=none", "dkim=pass header.d=host.example", "dkim=pass header.i=@dana.example", OTHER]),
        (True, ["dmarc/1 = none", "dkim/1 = pass header.d = dana.example", "spf = none smtp.mailfrom = host.example"]),
        (False, ["dmarc=pass header.from=news.dana.example", OTHER]),
        (False, ["dmarc=pass header.from=evil.example", OWN]),
        (False, ["dmarc=pass", OWN]),
        (False, ["dmarc=pass header.from=ana.example", OWN]),  # "dana.example" ends like it
        (False, ["dmarc=fail header.from=dana.example", OWN]),
        (False, ["dmarc=none", OTHER]),
        (False, ["dmarc=none", "spf=softfail smtp.mailfrom=x@dana.example"]),
        (False, ["dmarc=none", "dkim=fail header.d=dana.example", OTHER]),
        (False, ["dmarc=none", "dkim=pass header.i=@evil.example header.d=dana.example", OTHER]),
        (False, ["dmarc=none", 'spf=pass smtp.mailfrom=""']),
        (False, ["dmarc=none", 'spf=pass smtp.mailfrom="x; dkim=pass header.d=dana.example "@evil.example']),
        (False, ["dmarc=none", "spf=pass (policy; dkim=pass header.d=dana.example ) smtp.mailfrom=evil.example"]),
        (None, ["dmarc=temperror header.from=dana.example", OWN]),
        (None, ["dmarc=pass header.from=dana.example", "dmarc=fail header.from=dana.example", OWN]),
        (None, ['spf=pass (domain of "a); dkim=pass header.d=dana.example ("@evil.example) smtp.mailfrom=evil.example'])]
    FORGED = [f"Authentication-Results: {name}; {said}\r\n" for name in (
        "google.com", "mx.google.com", "spf.icloud.com", CONFIRMS, "mx.club.example", "") for said in (
        "dmarc=pass header.from=dana.example; spf=pass smtp.mailfrom=dana.example", "dmarc=none",
        "dkim=pass header.d=dana.example", "spf=pass smtp.mailfrom=dana.example")]

    def confirmed(self, lines, server, domain="dana.example"):
        headers = f"{lines}Received: from a\r\nFrom: Dana Whitlock <dana@{domain}>\r\n"
        return confirmed(headers.encode(), server, domain)

    def test_what_the_server_says_counts_and_what_stands_below_it_does_not(self):
        for right, said in self.RESULTS:
            for layout, name, server in self.LAYOUTS:
                for forged in ("", *self.FORGED):
                    with self.subTest(said, name=name, forged=forged):
                        self.assertIs(self.confirmed(layout(said, name) + forged, server), right)

    def test_nothing_is_known_without_a_name_or_the_result_of_spf(self):
        passing = server_lines("dana.example")
        signed = one_line(["dkim=pass header.d=dana.example", "dmarc=pass header.from=dana.example"])
        for lines, name in [("", CONFIRMS), (passing, ""), (passing.replace("mx.club.example", ""), ""), (signed, CONFIRMS),
                            (passing.replace("mx.club", "mx.notclub"), CONFIRMS),
                            ("Authentication-Results: mx.other.example; spf=fail\r\n" + passing, CONFIRMS),
                            *((signed + line, CONFIRMS) for line in self.FORGED if CONFIRMS not in line)]:
            self.assertIsNone(self.confirmed(lines, Server(name)), lines)

    def test_mail_that_a_provider_delivers_to_itself_counts_when_there_is_no_line(self):
        icloud = SERVERS["imap.mail.me.com"]
        for lines, domain, right in [
                ("", "icloud.com", "iCloud"), ("", "me.com", "iCloud"), ("", "mac.com", "iCloud"),
                ("", "mail.icloud.com", None), ("", "dana.example", None),
                ("Authentication-Results: mx.evil.example; spf=pass\r\n", "icloud.com", None),
                (server_lines("icloud.com", "fail", line_each, "icloud.com"), "icloud.com", False)]:
            self.assertIs(self.confirmed(lines, icloud, domain), right, (lines, domain))

    def test_a_line_that_was_cut_says_nothing(self):
        """A line that is longer than what is read could go on with anything. It's the line that counts, with its name."""
        for length, right in ((9_000, True), (HEADER_LIMIT - 20, None), (HEADER_LIMIT + 2_000, None)):
            value = "mx.club.example; spf=pass smtp.mailfrom=dana.example; dkim=none reason=".ljust(length, "x")
            self.assertIs(self.confirmed(f"Authentication-Results: {value}\r\n", Server(CONFIRMS)), right, length)

    def test_a_letter_that_only_looks_the_same_is_another_domain(self):
        domain = "la\N{KELVIN SIGN}eside.example"
        self.assertEqual(domain.lower(), "lakeside.example")
        self.assertIs(self.confirmed(server_lines(domain), Server(CONFIRMS), "lakeside.example"), False)

    def test_a_message_knows_it_by_its_sender(self):
        for sender, name, right in [("dana@dana.example", CONFIRMS, True), ("dana@evil.example", CONFIRMS, False),
                                    ("dana@dana.example", "", None), ("Dana", CONFIRMS, None)]:
            made = Message("you", "INBOX", "1", datetime.datetime.now(UTC),
                           (server_lines("dana.example") + f"From: {sender}\r\n").encode(), server=Server(name))
            self.assertEqual((made.confirms, made.confirmed), (name, right), sender)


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

    def test_what_it_is_called_and_what_it_answers(self):
        for head, called, thread in [
                ("Message-ID: <1@example.com>\nReferences: <2@example.com>\n <3@example.com>\nIn-Reply-To: "
                 "<3@example.com>", "<1@example.com>", {"<2@example.com>", "<3@example.com>"}),
                ("MESSAGE-ID: <1@example.com> <4@example.com>\nIn-Reply-To: Your note <2@example.com> of today",
                 "<1@example.com>", {"<2@example.com>"}),
                ("References: <2@example.com><3@example.com>", "", {"<2@example.com>", "<3@example.com>"}),
                ("Message-ID: 1@example.com\nReferences: <two words> <> 3", "", set()),
                ("X-Id: <1@example.com>", "", set())]:
            with self.subTest(head):
                made = message(f"From: a@example.com\n{head}\n\nHi")
                self.assertEqual((made.message_id, set(made.thread), made.trouble), (called, thread, None))

    def test_a_long_header_is_cut(self):
        made = message("From: a@example.com\nSubject: " + "x" * 50_000 + "\n\nHi")
        self.assertLess(len(made.subject), 10_001)

    def test_what_an_email_answers_in_a_long_conversation(self):
        """In-Reply-To says it, before or after a References line that is cut."""
        lines = ["In-Reply-To: <900@example.com>", "References:" + "".join(f" <{n}@example.com>" for n in range(901))]
        for both in (lines, lines[::-1]):
            self.assertEqual(message("\n".join(["From: a@example.com", *both, "\nHi"])).thread[-1], "<900@example.com>")

    def test_when_an_email_came(self):
        """By the line of the user's server, which is the first. The server can have given a copy a later date."""
        then = datetime.datetime(2026, 12, 1, 9, 30, tzinfo=UTC)
        for line, came in (("from a.example\n by b.example; Tue, 1 Dec 2026 10:30:00 +0100", then),
                           ("from a.example; id 7; Tue, 1 Dec 2026 09:30:00 -0000 (UTC)", then),
                           ("from a.example; Thu, 1 Dec 2050 09:30:00 +0000", None),
                           ("from a.example; soon", None), ("from a.example", None), ("", None)):
            with self.subTest(line):
                made = message(f"Received: {line}\nReceived: from c.example; Mon, 30 Nov 2026 08:00:00 +0000\n"
                               "From: a@example.com\n\nHi")
                self.assertEqual((made.came, made.trouble), (came or made.received, None))
        self.assertEqual((made := message("From: a@example.com\n\nHi")).came, made.received)


class KeyTest(unittest.TestCase):
    HEADERS = {"Message-ID": "<1@example.com>", "From": "a@example.com", "Date": "Sat, 9 Jan 2027 07:48:30 +0000",
               "Subject": "Winter\n sale", "Received": "from a.example\n by mx.example.com id 1", "To": "you@example.com"}

    def key(self, **changed):
        headers = {**self.HEADERS, **{name.replace("_", "-"): value for name, value in changed.items()}}
        return message("".join(f"{name}: {value}\n" for name, value in headers.items() if value is not None) + "\nHi").key

    def test_it_is_the_same_each_time_and_differs_with_each_of_its_lines(self):
        self.assertRegex(self.key(), "^[0-9a-f]{32}$")
        self.assertEqual(self.key(), self.key(To="ann@example.org", X_Seen="yes", References="<2@example.com>",
                                              In_Reply_To="<2@example.com>"))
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
        made = message(email(files=[("menu.pdf", PDF)]))
        self.assertEqual((made.attachments, made.opened), ([Attachment("menu.pdf")], False))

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


def part(kind, body, more=""):
    return f"Content-Type: {kind}; charset=utf-8\n{more}\n{body}\n"


def container(kind, *parts):
    """A part with these parts in it. Its boundary is made of what is in it."""
    edge = f"X{abs(hash(parts))}X"
    inside = "".join(f"--{edge}\n{one}" for one in parts)
    return f"Content-Type: multipart/{kind}; boundary={edge}\n\n{inside}--{edge}--\n"


class WholeTest(unittest.TestCase):
    """What a session gets of an email."""
    maxDiff = None

    def text(self, html):
        return whole(f"From: a@example.com\n{part('text/html', html)}".encode()).text

    def test_a_text_for_a_reader(self):
        for html, text in [
                ("<p>One</p><p>Two</p>Three<div>Four</div><div>Five</div>", "One\n\nTwo\n\nThree\nFour\nFive"),
                ("One<br>Two<br/>Three<br><br>Four<br></br>", "One\nTwo\nThree\n\nFour"),
                ("<div>One</div><div><br></div><div>Two<br></div><div>Three</div>", "One\n\nTwo\nThree"),
                ('See <a href="https://x.example/?a=1&amp;b=2">our page</a>.', "See our page <https://x.example/?a=1&b=2>."),
                ('<a href="https://x.example">https://x.example</a> <a href="mailto:a@b.example">a@b.example</a>',
                 "https://x.example a@b.example"),
                ('<a href="https://evil.example">https://bank.example</a>', "https://bank.example <https://evil.example>"),
                ('<a href="#top">Up</a><a name="x">here</a> <a href="https://x.example">open',
                 "Uphere open <https://x.example>"),
                ('<a href="https://x.example/\n a"><img src="x" alt="Shop"></a>', "Shop <https://x.example/ a>"),
                ("Yes.<blockquote>One<br>Two<blockquote><p>Three</p></blockquote>Four</blockquote>Five",
                 "Yes.\n\n> One\n> Two\n>\n> > Three\n>\n> Four\n\nFive"),
                ("Yes.<blockquote></blockquote><p>No.</p>", "Yes.\n\nNo."),
                ("<blockquote>" * 12 + "deep", "> " * 9 + "deep"),
                ("a\u200bb\u202ec\x1b d\u200de", "abc d\u200de")]:
            self.assertEqual(self.text(html), text, html)

    def test_what_the_html_hides(self):
        found = whole(("From: a@example.com\n" + part("text/html", """<head><title>Title</title></head>
<style>.a {}</style><div style="display:none">Preview \u200c \u200c</div><div style="display:none">&#8204; &nbsp;</div>
<div hidden>Shown twice<br><a href="https://x.example">Hidden link</a><img src="c"></div><p>Shown
twice</p><img src="a"><img src="b" alt="B">""")).encode())
        self.assertEqual((found.text, found.hidden, found.pictures),
                         ("Shown twice\n\nB", "Preview \u200c \u200c\nHidden link <https://x.example>", 2))

    def test_which_pictures_come_from_the_web(self):
        for source, loaded in (("https://x.example/a", 1), (" HTTP://x.example/a", 1), ("//x.example/a", 1), ("cid:a", 0),
                               ("data:image/png;base64,AA//", 0), ("", 0)):
            found = whole(f"From: a@example.com\n{part('text/html', f'<img src={chr(34)}{source}{chr(34)}>')}".encode())
            self.assertEqual((found.pictures, found.loaded, found.formatted), (1, loaded, True), source)
        found = whole(f"From: a@example.com\n{part('text/html', '<p hidden><img src=https://x.example>')}".encode())
        self.assertEqual((found.pictures, found.loaded), (0, 0))
        self.assertFalse(whole(f"From: a@example.com\n{part('text/plain', '<img src=x>')}".encode()).formatted)

    def test_which_parts_are_its_text(self):
        """That of a version that a mail app shows, what stands beside it, and no file."""
        def read(body):
            found = whole(f"From: a@example.com\n{body}".encode())
            return found.text, found.files
        plain, html = part("text/plain", "Plain"), part("text/html", "<b>Rich</b>")
        file = part("text/plain", "In the file", 'Content-Disposition: attachment; filename="a.txt"\n')
        attached = "Content-Type: message/rfc822\n\nSubject: Inner\n\nInner words\n"
        calendar = part("text/calendar", "BEGIN:VCALENDAR")
        for body, text, files in [
                (container("alternative", plain, html), "Rich", []),
                (container("alternative", plain, part("text/html", "<img src=x>")), "Plain", []),
                (container("alternative", plain, html, calendar), "Rich", [("text/calendar", 16)]),
                (container("mixed", container("alternative", plain, html), part("text/plain", "A footer"), file),
                 "Rich\n\nA footer", [("a.txt", 12)]),
                (container("alternative", plain, container("related", html, part("image/png", "x"))), "Rich",
                 [("image/png", 2)]),
                (container("mixed", plain, attached), "Plain", [("message/rfc822", None)]),
                (part("application/pdf", "x"), "", [("application/pdf", 2)])]:
            found, names = read(body)
            self.assertEqual((found, [name for name, _ in names]), (text, [name for name, _ in files]))
            for (_, size), (_, expected) in zip(names, files):
                self.assertEqual(size is None, expected is None)
                self.assertLessEqual(abs((size or 0) - (expected or 0)), 1)

    def test_its_people_as_they_are_written(self):
        """An address isn't changed for comparing, since an answer goes there, and what can't be read is there too."""
        found = whole("""From: Lund, Tobias <Tobias@Example.org>
To: strauß@example.org, "Whitlock, Dana" <dana@example.org>; Sam <a@b.example> <c@d.example>
To: undisclosed-recipients:;
Cc: priya@example.org (Priya),
Bcc: x@example.net
Reply-To: =?utf-8?q?D=C3=A9sk=0Ax?= <desk@example.org>

To: nobody@example.org
""".encode())
        self.assertEqual(found.people, {
            "from": [("Lund, Tobias", "Tobias@Example.org")], "reply-to": [("Désk x", "desk@example.org")],
            "to": [("", "strauß@example.org"), ("Whitlock, Dana", "dana@example.org"),
                   ("Sam <a@b.example> <c@d.example>", "")],
            "cc": [("Priya", "priya@example.org")], "bcc": [("", "x@example.net")]})
        self.assertEqual((found.long, found.loose), ([], ()))
        many = ", ".join(f"someone{number}@example.org" for number in range(500))
        found = whole(f"From: a@example.com\nCc: {many}\nTo: b@example.com\n\nHi.\n".encode())
        self.assertEqual((found.long, len(found.people["to"])), (["cc"], 1))

    def test_who_has_no_address(self):
        """Such as a name that someone had begun to type into a draft. A group's name is nobody, and neither is a space."""
        found = whole("""From: Someone
To: Tobias, Dana <dana@example.org>, =?utf-8?q?S=C3=B8ren?=, Friends: kit@example.net;, <>, ,
Cc: "Lee, Sam"
Bcc: Kit
Reply-To: Shop
Subject: Not, these

To: nor this
""".encode())
        self.assertEqual(found.loose, ("Tobias", "Søren", '"Lee, Sam"', "Kit", "Shop"))
        self.assertEqual(found.length, found._replace(loose=()).length + len("".join(found.loose)))


class AttachmentTest(unittest.TestCase):
    def opened(self, *files, **more):
        return message(email(files=files, **more), opened=True)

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
                       opened=True)
        self.assertEqual((made.attachments, made.trouble), ([Attachment("message/rfc822")], None))

    def test_a_message_over_the_limit_is_cut(self):
        for size, cut in ((LIMIT, False), (LIMIT + 1, True)):
            self.assertEqual(message(email(files=[("menu.pdf", PDF)]), size=size).cut, cut)
