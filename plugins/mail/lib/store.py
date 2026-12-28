"""The user's side of it: accounts, passwords, and the answers that the judge gave before.

Everything is in ~/.orchestrator/mail/, except for the passwords, which are in the login keychain.
"""
import json
import os
import shlex
import subprocess

SERVICE = "orchestrator-mail"
MODEL = "claude-sonnet-5-6"
NO_ITEM = 44  # how `security` ends when there is no such item


class Trouble(Exception):
    """Something the user can act on, said in words."""


def path(*names):
    return os.path.join(os.path.expanduser("~/.orchestrator/mail"), *names)


def seconds(name, usual):
    """A time limit. The tests set shorter ones."""
    return float(os.environ.get(f"INBOX_{name}_SECONDS", usual))


def make_folder():
    os.makedirs(path(), exist_ok=True)
    os.chmod(path(), 0o700)


def config():
    """The accounts and the judge's model. Without a file there are no accounts."""
    try:
        with open(path("config.json"), encoding="utf-8") as f:
            found = json.load(f)
        accounts = found.setdefault("accounts", [])
        fine = isinstance(found.setdefault("model", MODEL), str) and all(
            isinstance(account[key], str) for account in accounts for key in ("name", "address", "host"))
    except FileNotFoundError:
        return {"accounts": [], "model": MODEL}
    except (OSError, ValueError, AttributeError, KeyError, TypeError) as e:
        raise Trouble(f"{path('config.json')} can't be read ({type(e).__name__}: {e}). Fix it, or delete it and run "
                      "mail-init again") from None
    if not fine:
        raise Trouble(f"{path('config.json')} has a value that isn't text. Fix it, or delete it and run "
                      "mail-init again")
    return found


def private_file(name, flags):
    return os.fdopen(os.open(path(name), flags | os.O_WRONLY | os.O_CREAT, 0o600), "w", encoding="utf-8")


def replace(name, text):
    """Write a file in one step, so that it's never there in part."""
    make_folder()
    with private_file(name + ".tmp", os.O_TRUNC) as f:
        f.write(text)
    os.replace(path(name + ".tmp"), path(name))


def save_config(config):
    replace("config.json", json.dumps(config, indent=2, ensure_ascii=False) + "\n")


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


def answers():
    """The judge's earlier answers by question. A line that can't be read is skipped."""
    found = {}
    try:
        with open(path("answers.jsonl"), encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    record = json.loads(line)
                    found[record["question"]] = {"answer": str(record["answer"]), "why": str(record["why"])}
                except (ValueError, KeyError, TypeError):
                    pass
    except FileNotFoundError:
        pass
    return found


def save_answer(record):
    with private_file("answers.jsonl", os.O_APPEND) as f:
        f.write(json.dumps(record) + "\n")
