"""What rules and the judge see of an email: who sent it, to whom, its subject, its text and the names of its
attachments. What is in those is read when it's wanted. And `whole`: what someone sees who reads it.

Everything here was written by strangers. Header lines are read by the code below, because Python's
parser takes the wrong sender from some forged lines and raises on malformed ones.
"""
import base64
import binascii
import contextlib
import datetime
import email
import email.message
import email.utils
import functools
import hashlib
import html.parser
import re
import typing
import unicodedata

LIMIT = 5 * 1024 * 1024  # bytes of a message that are read; what comes after them is attachments
HEADER_LIMIT = 10_000
KEY_HEADERS = (b"message-id", b"from", b"date", b"subject", b"received")

ADDRESS = re.compile(r'[^\s@<>()",;:\\\x00-\x1f\x7f]+@[^\s@<>()",;:\\\x00-\x1f\x7f]+')
ID = re.compile(r"<[^<>\s]+>")
ENCODED_WORD = re.compile(r"=\?([^?*\s]+)(?:\*[^?\s]*)?\?([bq])\?([^?]*)\?=", re.I)

HIDING_STYLE = re.compile(r"(?<![\w-])(?:display\s*:\s*none|max-height\s*:\s*0(?![\d.]))", re.I)
HIDDEN = {"script", "style", "head"}
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
PARAGRAPHS = {"p", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "table", "hr", "pre"}
INLINE = {"a", "abbr", "b", "bdi", "bdo", "big", "cite", "code", "del", "em", "font", "i", "img", "ins", "kbd", "label",
          "mark", "q", "s", "samp", "small", "span", "strike", "strong", "sub", "sup", "time", "tt", "u", "var", "wbr"}

QUOTE, END = "\x0e", "\x0f"  # where a quote begins and ends, while an HTML text is put together

# The files that Claude can read, by how they begin.
KINDS = {rb"%PDF-": "application/pdf", rb"\x89PNG\r\n\x1a\n": "image/png", rb"\xff\xd8\xff": "image/jpeg",
         rb"GIF8[79]a": "image/gif", rb"RIFF.{4}WEBP": "image/webp"}


class Server(typing.NamedTuple):
    """How a mail server says whether an email is from its address. In each line that it writes on that, it calls itself
    by its `name` or by one below it. `own` has the domains of its own users, when their mail to each other comes
    without such a line, and `called` what people call it then."""
    name: str = ""
    own: tuple = ()
    called: str = ""


# Another provider is a line here, or `confirms` in config.json. It has to write its SPF result into its lines.
SERVERS = {"imap.mail.me.com": Server("icloud.com", own=("icloud.com", "me.com", "mac.com"), called="iCloud"),
           "imap.gmail.com": Server("google.com")}
# Where the result of a test says which domain it's about.
ABOUT = {"dmarc": r"header\.from", "spf": r"smtp\.mailfrom", "dkim": r"header\.[di]"}


def normal(text):
    """Text as it is compared: without case, ways to type an accent, soft hyphens and line breaks."""
    text = unicodedata.normalize("NFKC", text).casefold()
    if not text.isascii():
        text = "".join(c for c in text if unicodedata.category(c) != "Cf")
    return " ".join(text.split())


def to_text(data, charset=None):
    """Bytes as text, whatever they claim to be."""
    if not charset or charset.lower() in ("us-ascii", "ascii"):
        charset = "utf-8"
    try:
        text = data.decode(charset, "replace")
    except (LookupError, ValueError):
        text = data.decode("utf-8", "replace")
    return text.encode("utf-8", "replace").decode("utf-8")  # utf-7 can give half a character


def payload(word):
    """The bytes in an encoded word, or None."""
    data = word[3].encode("utf-8", "replace")
    try:
        if word[2] in "qQ":
            return binascii.a2b_qp(data, header=True)
        return binascii.a2b_base64(data + b"=" * (-len(data) % 4))
    except ValueError:
        return None


def decoded(value):
    """Header text with its encoded words read. One that can't be decoded stays as it is."""
    text, end, charset, pending = "", 0, None, b""
    for word in ENCODED_WORD.finditer(value):
        between, end, data = value[end:word.start()], word.end(), payload(word)
        # The space between two encoded words isn't text, and a character can be split over both.
        joined = charset is not None and data is not None and not between.strip()
        if not joined or word[1].lower() != charset:
            text += to_text(pending, charset) + ("" if joined else between)
            pending = b""
        if data is None:
            text, charset = text + word[0], None
        else:
            pending, charset = pending + data, word[1].lower()
    return " ".join((text + to_text(pending, charset) + value[end:]).split())


def masked(value):
    """The value with quoted strings and comments blanked out, each character still in its place."""
    out, quoted, depth, escaped = [], False, 0, False
    for c in value:
        inside = quoted or depth
        if escaped:
            escaped = False
        elif inside and c == "\\":
            escaped = True
        elif quoted:
            quoted = c != '"'
        elif c == "(":
            depth += 1
        elif depth:
            depth -= c == ")"
        else:
            quoted = c == '"'
        out.append(" " if inside or quoted or depth else c)
    return "".join(out)


def mailbox(value):
    """The same as `written`, with the address as it's compared. That can be another one: "ß" becomes "ss"."""
    found = written(value)
    return found and (found[0], found[1].casefold())


def written(value):
    """(name, address) of the one address in a header value, as it's written there, or None. The address is looked for
    before anything is decoded, and outside quotes, because a name can be made to look like an address."""
    plain = masked(value)
    if "<" in plain or ">" in plain:
        found = re.fullmatch(r"[^<>]*<([^<>]*)>[^<>@]*", plain)
        start, end = found.span(1) if found else (0, 0)
        name = value[:start - 1] + value[end + 1:]
    else:
        words = [word for word in re.finditer(r"\S+", plain) if "@" in word[0]]
        start, end = words[0].span() if len(words) == 1 else (0, 0)
        name = (value[:start] + value[end:]).strip().strip("()")
    address = plain[start:end].strip()
    if not ADDRESS.fullmatch(address):
        return None
    return decoded(re.sub(r'\\(.)|"', lambda m: m[1] or "", name)), address


def unfolded(raw):
    """The header lines as bytes, each with the lines that continue it."""
    lines = []
    for line in raw.splitlines():
        if line[:1] in (b" ", b"\t") and lines:
            if len(lines[-1]) < HEADER_LIMIT:
                lines[-1] += line
        elif line:
            lines.append(line)
    return lines


def key(raw):
    """What tells a message from others in its account. It's made of header lines as they were sent, so nothing
    in them can be too malformed for it, and it stays the same when the message moves to another folder. Only their
    names are as servers like to write them: iCloud sends "FROM:" when it's asked for that. The Received
    lines are different for each delivery, also when a device sends the same report each day without a date or an id.
    Two messages with one key would be taken for a copy and its original, and one of them removed."""
    lines = [(name.strip().lower(), value) for name, _, value in (line.partition(b":") for line in unfolded(raw))]
    ours = b"\n".join(name + b":" + value for wanted in KEY_HEADERS for name, value in lines if name == wanted)
    return hashlib.sha256(ours).hexdigest()[:32]


def header_lines(raw):
    """(name, value) of each header line. A long value is cut, and a long From line is left empty,
    because the sender could be in what was cut."""
    for line in unfolded(raw):
        name, _, value = line.partition(b":")
        name = name.strip().lower().decode("ascii", "replace")
        limit = 0 if name == "from" and len(line) >= HEADER_LIMIT else HEADER_LIMIT
        yield name, to_text(value[:limit]).strip()


def within(domain, top):
    """Whether a domain is this one or below it."""
    return domain == top or domain.endswith("." + top)


def authentication(raw):
    """(name of the server, what it says) for each Authentication-Results line, from the top. What it says is None when
    the line can't be relied on: it's longer than what is read here, or has a quotation mark inside a comment. Servers
    repeat the sender's address there, and one such as "a); dkim=pass ("@evil.example would end the comment."""
    for line in unfolded(raw):
        name, _, value = line.partition(b":")
        if name.strip().lower() == b"authentication-results":
            value = value.decode("ascii", "replace").lower()  # the Kelvin sign would become a "k", so as ASCII first
            comments = masked(value.replace('"', "'"))
            fine = len(line) < HEADER_LIMIT and not any(a == '"' and b == " " for a, b in zip(value, comments))
            server, _, said = masked(value).partition(";")
            yield (server.split() or [""])[0], said if fine else None


def results(said):
    """(test, result, the domain that it's about) of what a server says."""
    for part in said.split(";"):
        found = re.match(r"\s*(\w+)(?:\s*/\s*\d+)?\s*=\s*(\w+)", part)
        if found and found[1] in ABOUT:
            about = re.search(rf"\s{ABOUT[found[1]]}\s*=\s*(\S+)", part)
            yield found[1], found[2], about[1].rpartition("@")[2].strip("<>") if about else ""


def confirmed(raw, server, domain):
    """Whether the user's mail server says that an email is from an address at this domain, or None when it says nothing
    that can be relied on. It writes its lines above all that the email came with (RFC 8601), so those from the top to
    its SPF result count, and what a sender adds stands below them. For mail between its own users, which comes without
    a line, it's what the server is called."""
    found, name = [], None
    for name, said in authentication(raw):
        if not server.name or not within(name, server.name) or said is None:
            return None
        found += results(said)
        if any(test == "spf" for test, _, _ in found):
            break
    else:
        return server.called if name is None and domain in server.own else None
    passed = [test for test, result, about in found if result == "pass" and about and within(domain, about)]
    dmarc = [result for test, result, _ in found if test == "dmarc"] or ["none"]
    if len(dmarc) > 1 or dmarc[0] not in ("pass", "none", "fail"):
        return None
    return "dmarc" in passed if dmarc[0] == "pass" else dmarc[0] == "none" and bool(passed)


def in_brackets(value):
    """What is in the angle brackets of a List-Id header, or all of it when there are none."""
    found = re.search(r"<([^<>]*)>", masked(value))
    return (found[1] if found else value).strip()


class PlainText(html.parser.HTMLParser):
    """The text that a reader of an HTML part sees, with what its images say."""

    def __init__(self):
        super().__init__()
        self.open, self.out = [], []  # open: (tag, whether what's inside is hidden)

    def hidden(self):
        return bool(self.open) and self.open[-1][1]

    def parse_marked_section(self, i, report=1):
        """Skip a tag such as <![endif]--> up to its first >, as a browser does. Python skips to the next ]>,
        and with it the text in between, or raises."""
        return self.rawdata.find(">", i) + 1 or -1

    def close_through(self, tag):
        """End an element, and with it those inside it that were never closed."""
        for i in range(len(self.open) - 1, -1, -1):
            if self.open[i][0] == tag:
                del self.open[i:]
                break

    def handle_starttag(self, tag, attrs):
        attrs = dict(reversed(attrs))  # the first of two counts, as in a browser
        if tag == "body":
            self.close_through("head")
        hidden = (self.hidden() or tag in HIDDEN or "hidden" in attrs
                  or bool(HIDING_STYLE.search(attrs.get("style") or "")))
        if tag not in VOID:  # those have no end tag, so nothing would end what they hide
            self.open.append((tag, hidden))
        self.say(f" {attrs.get('alt') or ''} " if tag == "img" else self.gap(tag, True), hidden)

    def handle_endtag(self, tag):
        self.say(self.gap(tag, False), self.hidden())
        self.close_through(tag)

    def handle_data(self, data):
        self.say(re.sub(r"\s+", " ", data), self.hidden())

    def gap(self, tag, begins):
        """What stands for a tag in the text, where the element begins or ends."""
        return "" if tag in INLINE else "\n"

    def say(self, words, hidden):
        if not hidden:
            self.out.append(words)


def html_text(source):
    parser = PlainText()
    parser.feed(source)
    parser.close()
    lines = (" ".join(line.split()) for line in "".join(parser.out).split("\n"))
    return "\n".join(line for line in lines if line)


class WholeText(PlainText):
    """The same for a reader: with the addresses of links, a line between paragraphs, "> " in front of what is quoted,
    what the HTML hides in `unseen`, and how many `pictures` it shows and how many of them are `loaded` from the web."""

    def __init__(self):
        super().__init__()
        self.unseen, self.pictures, self.loaded = [], 0, 0
        self.links = []  # (how deep in it is, its address, whether it's hidden, where its words begin)

    def handle_starttag(self, tag, attrs):
        super().handle_starttag(tag, attrs)
        attrs = dict(reversed(attrs))
        address = " ".join((attrs.get("href") or "").split())
        if tag == "a" and address and not address.startswith("#"):
            self.links.append((len(self.open), address, self.hidden(), len(self.out)))
        if tag == "img" and not self.hidden():
            self.pictures += 1
            self.loaded += bool(re.match(r"\s*(https?:)?//", attrs.get("src") or "", re.I))

    def close_through(self, tag):
        super().close_through(tag)
        self.end_links()

    def end_links(self):
        """Write the address behind the words of each link that has ended, unless it's the words themselves."""
        while self.links and self.links[-1][0] > len(self.open):
            _, address, hidden, start = self.links.pop()
            if hidden or "".join(self.out[start:]).strip() not in (address, address.replace("mailto:", "", 1)):
                self.say(f" <{address}>", hidden)

    def gap(self, tag, begins):
        if tag == "blockquote":
            return "\f" + QUOTE if begins else END + "\f"
        if tag == "br" and begins:  # and not where it ends, or <br/> would be two
            return "\v"
        return "\f" if tag in PARAGRAPHS else super().gap(tag, begins)

    def say(self, words, hidden):
        if not hidden:
            self.out.append(words)
        elif not any(tag in HIDDEN for tag, _ in self.open):
            self.unseen.append(words)

    def close(self):
        """And end what was never closed."""
        super().close()
        self.open.clear()
        self.end_links()

    def text(self):
        """What is seen, with an empty line where a mail app shows one: at the edge of a paragraph, for two line breaks
        in a row, and for one in a block of its own. One at the end of a block shows nothing."""
        def gap(found):
            ends = begins = 0
            for mark in found[0]:
                if mark == END and begins:  # a quote without words
                    begins -= 1
                else:
                    ends, begins = ends + (mark == END), begins + (mark == QUOTE)
            return END * ends + ("\n\n" if re.search(r"\f|\v *\v|\n *\v", found[0]) else "\n") + QUOTE * begins
        words = re.sub(f"[ {QUOTE}{END}]*[\n\v\f][ \n\v\f{QUOTE}{END}]*", gap, re.sub(" +", " ", "".join(self.out)))
        depth, found = 0, []
        for line in words.split("\n"):
            depth += line.count(QUOTE)
            found.append(("> " * min(depth, 9) + visible(line)).rstrip())  # or a stranger's depth could fill the memory
            depth = max(depth - line.count(END), 0)
        return "\n".join(found).strip()

    def hides(self):
        """The lines with words that the HTML hides and that aren't in the text as well."""
        there = set(worded(self.out))
        return "\n".join(visible(line) for line in worded(self.unseen) if line not in there and re.search(r"\w", line))


def worded(words):
    """The lines with words of a text in pieces, with one space between words."""
    words = re.sub(f"[{QUOTE}{END}]", "", "".join(words))
    return [line for line in (" ".join(line.split()) for line in re.split("[\n\v\f]", words)) if line]


def visible(text):
    """Without the characters that nobody sees: control characters, and those of Unicode's format class but for the two
    that join letters and emoji. Each kind of line break becomes the usual one."""
    return "".join(c for c in "\n".join(text.splitlines())
                   if c in "\n\t\u200c\u200d" or unicodedata.category(c) not in ("Cc", "Cf"))


def in_line(text):
    """The same on one line, for a name or a subject."""
    return " ".join(visible(text).split())


def is_container(part):
    """Whether a part has others in it. An attached message counts as one part, like a container without parts."""
    return part.get_content_maintype() == "multipart" and part.is_multipart()


def parts(part):
    """The parts of a message that aren't containers."""
    if is_container(part):
        for inner in part.get_payload():
            yield from parts(inner)
    else:
        yield part


def kind_of(part):
    """What kind of text or file a part is. A container without parts is shown as text by mail apps."""
    kind = part.get_content_type()
    return "text/plain" if kind.startswith("multipart/") else kind


def is_file(part):
    return bool(part.get_filename()) or kind_of(part) not in ("text/plain", "text/html")


def length(part):
    """How many bytes a part has. For an attached email it's those of the texts and files in it."""
    return sum(map(length, part.get_payload())) if part.is_multipart() else len(part.get_payload(decode=True) or b"")


class Seen(typing.NamedTuple):
    """A part that a mail app shows as text: what is seen and what is `hidden`, how many `pictures` are in it, and how
    many of them are `loaded` from the web."""
    part: email.message.Message
    text: str
    hidden: str = ""
    pictures: int = 0
    loaded: int = 0


def seen(part):
    """A `Seen` for each part that a mail app shows as text. Of several versions of one text it's the last with
    words."""
    if is_container(part):
        versions = [list(seen(inner)) for inner in part.get_payload()]
        if part.get_content_subtype() == "alternative":
            versions = [one for one in versions if any(found.text for found in one)][-1:] or versions[-1:]
        for version in versions:
            yield from version
    elif not is_file(part):
        text = to_text(part.get_payload(decode=True) or b"", part.get_content_charset())
        if kind_of(part) == "text/html":
            parser = WholeText()
            parser.feed(re.sub(f"[{QUOTE}{END}]", "", text))  # also from addresses and `alt`. `&#14;` gives nothing
            parser.close()
            yield Seen(part, parser.text(), parser.hides(), parser.pictures, parser.loaded)
        else:
            yield Seen(part, visible(text).strip())


class Whole(typing.NamedTuple):
    """An email for someone who reads it: the `text` that a mail app shows, what its HTML has `hidden`, how many
    `pictures` are in the text, the `files` as (name, bytes), the `people` as `people` gives them, and the names
    of the header lines that are too `long` to be read whole. Of the pictures, so many are `loaded` from the web, and
    the text is `formatted` when a part of it is HTML. `loose` has what is among the recipients without an address, such
    as a name that someone had begun to type. Everything in it but the addresses is `visible`."""
    text: str
    hidden: str
    pictures: int
    files: list
    people: dict
    long: list
    loaded: int = 0
    formatted: bool = False
    loose: tuple = ()

    @property
    def length(self):
        """How many characters there are to look at."""
        return sum(map(len, [self.text, self.hidden, *(name for name, _ in self.files), *self.loose,
                             *(name + address for found in self.people.values() for name, address in found)]))


def whole(raw):
    """A message as it was sent, as `Whole`. What a session gets of an email is made from this alone, and so is the
    question whether it may have that, so that it can't get a word that wasn't looked at."""
    mail = email.message_from_bytes(raw)
    found = list(seen(mail))
    files = [(in_line(decoded(part.get_filename() or kind_of(part))), length(part)) for part in parts(mail)
             if is_file(part)]
    return Whole("\n\n".join(one.text for one in found if one.text),
                 "\n".join(one.hidden for one in found if one.hidden),
                 sum(one.pictures for one in found), files, *people(raw), sum(one.loaded for one in found),
                 any(kind_of(one.part) == "text/html" for one in found), loose(raw))


def people(raw):
    """({"from", "reply-to", "to", "cc" and "bcc": [(name, address as it's written)]}, the names of the header lines
    that are cut because of their length) of a message as it was sent. What can't be read has its words as the name and
    no address."""
    lines = re.split(rb"\r?\n\r?\n", raw, maxsplit=1)[0]
    found = {name: [] for name in ("from", "reply-to", "to", "cc", "bcc")}
    for name, value in header_lines(lines):
        for piece in [value] if name == "from" else between(value) if name in found else ():
            if "@" in piece:
                who, address = written(piece) or (decoded(piece), "")
                found[name].append((in_line(who), address))
    return found, [line.partition(b":")[0].strip().lower().decode("ascii", "replace") for line in unfolded(lines)
                   if len(line) >= HEADER_LIMIT]


def loose(raw):
    """What is among the recipients of a message without an address. The name of a group isn't."""
    return tuple(in_line(decoded(piece)) for name, value in header_lines(re.split(rb"\r?\n\r?\n", raw, maxsplit=1)[0])
                 if name in ("to", "cc", "bcc", "reply-to") for piece in between(value)
                 if piece.strip(" \t<>") and "@" not in piece and not piece.strip().endswith(":"))


class Attachment(typing.NamedTuple):
    """`kind` and `data`, which is base64, are there when it was opened and is a file that Claude can read."""
    name: str
    kind: str = ""
    data: str = ""


def open_attachment(name, part):
    """An attachment with what is in it. Its first bytes say what it is, whatever the email calls it."""
    data = part.get_payload(decode=True) or b""
    kind = next((kind for start, kind in KINDS.items() if re.match(start, data, re.S)), None)
    return Attachment(name, kind, base64.b64encode(data).decode()) if kind else Attachment(name)


def ref(item):
    """A name for a message that the log has no number for: the day it was received here, and the start of its key. It's
    the same in each folder, and after the server has given its messages new numbers."""
    return f"{item.received.astimezone():%Y-%m-%d}-{item.key[:8]}"


class Message:
    """One email. `to` has who is in its To and Cc lines, `direct` the addresses in To alone, and `reply_to` those that
    its sender wants answers to go to, if it says so. `trouble` says why it can't be decided on, when the sender or the
    message can't be read, and `opened` whether its attachments were opened.
    `confirmed` is whether the user's mail server says that it's from its address, or None when it doesn't say. For mail
    between two accounts of a provider that says nothing then, it's the provider, such as "iCloud". `confirms` is the
    name by which the server is known, or "". `wrote` has the days before it on which the user wrote to its address, as
    `Past.wrote` gives them, or is None when nobody looked or could look. `message_id` is what other emails call it, or
    "", and `thread` has what it calls those that it answers. `automatic` is whether it says that a program wrote it,
    such as a vacation responder. These three are the sender's word. `came` is when it was received by its first
    Received line, which the user's mail server wrote. Some servers give a copy a new date, and that line stays."""

    def __init__(self, account, folder, uid, received, headers, flags=(), size=0, server=Server()):
        self.account, self.folder, self.uid, self.received, self.size = account, folder, uid, received, size
        self.flagged, self.answered, self.deleted, self.seen, self.draft = (
            mark in flags for mark in ("\\flagged", "\\answered", "\\deleted", "\\seen", "\\draft"))
        self.key = key(headers)
        self.sender, self.name, self.subject, self.list_id, self.to, self.direct = "", "", "", "", [], []
        self.text, self.attachments, self.cut, self.opened, self.trouble = "", [], False, False, None
        self.confirms, self.confirmed, self.wrote = server.name, None, None
        self.message_id, self.thread, self.reply_to, self.automatic, self.came = "", [], [], False, received
        try:
            self.read_headers(headers)
            if self.sender:
                self.confirmed = confirmed(headers, server, self.domain)
        except Exception as e:
            self.trouble = f"can't be read ({type(e).__name__})"

    def read_headers(self, raw):
        lines = list(header_lines(raw))
        values = {name: value for name, value in reversed(lines)}  # the first of each
        self.subject = decoded(values.get("subject", ""))
        self.list_id = in_brackets(values.get("list-id", "")).casefold()
        self.message_id = (ID.findall(values.get("message-id", "")) or [""])[0]
        # The last id is the email that this one answers. In-Reply-To says it too, and a long References line is cut.
        self.thread = [id for wanted in ("references", "in-reply-to") for name, value in lines if name == wanted
                       for id in ID.findall(value)]
        with contextlib.suppress(Exception):  # there is no such line, or no date in it
            came = email.utils.parsedate_to_datetime(values["received"].rpartition(";")[2])
            self.came = min(self.received, came if came.tzinfo else came.replace(tzinfo=datetime.timezone.utc))
        for name, value in lines:
            if name in ("to", "cc"):
                self.to += recipients(value)
            if name == "to":
                self.direct += [address for _, address in recipients(value)]
            if name == "reply-to":
                self.reply_to += [address for _, address in recipients(value)]
        self.automatic = not re.match(r"(no\b|$)", values.get("auto-submitted", ""), re.I)
        senders = [value for name, value in lines if name == "from"]
        sender = mailbox(senders[0]) if len(senders) == 1 else None
        if sender:
            self.name, self.sender = sender
        else:
            self.name, self.trouble = decoded(values.get("from", "")), "sender can't be read"

    def read(self, raw):
        """Take the text and the names of the attachments from the message as it was sent. Gives the attachments for
        `open`, since whether they're wanted can depend on the text."""
        plain, rich, attached = [], [], []
        for part in parts(email.message_from_bytes(raw)):
            if is_file(part):
                attached.append((decoded(part.get_filename() or kind_of(part)), part))
                continue
            text = to_text(part.get_payload(decode=True) or b"", part.get_content_charset())
            if kind_of(part) == "text/html":
                rich.append(html_text(text))
            else:
                plain.append(text.strip())
        plain, rich = "\n".join(plain), "\n".join(rich)
        self.text = rich if len(rich) > 2 * len(plain) else plain
        self.cut = self.size > LIMIT
        self.attachments = [Attachment(name) for name, _ in attached]
        return attached

    def open(self, attached):
        """Take what is in the attachments too."""
        self.attachments, self.opened = [open_attachment(name, part) for name, part in attached], True

    domain = property(lambda self: self.sender.rpartition("@")[2])
    # Phrases are compared with these, by several rules.
    normal_name = functools.cached_property(lambda self: normal(self.name))
    normal_subject = functools.cached_property(lambda self: normal(self.subject))
    normal_text = functools.cached_property(lambda self: normal(self.text))


def recipients(value):
    """(name, address) of each recipient in a To or Cc line that can be read."""
    return [found for found in map(mailbox, between(value)) if found]


def between(value):
    """What is between the commas of a line with several addresses."""
    plain = re.sub(r"<[^<>]*>", lambda m: " " * len(m[0]), masked(value))
    start = 0
    for end in [m.start() for m in re.finditer("[,;]", plain)] + [len(value)]:
        yield value[start:end]
        start = end + 1
