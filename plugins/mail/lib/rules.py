"""Read rules.md, and tell which emails a rule fits and where its answers put them."""
import contextlib
import datetime
import re

import notes
import store
from message import ADDRESS, in_brackets, normal, within

ACTIONS = ("filter", "flag", "keep")
MATCHES = ("from", "to", "list", "subject", "text")
FIELDS = MATCHES + ("do", "after", "folder", "attachments", "note")
FILTERED = "Filtered"  # the folder for what is filtered
SUSPECTS = "Suspicious"  # the folder for mail in which Claude found prompt injection

HEADING = re.compile(r"##(?:\s+(.*))?")
FIELD = re.compile(r"\s*-\s*(\w+)\s*:\s*(.*)")
DOMAIN = re.compile(r"[\w-]+(?:\.[\w-]+)*\.[^\W\d_]{2,}")
NOTE = re.compile(r"\b(?:people|orgs)/.*\.md\b", re.I)  # a From or To with this is meant to be a note, not a name
QUOTED = re.compile(r'^["“]([^"“”]*)["”]$')
AFTER = re.compile(r"([1-9]\d{0,2}) (hour|day)s?", re.I)
DATED = re.compile(r"[\s*-]*review(?:\s+date)?[\s*]*:?[\s*]*(\d{4}[-/.].*)", re.I)  # also without the dash, or in bold
REVIEW = re.compile(r"(\d{4}-\d\d-\d\d)\b[\s,:]*(.*\w.*)")
FOLDER = re.compile(r"[\w -]+", re.A)  # IMAP writes other letters in a code of its own, and "/" makes a subfolder


class Rule:
    """`matches` has the values of each kind of match line, `do` the actions, `after` a time such as "1 day", `folder`
    the one for what the rule keeps, `attachments` whether Claude is to read them, `reviews` pairs as `read_review`
    gives them, and `notes` what `notes.stands_for` gives by the file of each note that the rule names."""

    def __init__(self, name, line):
        self.name, self.line = name, line
        self.matches, self.do, self.after, self.folder, self.policy = {}, (), None, None, ""
        self.attachments, self.reviews, self.notes = False, [], {}

    def fits(self, message):
        return all(any(fits(kind, value, message) for value in values) for kind, values in self.matches.items())

    def target(self, outcome):
        """The folder that a message goes to with this outcome, or None when it stays in the inbox."""
        return {"filter": FILTERED, "keep": self.folder, "suspicious": SUSPECTS}.get(outcome)

    def targets(self):
        """The folders that its `Do` can put mail in. What is suspicious goes to its own whatever that says, and
        `run.Check.handle` looks whether it can."""
        return {self.target(action) for action in self.do} - {None}

    def wait(self):
        """How long a message stays before it goes to a folder."""
        number, unit = AFTER.fullmatch(self.after).groups() if self.after else (0, "hour")
        return datetime.timedelta(**{unit.lower() + "s": int(number)})


def has_phrase(text, phrase):
    """Whether the phrase is there as whole words. Both come from normal()."""
    return bool(re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", text))


def fits(kind, value, message):
    if kind == "from":
        return fits_mailbox(value, message.normal_name, message.sender)
    if kind == "to":
        return any(fits_mailbox(value, normal(name), address) for name, address in message.to)
    if kind == "list":
        return within(message.list_id, value)
    return has_phrase(message.normal_subject, value) or kind == "text" and has_phrase(message.normal_text, value)


def fits_mailbox(value, name, address):
    if value.startswith("@"):
        return within(address.rpartition("@")[2], value[1:])
    return address == value if "@" in value else has_phrase(name, value)


def read(path, name):
    """(text, rules, problems) of a rules file. Without a text the file can't be read."""
    try:
        with open(path, encoding="utf-8-sig") as f:
            text = f.read()
    except (OSError, ValueError) as e:
        reason = e.strerror if isinstance(e, OSError) else "it isn't UTF-8 text"
        return None, [], [f"{name} can't be read: {reason} ({path})"]
    found, errors = parse(text, *saved_notes())
    return text, found, [f"{name}, line {line}: {error}" for line, error in errors]


def saved_notes():
    """What `parse` and `read_field` need for a line that names a note: the notes, and the addresses of the accounts, by
    which the user's own note is known. The job goes by them too."""
    return notes.read(), [account["address"].casefold() for account in store.config()["accounts"]]


def current():
    """The same as `read`, of rules.md and for when its rules are applied. Without a rule something is wrong with it,
    or the mail that comes meanwhile would count as handled."""
    text, found, problems = read(store.path("rules.md"), "rules.md")
    return text, found, problems or ([] if found else ["rules.md has no rule"])


def parse(text, saved=None, own=()):
    """(rules, errors), where an error is (line number, what is wrong). With an error there are no rules,
    because a rule left out could be the exception that protects something. Without the `saved` notes, a line that names
    one is an error."""
    rules, errors, policies = [], [], []
    for number, line in enumerate(text.split("\n"), 1):
        heading, field, dated = (kind.fullmatch(line.rstrip()) for kind in (HEADING, FIELD, DATED))
        if heading:
            name = (heading[1] or "").strip()
            if not name:
                errors.append((number, "a rule needs a name"))
            elif normal(name) in [normal(rule.name) for rule in rules]:
                errors.append((number, f'there is already a rule called "{name}"'))
            rules.append(Rule(name, number))
            policies.append([])
        elif not rules:  # words for whoever reads the file, unless the first rule has a mistyped heading
            if field and field[1].lower() in FIELDS:
                errors.append((number, f'"{field[1]}" is above the first rule; a rule begins with "## " and its name'))
        elif dated:  # also below the policy, where someone adds a line by hand and it would be silent for good
            rules[-1].reviews.append(read_review(dated[1]))
        elif not (line.strip() or policies[-1]):
            pass  # blank lines above a policy
        elif field and not policies[-1] and field[1].lower() == "review":
            rules[-1].reviews.append(read_review(field[2]))
        elif field and not policies[-1]:
            errors += [(number, error)
                       for error in read_field(rules[-1], field[1].lower(), field[2].strip(), saved, own)]
        else:
            if field and field[1].lower() in FIELDS:
                errors.append((number, f'"{field[1]}" is below the policy; move it up to the other fields'))
            policies[-1].append(line)
    for rule, policy in zip(rules, policies):
        rule.policy = "\n".join(policy).strip()
        errors += [(rule.line, f'"{rule.name}" {error}') for error in misfits(rule, rule is rules[-1])]
    return ([] if errors else rules), sorted(errors)


def read_field(rule, word, value, saved=None, own=()):
    """Put a field into the rule, and yield what is wrong with it."""
    if word in MATCHES or word == "folder":
        value = QUOTED.sub(r"\1", value).strip()
        if word == "list":
            value = in_brackets(value)
    if word not in FIELDS:
        yield f'unknown field "{word}"; if this is part of the policy, begin the policy with a sentence'
    elif not normal(value):
        yield f'"{word}" has no value'
    elif word == "do":
        if rule.do:
            yield 'a second "Do"; put the actions on one line, with commas'
        rule.do = tuple(dict.fromkeys(action.strip().lower() for action in value.split(",")))
        for action in rule.do:
            if action not in ACTIONS:
                yield f'unknown action "{action}"; it can be filter, flag or keep'
    elif word == "after":
        if rule.after:
            yield 'a second "After"'
        rule.after = value.lower()
        if not AFTER.fullmatch(value):
            yield f'"{value}" isn\'t a time such as "12 hours" or "1 day"'
    elif word == "folder":
        if rule.folder:
            yield 'a second "Folder"'
        rule.folder = value
        if not FOLDER.fullmatch(value):
            yield f'"{value}" can\'t be a folder; its name can have the letters a to z, digits, spaces, "-" and "_"'
        elif value.lower() in ("inbox", FILTERED.lower(), SUSPECTS.lower()):
            yield f'"{value}" isn\'t a folder for mail that is kept; leave the line out, or name another one'
    elif word == "attachments":
        rule.attachments = value.lower() == "read"
        if not rule.attachments:
            yield f'"Attachments" can\'t be "{value}"; write "Attachments: read", or leave the line out'
    elif word in ("from", "to") and NOTE.search(value):
        # The kind of line is there whatever the note has, or a rule with a Subject too would fit mail from anyone.
        meant, file = rule.matches.setdefault(word, []), note(value, saved)
        if file:
            rule.notes[file] = notes.stands_for(saved, file, own)
            meant += rule.notes[file][0]
        else:
            yield (f'there is no note "{value}"; name one that is there, or write the addresses, each on a line of its '
                   "own")
    elif word in MATCHES:
        if word in ("from", "to"):
            if DOMAIN.fullmatch(value):
                yield f'for everyone at a domain, write "@{value}"'
            elif "@" in value and ("*" in value or not ADDRESS.fullmatch("x" * value.startswith("@") + value)):
                yield f'"{value}" is neither an address, nor "@" and a domain, nor a name'
            elif note(value + ".md", saved):
                yield f'for the addresses in that note, write "{value}.md"'
        if word == "list" and "*" in value:
            yield f'"{value}" has a "*"; the end of an id is enough, such as "club.example" for "news.club.example"'
        rule.matches.setdefault(word, []).append(normal(value))


def note(value, saved):
    """The file of the saved note that a value names, or None."""
    return next((file for file in saved or () if normal(file) == normal(value)), None)


def covers(found):
    """A line for each note that these rules name: how many addresses it stands for, and which members have none."""
    return [f"[{rule.name}] " * bool(rule.name) + f"{file}: {len(meant):,} address{'es' * (len(meant) != 1)}"
            + f", none in {', '.join(without)}" * bool(without)
            for rule in found for file, (meant, without) in rule.notes.items()]


def read_review(text):
    """(date, what to do then). One that can't be read has no date and its whole text. It's no error, since a reminder
    is no reason to stop the mail."""
    found = REVIEW.fullmatch(text)
    with contextlib.suppress(ValueError):  # such as February 30
        if found:
            return datetime.date.fromisoformat(found[1]), found[2]
    return None, text


def misfits(rule, last):
    """What is wrong with the rule as a whole."""
    if not rule.do:
        yield 'has no "Do"'
    if len(rule.do) > 1 and not rule.policy:
        yield "has several actions, and no policy to choose between them"
    if rule.folder and "keep" not in rule.do:
        yield 'has "Folder", which is for rules that keep'
    if rule.after and "filter" not in rule.do and not rule.folder:
        yield 'has "After", which is for rules that filter or have a "Folder"'
    if rule.attachments and not rule.policy:
        yield 'has "Attachments", which is for rules with a policy'
    if not rule.matches:
        if not last:
            yield "fits every message, so no rule below it is reached; add a From, To, List, Subject or Text"
        if not rule.policy:
            yield "fits every message and has no policy; add a From, To, List, Subject or Text"
        if "filter" in rule.do:
            yield "fits every message, so it can't filter; add a From, To, List, Subject or Text"
        if rule.folder:
            yield 'fits every message, so it can\'t have a "Folder"; add a From, To, List, Subject or Text'
