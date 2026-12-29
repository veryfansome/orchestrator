"""The history itself: a git repository in ~/.local/share/orchestrator-history/, saving to it and reading from it.

A save is a commit on `main`. Nothing here deletes or changes one.
"""
import contextlib
import glob
import os
import re
import shutil
import subprocess
import time
from typing import Dict, NamedTuple, Optional

import files
from files import Trouble

PLACE = "~/.local/share/orchestrator-history"
WAIT = 10  # seconds for another save to end

# git's defaults on a Mac take People/ and people/ for the same folder, don't find a name whose accents are characters
# of their own, and leave the newest save to the disk's cache, where a power cut could damage it.
SETTINGS = ("core.ignoreCase=false", "core.precomposeUnicode=false", "core.fsync=all", "core.fsyncMethod=fsync",
            "gc.auto=256", "gc.autoDetach=false")

README = """\
Earlier versions of the private files in ~/.orchestrator/, such as notes on people, todos, memories and mail rules.
The plugin `history` of https://github.com/veryfansome/orchestrator saves them here, and its README says more.

With the plugin, ask Claude to put something back. Without it, git alone does it. A path is the one below
~/.orchestrator/.

When a file was saved, and what changed in it. The long number is the id of a save:

    git --git-dir ~/.local/share/orchestrator-history/history.git log --stat -- mail/rules.md

One file as it was in a save. Look at it before you put it in its place:

    git --git-dir ~/.local/share/orchestrator-history/history.git show <id>:mail/rules.md > ~/rules.md

Everything as it was saved last, in a folder of its own, and then as it was in an earlier save:

    git clone ~/.local/share/orchestrator-history/history.git ~/orchestrator-before
    git -C ~/orchestrator-before checkout <id>

Git doesn't keep who may read a file, so close that folder to others:

    chmod -R go= ~/orchestrator-before

What was deleted from ~/.orchestrator/ is still in here. To drop it for good, delete this folder, which drops the
earlier versions of the other files too.
"""


class Saved(NamedTuple):
    found: files.Found
    unpacked: Optional[str]  # why the history couldn't be packed


class Change(NamedTuple):
    status: str  # A for added, M for modified, D for deleted
    old: str  # git's short id of the content before
    lines: Optional[tuple]  # how many were added and removed, with --numstat and for text


class Save(NamedTuple):
    id: str
    before: str  # the id of the save before, empty for the first one
    time: int
    message: str
    changes: Dict[str, Change]


def folder(*names):
    return os.path.join(os.path.expanduser(PLACE), *names)


def is_there():
    return os.path.isdir(folder("history.git"))


def git(*args, given=None, repo=None):
    """What git prints. The environment is made from nothing, so the user's settings and a surrounding git hook don't
    count. When the time is up, git is asked to stop and not killed, or its lock files could stay behind."""
    files.place = f"git {args[0]}"
    settings = [part for setting in SETTINGS for part in ("-c", setting)]
    try:
        with subprocess.Popen(
                ["git", *settings, "--git-dir", repo or folder("history.git"), *args], cwd=folder(),
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                env={"PATH": os.environ.get("PATH", os.defpath),
                     "GIT_CONFIG_NOSYSTEM": "1", "GIT_LITERAL_PATHSPECS": "1",
                     # or a newer git makes a repository that an older one can't read
                     "GIT_DEFAULT_HASH": "sha1", "GIT_DEFAULT_REF_FORMAT": "files"}) as process:
            try:
                printed, error = process.communicate(given)
            except BaseException:
                process.terminate()
                raise
    except OSError as e:
        raise Trouble(f"git can't be run ({e.strerror})") from None
    if process.returncode:
        lines = error.decode("utf-8", "replace").strip().splitlines()
        raise Trouble(next((line for line in lines if line.startswith(("fatal:", "error:"))),
                           lines[0] if lines else f"git {args[0]} ended with {process.returncode}"))
    return printed


def tree(version="main", repo=None):
    """The files of a save: git's id of the content by path."""
    lines = os.fsdecode(git("ls-tree", "-r", "-z", version, repo=repo)).split("\0")
    return {path: about.split()[2] for about, _, path in (line.partition("\t") for line in lines if line)}


def content(version, path):
    return git("cat-file", "blob", f"{version}:{path}")


def sizes(blobs):
    lines = git("cat-file", "--batch-check=%(objectsize)", given="".join(f"{blob}\n" for blob in blobs).encode())
    return [int(line) for line in lines.split()]


def began():
    """The time of the first save."""
    return int(git("log", "--max-parents=0", "--format=%ct", "main"))


def saves(*options, of="main", path=""):
    """The saves that these options of `git log` pick, the newest first, each with what changed. With a path, those that
    changed it or something below it."""
    printed = git("log", *options, "--raw", "--no-renames", "-z", "--format=%x01%h %p %ct %s", of, "--",
                  *filter(None, [path]))
    found, pieces = [], iter(os.fsdecode(printed).split("\0"))
    for piece in pieces:
        if piece.startswith("\x01"):
            id, before, moment, message = piece[1:].split(" ", 3)
            found.append(Save(id, before, int(moment), message, {}))
        elif piece.lstrip("\n").startswith(":"):  # the first change of a save has a line break in front
            _, _, old, _, status = piece.split()
            found[-1].changes[next(pieces)] = Change(status, old, None)
        elif piece:
            added, removed, name = piece.split("\t", 2)
            if added != "-":
                changes = found[-1].changes
                changes[name] = changes[name]._replace(lines=(int(added), int(removed)))
    return found


def since(moment):
    """The option for the saves since a time. Without the zone git misreads one before March 1973."""
    return f"--since=@{max(moment, 0)} +0000"


def newest():
    return saves("-1")[0]


def version(text, *options):
    """The save that someone names by its id, with these options of `git log`."""
    if re.fullmatch("[0-9a-fA-F]{4,40}", text):
        commit, kind = git("cat-file", "--batch-check", given=b"%s^{commit}\n" % text.encode()).decode().split()[:2]
        if kind == "commit":
            return saves("-1", *options, of=commit)[0]
    raise Trouble(f'There is no save called {text}. "versions list" shows them.')


def save(message="Saved"):
    """Save what is there now. None when there is no history and nothing to begin one with."""
    if not is_there():
        found = files.read()
        if not found.contents and not found.unread:
            return None
    with alone():
        found = files.read()
        first, unpacked = not is_there(), None
        before = {} if first else tree()
        # What can't be read stays as it was in the save before. It can also be a link to a folder.
        kept = {path: blob for path, blob in before.items()
                if any(path == name or path.startswith(name + "/") for name in found.unread)}
        kept.update((path, files.blob(data)) for path, data in found.contents.items())
        if first:
            begin(kept, found.contents)
        elif kept != before:
            commit(message, before, kept, found.contents)
        if first or kept != before:
            try:
                git("gc", "--auto", "--quiet")
            except Trouble as e:
                unpacked = str(e)
    return Saved(found, unpacked)


@contextlib.contextmanager
def alone():
    """Be the one save that is at work, in a folder that is there."""
    files.place = "the lock of the history"
    try:
        os.makedirs(folder(), exist_ok=True)
        with open(folder("lock"), "ab") as lock:
            try:
                files.wait_for(lock, time.monotonic() + WAIT)
            except BlockingIOError:
                raise Trouble(f"another save has been at work for more than {WAIT} seconds") from None
            yield
    except OSError as e:
        raise Trouble(f"{PLACE} can't be used ({e.strerror})") from None


def begin(kept, contents):
    """Make the repository. It gets its name once it has the first save, so that `history.git` is never half made."""
    new = folder("history.git.new")
    shutil.rmtree(new, ignore_errors=True)
    git("init", "--bare", "--quiet", "--template=", "--initial-branch=main", repo=new)
    with open(folder("README.txt"), "w", encoding="utf-8") as f:
        f.write(README)
    commit("First save", None, kept, contents, new)
    os.rename(new, folder("history.git"))


def commit(message, before, kept, contents, repo=None):
    """Add a save, and see that it has what it should. `before` is what the one before has, or None for the first."""
    try:
        git("fast-import", "--quiet", "--done", "--date-format=raw", repo=repo,
            given=b"".join(stream(message, before, kept, contents)))
    except Trouble:  # git leaves a report, and as much as it had written
        for left in ("fast_import_crash_*", "objects/pack/tmp_pack_*"):
            for path in glob.glob(f"{glob.escape(repo or folder('history.git'))}/{left}"):
                os.remove(path)
        raise
    if tree(repo=repo) != kept:
        raise Trouble("git doesn't have what was handed to it")


def stream(message, before, kept, contents):
    """A save as `git fast-import` reads it. Deletions come first, or a file that became a folder is lost."""
    now = int(time.time())
    yield (f"commit refs/heads/main\ncommitter history <> {now} {time.strftime('%z', time.localtime(now))}\n"
           f"data {len(message)}\n{message}\n").encode()
    if before is None:
        before = {}
    else:
        yield b"from refs/heads/main^0\n"
    for path in sorted(before.keys() - kept.keys()):
        yield b"D %s\n" % quoted(path)
    for path, data in sorted(contents.items()):
        if kept[path] != before.get(path):
            yield b"M 100644 inline %s\ndata %d\n%s\n" % (quoted(path), len(data), data)
    yield b"done\n"


def quoted(path):
    return b'"%s"' % os.fsencode(path).replace(b"\\", b"\\\\").replace(b'"', b'\\"').replace(b"\n", b"\\n")
