"""What is special about todos: their scopes, when they come up, and the `todos` command."""
import argparse
import datetime
import json
import os
import re

import entries
from project import project

SCOPES = os.path.join(entries.STORE, "todos", "scopes.json")  # {project: the scopes it covers}
MAX_SHOWN = 10  # todos in one list for Claude, or for the user


# Scopes

def saved_scopes():
    try:
        with open(SCOPES, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}
    except ValueError as error:
        entries.fail(f"can't read {SCOPES} ({error})")


def covered(here):
    """The scopes of the todos that can come up in this project: its own, and the ones it was given."""
    return {here, *saved_scopes().get(here, [])}


def values(db, file, kind):
    return [value for value, in db.execute("SELECT value FROM key WHERE file = ? AND kind = ? ORDER BY value",
                                           (file, kind))]


def open_todos(db):
    return [file for file, in db.execute("SELECT file FROM entry WHERE file LIKE 'todos/%' AND file NOT IN "
                                         "(SELECT file FROM key WHERE kind = 'done') ORDER BY mtime DESC, file")]


def in_scope(db, files):
    """The files without the todos of other projects and scopes."""
    if not any(file.startswith("todos/") for file in files):
        return list(files)  # without asking git
    scopes = {key for scope in covered(project()) for key in entries.keys("scope", scope)}
    return [file for file in files if not file.startswith("todos/") or scopes & {
        key for value in values(db, file, "scope") for key in entries.keys("scope", value)}]


# When they come up

def title(db, file):
    first = entries.stored_text(db, file).lstrip().split("\n")[0]
    return first.lstrip("# ").strip() or file


def described(db, file, *kinds):
    facts = [f"{kind} {value}" for kind in kinds for value in values(db, file, kind)]
    return title(db, file) + (f" ({'; '.join(facts)})" if facts else "")


def listed(db, files, *kinds):
    lines = [f"- {file}: {described(db, file, *kinds)}" for file in files[:MAX_SHOWN]]
    return lines + ([f"- and {len(files) - MAX_SHOWN} more, see `todos list`"] if len(files) > MAX_SHOWN else [])


def about(db, files):
    """The open todos about one of these people and orgs that can come up here."""
    if not db.execute("SELECT 1 FROM key WHERE kind = 'about' LIMIT 1").fetchone():
        return []
    return in_scope(db, [todo for todo in open_todos(db) if set(values(db, todo, "about")) & set(files)])


def at_start(db):
    """(the todos that are due, those that nothing else brings up), of those that can come up here."""
    today = datetime.date.today().isoformat()
    due, rest = [], []
    for todo in in_scope(db, open_todos(db)):
        dates, subjects = values(db, todo, "due"), values(db, todo, "about")
        if dates and dates[0] <= today:
            due.append((dates[0], todo))
        elif not dates and not any(entries.exists(db, subject) for subject in subjects):
            rest.append(todo)
    return [todo for _, todo in sorted(due)], rest


# The command

def subject(db, text):
    """The file of the person or org that a todo is about, by its file name or a name."""
    name = os.path.basename(text)
    name += "" if name.endswith(".md") else ".md"
    found = [file for file in (f"people/{name}", f"orgs/{name}")
             if entries.exists(db, file) and (os.sep not in text or text.endswith(file) or text + ".md" == file)]
    if not found:
        found = sorted({file for kind in ("name", "title") for key in [entries.whole(kind, text)] if key
                        for file in entries.having(db, kind, key)})
    if len(found) != 1:
        entries.fail(f'"{text}" could be {", ".join(found)}' if found else f'no person or org is saved as "{text}"')
    return found[0]


def prepare(args):
    """Fill in what `add` and `update` leave to the command."""
    if args.about:
        with entries.synced() as db:
            args.about = [subject(db, text) for text in args.about]
    if args.command == "add" and not args.scope:
        args.scope = [project()]


def where(scopes):
    """In which projects a todo with these scopes comes up, for the user to check."""
    given = saved_scopes()
    for scope in scopes:
        if scope.startswith("/"):
            continue
        projects = sorted(path for path, covers in given.items() if scope.lower() in covers)
        if projects:
            print(f'"{scope}" is covered by {", ".join(projects)}')
        else:
            known = sorted({scope for covers in given.values() for scope in covers})
            print(f'No project covers "{scope}" yet, so this scope doesn\'t bring it up anywhere. '
                  f'Run `todos cover {scope}` in a project where it should.' + (f" Covered scopes: {', '.join(known)}" if known else ""))


def cover(add, remove):
    here, given = project(), saved_scopes()
    for scope in add + remove:
        if scope.startswith("/") or not entries.keys("scope", scope):
            entries.fail(f'"{scope}" doesn\'t look like a scope; use one word, such as club')
    covers = set(given.get(here, [])) | {scope.lower() for scope in add}
    covers -= {scope.lower() for scope in remove}
    if add or remove:
        given[here] = sorted(covers)
        os.makedirs(os.path.dirname(SCOPES), mode=0o700, exist_ok=True)
        with open(SCOPES + ".tmp", "w", encoding="utf-8") as f:
            json.dump(given, f, indent=2, ensure_ascii=False)
        os.replace(SCOPES + ".tmp", SCOPES)
    print(f"{here} covers: {', '.join(['its own todos', *sorted(covers)])}")
    others = sorted({scope for path, scopes in given.items() if path != here for scope in scopes} - covers)
    if others:
        print(f"Other projects also cover: {', '.join(others)}")


def show(everything):
    if not entries.is_there("todos"):
        print("no open todos")
        return
    with entries.synced() as db:
        todos = open_todos(db)
        here = todos if everything else in_scope(db, todos)
        # Those with a date first, the earliest at the top.
        here.sort(key=lambda todo: values(db, todo, "due") or ["9999"])
        for todo in here:
            print(f"- {todo}: {described(db, todo, 'due', 'about', *(['scope'] if everything else []))}")
        if not here:
            print("no open todos" + ("" if everything else " that can come up in this project"))
        if len(todos) > len(here):
            print(f"{len(todos) - len(here)} in other scopes, see `todos list --all`")


def main(description):
    parser = argparse.ArgumentParser(description=description, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    add = commands.add_parser("add", help="save something to do")
    add.add_argument("entry", metavar="todo", help="what to do, in one line")
    update = commands.add_parser("update", help="add to a todo, or give it another date")
    update.add_argument("entry", metavar="file", help="the file name, with or without .md, or its path")
    for command in (add, update):
        command.add_argument("--scope", action="append", default=[], metavar="WORD",
                             help="where it can come up: in the projects that cover this scope, instead of only in "
                                  "this project; can be repeated")
        command.add_argument("--about", action="append", default=[], metavar="FILE",
                             help="a person or an org, by file name or name; can be repeated")
        command.add_argument("--due", action="append", default=[], metavar="YYYY-MM-DD", help="from when it comes up")
        command.add_argument("--note", action="append", default=[], help="one line for the notes; can be repeated")
    add.add_argument("--new", action="store_true", help="save it although the same todo is open")
    done = commands.add_parser("done", help="mark todos as done")
    done.add_argument("files", nargs="+", metavar="file")
    show_all = commands.add_parser("list", help="list the open todos that can come up in this project")
    show_all.add_argument("--all", action="store_true", help="those of every project and scope")
    find = commands.add_parser("find", help="search the people, orgs and todos, notes included")
    find.add_argument("words", nargs="+")
    find.add_argument("--all", action="store_true", help="also the todos that can't come up in this project")
    for name, text in (("cover", "have the todos of these scopes come up in this project; without any, say which do"),
                       ("uncover", "stop that")):
        commands.add_parser(name, help=text).add_argument("scopes", nargs="*" if name == "cover" else "+")

    def run():
        args = parser.parse_args()
        if args.command == "list":
            show(args.all)
        elif args.command == "find":
            entries.find(" ".join(args.words), args.all)
        elif args.command == "cover":
            cover(args.scopes, [])
        elif args.command == "uncover":
            cover([], args.scopes)
        elif args.command == "done":
            for file in args.files:
                today = [datetime.date.today().isoformat()]
                entries.save("todos", argparse.Namespace(command="update", entry=file, note=[], done=today))
        else:
            prepare(args)
            entries.save("todos", args)
            where(args.scope)

    entries.guarded(run)
