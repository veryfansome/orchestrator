"""Ask Claude which of a rule's answers fits an email.

Claude gets one email at a time and has no tools, so what an email or its attachments say can do no more than sway
which of the rule's own answers is picked, and what the reason for it says.
"""
import contextlib
import datetime
import glob
import hashlib
import json
import os
import re
import signal
import subprocess
import threading
import time

import store
from message import ADDRESS, LIMIT, Message

EMPTY = "/var/empty"  # macOS keeps it empty. Claude Code can add files of the folder it runs in to a prompt.
TEXT_LIMIT = 15_000  # characters of a message that the judge gets
MEANING = {
    "filter": "filter (unwanted, leaves the inbox)",
    "flag": "flag (matters, gets a flag)",
    "keep": "keep (stays in the inbox)",
}
ALWAYS = {"none": "none (the rule isn't about this email)", "unsure": "unsure"}
# How memory-extended saves an address, such as "- Email: priya@example.com (work)".
SAVED = re.compile(rf"^- Email: *({ADDRESS.pattern})(?: \([^()\n]*\))?\s*$", re.I | re.M)

with open(os.path.join(os.path.dirname(os.path.realpath(__file__)), "judge.md"), encoding="utf-8") as f:
    INSTRUCTIONS = f.read()


class Failed(Exception):
    """This email couldn't be judged."""


class Down(Exception):
    """No email can be judged at the moment."""


def notes():
    """What memory-extended has saved on people and orgs, if it's there."""
    folder = os.path.expanduser("~/.orchestrator/memory-extended")
    found = []
    for path in sorted(glob.glob(os.path.join(folder, "people", "*.md"))
                       + glob.glob(os.path.join(folder, "orgs", "*.md"))):
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                found.append(f"{os.path.relpath(path, folder)}:\n{f.read().strip()}\n")
        except OSError:
            pass
    return "\n".join(found)


def addresses(notes):
    """The addresses that the notes have in a line of their own. One that is mentioned in a sentence can be anyone's."""
    return {address.casefold() for address in SAVED.findall(notes)}


def escaped(text):
    """So that a value can't close the tag it is in, and can't name a file with an @, which Claude
    Code would add to the prompt, even without tools."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("@", "&#64;")


def schema(rule):
    answers = [*rule.do, *ALWAYS]
    return {
        "type": "object",
        "properties": {"why": {"type": "string"}, "answer": {"type": "string", "enum": answers}},
        "required": ["why", "answer"],
        "additionalProperties": False,
    }


def meaning(rule, action):
    if action == "keep" and rule.folder:
        return f'keep (wanted, goes to the folder "{rule.folder}")'
    return MEANING[action]


def question(rule, message, given=()):
    """The rule and the email as Claude gets them, below the notes. `given` are the attachments that go along. Their
    names are listed here, since the sender chose them."""
    to = ", ".join(f"{name} <{address}>" if name else address for name, address in message.to)
    numbered = ", ".join(f"{number}. {one.name}" for number, one in enumerate(given, 1))
    unread = ", ".join(one.name for one in message.attachments if not (given and one.data))
    lines = [
        "<rule>",
        f"Name: {escaped(rule.name)}",
        escaped(rule.policy),
        "Answers: " + ", ".join([*(meaning(rule, action) for action in rule.do), *ALWAYS.values()]),
        "</rule>",
        "<email>",
        "From: " + escaped(f"{message.name} <{message.sender}>"),
        "To: " + escaped(to),
        f"Received: {message.received.astimezone(datetime.timezone.utc):%Y-%m-%d %H:%M} UTC",
        "Subject: " + escaped(message.subject),
        *(["Attachments, given above: " + escaped(numbered[:1_000])] if given else []),
        "Attachments, not read: " + (escaped(unread[:1_000]) or "none"),
        "Text:",
        escaped(message.text[:TEXT_LIMIT]),
    ]
    if len(message.text) > TEXT_LIMIT:
        lines.append(f"[Only the first {TEXT_LIMIT:,} characters are here.]")
    if message.cut:
        lines.append(f"[The email is larger than {LIMIT // 1024 ** 2} MB. What comes after that isn't here; "
                     "it is usually attachments.]")
    return "\n".join([*lines, "</email>", ""])


def result(printed):
    """The line with the result among those that `claude` printed, or {}."""
    for line in reversed(printed.splitlines()):
        with contextlib.suppress(ValueError):
            found = json.loads(line)
            if isinstance(found, dict) and found.get("type") == "result":
                return found
    return {}


def made_up():
    """An email that nothing is wrong with, to tell a message that can't be judged from a Claude that can't answer."""
    message = Message("", "", "", datetime.datetime(2027, 1, 9, 12, tzinfo=datetime.timezone.utc),
                      b"From: Alex Example <alex@example.com>\r\nTo: you@example.com\r\nSubject: Lunch on Friday\r\n")
    message.read(b"\r\nDoes Friday at noon still work for you?\r\n")
    return message


class Judge:
    """`answers` has the earlier answers by question, and `save` is called with each new one. With a `limit`,
    no call begins that many seconds after the first. Can be used from several threads."""

    def __init__(self, model, notes="", answers=None, save=lambda record: None, limit=float("inf")):
        self.model, self.notes, self.answers, self.save = model, notes, dict(answers or {}), save
        self.known = addresses(notes)
        self.end, self.limit = float("inf"), limit
        self.calls, self.seconds, self.cost = 0, 0.0, 0.0
        self.down = None  # why Claude can't be asked, once that's known
        self.counting, self.asking_why = threading.Lock(), threading.Lock()

    def opens(self, rule, message):
        """Whether Claude gets attachments with this rule: it says so, and the sender's address is in the notes."""
        return rule.attachments and message.sender in self.known

    def unread(self, rule, message):
        """Why Claude doesn't get an attachment that the rule goes by, or None."""
        if not rule.attachments or not (message.attachments or message.cut):
            return None
        if not self.opens(rule, message):
            return "an attachment wasn't read: the sender's address isn't in your notes"
        if message.cut:
            return f"an attachment wasn't read: the email is larger than {LIMIT // 1024 ** 2} MB"
        if not all(one.data for one in message.attachments):
            return "an attachment wasn't read: it's neither a PDF nor a JPEG, PNG, GIF or WebP image"
        return None

    def content(self, rule, message, notes=""):
        """The question as the blocks of a message: each attachment below its number, and then the text."""
        given = [one for one in message.attachments if one.data] if self.opens(rule, message) else []
        blocks = []
        for number, one in enumerate(given, 1):
            blocks += [{"type": "text", "text": f"Attachment {number}:"},
                       {"type": "document" if one.kind == "application/pdf" else "image",
                        "source": {"type": "base64", "media_type": one.kind, "data": one.data}}]
        return [*blocks, {"type": "text", "text": notes + question(rule, message, given)}]

    def key(self, rule, message):
        """What makes two questions the same. The notes aren't part of it, or each new note would put all
        questions again."""
        parts = [INSTRUCTIONS, self.model, schema(rule), self.content(rule, message)]
        return hashlib.sha256(json.dumps(parts).encode()).hexdigest()

    def answered(self, rule, message):
        return self.key(rule, message) in self.answers

    def ask(self, rule, message):
        """{"answer": ..., "why": ...}. Raises Failed for this email, or Down for all."""
        key = self.key(rule, message)
        if key in self.answers:
            return self.answers[key]
        if not self.down and time.monotonic() > self.end:
            self.down = "left for the next run"
        if self.down:
            raise Down(self.down)
        try:
            answer, cost = self.call(rule, message)
        except Failed:
            self.check(rule)
            raise
        self.answers[key] = answer
        with self.counting:
            self.save({"question": key, **answer, "cost": cost,
                       "at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")})
        return answer

    def check(self, rule):
        """Ask the same about a made-up email, without looking at or saving answers. Raises Down if that fails too."""
        with self.asking_why:
            if not self.down:
                try:
                    self.call(rule, made_up())
                except Failed as e:
                    self.down = str(e)
            if self.down:
                raise Down(self.down)

    def count(self, started, cost=0):
        with self.counting:
            self.calls += 1
            self.seconds += time.monotonic() - started
            self.cost += cost

    def call(self, rule, message):
        limit = store.seconds("JUDGE", 90)
        command = [
            "claude", "-p", "--model", self.model, "--tools", "", "--strict-mcp-config", "--safe-mode", "--restricted",
            "--no-session-persistence", "--system-prompt", INSTRUCTIONS, "--input-format", "stream-json",
            "--output-format", "stream-json", "--verbose", "--json-schema", json.dumps(schema(rule))]
        notes = f"<notes>\n{escaped(self.notes)}\n</notes>\n" if self.notes else ""
        asked = {"type": "user", "message": {"role": "user", "content": self.content(rule, message, notes)}}
        started = time.monotonic()
        self.end = min(self.end, started + self.limit)
        try:
            done = subprocess.run(command, input=json.dumps(asked).encode() + b"\n", capture_output=True, timeout=limit,
                                  cwd=EMPTY)
        except subprocess.TimeoutExpired:
            self.count(started)
            raise Failed(f"no answer from Claude in {limit:g} seconds") from None
        except OSError as e:
            raise Failed(f"`claude` can't be run: {e.strerror}") from None
        if done.returncode in (-signal.SIGINT, 128 + signal.SIGINT):  # Ctrl-C, which reached this call before us
            self.down = "stopped"
            raise Down(self.down)
        reply = result(done.stdout)
        cost = reply.get("total_cost_usd") or 0
        self.count(started, cost)
        answer = reply.get("structured_output")
        if done.returncode == 0 and not reply.get("is_error") and isinstance(answer, dict) \
                and isinstance(answer.get("why"), str) and answer.get("answer") in (*rule.do, *ALWAYS):
            return {"answer": answer["answer"], "why": answer["why"]}, cost
        said = str(reply.get("result") or "") or done.stderr.decode("utf-8", "replace").strip()
        raise Failed("Claude gave no valid answer" + (f": {said.splitlines()[-1]}" if said.strip() else ""))
