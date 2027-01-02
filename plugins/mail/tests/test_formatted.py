"""What is done to an email that a mail app wrote: that it stays as it is, and that a change of words touches these alone."""
import email
import random
import re
import tracemalloc
import unittest

import home  # which makes the plugin's own modules known
import formatted
import layouts
from layouts import alternative, mail
from message import parts, whole
from store import Trouble

# The part of each layout that is the plain version of a formatted text.
PLAIN = {"MAIL": 0, "MAIL_OBJECT": 0, "MAIL_FILES": 0, "IPHONE_PICTURE": 0, "IPHONE": None, "IPHONE_BOLD": 0,
         "GMAIL_PLAIN": None, "GMAIL_BOLD": 0, "GMAIL": 0}


def found(data):
    return list(parts(email.message_from_bytes(data)))


def as_sent(part):
    """A part with its header lines, as it goes from server to server."""
    return part.items(), part.get_payload()


def text(part):
    return part.get_payload(decode=True).decode(part.get_content_charset("utf-8")).replace("\r\n", "\n")


def single(kind, source, charset="utf-8", how="8bit"):
    return (f"Content-Type: {kind}; charset={charset}\r\nContent-Transfer-Encoding: {how}\r\n\r\n".encode()
            + source.encode(charset))


class TakenTest(unittest.TestCase):
    maxDiff = None

    def refused(self, why, function, *args):
        with self.assertRaises(Trouble) as caught:
            function(*args)
        self.assertEqual(str(caught.exception), why)

    def test_each_layout_stays_as_it_is(self):
        """But for its plain version, which says what the formatted one does."""
        for name, data in layouts.EACH.items():
            with self.subTest(name):
                taken = formatted.taken(data)
                before, after = found(data), found(taken)
                self.assertEqual(len(before), len(after))
                for number, (old, new) in enumerate(zip(before, after)):
                    if number == PLAIN[name]:
                        self.assertEqual((text(new), new.get_content_type()), (whole(data).text + "\n", "text/plain"))
                    else:
                        self.assertEqual(as_sent(old), as_sent(new))
                self.assertEqual([whole(taken)], [whole(data)])
                self.assertEqual(formatted.taken(taken), taken)

    def test_a_file_that_only_apples_mail_shows(self):
        """It's attached in what goes out, and a reader sees the same as before. All else stays, also in each other
        layout."""
        data = formatted.taken(layouts.MAIL_OBJECT)
        out = formatted.for_others(data)
        self.assertEqual(out, formatted.for_others(data))
        mail = email.message_from_bytes(out)
        text, form = mail.get_payload()
        self.assertEqual([part.get_content_type() for part in mail.walk()], [
            "multipart/mixed", "multipart/alternative", "text/plain", "multipart/related", "text/html", "image/png",
            "application/pdf"])
        self.assertEqual((form.get_content_disposition(), form.get_filename(), form.get_payload(decode=True)),
                         ("attachment", "The form, 2027.pdf", layouts.FORM))
        self.assertEqual([as_sent(part) for part in parts(text)], [as_sent(part) for part in found(data)[:3]])
        self.assertEqual([whole(out)], [whole(data)])
        self.assertEqual(out.lower().count(b"mime-version"), 1)
        self.assertEqual(formatted.for_others(out), out)
        for name, data in layouts.EACH.items():
            if name != "MAIL_OBJECT":
                self.assertEqual(formatted.for_others(data), data, name)

    def test_what_a_text_shows(self):
        """Such a picture stays, however its id is written, and any other file is attached."""
        for source, id, lines, stays in (
                ('<img src="cid:a@b">', "<a@b>", "Content-Disposition: inline\n", True), ("<IMG SRC=CID:a>", "<a>", "", True),
                ('<img src="cid:a%2Fb&amp;c">', "<a/b&c>", "", True), ('<img src="cid:a%2Fb">', "<a%2Fb>", "", True),
                ("<p style='background:url(cid:a)'>", "<a>", "", True), ('<img src="cid:ab">', "<a>", "", False),
                ('<OBJECT data="cid:a"></OBJECT>', "<a>", "Content-Disposition: inline;\n filename=ü.png\n", False),
                ("<p>Hi.</p>", "<a>", "", False), ("<p>Hi.</p>", "", "Content-Disposition: inline\n", False)):
            with self.subTest([source, id]):
                data = mail("Content-Type: multipart/related; boundary=zz\n\n--zz\nContent-Type: text/html; name=text.html\n\n"
                            f"{source}\n--zz\nContent-Type: image/png; name=ü.png\n{f'Content-Id: {id}' + chr(10) if id else ''}"
                            f"{lines}\nPNG\n--zz--\n")
                out = formatted.for_others(data)
                if stays:
                    self.assertEqual(out, data)
                else:
                    self.assertEqual([part.get_content_disposition() for part in found(out)], [None, "attachment"])
                    self.assertEqual([whole(out)], [whole(data)])

    def test_what_python_may_not_write_anew(self):
        """Lines that begin with "From ", long header lines, names in letters as they are, and an email that is attached."""
        long = "Content-Disposition: attachment; filename=" + "a-long-name-" * 20 + "ü.txt"
        inner = "From: dana@example.org\nSubject: " + "long words " * 20 + "\nX-Folder: ü\n\nFrom here on\n"
        data = mail(f"Content-Type: multipart/mixed; boundary=zz\nContent-Description: {'word ' * 40}ü\n\n--zz\n"
                    f"Content-Type: text/plain; charset=utf-8\n\nFrom the bridge. Grüße\n\n--zz\nContent-Type:text/plain\n{long}\n"
                    f"\nFrom\n\n--zz\n\nno lines above this\n--zz\nContent-Type: message/rfc822\n\n{inner}\n--zz--\n")
        self.assertEqual(formatted.taken(data).replace(b"Content-Type: text/plain\r\nC", b"Content-Type:text/plain\r\nC"), data)

    def test_words_around_the_parts(self):
        """No mail app shows them, so they don't go along. An end that is missing is put there."""
        part = "--zz\nContent-Type: text/plain\n\nHi.\n"
        for before, after in (("", "--zz--\n"), ("before\n", "--zz--\n"), ("", "--zz--\nafter\n"), ("before\n", "")):
            with self.subTest([before, after]):
                self.assertEqual(formatted.taken(mail(f"Content-Type: multipart/mixed; boundary=zz\n\n{before}{part}{after}")),
                                 mail(f"Content-Type: multipart/mixed; boundary=zz\n\n{part}--zz--\n"))

    def test_its_last_line_has_an_end(self):
        """Without one, a mail server doesn't see where the email ends."""
        for data in (single("text/plain", "Hi."), single("text/html", "<b>Hi.</b>=\r\n=", how="quoted-printable")):
            self.assertEqual(formatted.taken(data), data + b"\r\n")
            self.assertEqual(formatted.taken(data + b"\r\n"), data + b"\r\n")

    def test_parts_that_cannot_be_told_apart(self):
        """An email that reads in another way once it's written, which another program might do at once."""
        no_end = mail("Content-Type: multipart/mixed; boundary=zz\n\n--zz\nContent-Type: multipart/mixed\n\nHi.\n--zz--\n")
        without_parts = mail("Content-Type: multipart/mixed\n\nGrüße\n")
        for data in (no_end, without_parts):
            self.refused("its parts can't be told apart", formatted.taken, data)

    def test_a_line_that_would_become_two(self):
        """A form feed in a header line: one Python writes it as it is, and another one as the end of the line."""
        data = mail("Content-Type: text/plain\nContent-Description: a\x0cBcc: x@y.example\n\nHi.\n")
        try:
            self.assertEqual(formatted.taken(data), data)
        except Trouble as e:
            self.assertEqual(str(e), "its parts can't be told apart")

    def test_several_formatted_versions(self):
        """Only one of them is seen, so nobody would know what the other says."""
        why = "it has several versions of its text, and only one of them could be shown to you"
        self.refused(why, formatted.taken, alternative(("text/plain", "One"), ("text/html", "Two"), ("text/html", "Three")))
        self.refused(why, formatted.taken, alternative(("text/html", "Two"), ("text/plain", "Three")))
        self.refused(why, formatted.taken, alternative(("text/plain", "One"), ("text/html", "<div></div>")))

    def test_each_plain_version_has_its_own_text(self):
        """Two formatted texts in one email, and a text below them both."""
        def both(plain, rich):
            return [(alternative(("text/plain", plain), ("text/html", f"<p>{rich}</p>"))).decode().replace("zz", rich)]
        data = mail("Content-Type: multipart/mixed; boundary=all\n\n--all\n").decode() + "\r\n--all\r\n".join(
            [*both("old", "One"), *both("old", "Two"), "Content-Type: text/plain\r\n\r\nThree"]) + "\r\n--all--\r\n"
        self.assertEqual([text(part).strip() for part in found(formatted.taken(data.encode()))],
                         ["One", "<p>One</p>", "Two", "<p>Two</p>", "Three"])

    def test_how_the_plain_version_was_laid_out(self):
        """A reader would join lines of the new text by it."""
        data = alternative(("text/plain; format=flowed; delsp=yes", "Hi."), ("text/html", "<p>Hi. </p><p>You</p>"))
        plain = found(formatted.taken(data))[0]
        self.assertEqual(plain["content-type"], 'text/plain; charset="utf-8"')

    def test_an_invitation_stays(self):
        """It's another version of the text by its place, and mail apps show it beside that."""
        data = alternative(("text/plain", "Hi."), ("text/html", "<p>Hi.</p>"), ("text/calendar", "BEGIN:VCALENDAR"))
        self.assertEqual([as_sent(part) for part in found(formatted.taken(data))][1:], [as_sent(part) for part in found(data)][1:])

    def test_a_picture_alone(self):
        """A mail app shows the picture, so the plain version can't say something else."""
        for plain in ("[image: map.png]", ""):
            taken = formatted.taken(alternative(("text/plain", plain), ("text/html", '<img src="cid:x">')))
            self.assertEqual([text(part).strip() for part in found(taken)], ["", '<img src="cid:x">'])


class WordsTest(unittest.TestCase):
    maxDiff = None
    refused = TakenTest.refused

    def source(self, data, number):
        return text(found(data)[number])

    def test_words_in_each_layout(self):
        """That piece of the source is another one, each other part is as it was, and the plain version follows."""
        for name, number, old, new, was, now in (
                ("MAIL", 1, "Thursday at 3", "Friday at 4", "Thursday&nbsp;at 3 works", "Friday at 4 works"),
                ("MAIL", 1, "me. Über the", "us. Under the", "me. &Uuml;ber the", "us. Under the"),
                ("MAIL", 1, "Hello Dana", "Zoë <3 & all\nof you", "Hello Dana", "Zo&#235; &lt;3 &amp; all<br>of you"),
                ("MAIL_FILES", 4, "And the form.", "And both forms.", "And the form.", "And both forms."),
                ("MAIL_OBJECT", 1, "And the form.", "And both.", "And the form.", "And both."),
                ("IPHONE_PICTURE", 1, "Sent from my iPhone", "", "Sent from my iPhone", ""),
                ("GMAIL_BOLD", 1, "Hello Dana", "Hi Dana", "Hello", "Hi"),
                ("IPHONE", 0, "3 works for me.", "4 works,\n日本.", "3 works for \nme.", "4 works,\n日本."),
                ("IPHONE", 2, "Sent from my iPhone", "", "Sent from my iPhone", ""),
                ("IPHONE_BOLD", 1, "at 3", "at 4", "at 3", "at 4"),
                ("GMAIL_PLAIN", 0, "last week we could", "ever, we", "last week we\ncould", "ever, we"),
                ("GMAIL", 1, "the map", "it", "the map", "it")):
            with self.subTest([name, old]):
                data = formatted.taken(layouts.EACH[name])
                changed, times = formatted.reworded(data, old, new)
                self.assertEqual(times, 1)
                self.assertEqual(self.source(data, number).count(was), 1)
                self.assertEqual(self.source(changed, number), self.source(data, number).replace(was, now))
                for place, (one, other) in enumerate(zip(found(data), found(changed))):
                    if place == PLAIN[name]:
                        self.assertEqual(text(other), whole(changed).text + "\n")
                        self.assertNotEqual(text(one), text(other))
                    elif place != number:
                        self.assertEqual(as_sent(one), as_sent(other))
                self.assertEqual(" ".join(whole(changed).text.split()),
                                 " ".join(" ".join(whole(data).text.split()).replace(old, new).split()))
                self.assertNotRegex(changed, b"(?<!\r)\n|\r(?!\n)")

    def test_words_that_are_not_there_once(self):
        """Then the bytes are as they were."""
        gmail = alternative(("text/plain", "x"), ("text/html", "<p>One two</p><p>two One</p>"))
        for data, old, times in (
                (layouts.MAIL, "the", 2), (layouts.MAIL, "bridge, not", None), (layouts.MAIL, "3\nworks", 1),
                (layouts.MAIL, "Dana, Thursday", None), (layouts.MAIL, "overflow", 0), (layouts.MAIL, "*not*", 0),
                (layouts.MAIL_FILES, "the", 1), (layouts.IPHONE, "the", 1), (layouts.IPHONE, "Sent", 1), (layouts.IPHONE, "e", 5),
                (layouts.GMAIL, "bridges.example", 0), (layouts.GMAIL, "bridge.png", 0), (layouts.GMAIL, "hidden words", 0),
                (gmail, "two", 2), (gmail, "two two", None), (gmail, "nowhere", 0)):
            with self.subTest(old):
                changed, count = formatted.reworded(data, old, "x")
                self.assertEqual(count, times)
                self.assertEqual(changed == data, times != 1)

    def test_words_with_tags_in_them(self):
        """They count as a reader sees them, and only what differs is written, in the formatting that it had."""
        bold = "<div><b>Thursday</b> at 3 works.</div><div>Priya</div>"
        quote = "<blockquote>Hi Priya,<div>does Thursday at 3 work?</div></blockquote>"
        for source, old, new, now in (
                (bold + quote, "Thursday at 3", "Friday at 3", 2), (bold + quote, "Priya", "Priya N.", 2),
                (bold + quote, "Thursday at 3 works", "Friday at 3 works", bold.replace("Thursday", "Friday") + quote),
                (bold + quote, "at 3 works.\nPriya", "at 3 works.\nPriya N.", bold.replace("Priya", "Priya N.") + quote),
                (bold, "Thursday at 3", "Thursday at 4 or 5", bold.replace("3", "4 or 5")),
                (bold, "Thursday at 3", "Thursday or Friday at 3", bold.replace("at", "or Friday at")),
                (bold, "Thursday at", "On Thursday at", bold.replace("Thu", "On Thu")),
                (bold, "Thursday at 3 works", "Thursday works", bold.replace("at 3 ", "")),
                (bold, "Thursday at 3", "Friday at 4", None), (bold, "3 works.\nPriya", "3 works. Priya", None),
                (bold, "Thursday at 3", "at 3", "<div><b></b>at 3 works.</div><div>Priya</div>"),
                (bold, "Thursday at", "", "<div><b></b> 3 works.</div><div>Priya</div>"),
                (bold + quote, "on Thursday", "", 0), ("<p>ha ha<br>ha</p>", "ha ha", "ha", 2),
                ("<p>(<b>a</b>,<br><i>b</i>)</p>", "a,\nb", "c,\nb", "<p>(<b>c</b>,<br><i>b</i>)</p>"),
                ("<b>two</b> boats.<p>Or two?</p>", "two boats", "boats", "<b></b>boats.<p>Or two?</p>"),
                ("<p>on <b>two</b> boats.<p>two", "on two boats", "on boats", "<p>on <b></b>boats.<p>two"),
                ("<p>a<i>&NotEqualTilde;b</i></p>", "a\u2242\u0338b", "b", "<p><i>b</i></p>"),
                ("<p>a,</p>\n<p>b</p>", "a,\nb", "a,b", None), ("<p>a<span hidden><br></span>b</p>", "ab", "ac", None),
                ("<p>a<br>b</p>", "a\nb", "a b", "<p>a b</p>"), ("<p>a<br/>b</p>", "a\nb", "a\nc", "<p>a<br/>c</p>"),
                ("<p>a<br/>b c</p>", "a\nb", "x", "<p>x c</p>"),
                ("<p>un<i>believ</i>able&nbsp;<br>so</p>", "unbelievable so", "unbelievable too",
                 "<p>un<i>believ</i>able&nbsp;<br>too</p>"),
                ("<p>un<i>believ</i>able</p>", "un believable", "x", 0), ("<p>a</p><p>b</p>", "ab", "x", 0),
                ("<p>a<span hidden>, not</span> b</p>", "a b", "a c", "<p>a<span hidden>, not</span> c</p>"),
                ("a<div hidden>x</div>b", "ab c", "x", 0), ("a<div hidden>x</div>b", "ab", "x", None),
                ('a<img src="cid:x">b c', "a b c", "a b d", 'a<img src="cid:x">b d')):
            with self.subTest([source, old, new]):
                data = single("text/html", source)
                changed, times = formatted.reworded(data, old, new)
                if isinstance(now, str):
                    self.assertEqual((times, self.source(changed, 0).strip()), (1, now))
                else:
                    self.assertEqual((times, changed), (now, data))

    def test_where_new_words_go(self):
        """Not to the end of the line above, and not into what nobody sees."""
        for source, old, new, now in (
                ("a<br>b", "a\nb", "a\nx b", "a<br>x b"), ("a<br>b", "a\nb", "a\nx\nb", "a<br>x<br>b"),
                ("a<div>b</div>", "a\nb", "a\nx\nb", "a<div>x<br>b</div>"), ("a<br>b", "a\nb", "a x\nb", "a x<br>b"),
                ("<p>a</p>\n<p><b>b</b></p>", "a\n\nb", "a\n\nx b", "<p>a</p>\n<p><b>x b</b></p>"),
                ("<p>a</p><p>b</p>", "a\n\nb", "a x\n\nb", "<p>a x</p><p>b</p>"),
                ("a <span hidden>y</span>b", "a b", "a x b", "a x <span hidden>y</span>b"),
                ("a<br><span hidden>y</span>b", "a\nb", "a\nx b", "a<br>x <span hidden>y</span>b"),
                ("a <b>b</b>", "a b", "a x b", "a x <b>b</b>"), ("<b>a</b> b", "a b", "a x b", "<b>a</b> x b"),
                ("<b>a</b>, b", "a, b", "a x, b", "<b>a x</b>, b"), ("a<br><b>b</b>", "a\nb", "a\nx\nb", "a<br>x<br><b>b</b>")):
            with self.subTest([source, new]):
                changed, times = formatted.reworded(single("text/html", source), old, new)
                self.assertEqual((times, self.source(changed, 0).strip()), (1, now))

    def test_any_words(self):
        """After a change, a reader sees the email as it was with the new words in place of the old ones, whatever tags
        are where. Or nothing was changed. When words are only taken out, the lines around them stay."""
        pick, done = random.Random(3), 0
        tags = ["<b>", "</b>", "<div>", "</div>", "<p>", "</p>", "<br>", "<br/>", "<span hidden>no</span>", " ", " ", " ", " ",
                "&nbsp;", "\n", ", ", ".", "<i>", "</i>", "<!-- no -->"]
        for _ in range(4000):
            source = "".join(f"w{n}" + "".join(pick.choices(tags, k=pick.choice((1, 1, 2, 3)))) for n in range(8))
            data = single("text/html", source)
            seen = whole(data).text
            tokens = formatted.pieces(seen)
            start = pick.randrange(len(tokens))
            old = "".join(tokens[start:start + pick.randint(1, 7)]).strip()
            new = formatted.pieces(old)
            at = pick.randrange(len(new) + 1)
            new[at:at + pick.randrange(3)] = pick.choice(([], ["x"], ["x", " "], [" ", "x"], ["x", "\n"]))
            new = "".join(new).strip()
            if not old or not new or not re.search(r"\w", old):
                continue
            with self.subTest([source, old, new]):
                changed, times = formatted.reworded(data, old, new)
                if times:
                    done += 1
                    between = " " if "x" in new else ""
                    self.assertEqual(between.join(whole(changed).text.split()),
                                     between.join(seen.replace(old, new, 1).split()))
                else:
                    self.assertEqual((times, changed), (None, data))
        self.assertGreater(done, 2000)

    def test_words_that_are_there_often(self):
        """They're counted, and that takes no copy of a long email for each."""
        data = single("text/html", "<p>the</p>" * 20000)
        tracemalloc.start()
        self.addCleanup(tracemalloc.stop)
        self.assertEqual(formatted.reworded(data, "the", "a"), (data, 20000))
        self.assertLess(tracemalloc.get_traced_memory()[1], 200_000_000)

    def test_words_in_two_parts(self):
        data = alternative(("text/plain", "One here"), ("text/html", "<p>One there</p>"), kind="mixed")
        self.assertEqual(formatted.reworded(data, "One", "x"), (data, 2))
        changed, _ = formatted.reworded(data, "One there", "x")
        self.assertEqual([text(part).strip() for part in found(changed)], ["One here", "<p>x</p>"])

    def test_what_stands_for_a_character(self):
        """"&b" in an address isn't one, and neither is what no reader sees."""
        for source, old, now in (
                ("x?a=1&b=2", "b=2", "x?a=1&!"), ("x?a=1&b=2", "a=1&b=2", "x?!"), ("a &amp b", "& b", "a !"),
                ("&#8364;5 &euro; &nbsp; 6", "€5 € 6", "!"), ("a\x00b<i>c</i>", "ab", "!<i>c</i>"),
                ("so&shy;ft &#8203;word", "soft word", "!"), ("<p>a<!-- b -->c</p>", "a", "<p>!<!-- b -->c</p>"),
                ("a < b", "<", "a ! b"), ("<textarea>a<b>c</textarea>", "c", "<textarea>a<b>!</textarea>")):
            with self.subTest(source):
                changed, times = formatted.reworded(single("text/html", source), old, "!")
                self.assertEqual((times, self.source(changed, 0).strip()), (1, now))

    def test_a_long_line(self):
        """Python breaks it with line ends that aren't those of mail."""
        changed, _ = formatted.reworded(single("text/html", f"<p>{'word ' * 600}end</p>"), "end", "ënd")
        self.assertNotRegex(changed, b"(?<!\r)\n|\r(?!\n)")
        self.assertLess(max(map(len, changed.split(b"\r\n"))), 80)
        self.assertEqual(whole(changed).text, "word " * 600 + "ënd")

    def test_the_encoding_stays(self):
        """As long as it has the new words. What can't be read isn't written over."""
        for kind, charset, new, after in (
                ("text/plain", "iso-8859-1", "schön", "iso-8859-1"), ("text/plain", "iso-8859-1", "日本", "utf-8"),
                ("text/html", "iso-8859-1", "日本", "iso-8859-1"), ("text/plain", "us-ascii", "schön", "utf-8"),
                ("text/plain", "ascii", "schön", "utf-8")):
            with self.subTest([charset, new]):
                changed, _ = formatted.reworded(single(kind, "Gr" + "üß" * (charset[0] == "i") + "e, old", charset), "old", new)
                part, = found(changed)
                self.assertEqual(part.get_content_charset(), after)
                self.assertEqual(whole(changed).text, "Gr" + "üß" * (charset[0] == "i") + f"e, {new}")
        odd = single("text/plain", "Hi.").replace(b"utf-8", b"x-nobody-knows")
        for data in (odd, single("text/plain", "Hi.").replace(b"utf-8", b'"a\x00b"'), single("text/plain", "Hi.") + b"\xff"):
            self.refused("Its text is in an encoding that can't be read here, so words in it can't be changed",
                         formatted.reworded, data, "Hi", "x")

    def test_words_in_front(self):
        for data, old, now in (
                (single("text/plain", "Hi.\r\n"), "", "Zoë,\n\nHi.\n"), (single("text/html", "<b>Hi.</b>"), "",
                                                                      "<div>Zo&#235;,</div><div><br></div><b>Hi.</b>"),
                (single("text/html", "<html><body class=x\n>Hi.<body>"), "",
                 "<html><body class=x\n><div>Zo&#235;,</div><div><br></div>Hi.<body>"),
                (single("text/plain", ""), "", "Zoë,\n\n")):
            changed, times = formatted.reworded(data, old, "Zoë,")
            self.assertEqual((times, self.source(changed, 0).rstrip("\n")), (1, now.rstrip("\n")))
        front = formatted.reworded(layouts.IPHONE, "", "Dear Dana,")[0]
        self.assertEqual([self.source(front, 0)[:17], self.source(front, 2)], ["Dear Dana,\n\nLook ", self.source(layouts.IPHONE, 2)])

    def test_a_draft_without_words(self):
        """A picture has no place for them, and a text that is empty does."""
        picture = mail("Content-Type: image/png\nContent-Transfer-Encoding: base64\n\nAAAA\n")
        self.refused("It has no text that words can be put into. Write them in your mail app, and hand it back again",
                     formatted.reworded, picture, "", "Hi.")
        changed, _ = formatted.reworded(alternative(("text/plain", ""), ("text/html", "<div><br></div>")), "", "Hi.")
        self.assertEqual(whole(changed).text, "Hi.")
        self.assertEqual(text(found(changed)[0]), "Hi.\n")

    def test_the_last_words(self):
        """They can go when something else is there to be seen."""
        for data in (single("text/plain", "Hi."), single("text/html", "<p>Hi.</p>"),
                     alternative(("text/plain", "Hi."), ("text/html", "<p>Hi.</p>"))):
            self.refused("Nothing was changed, since no text would be left in it", formatted.reworded, data, "Hi.", "")
        for data in (alternative(("text/plain", "Hi."), ("text/html", '<p>Hi.</p><img src="cid:x">')),
                     alternative(("text/plain", "Hi."), ("text/plain", "You."), kind="mixed")):
            changed, _ = formatted.reworded(formatted.taken(data), "Hi.", "")
            self.assertNotIn("Hi.", whole(changed).text)
