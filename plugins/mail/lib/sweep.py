"""Decide what the rules do with a message."""
import contextlib
import signal

import store
from judge import Down, Failed

FILTER, FLAG, KEEP, UNSURE, NOT_JUDGED = "filter", "flag", "keep", "unsure", "not judged"
# What else can become of a message once the job acts on it: `After` holds it back, it left the inbox before it was
# its turn, or `inbox undo` took back what was done with it alone, or with those of a rule or a time.
WAITING, GONE, PUT_BACK, UNDONE = "waiting", "gone", "put back", "undone"
OUTCOMES = (FILTER, FLAG, KEEP, UNSURE, NOT_JUDGED, WAITING, GONE, PUT_BACK, UNDONE)


class Decision:
    """`rule` is the one that decided, or None, and `folder` where it puts the message, or None for the inbox.
    `asked` says whether a policy was asked about the message, and `down` whether it isn't judged because
    Claude can't be asked at all."""

    def __init__(self, outcome, rule=None, why="", asked=False, down=False):
        self.outcome, self.rule, self.why, self.asked, self.down = outcome, rule, why, asked, down
        self.folder = rule.target(outcome) if rule else None


def first_fit(message, rules):
    """The first rule that fits, before any policy is asked."""
    return next((rule for rule in rules if rule.fits(message)), None)


def decide(message, rules, judge):
    """The first rule that fits decides. Whatever goes wrong stays with this message."""
    rule, asked = None, False
    try:
        if message.trouble:
            return Decision(NOT_JUDGED, None, message.trouble)
        for rule in rules:
            if not rule.fits(message):
                continue
            if not rule.policy:
                return Decision(rule.do[0], rule, asked=asked)
            asked = True
            answer = judge.ask(rule, message)
            if answer["answer"] != "none":
                return Decision(answer["answer"], rule, answer["why"], asked)
        return Decision(KEEP, asked=asked)
    except Down as e:
        return Decision(NOT_JUDGED, rule, str(e), asked, down=True)
    except Failed as e:
        return Decision(NOT_JUDGED, rule, str(e), asked)
    except Exception as e:
        return Decision(NOT_JUDGED, rule, type(e).__name__, asked)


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


def read(message, raw):
    """Read the text of a message, or say in `trouble` why it can't be."""
    try:
        with limited():
            message.read(raw)
    except TimeoutError as e:
        message.trouble = str(e)
    except Exception as e:
        message.trouble = f"can't be read ({type(e).__name__})"
