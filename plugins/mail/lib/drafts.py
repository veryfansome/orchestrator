"""Take a draft out of the user's Drafts folder, as an email that waits. The other way is `outbox.to_drafts`.

`outbox` can't do this: to find a draft it would need `single`, which needs `run`, which needs `outbox`.
"""
import contextlib
import os
import types

import formatted
import imap
import letter
import outbox
import single
import store
from log import Log
from message import ref, whole
from store import Trouble
from words import clean, clean_reason

FURTHER = 90  # days


def from_drafts(name, days, anyway, again):
    """Take over the draft with this name, or go on with what was begun before. Its file is written first, and then the
    draft goes to the Trash, so at each moment one of them is there."""
    outbox.tidy()
    id, found, waiting = taken_before(name), None, None
    if id:
        waiting = outbox.load(id)
        account, draft, original = outbox.account_of(id, waiting), waiting["draft"], waiting["original"]
        made, hidden = letter.read(waiting["raw"], waiting["own"]), waiting["bcc"]
    else:
        found = single.fetch(name, anyway, again, draft=True)
        (made, hidden, draft), account, original = read(found), found.account, None
    with imap.connect(account) as mailbox:
        now_found = None if original else original_of(mailbox, account, made, days)
        original, odd = original or now_found, None
        if found or now_found:
            _, odd = outbox.look_up(made, hidden, account, original, made.sender[0])
        with outbox.locked():
            if taken_before(name) != id or id and outbox.load(id) != waiting:
                raise Trouble(f"another command was at work on it. Give this one again: inbox from-drafts {name}")
            if found:
                made = made._replace(id=outbox.new_id(account["address"]))
            if found or now_found and not (waiting["handing"] or outbox.went(id)):
                id = outbox.keep(made, hidden, account, odd, original, draft, files=waiting and waiting.get("files"))
            there, trouble = put_away(mailbox, draft, bool(found))
            outbox.save(id, {**outbox.load(id), "draft": {**draft, "there": there}})
    outbox.print_email(id, outbox.load(id))
    print("\n" + " ".join(what_became(name, id, there, trouble)))
    if found and letter.OWN.match(found.message.message_id):
        print("Nothing was changed in it since it was put into your Drafts folder. If you did change it, save it in "
              "your mail app, have that one taken over, and this one dropped.")
    if letter.is_answer(made) and not original and days < FURTHER:
        print(f"inbox from-drafts {name} --days {FURTHER} looks further back for the email that it answers.")


def item_of(draft):
    """What a mailbox finds a draft by."""
    return types.SimpleNamespace(key=draft["key"], received=store.when(draft["received"]))


def taken_before(name):
    """The email that came from the draft with this name or number, if it still waits."""
    entry = Log().named(name)  # which a draft has once it was moved or flagged from here
    for id in outbox.ids():
        with contextlib.suppress(Trouble):
            draft = outbox.load(id).get("draft")
            if draft and (draft["key"] == entry.key if entry else ref(item_of(draft)) == name):
                return id
    return None


def read(found):
    """(a draft as a letter, its hidden recipients, what the file keeps of where it's from). Those to whom mail can't go
    are left out of it."""
    message, looked_at = found.message, found.whole
    handed = outbox.name_of(message.message_id)
    if letter.OWN.match(message.message_id) and os.path.exists(outbox.path(handed)):
        raise Trouble(outbox.unsettled(handed))
    try:
        made, hidden = letter.taken(found.raw, message)
        if letter.problem(made.sender[1]):
            raise Trouble(f"{clean(made.sender[1] or made.sender[0])} isn't an address that mail can come from")
        lines = made.to, made.cc, hidden, made.reply_to
        left = [address or name for line in lines for name, address in line if letter.problem(address)]
        to, cc, bcc, asks = ([one for one in line if not letter.problem(one[1])] for line in lines)
        to, cc, bcc = outbox.once_each(to, cc, bcc)
        made, hidden = made._replace(to=to, cc=cc, reply_to=tuple(asks)), [address for _, address in bcc]
        raw = letter.build(made)
        too_long = {*looked_at.long, *letter.too_long(letter.complete(raw, hidden, ""))}
        for line in ("to", "cc", "bcc", "reply-to", "subject"):
            if line in too_long:
                raise Trouble(f"its line {line.title()} is longer than can be read whole")
        shown = whole(raw.encode("latin-1"))
        if shown.text not in ("", looked_at.text) or shown.hidden != looked_at.hidden:  # Claude didn't look at that
            raise Trouble(formatted.SEVERAL)
    except Trouble as e:
        raise Trouble(f"This draft can't be taken over: {e}. It's in your Drafts folder as before, and your mail app "
                      "changes and sends it") from None
    return made, hidden, {"key": message.key, "received": store.written(message.received), "there": True,
                          "left": [clean(one) for one in [*left, *looked_at.loose]]}


def original_of(mailbox, account, made, days):
    """The email that a draft answers, as its file keeps it, or None. Mail apps name one in a forward as well, so the
    subject has to say that it's an answer. Claude hasn't looked at it, so nothing but addresses may get to a session:
    one whose sender can't be read has words in their place, and is passed over."""
    if not letter.is_answer(made):
        return None
    for folder in single.everywhere(mailbox):
        for message in mailbox.messages(folder, store.now() - days * imap.DAY):
            if message.message_id == made.answers and not (message.deleted or message.trouble):
                return outbox.original_of(message, account, [(message.name, message.sender), *message.to],
                                          outbox.nameless(message.reply_to))
    return None


def put_away(mailbox, draft, first):
    """(whether the draft is still in its folder, what went wrong). A look at the end says it, and not whether the move
    failed. It's None when the draft is in neither folder, or had left before the `first` try to move it: a mail app may
    have saved another version by then. In the Trash, a draft without its mark would count as an answer that was given,
    and Gmail takes the mark off."""
    item, trouble, had_left = item_of(draft), "", False

    def copies(folder):  # also what is marked as deleted, as a move that was cut off leaves it
        return mailbox.copies(folder, item) if folder else []
    try:
        mailbox.can_move()
        if not mailbox.trash:
            raise Trouble("no folder is marked as the Trash")
        there = copies(mailbox.drafts)
        # A move of ours that was cut off has its copy in the Trash before it marks anything.
        had_left = all(one.deleted for one in there) and (first or not copies(mailbox.trash))
        for one in [] if had_left else there:
            mailbox.move(one.uid, item, mailbox.drafts, mailbox.trash, spare=False)
        for one in copies(mailbox.trash):
            if not one.draft:
                mailbox.open(mailbox.trash, write=True)
                mailbox.flag(one.uid, True, r"(\Draft)")
    except Trouble as e:
        trouble = clean_reason(e)
    if had_left:
        return None, trouble
    try:
        return True if copies(mailbox.drafts) else False if copies(mailbox.trash) else None, trouble
    except Trouble as e:
        return True, trouble or clean_reason(e)


def what_became(name, id, there, trouble):
    """What the user should know about the draft."""
    why = f" ({trouble})" * bool(trouble)
    if there:
        yield (f"The old version is still in your Drafts folder{why}. Delete it there, or it could be sent as well. "
               "The same command tries again.")
    elif there is None:
        yield (f"The draft isn't in your Drafts folder any more{why}. If your mail app has saved it once more, inbox "
               "find --drafts lists the new one, and this email doesn't have what you changed since. Then inbox drop "
               f"{id} deletes this one, and the new one can be taken over.")
    else:
        yield ("The draft is in the Trash now. If it's still open in your mail app, close it there, or the app can "
               "save it once more.")
        if trouble:
            yield (f"It couldn't be marked as a draft there{why}, so it can look like an answer that you gave. The "
                   "same command tries again.")
