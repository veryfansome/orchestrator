"""Ask Claude for one of a few answers, without tools, and keep what it said.

Claude has no tools here, so what others wrote in a question can do no more than sway which of its answers is picked,
and what the reason for it says. The questions are each plugin's own, in a class that builds on `Asker`.
"""
import contextlib
import datetime
import hashlib
import json
import os
import signal
import subprocess
import threading
import time
import typing

from folder import path, private_file, seconds, when

MODEL = "claude-sonnet-5-6"
EMPTY = "/var/empty"  # macOS keeps it empty. Claude Code can add files of the folder it runs in to a prompt.


class Failed(Exception):
    """This question got no valid answer."""


class Down(Exception):
    """Claude can't be asked at the moment."""


class Question(typing.NamedTuple):
    """What Claude is asked. `beside` goes along behind the first of the `blocks`, and doesn't make it another
    question."""
    instructions: str
    answers: tuple
    blocks: list
    beside: str = ""


def escaped(text):
    """So that a value can't close the tag it is in, and can't name a file with an @, which Claude
    Code would add to the prompt, even without tools."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("@", "&#64;")


def tagged(tag, words):
    return f"<{tag}>\n{escaped(words)}\n</{tag}>\n" if words else ""


def schema(answers):
    return {
        "type": "object",
        "properties": {"why": {"type": "string"}, "answer": {"type": "string", "enum": [*answers]}},
        "required": ["why", "answer"],
        "additionalProperties": False,
    }


def text(words):
    """A block of a message."""
    return {"type": "text", "text": words}


def result(printed):
    """The line with the result among those that `claude` printed, or {}."""
    for line in reversed(printed.splitlines()):
        with contextlib.suppress(ValueError):
            found = json.loads(line)
            if isinstance(found, dict) and found.get("type") == "result":
                return found
    return {}


def answer_records():
    """What is in answers.jsonl. A line that can't be read is skipped."""
    with contextlib.suppress(FileNotFoundError), \
            open(path("answers.jsonl"), encoding="utf-8", errors="replace") as f:
        for line in f:
            with contextlib.suppress(ValueError):
                yield json.loads(line)


def answers():
    """The earlier answers by question."""
    found = {}
    for record in answer_records():
        with contextlib.suppress(KeyError, TypeError):
            found[record["question"]] = {"answer": str(record["answer"]), "why": str(record["why"]),
                                         **({"looked": str(record["looked"])} if "looked" in record else {})}
    return found


def judging_cost(since):
    """(calls, their cost at list price) of the answers since a time."""
    costs = []
    for record in answer_records():
        with contextlib.suppress(ValueError, KeyError, TypeError):
            if when(record["at"]) >= since:
                costs.append(float(record["cost"]))
    return len(costs), sum(costs)


def save_answer(record):
    with private_file("answers.jsonl", os.O_APPEND) as f:
        f.write(json.dumps(record) + "\n")


class Asker:
    """`answers` has the earlier answers by question, and `save` is called with each new one. With a `limit`, no call
    begins that many seconds after the first. Can be used from several threads."""

    def __init__(self, model, answers=None, save=lambda record: None, limit=float("inf")):
        self.model, self.answers, self.save = model, dict(answers or {}), save
        self.end, self.limit = float("inf"), limit
        self.calls, self.seconds, self.cost = 0, 0.0, 0.0
        self.down = None  # why Claude can't be asked, once that's known
        self.counting, self.asking_why = threading.Lock(), threading.Lock()

    def harmless(self, about):
        """A question about something that nothing is wrong with, to tell a question that can't be answered from a
        Claude that can't answer."""
        raise NotImplementedError

    def key(self, question):
        """What makes two questions the same."""
        parts = [question.instructions, self.model, schema(question.answers), question.blocks]
        return hashlib.sha256(json.dumps(parts).encode()).hexdigest()

    def put(self, question, about=None, **more):
        """What Claude says to a question, and what `more` is kept with it. `about` is what the question came up with,
        for `harmless`."""
        key = self.key(question)
        if key in self.answers:
            return self.answers[key]
        if not self.down and time.monotonic() > self.end:
            self.down = "left for the next run"
        if self.down:
            raise Down(self.down)
        try:
            answer, cost = self.call(question)
        except Failed:
            self.check(about)
            raise
        return self.keep(key, {**answer, **more}, cost=cost)

    def keep(self, key, answer, **more):
        self.answers[key] = answer
        with self.counting:
            self.save({"question": key, **answer, **more,
                       "at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")})
        return answer

    def check(self, about=None):
        """Ask the harmless question, without looking at or saving answers. Raises Down if that fails too."""
        with self.asking_why:
            if not self.down:
                try:
                    self.call(self.harmless(about))
                except Failed as e:
                    self.down = str(e)
            if self.down:
                raise Down(self.down)

    def count(self, started, cost=0):
        with self.counting:
            self.calls += 1
            self.seconds += time.monotonic() - started
            self.cost += cost

    def call(self, question, limit=None):
        limit = limit or seconds("JUDGE", 90)
        command = [
            "claude", "-p", "--model", self.model, "--tools", "", "--strict-mcp-config", "--safe-mode", "--restricted",
            "--no-session-persistence", "--system-prompt", question.instructions, "--input-format", "stream-json",
            "--output-format", "stream-json", "--verbose", "--json-schema", json.dumps(schema(question.answers))]
        first, *others = question.blocks
        asked = {"type": "user", "message": {"role": "user", "content": [
            text(first["text"] + question.beside), *others]}}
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
                and isinstance(answer.get("why"), str) and answer.get("answer") in question.answers:
            return {"answer": answer["answer"], "why": answer["why"]}, cost
        said = str(reply.get("result") or "") or done.stderr.decode("utf-8", "replace").strip()
        raise Failed("Claude gave no valid answer" + (f": {said.splitlines()[-1]}" if said.strip() else ""))
