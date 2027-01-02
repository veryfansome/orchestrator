"""What is done to an email with formatting, pictures and files: that it stays as it is, that a change of words touches
these alone, and what goes along when it's passed on."""
import email
import hashlib
import random
import re
import tracemalloc
import unittest
import unittest.mock

import home  # which makes the plugin's own modules known
import formatted
import layouts
from layouts import alternative, mail
from message import kind_of, parts, seen, to_text, visible, whole
from store import Trouble

# The part of each layout that is the plain version of a formatted text.
PLAIN = {"MAIL": 0, "MAIL_OBJECT": 0, "MAIL_FILES": 0, "IPHONE_PICTURE": 0, "IPHONE": None, "IPHONE_BOLD": 0,
         "GMAIL_PLAIN": None, "GMAIL_BOLD": 0, "GMAIL": 0}


# What goes along of an email that is passed on: the kinds of its parts and the names of its files, with its files and
# without them. Each that isn't here has one text, and keeps it.
BOTH = "alternative[plain, html]"
ALONG = {
    "two versions": (BOTH, [], BOTH, []),
    "picture": ("related[html, png]", ["cover.png"], "related[html, png]", ["cover.png"]),
    "pdf": (f"mixed[{BOTH}, pdf]", ["invoice.pdf"], f"mixed[{BOTH}]", []),
    "picture, calendar and pdf": ("mixed[alternative[plain, related[html, png]], pdf]", ["cover.png", "invoice.pdf"],
                                  "mixed[alternative[plain, related[html, png]]]", ["cover.png"]),
    "mixed of one": ("mixed[html]", [], "mixed[html]", []),
    "related of one": (f"related[{BOTH}]", [], f"related[{BOTH}]", []),
    "invitation": (f"mixed[{BOTH}, ics]", ["invite.ics"], f"mixed[{BOTH}]", []),
    "invitation without a word": ("alternative[plain]", [], "alternative[plain]", []),
    "invitation with empty html": (BOTH, [], BOTH, []),
    "invitation as a file, without a word": ("mixed[alternative[plain], ics]", ["invite.ics"],
                                             "mixed[alternative[plain]]", []),
    "signed": (f"mixed[{BOTH}]", [], f"mixed[{BOTH}]", []),
    "amp": (BOTH, [], BOTH, []),
    "two html versions": (BOTH, [], BOTH, []),
    "two html versions, one with a picture": (f"mixed[{BOTH}, png]", ["cover.png"], BOTH, []),
    "pdf in a version": ("mixed[alternative[html], pdf]", ["invoice.pdf"], "alternative[html]", []),
    "two html parts": ("mixed[html, html]", [], "mixed[html, html]", []),
    "pdf as a version": ("mixed[alternative[plain], pdf]", ["invoice.pdf"], "alternative[plain]", []),
    "pdf and calendar as versions": ("mixed[plain, alternative[calendar], pdf]", ["text/calendar", "invoice.pdf"],
                                     "mixed[plain]", []),
    "html is a picture": (BOTH, [], BOTH, []),
    "html is empty": ("alternative[plain]", [], "alternative[plain]", []),
    "attached email": ("mixed[html, rfc822[plain]]", ["old.eml"], "mixed[html]", []),
    "text around a video": ("mixed[plain, mp4, plain]", ["v.mp4"], "mixed[plain, plain]", []),
    "pdf alone": ("mixed[plain, pdf]", ["invoice.pdf"], "mixed[plain]", []),
    "pdf in mixed": ("mixed[plain, mixed[pdf]]", ["invoice.pdf"], "mixed[plain]", []),
    "picture alone": ("mixed[plain, png]", ["image/png"], "mixed[plain]", []),
    "no parts": ("plain", [], "plain", []),
    "MAIL": (BOTH, [], BOTH, []),
    "MAIL_OBJECT": ("mixed[alternative[plain, related[html, png]], pdf]", ["bridge.png", "The form, 2027.pdf"],
                    "alternative[plain, related[html, png]]", ["bridge.png"]),
    "MAIL_FILES": ("alternative[plain, mixed[html, png, pdf, html]]", ["bridge.png", "form.pdf"],
                   "alternative[plain, mixed[html, png, html]]", ["bridge.png"]),
    "IPHONE_PICTURE": ("alternative[plain, related[html, png]]", ["image0.png"],
                       "alternative[plain, related[html, png]]", ["image0.png"]),
    "IPHONE": ("mixed[plain, png, plain]", ["IMG_0412.png"], "mixed[plain, plain]", []),
    "IPHONE_BOLD": (BOTH, [], BOTH, []),
    "GMAIL_BOLD": (BOTH, [], BOTH, []),
    "GMAIL": (f"mixed[related[{BOTH}, png], pdf]", ["bridge.png", "form.pdf"],
              f"mixed[related[{BOTH}, png]]", ["bridge.png"]),
}
HEADING = "From: Corner Books <letters@corner-books.example>\nSubject: <b>Books</b> & more"


def passed(data, files=True, looked_at=None):
    """An email as it's passed on, below the heading."""
    return formatted.forwarded(formatted.below(data.decode("latin-1")).encode("latin-1"), HEADING, files,
                               looked_at or whole(data))


def tree(part):
    """The kind of a part, with those of the parts in it."""
    kind = part.get_content_subtype()
    return f"{kind}[{', '.join(map(tree, part.get_payload()))}]" if part.is_multipart() else kind


def source(part):
    """The text of a part as it's written, with one kind of line end."""
    return to_text(part.get_payload(decode=True), part.get_content_charset()).replace("\r\n", "\n").strip()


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
                ("text/plain", "ascii", "schön", "utf-8"), ("text/plain", "shift_jis", "¥5", "utf-8"),
                ("text/plain", "shift_jis", "本", "shift_jis"), ("text/html", "utf-16", "schön", "utf-8")):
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


class PassedOnTest(unittest.TestCase):
    """An email that goes along with a forward."""
    maxDiff = None

    def refused(self, why, function, *args):
        with self.assertRaises(Trouble) as caught:
            function(*args)
        self.assertEqual(str(caught.exception), why)

    def test_what_goes_along(self):
        """Each text as it's shown, with its plain version, the pictures in it, and the files if they're wanted. No
        other version of it and no signature."""
        for name, data in {**layouts.RECEIVED, **layouts.EACH}.items():
            kind = tree(email.message_from_bytes(data))
            expected = ALONG.get(name, (kind, [], kind, []))
            for files, kinds, names in ((True, *expected[:2]), (False, *expected[2:])):
                with self.subTest(name, files=files):
                    out = passed(data, files)
                    self.assertEqual((tree(email.message_from_bytes(out)), [name for name, _ in whole(out).files]),
                                     (kinds, names))
                    self.assertEqual(formatted.for_others(out), out)
                    self.assertEqual(out.lower().count(b"mime-version"), 1)

    def test_it_is_the_original(self):
        """But for the heading, which is in front of its text and behind what that has for all of it. Each other part is
        as it was, and a plain version says what the formatted one does."""
        put_in = formatted.in_front(HEADING)
        self.assertEqual(put_in, f'<div style="{formatted.STYLE}">From: Corner Books &lt;letters@corner-books.example'
                                 "&gt;<br>Subject: &lt;b&gt;Books&lt;/b&gt; &amp; more<br><br></div>")

        def same(part):
            return part["Content-Type"], part["Content-ID"], part.get_payload()
        for name, data in {**layouts.RECEIVED, **layouts.EACH}.items():
            with self.subTest(name):
                out = passed(data)
                mail, was = email.message_from_bytes(out), [same(part) for part in found(data)]
                first = next(seen(mail)).part
                # An attached email has a test of its own.
                others = [part for part in parts(mail) if part is not first and not part.is_multipart()]
                if kind_of(first) == "text/html":
                    now = source(first)
                    self.assertEqual(now.count(put_in), 1)
                    self.assertIn(now.replace(put_in, ""), [
                        source(part) for part in found(data) if kind_of(part) == "text/html"])
                    plain = [part for part in others if kind_of(part) == "text/plain"]
                    self.assertEqual([source(part) for part in plain], [whole(out).text] * len(plain))
                    others = [part for part in others if part not in plain]
                self.assertEqual([part for part in map(same, others) if part not in was], [])
        for name, front in (
                ("html", '<!DOCTYPE html><html><head><style>p{color:#800}</style></head><body bgcolor="#f4f4f4">'),
                ("no body", ""), ("words before the body", ""),
                ("pre", "<html>\n<head>\n</head>\n<body>"), ("open tags", "<html><body>"), ("two bodies", '<body class="a">'),
                ("body in a comment", '<html><head></head><!--[if mso]><body class="mso"><![endif]-->'
                                      '<!--[if !mso]><!--><body style="background:#efe">')):
            html, = found(passed(layouts.RECEIVED[name]))
            self.assertEqual(source(html).partition(put_in)[0], front)

    def test_an_attached_email_stays_as_it_is(self):
        """But for a space that Python puts behind the colon of a line without one, which means nothing in mail."""
        inner = layouts.OLD_EMAIL.partition(b"\r\n\r\n")[2]
        self.assertIn(inner.replace(b"From:T", b"From: T"), passed(layouts.RECEIVED["attached email"]))

    def test_how_it_is_written(self):
        """In the encoding that it has, unless that's unknown, lacks a character or has the usual ones in another way.
        What couldn't be read is seen as before."""
        for name, charset in (
                ("html", "utf-8"), ("latin-1", "iso-8859-1"), ("plain latin-1", "iso-8859-1"),
                ("shift-jis", "shift_jis"), ("another set in meta", "iso-2022-jp"), ("utf-16", "utf-8"),
                ("unknown set", "utf-8"), ("wrong bytes", "utf-8"), ("no mime", "utf-8")):
            with self.subTest(name):
                data = layouts.RECEIVED[name]
                out = passed(data)
                part, = found(out)
                self.assertEqual(part.get_content_charset(), charset)
                self.assertEqual(whole(out).text, f"{HEADING}\n\n{whole(data).text}")
        self.assertIn("本の知らせ", whole(passed(layouts.RECEIVED["shift-jis"])).text)
        out, _ = formatted.with_words(passed(layouts.RECEIVED["plain latin-1"]), "", "¥5 日本")
        self.assertEqual((found(out)[0].get_content_charset(), whole(out).text),
                         ("utf-8", f"¥5 日本\n\n{HEADING}\n\nUn café."))

    def test_any_words_in_front(self):
        """They're seen as they come back, what is below them stays, and without them all is as before."""
        pick = random.Random(4)
        bits = ["Hi", "<b>", "</div>", "&amp;", "&#65;", "&", "\n", "\n\n", " ", "  ", "\u00a0", "\t", "é", "¥", "本",
                "\u202e", "\u200b", "👩\u200d🔧", "<!--", '"', "From: x", "> "]
        for name in ("html", "pdf", "picture", "invitation", "shift-jis", "latin-1", "open tags", "html is a picture",
                     "words before the body", "plain", "plain indented", "text around a video", "pdf alone", "nothing"):
            data = passed(layouts.RECEIVED[name])
            below = whole(data)
            plain = kind_of(next(seen(email.message_from_bytes(data))).part) == "text/plain"
            for _ in range(60):
                one, two = (visible("".join(pick.choices(bits, k=pick.randint(1, 9)))).strip() for _ in range(2))
                with self.subTest([name, one, two]):
                    once, first = formatted.with_words(data, "", one)
                    twice, second = formatted.with_words(once, first, two)
                    for out, words, typed in ((once, first, one), (twice, second, two)):
                        seen_now = "\n\n".join(filter(None, [words, below.text]))
                        self.assertEqual(whole(out), below._replace(text=seen_now))
                        self.assertEqual(words.split(), typed.split())
                        self.assertTrue(words == typed or not plain)
                    out, _ = formatted.with_words(twice, second, "")
                    self.assertEqual(whole(out), below)
                    self.assertEqual(*([source(part) for part in found(one) if kind_of(part).startswith("text/")]
                                       for one in (out, data)))

    def test_words_of_another_version(self):
        """They aren't taken for a part of the original."""
        for name in ("html", "pdf"):
            out, words = formatted.with_words(passed(layouts.RECEIVED[name]), "", "Hi Dana.")
            with unittest.mock.patch.object(formatted, "STYLE", "color: #000"):
                self.refused("Your words in it were written by another version of this plugin, so they can't be "
                             "changed. Drop it, and forward the email anew", formatted.with_words, out, words, "Hello.")

    def test_what_claude_did_not_look_at(self):
        """It looked at the email as it came. Spaces make no difference, since the text has something in front now."""
        why = "with your words in front, its text would be another one than Claude looked at"
        for name in ("html", "plain indented"):
            data = layouts.RECEIVED[name]
            looked_at = whole(data)
            for other in (looked_at._replace(text=looked_at.text + " more"), looked_at._replace(text=""),
                          looked_at._replace(hidden="Another line")):
                self.refused(why, passed, data, True, other)
        picture = layouts.RECEIVED["html is a picture"]
        self.assertEqual(whole(passed(picture)).text, HEADING)
        self.refused(why, passed, picture, True, whole(picture)._replace(hidden="Another line"))

    def test_no_place_for_words(self):
        """What is passed on always has one."""
        self.refused("there is no text in it that words could stand in front of",
                     formatted.with_words, layouts.INVOICE, "", "Hi.")

    def test_one_that_nobody_can_read_for_sure(self):
        """Python finds no parts in the inner container here, and another program might."""
        for words in ("Hi.", "Hé."):
            self.refused("its parts can't be told apart", passed, layouts.TOP + layouts.mail(
                f"Content-Type: multipart/mixed; boundary=a\n\n--a\nContent-Type: multipart/mixed\n\n{words}\n--a--\n"))

    def test_any_layout(self):
        """It's passed on, or the user gets to know that it can't be."""
        pick = random.Random(5)
        leaves = [*map(layouts.text, ("", " ", "hi\n")), *map(layouts.html, (
            "", "<p>&nbsp;</p>", "<p>yo</p>", '<img src="cid:cover">')), layouts.ENTRY, layouts.INVOICE, layouts.COVER,
            layouts.leaf("text/x-amp-html", "<p>amp</p>"), layouts.OLD_EMAIL]

        def some(depth=0):
            if depth == 3 or pick.random() < .45:
                return pick.choice(leaves)
            return layouts.several(pick.choice(("mixed", "alternative", "related", "signed")),
                                   *(some(depth + 1) for _ in range(pick.randint(1, 3))))
        done, number = 0, 1500
        for _ in range(number):
            data, files = layouts.TOP + some(), pick.random() < .7
            with self.subTest(data):
                try:
                    out = passed(data, files)
                except Trouble:
                    continue
                done += 1
                self.assertTrue(whole(out).text.startswith(HEADING))
                self.assertLessEqual({name for name, _ in whole(out).files}, {name for name, _ in whole(data).files})
        self.assertGreater(done, number * .9)

    def test_files_at_the_end(self):
        """Behind what is there, in place of the last ones that were put there, and the same each time."""
        one, two, three = (formatted.file_part(f"{name}.txt", name.encode()) for name in ("one", "two", "three"))
        for name, inside in (("html", ["html"]), ("two versions", [BOTH]), ("pdf", [BOTH, "pdf"]),
                             ("picture", ["related[html, png]"])):
            data = passed(layouts.RECEIVED[name])
            files = whole(data).files

            def has(out, *names):
                mail = email.message_from_bytes(out)
                self.assertEqual(tree(mail), f"mixed[{', '.join([*inside, *(['plain'] * len(names))])}]")
                self.assertEqual(whole(out), whole(data)._replace(
                    files=[*files, *((f"{name}.txt", len(name)) for name in names)]))
                self.assertEqual([part.get_payload(decode=True).decode() for part in found(out)[len(found(data)):]],
                                 [*names])
            with self.subTest(name):
                both = formatted.attached(data, [one, two])
                self.assertEqual(both, formatted.attached(data, [one, two]))
                has(both, "one", "two")
                has(formatted.attached(both, [three]), "one", "two", "three")
                has(formatted.attached(both, [three], 2), "three")
                has(formatted.attached(both, [], 2))

    def test_a_file_as_a_part(self):
        data = bytes(range(256)) * 20
        any_kind = "application/octet-stream"
        for name, kind in (("form.pdf", "application/pdf"), ("a.TXT", "text/plain"), ("old.eml", any_kind),
                           ("page.mhtml", any_kind), ("a.tar.gz", any_kind), ("no ending", any_kind),
                           ("letter.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
                           ('Ü "1"; x.png', "image/png")):
            part = email.message_from_bytes(formatted.file_part(name, data).as_bytes())
            self.assertEqual((part.get_content_type(), part.get_content_disposition(), whole(part.as_bytes()).files),
                             (kind, "attachment", [(name, len(data))]))
            self.assertEqual(hashlib.sha256(part.get_payload(decode=True)).digest(), hashlib.sha256(data).digest())
