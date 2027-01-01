"""An email that is written here: how it's built and read back, and how it's shown. No network and no files.

The email as it's built is the one source of what the user sees and of what goes out, so they can't differ. It's read
back with the same code as any other email.
"""
import email.header
import email.headerregistry
import email.message
import email.policy
import re
import secrets
import typing
import uuid

from message import ADDRESS, ID, decoded, header_lines, in_line, people, visible, whole
from words import addressed, clock, counted, labelled

POLICY = email.policy.SMTP.clone(cte_type="7bit")  # which needs no extension of SMTP
PLAIN = 200  # characters of a name or a subject that are written as they are. A line can have 998
LONGEST_ADDRESS = 254  # characters, by the standard
LAST = 20  # how many of the ids of a long conversation an answer names, besides the first
LONGEST_ID = 400  # characters. So the line with all of them is shorter than what is read of one
# How a subject begins that says "answer" in one of the common languages, such as "Re: " and "AW[2]: ".
ANSWER = re.compile(r"(?:re|aw|antw|antwort|sv|vs|r|odp|ynt|回复|答复)\s*(?:\[\d+\]|\(\d+\))?\s*[:：]", re.I)


class Letter(typing.NamedTuple):
    """An email as its words: the `sender` and who is in `to` and `cc`, each as (name, address), the `text` that was
    written here, the `quote` below it, its own `id`, the one of the email that it `answers`, and those of the `thread`,
    that one last."""
    sender: tuple
    to: list
    cc: list
    subject: str
    text: str
    quote: str
    id: str
    answers: str = ""
    thread: tuple = ()


def build(letter):
    """The email without `Date` and `Bcc`, a character for each byte. What nobody can see is taken out of its words.

    Python writes the text and how it's encoded, and not the lines above that. Where it breaks a long one of these, two
    people can become one, and an address in a stranger's long name another recipient (tried with 3.9 and 3.12)."""
    lines = [people_line("From", [letter.sender]), people_line("To", letter.to)]
    if letter.cc:
        lines.append(people_line("Cc", letter.cc))
    lines += [f"Subject: {encoded(in_line(letter.subject))}", f"Message-ID: {letter.id}"]
    if letter.answers:
        lines += [f"In-Reply-To: {letter.answers}", "References: " + "\r\n ".join(letter.thread)]
    text = email.message.EmailMessage(policy=POLICY)
    text.set_content(written(letter.text) + "\n" + (f"\n{letter.quote}\n" if letter.quote else ""))
    return "".join(f"{line}\r\n" for line in lines) + text.as_bytes().decode("latin-1")


def people_line(label, people):
    """A header line with (name, address) of each, which has a line of its own."""
    return f"{label}: " + ",\r\n ".join(f"{phrase(in_line(name))} <{address}>" if in_line(name) else address
                                       for name, address in people)


def phrase(name):
    """A name in front of an address. In quotes, a comma or an address in it is only a part of the name."""
    return '"' + re.sub(r'([\\"])', r"\\\1", name) + '"' if as_it_is(name) else encoded(name)


def encoded(words):
    """Words as they stand in a header line. By the standard, an encoded word has up to 75 characters, and a line with one
    up to 76. The name is that of the longest header line, for the room that it takes."""
    return words if as_it_is(words) else email.header.Header(
        words, "utf-8", maxlinelen=75, header_name="Subject").encode(linesep="\r\n")


def as_it_is(words):
    """Whether words can stand in a header line without being encoded. `=?` would make them look encoded."""
    return words.isascii() and len(words) <= PLAIN and "=?" not in words


def written(text):
    """A text that was typed, as it's in the email."""
    return visible(text).strip()


def read(raw, own):
    """The letter in what `build` gives. `own` is how many characters of its text were written here."""
    data = raw.encode("latin-1")
    found = whole(data)
    values = dict(header_lines(re.split(rb"\r?\n\r?\n", data, maxsplit=1)[0]))
    return Letter(found.people["from"][0], found.people["to"], found.people["cc"], in_line(decoded(values["subject"])),
                  found.text[:own], found.text[own:].lstrip("\n"), values["message-id"], values.get("in-reply-to", ""),
                  tuple(ID.findall(values.get("references", ""))))


def complete(raw, bcc, date):
    """The bytes of an email with its `date`, as a header line has it, and with a line for its hidden recipients. That
    line is for the user's own folders: a mail app goes by it when it sends a draft, and keeps it in what was sent. For
    what goes out, `bcc` is empty."""
    hidden = "Bcc: " + ",\r\n ".join(bcc) + "\r\n" if bcc else ""
    return f"Date: {date}\r\n{hidden}{raw}".encode("latin-1")


def as_draft(raw):
    """`raw` for the folder for drafts, and for nowhere else. By these two lines, Apple's Mail takes it for a draft of
    its own. Without them, it leaves the old draft in the folder when someone changes and sends it in one go, and that
    can be sent again (tried with Mail 16)."""
    return ("X-Uniform-Type-Identifier: com.apple.mail-draft\r\n"
            f"X-Universally-Unique-Identifier: {str(uuid.uuid4()).upper()}\r\n{raw}")


def too_long(data):
    """The names of the header lines that can't be read whole, so that the view would leave something out."""
    return people(data)[1]


def problem(address):
    """Why mail can't be sent to an address from here, or ""."""
    if not address.isascii():
        return "has other letters than a to z, and this can't write to such an address"
    try:
        fine = bool(ADDRESS.fullmatch(address)) and len(address) <= LONGEST_ADDRESS \
            and email.headerregistry.Address(addr_spec=address).addr_spec == address
    except Exception:  # Python raises several kinds for what it can't read
        fine = False
    return "" if fine else "isn't an address that mail can go to, such as dana@example.org"


def quote(name, address, received, text):
    """An email as an answer has it below, without words of a language, or "" when there is no text in it."""
    if not text:
        return ""
    sender = f"{in_line(name)} <{in_line(address)}>" if in_line(name) else in_line(address)
    return "\n".join([f"{sender}, {clock(received)}:", *(f"> {line}".rstrip() for line in text.split("\n"))])


def subject_of(subject):
    """The subject of an answer."""
    return subject if ANSWER.match(subject) else f"Re: {subject}"


def thread_of(message):
    """(the id of the email that an answer is to, the ids of its conversation with that one last). Ids that aren't plain
    or are too long for a line are left out. Without one of its own, an email can't be named in an answer."""
    def fine(id):
        return id.isascii() and id.isprintable() and "=?" not in id and len(id) <= LONGEST_ID
    if not fine(message.message_id) or not message.message_id:
        return "", ()
    earlier = [id for id in dict.fromkeys(message.thread) if fine(id) and id != message.message_id]
    return message.message_id, (*earlier[:1], *earlier[1:][-LAST:], message.message_id)


def new_id(address):
    """An id for an email from this address. Python's own way would put the name of the Mac into it."""
    return f"<{secrets.token_hex(16)}@{address.rpartition('@')[2]}>"


def view(waiting, odd):
    """An email that waits, as the user sees it wherever it's shown: what is `odd` about it, a remark for each thing,
    and then the email, from what is in its file alone. Each line begins with two spaces, or with "| " when it's
    someone else's. When each recipient has the email that is quoted, one line of it is enough, since hundreds of them
    would hide the few that matter."""
    letter, bcc = read(waiting["raw"], waiting["own"]), [("", address) for address in waiting["bcc"]]
    sender, = addressed("From", [letter.sender])
    above = ["LOOK AT THIS FIRST:", *(f"- {said}" for said in odd), ""] if odd else []
    lines = [*above, f"{sender}  ({waiting['account']})", *addressed("To", letter.to), *addressed("Cc", letter.cc),
             *addressed("Bcc", bcc), labelled("Subject", letter.subject), "", *letter.text.split("\n")]
    quoted = []
    if letter.quote:
        first, *below = letter.quote.split("\n")
        have_it = waiting["original"]["people"]
        known = all(address.lower() in have_it for _, address in [*letter.to, *letter.cc, *bcc])
        lines += ["", "[Below it, the email that this answers" + (
            f", {counted(len(below), 'line')}:]" if known else ":]")]
        quoted = [first] if known else [first, *below]
    return "\n".join([*(f"  {line}" if line else "" for line in lines), *(f"| {line}" for line in quoted)])
