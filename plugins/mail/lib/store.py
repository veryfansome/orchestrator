"""The user's side of it: accounts, passwords, how the last checks went, and the answers that the judge gave before.

Everything is in ~/.orchestrator/mail/, except for the passwords, which are in the login keychain.
"""
import contextlib
import datetime
import fcntl
import json
import os
import re
import shlex
import subprocess
import time

SERVICE = "orchestrator-mail"
MODEL = "claude-sonnet-5-6"
NO_ITEM = 44  # how `security` ends when there is no such item


class Trouble(Exception):
    """Something the user can act on, said in words."""


class Busy(Trouble):
    """Something else holds the lock."""


def path(*names):
    return os.path.join(os.path.expanduser("~/.orchestrator/mail"), *names)


def seconds(name, usual):
    """A time limit. The tests set shorter ones."""
    return float(os.environ.get(f"INBOX_{name}_SECONDS", usual))


def now():
    return datetime.datetime.now(datetime.timezone.utc)


def written(moment):
    return moment.astimezone(datetime.timezone.utc).isoformat(timespec="seconds")


def when(text):
    """A time as `written`, or as someone typed it: without a zone it's local. Raises ValueError."""
    return datetime.datetime.fromisoformat(re.sub("[zZ]$", "+00:00", text)).astimezone()


def make_folder(*names):
    """Make the folder of this plugin, or one in it."""
    for folder in (path(), path(*names)):
        os.makedirs(folder, exist_ok=True)
        os.chmod(folder, 0o700)


def config():
    """The accounts and the judge's model. Without a file there are no accounts."""
    try:
        with open(path("config.json"), encoding="utf-8") as f:
            found = json.load(f)
        accounts = found.setdefault("accounts", [])
        servers = [account[key] for account in accounts for key in ("confirms", "smtp") if key in account]
        fine = isinstance(found.setdefault("model", MODEL), str) and all(
            isinstance(account[key], str) for account in accounts for key in ("name", "address", "host")) and all(
            isinstance(name, str) and name.strip() for name in servers) and all(
            isinstance(account.get("sender", ""), str) for account in accounts)  # an empty one says: no name
        for account in accounts:
            started(account)
    except FileNotFoundError:
        return {"accounts": [], "model": MODEL}
    except (OSError, ValueError, AttributeError, KeyError, TypeError) as e:
        raise Trouble(f"{path('config.json')} can't be read ({type(e).__name__}: {e}). Fix it, or delete it and run "
                      "mail-init again") from None
    if not fine:
        raise Trouble(f"{path('config.json')} has a value that isn't text, or an empty one. Fix it, or delete it and "
                      "run mail-init again")
    return found


def accounts():
    """The accounts in config.json, for what can't be done without one."""
    found = config()["accounts"]
    if not found:
        raise Trouble("there are no accounts yet; mail-init <address> adds one")
    return found


def started(account):
    """The time from which on the job handles the mail of an account, or None when it doesn't."""
    return when(account["started"]) if "started" in account else None


def private_file(name, flags):
    return os.fdopen(os.open(path(name), flags | os.O_WRONLY | os.O_CREAT, 0o600), "w", encoding="utf-8")


def replace(name, text):
    """Write a file in one step, so that it's never there in part."""
    make_folder()
    with private_file(name + ".tmp", os.O_TRUNC) as f:
        f.write(text)
    os.replace(path(name + ".tmp"), path(name))


def add_line(name, line):
    """Add a line of JSON to a file."""
    make_folder()
    with os.fdopen(os.open(path(name), os.O_RDWR | os.O_APPEND | os.O_CREAT, 0o600), "ab+") as f:
        size = f.seek(0, os.SEEK_END)
        f.seek(max(size - 1, 0))
        torn = f.read(1) not in (b"", b"\n")  # or this line would be lost with the one that was cut off
        f.write(b"\n" * torn + json.dumps(line).encode() + b"\n")


def save_config(config):
    replace("config.json", json.dumps(config, indent=2, ensure_ascii=False) + "\n")


AT_WORK = ('the job or another command is at work; try again in a few minutes. After "inbox apply --yes" it can take '
           "longer")


@contextlib.contextmanager
def locked(wait, folder="", busy=AT_WORK):
    """Be the one process that changes mailboxes and what is written about them, or with a `folder` the one that changes
    what is in there. Raises Busy when another one still does after `wait` seconds."""
    make_folder(folder)
    with private_file(os.path.join(folder, "lock"), os.O_APPEND) as f:
        end = time.monotonic() + wait
        while True:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= end:
                    raise Busy(busy) from None
                time.sleep(0.1)
        yield


def state():
    """How the last checks went, which emails are in "Suspicious", and which addresses may belong to someone in the
    notes: {"accounts": {<name>: {"tried", "checked", "error", "refused", "unsaid"}}, "judging": {...}, "suspicious":
    [...], "addresses": [{"address", "name", "days", "last"}]}. One that can't be read counts as empty, since each run
    writes it again."""
    try:
        with open(path("state.json"), encoding="utf-8") as f:
            found = json.load(f)
        for times in [*found["accounts"].values(), found["judging"]]:
            for key in {"tried", "checked", "since"} & times.keys():
                when(times[key])
        found.setdefault("suspicious", [])  # one from before version 0.7.0 doesn't have it
        found.setdefault("addresses", [])  # and this came with 0.10.0
        return found
    except (OSError, ValueError, AttributeError, KeyError, TypeError):
        return {"accounts": {}, "judging": {}, "suspicious": [], "addresses": []}


def save_state(state):
    replace("state.json", json.dumps(state, indent=2, ensure_ascii=False) + "\n")


def security(*args, limit):
    """Run macOS's `security`: (exit code, what it printed, what went wrong)."""
    try:
        done = subprocess.run(["security", *args], stdin=subprocess.DEVNULL, capture_output=True, timeout=limit)
    except subprocess.TimeoutExpired:
        return None, "", f"no answer in {limit:g} seconds; it may be locked, or asking on the Mac's screen"
    except OSError as e:
        return None, "", f"`security` can't be run: {e.strerror}"
    error = done.stderr.decode("utf-8", "replace").strip().splitlines()
    return done.returncode, done.stdout.decode("utf-8", "replace"), error[-1] if error else f"exit {done.returncode}"


def password(address):
    code, found, error = security("find-generic-password", "-s", SERVICE, "-a", address, "-w",
                                  limit=seconds("KEYCHAIN", 10))
    if code == NO_ITEM:
        raise Trouble(f"there is no password for it in the keychain. In your own terminal: {add_command(address)}")
    if code != 0:
        raise Trouble(f"the keychain couldn't be read ({error})")
    found = "".join(found.split())  # Google shows its passwords with spaces
    if not found.isascii() or not found:
        raise Trouble(f"the password in the keychain can't be an app-specific one. To replace it, in your own "
                      f"terminal: {add_command(address)}")
    return found


def add_command(address):
    return f"security add-generic-password -U -s {SERVICE} -a {shlex.quote(address)} -w"


def answer_records():
    """What is in answers.jsonl. A line that can't be read is skipped."""
    with contextlib.suppress(FileNotFoundError), \
            open(path("answers.jsonl"), encoding="utf-8", errors="replace") as f:
        for line in f:
            with contextlib.suppress(ValueError):
                yield json.loads(line)


def answers():
    """The judge's earlier answers by question."""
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
