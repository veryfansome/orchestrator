"""The parts of an email with formatting, pictures or files: its plain version, words in it or in front of it, what goes
along when it's passed on, and files at its end. What nobody asked to change stays as it is, byte for byte, unless its
bytes don't fit the encoding that it names. No network, and it opens no file itself. Only `mimetypes` looks into the
Mac's own list of kinds of files, which has more than Python's, such as Word's.

`data` is the email from its `Content-...` lines on, with "\\r\\n" at the end of each line.
"""
import base64
import contextlib
import email
import email.errors
import email.message
import email.policy
import hashlib
import html
import mimetypes
import quopri
import re
import string
import urllib.parse

from message import PlainText, is_container, is_file, kind_of, parts, seen, to_text, visible, whole
from store import Trouble

AS_IT_IS = email.policy.SMTP.clone(refold_source="none", cte_type="8bit", utf8=True)  # no line is folded anew
NO_TEXT = "It has no text that words can be put into. Write them in your mail app, and hand it back again"
NOTHING_LEFT = "no text would be left in it"
SEVERAL = "it has several versions of its text, and only one of them could be shown to you"
# How words in front of an original look. What that has for its own can be white on white here, or one pixel high. Each
# forward that waits has this in it, and with another one here, `with_words` can't take the words out any more.
STYLE = "text-align: left; font: medium sans-serif; color: #000; background: #fff"
TAG, GAP = "\0", "\1"  # what stands for a tag in the words of an HTML text: one that nobody sees, and one between words


def below(raw):
    """What an email has below its sender, recipients, subject and ids: the lines on how it's written, and the rest."""
    head, _, rest = raw.partition("\r\n\r\n")
    return "".join(f"{line}\r\n" for line in re.split(r"\r\n(?![ \t])", head)
                   if re.match(r"content-|mime-version\s*:", line, re.I)) + f"\r\n{rest}"


def line_ends(data):
    """Each kind of line break as mail has it."""
    return re.sub(rb"\r\n|\r|\n", b"\r\n", data)


def put(part, text, charset="utf-8"):
    """Another text into a part. Its header lines stay, but for how that is written. That's in this encoding, if it has
    each character and the usual ones as ASCII does."""
    try:
        raw = text.encode(charset)
        fits = raw.decode(charset) == text and "<\n".encode(charset) == b"<\n"
    except (LookupError, ValueError):  # the name of the encoding can be anything
        fits = False
    if not fits:
        charset, raw = "utf-8", text.encode()
    part.set_param("charset", charset)
    del part["Content-Transfer-Encoding"]
    part["Content-Transfer-Encoding"] = "quoted-printable"
    part.set_payload(line_ends(quopri.encodestring(raw)).decode())  # where it breaks a line, it can write "\n" alone


def containers(part):
    if is_container(part):
        yield part
        for inner in part.get_payload():
            yield from containers(inner)


def contents(mail):
    """What an email and its parts are, and those of the emails that are attached to it."""
    return [(part.keys(), part.get_content_type(), part.get_filename(),
             part.is_multipart() or part.get_payload(decode=True)) for part in mail.walk()]


def written(mail):
    """An email as its bytes. Words around its parts are left out, since no mail app shows them. An email that Python
    would read in another way afterwards is refused, since nobody can say what another program would see in it."""
    for container in containers(mail):
        container.preamble = container.epilogue = None
    # An error comes from 8-bit text where a container should have parts, and newer versions of Python raise one for a
    # header line with a form feed, which older ones write as two lines.
    with contextlib.suppress(UnicodeError, email.errors.MessageError):
        data = mail.as_bytes(policy=AS_IT_IS)
        if contents(email.message_from_bytes(data)) == contents(mail):
            return data + b"\r\n" * (not data.endswith(b"\r\n"))  # smtp needs that
    raise Trouble("its parts can't be told apart")


def pictures(mail):
    """The ids of the parts that a formatted text shows. An `<object>` shows nothing outside Apple's Mail."""
    for part in parts(mail):
        if kind_of(part) == "text/html":
            source = to_text(part.get_payload(decode=True) or b"", part.get_content_charset())
            for id in re.findall(r"cid:([^\s\"'<>)]+)", html.unescape(re.sub("(?i)<object[^>]*>", "", source)), re.I):
                yield from (id, urllib.parse.unquote(id))


def is_shown(part, ids):
    """Whether a part is one of these `pictures`."""
    return str(part["Content-ID"]).strip(" <>") in ids


def attached(data, files, earlier=0):
    """An email with these parts at its end as files, in place of the `earlier` ones that this put there."""
    mail = email.message_from_bytes(data)
    for part in files:
        if not is_container(part):
            how = next((value for name, value in part.raw_items() if name.lower() == "content-disposition"), "inline")
            del part["Content-Disposition"]
            part["Content-Disposition"] = re.sub(r"^\s*[^\s;]+", "attachment", how)
    if not is_container(mail) or mail.get_content_subtype() != "mixed":
        del mail["MIME-Version"]
        inner, mail = mail, email.message.Message()
        mail["MIME-Version"] = "1.0"
        # The copy in Sent is made later, and has to be the same.
        mail["Content-Type"] = f'multipart/mixed; boundary="{hashlib.sha256(data).hexdigest()}"'
        mail.set_payload([inner])
    there = mail.get_payload()
    mail.set_payload([*there[:len(there) - earlier], *files])
    return written(mail)


def file_part(name, data):
    """A file as a part of an email. Its name says what kind it is. One that is an email itself goes as any other file,
    or a server could write it anew."""
    kind, packed = mimetypes.guess_type(name)
    part = email.message.Message()
    part["Content-Type"] = kind if kind and not packed and not kind.startswith(("message/", "multipart/")) \
        else "application/octet-stream"
    part.add_header("Content-Disposition", "attachment", filename=name)
    part["Content-Transfer-Encoding"] = "base64"
    part.set_payload(base64.encodebytes(data).decode())
    return part


def without_files(part, ids):
    """Take the files out of a part, but for the pictures with these ids. Gives whether something is left of it."""
    if is_container(part):
        part.set_payload([one for one in part.get_payload() if without_files(one, ids)])
        return bool(part.get_payload())
    return not is_file(part) or is_shown(part, ids)


def passed_on(data, files):
    """What goes along of an email that is forwarded: each text as a mail app shows it, with its plain version, the
    pictures in it and, if they're wanted, the `files`. Another version of a text stays behind, such as a calendar entry
    without a name, and so does a digital signature, which is about what the email was before."""
    mail, apart = email.message_from_bytes(data), []
    for container in containers(mail):
        there = container.get_payload()
        if container.get_content_subtype() == "signed":
            container.set_type("multipart/mixed")
            there = there[:1]
        elif container.get_content_subtype() == "alternative":
            shown = the_shown(there)
            kept = [one for one in there if one is shown or one.get_content_type() == "text/plain" and not is_file(one)]
            apart += [file for one in there if one not in kept for file in parts(one) if file.get_filename()]
            there = kept
        container.set_payload(there)
    left = files or without_files(mail, set(pictures(mail)))
    if all(is_file(part) for part in parts(mail)):  # then there is no text yet that words can stand in front of
        del mail["MIME-Version"]
        return attached(b"MIME-Version: 1.0\r\nContent-Type: text/plain\r\n\r\n", [mail] * left + apart * files)
    return attached(written(mail), apart) if files and apart else written(mail)


def forwarded(data, heading, files, looked_at):
    """An email as it's passed on, below a `heading` that says what it is. What is seen of it has to be what Claude
    `looked_at`, a `Whole`."""
    data, heading = with_words(passed_on(data, files), "", heading)
    found = whole(data)
    # Spaces don't count, since those at the start of the text are in the middle now. Nothing but the heading is seen
    # when the HTML is one picture, and then Claude looked at the plain version.
    if found.text.split() not in (heading.split(), f"{heading} {looked_at.text}".split()) \
            or found.hidden.split() != looked_at.hidden.split():
        raise Trouble("with your words in front, its text would be another one than Claude looked at")
    return for_others(data)


def for_others(data):
    """The email as it goes out. Apple's Mail keeps a file beside the pictures of a text, and only an `<object>` says
    where it belongs (seen with Mail 16). Another mail app may not show that file at all, so it's attached here, as is
    any other that the text doesn't show."""
    mail, files = email.message_from_bytes(data), []
    shown = set(pictures(mail))
    for container in containers(mail):
        if container.get_content_subtype() == "related":
            text, *others = container.get_payload()
            apart = [part for part in others if not is_container(part) and is_file(part) and not is_shown(part, shown)]
            container.set_payload([text, *(part for part in others if part not in apart)])
            files += apart
    if not files:
        return data
    return attached(written(mail), files)


def the_shown(versions):
    """The one of several versions of a text that mail apps show: the last one, and here it has to have something in it.
    When none has, as in an invitation without a word, it's the last one that is a text."""
    return ([one for one in versions if any(found.text or found.pictures for found in seen(one))]
            or [one for one in versions if any(seen(one))] or versions)[-1]


def unseen(part):
    """(a version of a text that mail apps leave out because they show another one, the text of that one)."""
    if not is_container(part):
        return
    versions = part.get_payload()
    if part.get_content_subtype() == "alternative":
        shown = the_shown(versions)
        text = "\n\n".join(found.text for found in seen(shown) if found.text)
        yield from ((one, text) for version in versions if version is not shown
                    for one in parts(version) if not is_file(one))
        versions = [shown]
    for version in versions:
        yield from unseen(version)


def in_step(mail):
    """Have the plain version say what the formatted one does."""
    for part, text in list(unseen(mail)):
        if kind_of(part) != "text/plain":
            raise Trouble(SEVERAL)
        del part["Content-Type"]
        part["Content-Type"] = "text/plain"
        put(part, text + "\n")
    return mail


def taken(data):
    """The email as it's kept here."""
    return written(in_step(email.message_from_bytes(data)))


def in_html(words):
    """Words as they stand in the source of an HTML text, whatever its encoding is."""
    return html.escape(words, quote=False).replace("\n", "<br>").encode("ascii", "xmlcharrefreplace").decode()


def in_front(words):
    """Words in front of an original, with an empty line below them."""
    return f'<div style="{STYLE}">{in_html(words)}<br><br></div>' if words else ""


def with_words(data, old, new):
    """(an email with the words `new` in front of its text, in place of the words `old` that this put there before, the
    new ones as they're seen). HTML shows several spaces as one."""
    mail = email.message_from_bytes(data)
    others = [part for part, _ in unseen(mail)]
    part = next((part for part in parts(mail) if not is_file(part) and part not in others), None)
    if part is None:
        raise Trouble("there is no text in it that words could stand in front of")
    if "MIME-Version" not in mail:
        mail["MIME-Version"] = "1.0"
    charset = part.get_content_charset("utf-8")
    source = to_text(part.get_payload(decode=True) or b"", charset)
    if kind_of(part) == "text/html":
        new = whole(f"Content-Type: text/html\r\n\r\n{in_front(new)}".encode()).text
        start, before = Source(source).front, in_front(old)
        if not source.startswith(before, start):
            raise Trouble("Your words in it were written by another version of this plugin, so they can't be changed. "
                          "Drop it, and forward the email anew")
        source = source[:start] + in_front(new) + source[start + len(before):]
    else:
        del part["Content-Type"]
        part["Content-Type"] = "text/plain"  # without what it says on how its lines are broken
        rest = source.replace("\r\n", "\n")[len(old):].strip()
        source = "\n\n".join(filter(None, [new, rest])) + "\n"
    put(part, source, charset)
    return written(in_step(mail)), new


class Source(PlainText):
    """Where the words that a reader sees stand in the source of an HTML text. `text` has a character for each, also for
    a `<br>`, and TAG or GAP for each other tag, and `at` where it's from. `front` is where the text begins: behind the
    `<body>` tag, or at the start when there is none or a reader sees something before it."""

    def __init__(self, source):
        super().__init__()
        self.convert_charrefs, self.source, self.text, self.at, self.front = False, source, [], [], 0
        self.lines = [0, *(found.end() for found in re.finditer("\n", source))]
        self.feed(source)
        self.close()

    def here(self):
        line, column = self.getpos()
        return self.lines[line - 1] + column

    def add(self, characters, start, end=None):
        """Characters as a reader sees them: each stands for itself, or they're all written from `start` to `end`."""
        for i, c in enumerate(characters if not self.hidden() else ""):
            if c.isspace() or visible(c):
                self.text.append(c)
                self.at.append((start, end) if end else (start + i, start + i + 1))

    def say(self, words, hidden):
        """This is called for each tag, with what a reader sees of it."""
        self.text.append(GAP if words and not hidden else TAG)
        self.at.append((self.here(), self.here()))

    def handle_starttag(self, tag, attrs):
        super().handle_starttag(tag, attrs)
        end = self.here() + len(self.get_starttag_text())
        if tag == "br" and self.text[-1] == GAP:
            self.text[-1], self.at[-1] = "\n", (self.here(), end)
        if tag == "body" and not self.front and not "".join(self.text).strip(TAG + GAP + string.whitespace):
            self.front = end

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag != "br":  # one that closes itself is still one
            self.handle_endtag(tag)

    def handle_data(self, data):
        self.add(data, self.here())

    def handle_entityref(self, name):
        start = self.here()
        end = start + len(name) + 1
        end += self.source[end:end + 1] == ";"
        source = self.source[start:end]
        said = html.unescape(source)
        self.add(said, start, end if said != source else None)  # "&b" in an address is no character of its own

    def handle_charref(self, name):
        self.handle_entityref("#" + name)


def pieces(words):
    """Words, each mark between them, and the spaces."""
    return re.findall(r"\s+|\w+|[^\w\s]", words)


def pattern(words):
    """What finds words as a reader sees them, whatever spaces, line breaks and tags are in them. Each of the `pieces`
    is a group of it, and the whole has no width, so "ha ha" is twice in "ha ha ha"."""
    def finds(piece):
        if piece.isspace():
            return f"([{GAP}\\s][{TAG}{GAP}\\s]*)"
        return f"({f'{TAG}*'.join(map(re.escape, piece))}){TAG}*"
    return re.compile(f"(?={''.join(map(finds, pieces(words)))})")


def difference(old, new):
    """(how many `pieces` are the same in front, how many of the old ones there are up to the last that isn't, what
    comes in place of those between)."""
    old, new = pieces(old), pieces(new)
    most = min(len(old), len(new))
    front = next((i for i in range(most) if old[i] != new[i]), most)
    end = next((i for i in range(most - front) if old[-1 - i] != new[-1 - i]), most - front)
    return front, len(old) - end, "".join(new[front:len(new) - end])


def spots(found, text, at, front, end, words):
    """Where the source changes when `words` come in place of the pieces from `front` to `end` of what was `found`, as
    [(where something to leave out begins, where it ends)]. The words go to the first of these. It's [] when a tag is
    among the pieces, since nobody can say on which side of it the words belong. To take words out, the tags stay."""
    if front == end:  # right behind what stays, but behind the tags where a line ends
        last = found.end(front) - 1
        while text[last] == TAG:
            last -= 1
        return [(at[last][1] if front and text[last] != GAP else at[found.start(front + 1)][0],) * 2]
    there = range(found.start(front + 1), found.end(end))
    kept = [i for i in there if text[i] not in (TAG, GAP)]
    if len(kept) == len(there):
        return [(at[there[0]][0], at[there[-1]][1])]
    return [] if words or all(text[i].isspace() for i in kept) else [at[i] for i in kept]


def changed(source, spots, words):
    """A source without what is in these spots, and with the words at the first."""
    edges = [0, *(edge for spot in spots for edge in spot), len(source)]
    before, *others = [source[start:end] for start, end in zip(edges[::2], edges[1::2])]
    return "".join([before, words, *others])


def reworded(data, old, new):
    """(the email with `new` in place of the words `old`, how often these were there). Unless that's once, it's the
    email as it was. Only what differs in them is written, and it's None times when that can't be. Without `old`, the
    new words go in front."""
    mail = email.message_from_bytes(data)
    texts, found = [one.part for one in seen(mail)], []
    front, end, words = difference(old, new)
    for part in texts:
        charset = part.get_content_charset("utf-8")
        try:
            source = (part.get_payload(decode=True) or b"").decode(charset)
        except (LookupError, ValueError):  # the name of the encoding can be anything
            raise Trouble("Its text is in an encoding that can't be read here, so words in it can't be "
                          "changed") from None
        if kind_of(part) == "text/html":
            read_as = Source(source)
            text, at, top = "".join(read_as.text), read_as.at, read_as.front
            put_in = in_html(words) if old else f"<div>{in_html(words)}</div><div><br></div>"
        else:
            kept = [(c, (i, i + 1)) for i, c in enumerate(source) if c.isspace() or visible(c)]
            text, at, top = "".join(c for c, _ in kept), [one for _, one in kept], 0
            put_in = words if old else f"{words}\n\n"
        if not old:
            found = [(part, charset, source, [(top, top)], put_in)]
            break
        found += [(part, charset, source, spots(one, text, at, front, end, words), put_in)
                  for one in pattern(old).finditer(text)]
    if not old and not found:
        raise Trouble(NO_TEXT)
    if len(found) != 1:
        return data, len(found)
    (part, charset, *change), = found
    if not change[1]:
        return data, None
    put(part, changed(*change), charset)
    try:
        if not any(one.text or one.pictures for part in texts for one in seen(part)):
            raise Trouble(NOTHING_LEFT)
        return written(in_step(mail)), 1
    except Trouble as e:
        raise Trouble(f"Nothing was changed, since {e}") from None
