"""What rules and the judge see of an email: who sent it, to whom, its subject, its text and the names of its
attachments. What is in those is read when it's wanted.

Everything here was written by strangers. Header lines are read by the code below, because Python's
parser takes the wrong sender from some forged lines and raises on malformed ones.
"""
import base64
import binascii
import contextlib
import datetime
import email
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
INLINE = {"a", "abbr", "b", "bdi", "bdo", "big", "cite", "code", "del", "em", "font", "i", "img", "ins", "kbd", "label",
          "mark", "q", "s", "samp", "small", "span", "strike", "strong", "sub", "sup", "time", "tt", "u", "var", "wbr"}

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
    """(name, address) of the one address in a header value, or None. The address is looked for before
    anything is decoded, and outside quotes, because a name can be made to look like an address."""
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
    return decoded(re.sub(r'\\(.)|"', lambda m: m[1] or "", name)), address.casefold()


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
        if not hidden:
            self.out.append(f" {attrs.get('alt') or ''} " if tag == "img" else "" if tag in INLINE else "\n")

    def handle_endtag(self, tag):
        if not self.hidden() and tag not in INLINE:
            self.out.append("\n")
        self.close_through(tag)

    def handle_data(self, data):
        if not self.hidden():
            self.out.append(re.sub(r"\s+", " ", data))


def html_text(source):
    parser = PlainText()
    parser.feed(source)
    parser.close()
    lines = (" ".join(line.split()) for line in "".join(parser.out).split("\n"))
    return "\n".join(line for line in lines if line)


def parts(part):
    """The parts of a message that aren't containers. An attached message counts as one part."""
    if part.get_content_maintype() == "multipart" and part.is_multipart():
        for inner in part.get_payload():
            yield from parts(inner)
    else:
        yield part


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
            kind, name = part.get_content_type(), part.get_filename()
            if kind.startswith("multipart/"):  # it names no parts, so mail apps show it as text
                kind = "text/plain"
            if name or kind not in ("text/plain", "text/html"):
                attached.append((decoded(name or kind), part))
                continue
            text = to_text(part.get_payload(decode=True) or b"", part.get_content_charset())
            if kind == "text/html":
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
    plain = re.sub(r"<[^<>]*>", lambda m: " " * len(m[0]), masked(value))
    start, found = 0, []
    for end in [m.start() for m in re.finditer("[,;]", plain)] + [len(value)]:
        found.append(mailbox(value[start:end]))
        start = end + 1
    return [mailbox for mailbox in found if mailbox]
