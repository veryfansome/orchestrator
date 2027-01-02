"""Scopes: where something comes up. A scope is a project's folder, or a word that projects can cover, such as "club".

A project covers its own folder, and the scopes that it was given. Here are the list of these, what a scope looks like,
and the `scopes` command. Whoever has something with a scope asks `covered` whether it can come up.
"""
import argparse
import collections
import itertools
import json
import os
import re
import shlex
import sys
import unicodedata

from project import project

# `fcntl` and `glob` are imported where they are used, since `people recall` loads this module with each message, and
# needs neither.

FOLDER = os.path.expanduser("~/.orchestrator")
LIST = os.path.join(FOLDER, "scopes.json")  # {project: the scopes it covers}
TODOS = "memory-extended/todos/*.md"  # below FOLDER

LINE = re.compile(r"^- Scope: (.*)", re.I | re.M)
DONE = re.compile(r"^- Done: \d{4}-\d\d-\d\d(?: \([^()]*\))?\s*$", re.I | re.M)  # any other text leaves a todo open


def fail(message):
    sys.exit(f"scopes: {message}")


# What a scope looks like

def split(text):
    """(scope, label) of what a line has after "- Scope: ". A folder has no label, since its brackets are its own."""
    if text.startswith("/"):
        return text, None
    return re.fullmatch(r"(.*?)(?: \(([^()]*)\))?", text).groups()


def key(scope):
    """What is the same for two ways to write one scope, or None when it isn't one."""
    scope = unicodedata.normalize("NFC", scope)
    if scope.startswith("/"):
        return os.path.normpath(scope)
    return scope.lower() if re.fullmatch(r"[^\s/(),-][^\s/(),]*", scope) and re.search(r"\w", scope) else None


def keys(scopes):
    return {key(scope) for scope in scopes} - {None}


# What a project covers

class Damaged(Exception):
    """The list can't be read, for example after a hand edit."""


def saved():
    """{project: the keys of the scopes it covers}"""
    try:
        with open(LIST, encoding="utf-8") as f:
            given = json.load(f)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        raise Damaged(f"can't read {LIST} ({error})")
    if not isinstance(given, dict) or not all(
            path.startswith("/") and isinstance(scopes, list)
            and all(isinstance(scope, str) and key(scope) for scope in scopes) for path, scopes in given.items()):
        raise Damaged(f"can't read {LIST} (it should have a list of scopes for each project)")
    return {key(path): keys(scopes) for path, scopes in given.items()}


def there(given):
    """The projects whose folder wasn't moved or deleted, with the scopes they cover."""
    return {path: covers for path, covers in given.items() if os.path.isdir(path)}


def covered(here):
    """The keys of the scopes that come up in this project: its own, and the ones it was given."""
    try:
        return {key(here)} | saved().get(key(here), set())
    except Damaged:  # which the caller reports where the user sees it
        return {key(here)}


def where(scopes):
    """In which projects something with these scopes comes up, in a sentence for each, for the user to check."""
    given, sentences = there(saved()), []
    for scope, _ in map(split, scopes):
        projects = sorted(path for path, covers in given.items() if key(scope) in covers)
        command = f"`scopes cover {shlex.quote(scope)}`"
        if scope.startswith("/"):
            sentences.append(f"It can come up in {', '.join([scope, *projects])}")
        elif not projects:
            sentences.append(f'No project covers "{scope}" yet, so this scope doesn\'t bring it up anywhere. Run '
                             f"{command} in a project where it should, or `scopes` to see those in use.")
        elif key(project()) in projects:
            sentences.append(f'"{scope}" is covered by {", ".join(projects)}')
        else:
            sentences.append(f'"{scope}" is covered by {", ".join(projects)}, and not by this project. {command} '
                             "changes that, if it should come up here too.")
    return sentences


def change(add, remove):
    """Have this project cover some scopes, and others no longer."""
    import fcntl
    # A folder stands for its project. One that was moved is still in the list.
    add, remove = ([project(scope) if scope.startswith("/") else scope for scope in scopes] for scopes in (add, remove))
    for scope in add + remove:
        if not key(scope):
            fail(f'"{scope}" doesn\'t look like a scope; use one word, such as club')
    here = key(project())
    os.makedirs(FOLDER, exist_ok=True)
    folder = os.open(FOLDER, os.O_RDONLY)
    try:
        fcntl.flock(folder, fcntl.LOCK_EX)  # so that two sessions can't undo each other's change
        given = saved()
        missing = keys(remove) - given.get(here, set())
        if missing:
            fail(f"this project doesn't cover {', '.join(sorted(missing))}")
        given[here] = (given.get(here, set()) | keys(add)) - keys(remove)
        for path in keys(add) & given.keys() - there(given).keys():
            given[here] |= given.pop(path)
        # Other accounts of the computer can look into the folder, and this has the paths of projects.
        with open(os.open(LIST + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
            json.dump({path: sorted(scopes) for path, scopes in given.items()}, f, indent=2, ensure_ascii=False)
        os.replace(LIST + ".tmp", LIST)
    finally:
        os.close(folder)


# The command

def things():
    """(what it is, its text without the notes) for whatever can have a scope and comes up. It reads the files
    themselves, and not the index of a plugin, which may not be there."""
    import glob
    for path in glob.glob(os.path.join(glob.escape(FOLDER), TODOS)):
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                text = "".join(itertools.takewhile(lambda line: line.strip().lower() != "## notes", f))
        except FileNotFoundError:
            continue  # a link to nothing, or deleted just now
        if not DONE.search(text):
            yield "todo", text


def show():
    """What this project covers, and which other scopes are in use."""
    here, given = key(project()), saved()
    covers = given.get(here, set())
    print(f"{here} covers: {', '.join(['its own', *sorted(covers)])}")
    others = set().union(*there(given).values()) - covers
    if others:
        print(f"Other projects also cover: {', '.join(sorted(others))}")
    unused = {}  # {scope: what has it, once for each}
    for what, text in things():
        for scope in keys(split(value.rstrip())[0] for value in LINE.findall(text)) - covers - others:
            if not scope.startswith("/"):
                unused.setdefault(scope, []).append(what)
    if unused:
        def counted(found):
            return ", ".join(f"{n} {what}{'' if n == 1 else 's'}" for what, n in collections.Counter(found).items())

        print("In use, and no project covers them: "
              + ", ".join(f"{scope} ({counted(found)})" for scope, found in sorted(unused.items())))


def main(description):
    parser = argparse.ArgumentParser(description=description, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command")
    for name, text in (("cover", "have what has these scopes come up in this project"), ("uncover", "stop that")):
        commands.add_parser(name, help=text).add_argument("scopes", nargs="+", metavar="scope")
    args = parser.parse_args()
    try:
        if args.command == "cover":
            change(args.scopes, [])
        elif args.command == "uncover":
            change([], args.scopes)
        show()
    except (Damaged, OSError) as error:
        fail(error)
