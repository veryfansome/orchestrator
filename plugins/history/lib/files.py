"""The user's side of it: which files of ~/.orchestrator/ are kept, reading them and writing them back.

A path is the one below ~/.orchestrator/, with "/" between the names, such as mail/rules.md.
"""
import contextlib
import errno
import fcntl
import fnmatch
import hashlib
import os
import signal
import stat
import time
from typing import Dict, List, NamedTuple

# Directly in mail/, what fits the first list is kept: a new file there is probably mail. Elsewhere a file or folder is
# kept unless its name fits the second one: a new file there is probably something that a person wrote. The names that
# hold mail or its senders are in it for copies of the mail folder. An old state.json, apply.json or lock would do harm
# in mail/.
MAIL_KEPT = ("rules.md", "draft*.md", "config.json", "log.jsonl")
LEFT_OUT = (".*", "*.tmp", "*~", "browse.html", "session-pointers", "mail*.json*", "answers.jsonl*", "senders*.json*",
            "sent.jsonl*", "outbox")

LOG = "mail/log.jsonl"  # what was done with mail. Undo and the mail job go by it

LARGEST = 50_000_000  # bytes; it keeps a stray database from filling the disk with a copy per change

place = ""  # where the work is, for when it takes too long


class Trouble(Exception):
    """Something the user can act on, said in words."""


class Found(NamedTuple):
    contents: Dict[str, bytes]
    unread: Dict[str, str]  # what should be kept and can't be read, with the reason
    left_out: List[str]  # a folder with a slash at the end


def seconds(name, usual):
    """A time limit. The tests set shorter ones."""
    return float(os.environ.get(f"HISTORY_{name}_SECONDS", usual))


@contextlib.contextmanager
def limited():
    """End what takes too long with Trouble, before Claude Code ends the hook and what it says is lost."""
    limit = seconds("LIMIT", 20)

    def over(*_):
        raise Trouble(f"it took longer than {limit:g} seconds, at {place}")
    before = signal.signal(signal.SIGALRM, over)
    signal.setitimer(signal.ITIMER_REAL, limit)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, before)


def full(path):
    """Where a path is on the disk."""
    return os.path.join(os.path.expanduser("~/.orchestrator"), path)


def is_there(path):
    """Whether anything is at a path, kept or not. A link to nothing isn't."""
    return os.path.exists(full(path))


def typed(text):
    """The path that someone means: below ~/.orchestrator/, or in full."""
    root = full("")
    path = os.path.relpath(os.path.join(root, os.path.expanduser(text)), root)
    if path.split("/")[0] == "..":
        raise Trouble(f"{text} isn't in ~/.orchestrator/")
    return "" if path == "." else path


def is_below(path, folder):
    """Whether a path is in a folder, at any depth. Each one is in ""."""
    return not folder or path.startswith(folder + "/")


def is_kept(folder, name, is_folder):
    if folder == "mail":
        return not is_folder and any(fnmatch.fnmatchcase(name, pattern) for pattern in MAIL_KEPT)
    return not any(fnmatch.fnmatchcase(name, pattern) for pattern in LEFT_OUT)


def read():
    """What is there now. Links are followed. Each folder is visited once, so that a link in a circle ends. Real folders
    come before links, or mail/ would be found under the name of a link to it."""
    global place
    found, seen, folders = Found({}, {}, []), set(), [""]
    while folders:
        folder = folders.pop()
        place = folder + "/" if folder else "~/.orchestrator/"
        try:
            about = os.stat(full(folder))
            if (about.st_dev, about.st_ino) in seen:
                continue
            seen.add((about.st_dev, about.st_ino))
            names = sorted(os.listdir(full(folder)))
        except FileNotFoundError:
            continue
        except OSError as e:  # going on would look as if what is in it had been deleted
            raise Trouble(f"{place.rstrip('/')} can't be listed ({e.strerror})") from None
        for name in names:
            path = f"{folder}/{name}" if folder else name
            try:
                mode = os.stat(full(path)).st_mode
                if not is_kept(folder, name, stat.S_ISDIR(mode)):
                    found.left_out.append(path + "/" * stat.S_ISDIR(mode))
                elif stat.S_ISDIR(mode):
                    folders.insert(0 if os.path.islink(full(path)) else len(folders), path)
                elif stat.S_ISREG(mode):
                    found.contents[path] = content(path)
                else:
                    found.left_out.append(path)
            except FileNotFoundError:  # a link to nothing, or deleted just now
                pass
            except OSError as e:
                found.unread[path] = e.strerror
    return found


def content(path):
    """The bytes of a file, or an OSError."""
    with open(full(path), "rb") as f:
        data = f.read(LARGEST + 1)
    if len(data) > LARGEST:
        raise OSError(errno.EFBIG, f"larger than {LARGEST // 1_000_000} MB")
    return data


def blob(data):
    """What git calls this content."""
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def write(path, data):
    """Write a file in one step, so that it's never there in part. A link stays one, and what it points to is replaced.
    The mode of new folders comes from the umask."""
    target = os.path.realpath(full(path))
    beside = os.path.join(os.path.dirname(target), f".{os.path.basename(target)}.tmp")
    try:
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with os.fdopen(os.open(beside, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as f:
            f.write(data)
        os.replace(beside, target)
    except OSError as e:
        raise Trouble(f"{path} can't be written ({e.strerror})") from None


@contextlib.contextmanager
def held(paths):
    """Hold the `lock` of each top folder of these paths that has one, so that nothing else works there, such as the
    mail job."""
    end = time.monotonic() + seconds("LOCK", 60)
    with contextlib.ExitStack() as locks:
        for folder in sorted({path.split("/")[0] for path in paths}):
            if os.path.isfile(full(f"{folder}/lock")):
                try:
                    wait_for(locks.enter_context(open(full(f"{folder}/lock"), "rb")), end)
                except BlockingIOError:
                    raise Trouble(f"something else is at work in {folder}/; try again in a few minutes") from None
        yield


def wait_for(file, end):
    """Lock a file. Raises BlockingIOError when something else still has it at this time of the monotonic clock."""
    while True:
        try:
            return fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            if time.monotonic() >= end:
                raise
            time.sleep(0.1)
