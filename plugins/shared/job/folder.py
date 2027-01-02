"""The folder of this plugin in ~/.orchestrator/, how files are written there, its lock, and times and time limits."""
import contextlib
import datetime
import fcntl
import os
import re
import time

from plugin import AT_WORK, FOLDER, LIMITS

# `path` expands it at each call, since the tests set another HOME after the import. Where a test needs the user's own
# keychain, as `live` of `mail` does, it replaces this. Replacing `store.path` doesn't reach the functions here.
PLACE = f"~/.orchestrator/{FOLDER}"


class Trouble(Exception):
    """Something the user can act on, said in words."""


class Busy(Trouble):
    """Something else holds the lock."""


def path(*names):
    return os.path.join(os.path.expanduser(PLACE), *names)


def seconds(name, usual):
    """A time limit. The tests set shorter ones."""
    return float(os.environ.get(f"{LIMITS}_{name}_SECONDS", usual))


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


def private_file(name, flags):
    return os.fdopen(os.open(path(name), flags | os.O_WRONLY | os.O_CREAT, 0o600), "w", encoding="utf-8")


def replace(name, text):
    """Write a file in one step, so that it's never there in part."""
    make_folder()
    with private_file(name + ".tmp", os.O_TRUNC) as f:
        f.write(text)
    os.replace(path(name + ".tmp"), path(name))


@contextlib.contextmanager
def locked(wait, folder="", busy=AT_WORK):
    """Be the one process that does what the job does, or with a `folder` the one that changes what is in there. Raises
    Busy when another one still does after `wait` seconds."""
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
