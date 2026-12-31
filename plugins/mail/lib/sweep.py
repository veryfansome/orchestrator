"""Decide what the rules do with a message."""
import concurrent.futures
import contextlib
import datetime
import itertools
import signal

import store
from judge import Down, Failed
from words import counted

FILTER, FLAG, KEEP, SUSPICIOUS = "filter", "flag", "keep", "suspicious"
UNSURE, NOT_JUDGED = "unsure", "not judged"
# What else can become of a message once the job acts on it: `After` holds it back, it left the inbox before it was
# its turn, or `inbox undo` took back what was done with it alone, or with those of a rule or a time.
WAITING, GONE, PUT_BACK, UNDONE = "waiting", "gone", "put back", "undone"
BY_COMMAND = "by command"  # no rule decided, but the user: `inbox move` or `inbox flag`
OUTCOMES = (FILTER, FLAG, KEEP, SUSPICIOUS, UNSURE, NOT_JUDGED, WAITING, GONE, PUT_BACK, UNDONE, BY_COMMAND)


class Decision:
    """`rule` is the one that decided, or None, and `folder` where it puts the message, or None for the inbox. `wait` is
    how long the message stays before it goes there. What is suspicious doesn't wait: `After` is for mail that the rule
    files. `asked` says whether a policy was asked about the message, and `down` whether it isn't judged because Claude
    can't be asked at all. `files` is a `judge.Files`, when a rule that was asked reads attachments and there were
    some. `looked` says what a second look went by, when Claude was unsure at first."""

    def __init__(self, outcome, rule=None, why="", asked=False, down=False, files=None, looked=None):
        self.outcome, self.rule, self.why, self.asked, self.down = outcome, rule, why, asked, down
        self.files, self.looked = files, looked
        self.folder = rule.target(outcome) if rule else None
        self.wait = rule.wait() if self.folder and outcome != SUSPICIOUS else datetime.timedelta(0)


def first_fit(message, rules):
    """The first rule that fits, before any policy is asked."""
    return next((rule for rule in rules if rule.fits(message)), None)


def wants_attachments(rule_sets, judge):
    """A function that gives what `judge.grounds` says of the attachments of a message for the rules that can be asked
    about it: with True they're opened, for nothing else, and with None the past is looked at first. A rule without a
    policy decides, so those behind it aren't asked."""
    def wanted(message):
        asked = (rule for rules in rule_sets for rule in itertools.takewhile(
            lambda rule: rule.policy, (rule for rule in rules if rule.fits(message))))
        return {judge.grounds(rule, message)[0] for rule in asked} if message.attachments else set()
    return wanted


def decide(message, rules, judge):
    """The first rule that fits decides. Whatever goes wrong stays with this message. When Claude doesn't get an
    attachment that a rule goes by, an answer that would file the message becomes `unsure`. One that leaves it in the
    inbox counts, and so does `suspicious`, since what Claude found is in what it did get. `files` is about the rule
    that decides, or else about the last one before it that reads them. In the same way `looked` is about the last rule
    that took a second look, since that's why the ones after it got their turn."""
    rule, asked, files, looked = None, False, None, None
    try:
        if message.trouble:
            return Decision(NOT_JUDGED, None, message.trouble)
        for rule in rules:
            if not rule.fits(message):
                continue
            if not rule.policy:
                return Decision(rule.do[0], rule, asked=asked, files=files, looked=looked)
            asked = True
            ours = judge.files(rule, message)
            files = ours or files
            answer = judge.ask(rule, message)
            looked = answer.get("looked", looked)
            if answer["answer"] != "pass":
                decision = Decision(answer["answer"], rule, answer["why"], asked, files=files, looked=looked)
                if ours and not ours.complete and decision.folder and decision.outcome != SUSPICIOUS:
                    return Decision(UNSURE, rule, asked=asked, files=files)
                return decision
        return Decision(KEEP, asked=asked, files=files, looked=looked)
    except Down as e:
        return Decision(NOT_JUDGED, rule, str(e), asked, down=True)
    except Failed as e:
        return Decision(NOT_JUDGED, rule, str(e), asked)
    except Exception as e:
        return Decision(NOT_JUDGED, rule, type(e).__name__, asked)


def decide_each(messages, rule_sets, asked):
    """For each message a list with the decision of each set of rules."""
    to_judge = answered = 0
    for message in messages:
        policies = [rule for rule in (first_fit(message, found) for found in rule_sets) if rule and rule.policy]
        if policies and not message.trouble:
            to_judge += 1
            answered += all(asked.answered(rule, message) for rule in policies)
    print(f"{counted(to_judge, 'message')} to judge with {asked.model}, {answered:,} of them answered before")
    pool = concurrent.futures.ThreadPoolExecutor(8)
    try:
        return list(pool.map(lambda message: [decide(message, found, asked) for found in rule_sets], messages))
    except KeyboardInterrupt:
        asked.down = "stopped"  # or the open calls, which end too, would each be followed by another
        raise
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


@contextlib.contextmanager
def limited():
    """Interrupt what runs inside when reading one message takes too long, which a stranger can bring about.
    Uses SIGALRM, so it works in the main thread and has to be the one user of that signal."""
    limit = store.seconds("READ", 10)

    def stop(*_):
        raise TimeoutError(f"reading it took more than {limit:g} seconds")
    before = signal.signal(signal.SIGALRM, stop)
    signal.setitimer(signal.ITIMER_REAL, limit)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, before)


def read(message, raw, wanted, past):
    """Read the text of a message, and its attachments if they're `wanted`, or say in `trouble` why it can't be. The
    `past` is looked at outside the limit, since a full folder takes longer than one message."""
    try:
        with limited():
            attached = message.read(raw)
        if None in wanted(message):
            message.wrote = past.wrote(message)
        if True in wanted(message):
            with limited():
                message.open(attached)
    except TimeoutError as e:
        message.trouble = str(e)
    except Exception as e:
        message.trouble = f"can't be read ({type(e).__name__})"
