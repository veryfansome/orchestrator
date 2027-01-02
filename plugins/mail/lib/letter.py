"""An email that waits here: how it's built and read back, how words in it are changed, and how it's shown. No network
and no files. What is special about one with formatting, pictures or files is in `formatted`.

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

import formatted
from message import ADDRESS, ID, decoded, header_lines, in_line, people, visible, whole
from store import Trouble
from words import addressed, clock, counted, labelled, shown, size, sizes

POLICY = email.policy.SMTP.clone(cte_type="7bit")  # which needs no extension of SMTP
PLAIN = 200  # characters of a name or a subject that are written as they are. A line can have 998
LONGEST_ADDRESS = 254  # characters, by the standard
LAST = 20  # how many of the ids of a long conversation an answer names, besides the first
OWN = re.compile(r"<[0-9a-f]{32}@")  # how `new_id` begins. Apple's Mail and Gmail give a draft that changes another id
LONGEST_ID = 400  # characters. So the line with all of them is shorter than what is read of one
BLOCK = re.compile(r"^<{7}[^\n]*\n(.*?)^={7}[ \t]*\n(.*?)^>{7}[^\n]*$\n?", re.M | re.S)
HOW = ("Words are changed in blocks: a line <<<<<<<, the words that are there, a line =======, what takes their place, "
       "and a line >>>>>>>")
# How a subject begins that says "answer" in one of the common languages, such as "Re: " and "AW[2]: ", or "forward".
ANSWER = re.compile(r"(?:re|aw|antw|antwort|sv|vs|r|odp|ynt|回复|答复)\s*(?:\[\d+\]|\(\d+\))?\s*[:：]", re.I)
FORWARD = re.compile(r"(?:fwd?|wg|tr|rv|enc|vb|doorst|pd|转发)\s*[:：]", re.I)


class Letter(typing.NamedTuple):
    """An email as its words: the `sender` and who is in `to` and `cc`, each as (name, address), the `text` that was
    written here, the `quote` below it, which is the email that it answers or forwards, its own `id`, the one of the
    email that it `answers`, and those of the `thread`, that one last. One with formatting or files has a `body`, which
    is all from the lines on how it's written to its end, and `text` and `quote` are what is seen of that. In a `draft`
    that a mail app wrote, nobody can say whose words are whose, so its `text` is all of them. It can also name who gets
    the answers, in `reply_to`."""
    sender: tuple
    to: list
    cc: list
    subject: str
    text: str
    quote: str
    id: str
    answers: str = ""
    thread: tuple = ()
    reply_to: tuple = ()
    body: str = ""
    draft: bool = False


def build(letter):
    """The email without `Date` and `Bcc`, a character for each byte. What nobody can see is taken out of its words.

    Python writes the text and how it's encoded, and not the lines above that. Where it breaks a long one of these, two
    people can become one, and an address in a stranger's long name another recipient (tried with 3.9 and 3.12)."""
    lines = [people_line(label, people) for label, people in (
        ("From", [letter.sender]), ("Reply-To", letter.reply_to), ("To", letter.to), ("Cc", letter.cc)) if people]
    lines += [f"Subject: {encoded(in_line(letter.subject))}", f"Message-ID: {letter.id}"]
    if letter.answers:
        lines += [f"In-Reply-To: {letter.answers}", "References: " + "\r\n ".join(letter.thread)]
    return "".join(f"{line}\r\n" for line in lines) + (letter.body or body_of(letter.text, letter.quote))


def body_of(text, quote):
    """What an email with a text that was typed has below the lines on who gets it."""
    made = email.message.EmailMessage(policy=POLICY)
    made.set_content("\n\n".join(filter(None, [written(text), quote])) + "\n")
    return made.as_bytes().decode("latin-1")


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
    """The letter in what `build` gives. `own` is how many characters of its text were written here, or None for an
    email that a mail app wrote."""
    data = raw.encode("latin-1")
    found = whole(data)
    values = dict(reversed(list(header_lines(re.split(rb"\r?\n\r?\n", data, maxsplit=1)[0]))))  # the first of each
    made = Letter(found.people["from"][0], found.people["to"], found.people["cc"],
                  in_line(decoded(values.get("subject", ""))), found.text, "", values.get("message-id", ""),
                  values.get("in-reply-to", ""), tuple(ID.findall(values.get("references", ""))))
    if own is None:
        return made._replace(reply_to=tuple(found.people["reply-to"]), body=formatted.below(raw), draft=True)
    return made._replace(text=found.text[:own], quote=found.text[own:].lstrip("\n"),
                         body=formatted.below(raw) if found.formatted or found.files else "")


def taken(data, message):
    """(a draft that a mail app wrote as a letter, its hidden recipients). `data` are its bytes, and `message` is what
    the rules go by. Its other lines, such as those by which Apple's Mail knows a draft, are left out."""
    data = formatted.line_ends(data)
    made = read(data.decode("latin-1"), None)
    *earlier, last = message.thread or [""]
    answers, thread = thread_of(last, earlier)
    body = formatted.taken(made.body.encode("latin-1")).decode("latin-1")
    return made._replace(answers=answers, thread=thread, body=body), people(data)[0]["bcc"]


def forwarded(found, subject, its_files):
    """An email that passes another one on, which is as `single.fetch` gives it. The lines on who that one is from and
    who got it stay behind, or its recipients would get this one too."""
    message, data = found.message, formatted.line_ends(found.raw).decode("latin-1")
    body = formatted.forwarded(formatted.below(data).encode("latin-1"),
                               heading(found.whole, message.received, message.subject), its_files, found.whole)
    if subject is None:
        subject = in_line(message.subject)
        subject = subject if FORWARD.match(subject) else f"Fwd: {subject}".strip()
    return Letter(None, [], [], subject, "", "", "", body=body.decode("latin-1"))


def with_text(made, text):
    """A letter with another text in place of what was written here."""
    if not made.body:
        return made._replace(text=text)
    body, text = formatted.with_words(made.body.encode("latin-1"), made.text, written(text))
    return made._replace(body=body.decode("latin-1"), text=text)


def with_files(made, files, earlier=0):
    """A letter with these parts as files at its end, in place of the `earlier` ones that this put there."""
    body = made.body or body_of(made.text, made.quote)
    return made._replace(body=formatted.attached(body.encode("latin-1"), files, earlier).decode("latin-1"))


def reworded(made, old, new):
    """A letter with `new` in place of the words `old`, or in front of its text without `old`. Raises Trouble when the
    words can't be changed, or aren't there once."""
    if made.draft:
        body, times = formatted.reworded(made.body.encode("latin-1"), old, new)
        made = made._replace(body=body.decode("latin-1"))
    else:
        words = formatted.pattern(old)
        spans = [(one.start(), one.end(words.groups)) for one in words.finditer(made.text)] if old else [(0, 0)]
        times = len(spans)
        if times == 1:
            (start, end), = spans
            text = written(made.text[:start] + (new if old else f"{new}\n\n") + made.text[end:])
            if not text:
                raise Trouble(f"Nothing was changed, since {formatted.NOTHING_LEFT}")
            made = with_text(made, text)
    if times is None:
        raise Trouble(f"Nothing was changed. What changes in {shown(old)} goes over a line or a formatting. Change what is "
                      "before that and what is behind it in a block each")
    if times > 1:
        raise Trouble(f"{shown(old)} is there {times} times, so nothing was changed. Take more of the words around it")
    if not times:
        raise Trouble(f"Nothing was changed. {shown(old)} {why_not(made, old)}")
    return made


def why_not(made, old):
    """Why words that aren't in what can be changed can't be, for someone who sees the email as it's shown."""
    found = whole(build(made).encode("latin-1"))
    return next((why for text, why in (
        (made.quote, "is in the original below it, which stays as it is"),
        (found.text, "has a picture, a file, the address of a link or the mark of a quote in it. Change what is before "
                     "that and what is behind it in a block each"),
        (found.hidden, "is in text that the layout hides, which stays as it is"),
        (made.subject, "is in its subject. An answer keeps that. Any other email gets another one by a line "
                       "`Subject: ...` on stdin"),
    ) if formatted.pattern(old).search(text)), "isn't there. Take the words as inbox read shows them")


def complete(raw, bcc, date):
    """The bytes of an email with its `date`, as a header line has it, and with a line for its hidden recipients. That
    line is for the user's own folders: a mail app goes by it when it sends a draft, and keeps it in what was sent. For
    what goes out, `bcc` is empty."""
    hidden = "Bcc: " + ",\r\n ".join(bcc) + "\r\n" if bcc else ""
    return f"Date: {date}\r\n{hidden}{raw}".encode("latin-1")


def for_others(raw):
    """`raw` as it goes out, which is as it was but for where its files are."""
    body = formatted.below(raw)
    return raw[:len(raw) - len(body)] + formatted.for_others(body.encode("latin-1")).decode("latin-1")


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


def is_answer(made):
    """Mail apps name the email in a forward as well."""
    return bool(made.answers and ANSWER.match(made.subject))


def quote(name, address, received, text):
    """An email as an answer has it below, without words of a language, or "" when there is no text in it."""
    if not text:
        return ""
    return "\n".join([f"{person(name, address)}, {clock(received)}:",
                      *(f"> {line}".rstrip() for line in text.split("\n"))])


def person(name, address):
    return f"{in_line(name)} <{in_line(address)}>" if name and address else in_line(name or address)


def heading(found, received, subject):
    """What stands above an email that is forwarded, a line for each, as mail apps have it. `found` is a `Whole`. People
    who can't all be read, since their line is too long, are left out."""
    def those(name):
        return "" if name in found.long else ", ".join(person(*one) for one in found.people[name])
    return "\n".join(labelled(label, said) for label, said in (
        ("From", those("from")), ("Date", clock(received)), ("Subject", in_line(subject)), ("To", those("to")),
        ("Cc", those("cc"))) if said)


def subject_of(subject):
    """The subject of an answer."""
    return subject if ANSWER.match(subject) else f"Re: {subject}"


def swaps(typed):
    """[(words, what comes in their place)] of a text that is made of blocks with both, or [] for a usual text."""
    if not re.search(r"^<{7}", typed, re.M):
        return []
    found = [(old.strip(), new.strip()) for old, new in BLOCK.findall(typed)]
    if not found or BLOCK.sub("", typed).strip() or not all(old or new for old, new in found):
        raise Trouble(HOW)
    return found


def thread_of(id, earlier):
    """(the id of the email that an answer is to, the ids of its conversation with that one last). `earlier` are those
    before it. Ids that aren't plain or are too long for a line are left out. Without one of its own, an email can't be
    named in an answer."""
    def fine(id):
        return id.isascii() and id.isprintable() and "=?" not in id and len(id) <= LONGEST_ID
    if not id or not fine(id):
        return "", ()
    earlier = [one for one in dict.fromkeys(earlier) if fine(one) and one != id]
    return id, (*earlier[:1], *earlier[1:][-LAST:], id)


def new_id(address):
    """An id for an email from this address. Python's own way would put the name of the Mac into it."""
    return f"<{secrets.token_hex(16)}@{address.rpartition('@')[2]}>"


def view(waiting, odd):
    """An email that waits, as the user sees it wherever it's shown: first the email, from what is in its file alone,
    and then what is `odd` about it, a remark for each thing. Each line begins with two spaces, or with "| " when it
    comes from a mailbox. When each recipient has the email that is quoted, one line of it is enough, since hundreds of
    them would hide the few that matter."""
    letter, bcc = read(waiting["raw"], waiting["own"]), [("", address) for address in waiting["bcc"]]
    found, forwarded = whole(waiting["raw"].encode("latin-1")), waiting.get("forwarded")
    sender, = addressed("From", [letter.sender])
    lines = [f"{sender}  ({waiting['account']})", *addressed("Answers", letter.reply_to, "go to "),
             *(addressed("To", letter.to) if letter.to else [labelled("To", "nobody yet")]),
             *addressed("Cc", letter.cc), *addressed("Bcc", bcc), labelled("Subject", letter.subject),
             *layout(found, waiting.get("files") or [], forwarded)]
    if letter.draft:
        blocks = [ours([*lines, ""]), theirs(letter.text) if letter.text else ours(["No text in it."])]
    else:
        blocks = [ours([*lines, *(["", *letter.text.split("\n")] if letter.text else [])])]
    if forwarded:
        blocks += [ours(["", "[Below it, the email that is forwarded:]"]), theirs(letter.quote)]
    elif letter.quote:
        first, *below = letter.quote.split("\n")
        have_it = waiting["original"]["people"]
        known = all(address.lower() in have_it for _, address in [*letter.to, *letter.cc, *bcc])
        blocks += [ours(["", "[Below it, the email that this answers" + (
            f", {counted(len(below), 'line')}:]" if known else ":]")]), theirs(first if known else letter.quote)]
    if found.hidden:
        blocks += [ours(["", "[Also in it, and hidden by its layout:]"]), theirs(found.hidden)]
    if odd:
        blocks.append(ours(["", "WARNINGS:", *(f"- {said}" for said in odd)]))
    return "\n".join(blocks)


def ours(lines):
    return "\n".join(f"  {line}" if line else "" for line in lines)


def theirs(text):
    return "\n".join(f"| {line}" for line in text.split("\n"))


def layout(found, paths, forwarded):
    """What an email has besides text. A picture in it has a name among the files too. The last files are from the Mac,
    where they had these `paths`. Where a file is from stands in front of its name, which can be a stranger's choice."""
    if found.formatted:
        yield labelled("Format", ", ".join(["formatted", *(
            f"{counted(number, 'picture')} {where}" for number, where in (
                (found.pictures - found.loaded, "in it"), (found.loaded, "from the web")) if number)]))
    others = found.files[:len(found.files) - len(paths)]
    if others:
        yield labelled("Files of the original" if forwarded else "Files", sizes(others))
    for path, (name, number) in zip(paths, found.files[len(others):]):
        yield labelled("File from the Mac", f"{name} ({size(number)}, {path})")
