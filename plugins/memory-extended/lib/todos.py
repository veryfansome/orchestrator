"""What is special about todos: their scopes, when they come up, and the `todos` command."""
import argparse
import datetime
import json
import os
import re
import shlex

import entries
from project import project

SCOPES = os.path.join(entries.STORE, "todos", "scopes.json")  # {project: the scopes it covers}
MAX_SHOWN = 10  # todos in one list for Claude, or for the user

WEEKLY, EVERY_SESSION = 7, 1  # days from one showing to the next
LENGTH = re.compile(r"([1-9]\d{0,2}) (day|week)s?", re.I)
STEP = re.compile(r"(weekly|every session|every ([1-9]\d?) days?)(?: from (\d{1,4}) (day|week)s? before)?", re.I)


# Scopes

class Damaged(Exception):
    """The scopes can't be read, for example after a hand edit."""


def saved_scopes():
    """{project: the keys of the scopes it covers}"""
    try:
        with open(SCOPES, encoding="utf-8") as f:
            given = json.load(f)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        raise Damaged(f"can't read {SCOPES} ({error})")
    if not isinstance(given, dict) or not all(
            path.startswith("/") and isinstance(scopes, list)
            and all(isinstance(scope, str) and keys([scope]) for scope in scopes) for path, scopes in given.items()):
        raise Damaged(f"can't read {SCOPES} (it should have a list of scopes for each project)")
    return {own(path): keys(scopes) for path, scopes in given.items()}


def keys(scopes):
    return {key for scope in scopes for key in entries.keys("scope", scope)}


def own(path):
    """The key of a project's own scope."""
    [key] = entries.keys("scope", path)
    return key


def there(given):
    """The projects whose folder wasn't moved or deleted, with the scopes they cover."""
    return {path: covers for path, covers in given.items() if os.path.isdir(path)}


def covered(here):
    """The keys of the scopes whose todos can come up in this project: its own, and the ones it was given."""
    try:
        return {own(here)} | saved_scopes().get(own(here), set())
    except Damaged:  # which `problem` reports
        return {own(here)}


def problem():
    """What keeps the todos of other scopes from coming up, if anything."""
    try:
        saved_scopes()
    except Damaged as error:
        return f"{error}, so only a project's own todos come up"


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
    scopes = covered(project())
    return [file for file in files if not file.startswith("todos/") or scopes & keys(values(db, file, "scope"))]


# The pace: how early a todo begins to come up, and how often it does then

def days(number, unit):
    return int(number) * (7 if unit.lower() == "week" else 1)


def counted(number, unit):
    return f"{number} {unit}{'' if number == 1 else 's'}"


def spelled_out(text):
    """The steps that a length such as "3 weeks" stands for, which get closer together. Another text stays as it is."""
    length = LENGTH.fullmatch(" ".join(text.split()))
    if not length:
        return text
    third, ninth = (round(days(*length.groups()) / part) for part in (3, 9))
    found = [f"weekly from {counted(int(length[1]), length[2].lower())} before"]
    if third:
        found.append(f"every 3 days from {counted(third, 'day')} before")
    found.append("every session" + (f" from {counted(ninth, 'day')} before" if ninth else ""))
    return ", ".join(found)


def pace(text):
    """[(days before the date, days from one showing to the next)] for each step, or [] when it can't be read."""
    found = [STEP.fullmatch(" ".join(step.split())) for step in spelled_out(entries.plain(text)).split(",")]
    if not all(found):
        return []
    often = {"weekly": WEEKLY, "every session": EVERY_SESSION}
    return [(days(before or 0, unit or "day"), int(number or often[name.lower()]))
            for name, number, before, unit in (step.groups() for step in found)]


def due(db, todo):
    """The day a todo is due, or None."""
    [day] = db.execute("SELECT min(key) FROM key WHERE file = ? AND kind = 'due'", (todo,)).fetchone()
    return day and datetime.date.fromisoformat(day)


def reminds(db, todo):
    """What its `Remind` lines say, also when it can't be read."""
    return [value for _, kind, value in entries.parse(todo, entries.stored_text(db, todo)) if kind == "remind"]


def steps(db, todo, date):
    """[(day on which it begins, days from one showing to the next)] in order. The days are ordinals, since a date minus
    a length can be before the year 1."""
    date, found = date.toordinal(), []
    for text in reminds(db, todo):
        # A line that can't be read has begun, so that a mistake is seen at once and not on the due day.
        found += [(date - before, every) for before, every in pace(text)] or [(0, WEEKLY)]
    return sorted(found or [(date, WEEKLY)], key=lambda step: (step[0], -step[1]))


def begun(found):
    """The last of the steps that have begun, or None. It's the one that counts."""
    today = datetime.date.today().toordinal()
    return next((step for step in reversed(found) if step[0] <= today), None)


def comes_up(db, todo, date):
    """Whether a todo with this date is in today's list. A step begins with a showing, and so does the date."""
    step, today = begun(steps(db, todo, date)), datetime.date.today().toordinal()
    if not step:
        return False
    begins, every = step
    if date.toordinal() <= today:
        begins = max(begins, date.toordinal())
    row = db.execute("SELECT day FROM shown WHERE file = ?", (todo,)).fetchone()
    last = datetime.date.fromisoformat(row[0]).toordinal() if row else 0
    # On a day on which it was shown, each session shows it. A last day that is still to come was a wrong clock.
    return not begins <= last < today < last + every


# When they come up

def title(db, file):
    lines = entries.stored_text(db, file).split("\n")
    lines = lines[:next((number for number, line in enumerate(lines) if entries.is_notes(line)), None)]
    # The heading, or the first line with words that isn't a value.
    first = next((line[2:] for line in lines if line.startswith("# ")),
                 next((line for line in lines if re.search(r"\w", line) and not entries.LINE.match(line)), file))
    return "".join(c for c in " ".join(first.split()) if c.isprintable())


def described(db, file, *kinds):
    facts = [f"{kind} {value}" for kind in kinds for value in values(db, file, kind)]
    facts += [f'{kind} "{value}", which can\'t be read' for _, kind, value in entries.parse(
        file, entries.stored_text(db, file)) if kind in (*kinds, "remind", "done") and not entries.keys(kind, value)]
    if "scope" in kinds and not values(db, file, "scope"):
        facts.append("never comes up without a scope")
    return title(db, file) + (f" ({'; '.join(facts)})" if facts else "")


def listed(db, files, *kinds):
    lines = [f"- {file}: {described(db, file, *kinds)}" for file in files[:MAX_SHOWN]]
    return lines + ([f"- and {len(files) - MAX_SHOWN} more, see `todos list`"] if len(files) > MAX_SHOWN else [])


def for_user(db, files):
    """The lines of a list for the user. Those that are in it count as shown today."""
    today = datetime.date.today().isoformat()
    db.executemany("INSERT OR REPLACE INTO shown VALUES (?, ?)", [(file, today) for file in files[:MAX_SHOWN]])
    lines = [f"- {described(db, file, 'due')}" for file in files[:MAX_SHOWN]]
    return lines + ([f"- and {len(files) - MAX_SHOWN} more"] if len(files) > MAX_SHOWN else [])


def about(db, files):
    """The open todos about one of these people and orgs that can come up here. One with a date has to have begun."""
    if not db.execute("SELECT 1 FROM key WHERE kind = 'about' LIMIT 1").fetchone():
        return []
    found = [(todo, due(db, todo)) for todo in open_todos(db) if set(values(db, todo, "about")) & set(files)]
    return in_scope(db, [todo for todo, date in found if not date or begun(steps(db, todo, date))])


def at_start(db):
    """(those that are due, those that are coming up, those that nothing else brings up), of the todos that can come up
    here and do today."""
    is_due, coming, rest = [], [], []
    for todo in in_scope(db, open_todos(db)):
        date = due(db, todo)
        if date and comes_up(db, todo, date):
            (is_due if date <= datetime.date.today() else coming).append((date, todo))
        elif not date and not any(entries.exists(db, subject) for subject in values(db, todo, "about")):
            rest.append(todo)
    return [todo for _, todo in sorted(is_due)], [todo for _, todo in sorted(coming)], rest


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
    if args.remind:
        if not args.due and (args.command == "add" or saved(args.entry, "due") == []):
            entries.fail("--remind counts back from a date, so it needs a --due")
        args.remind = [spelled_out(text) for text in args.remind]
    if args.about:
        if not any(map(entries.is_there, entries.FOLDERS)):
            entries.fail(f'no person or org is saved as "{args.about[0]}"')
        with entries.synced() as db:
            args.about = [subject(db, text) for text in args.about]
    if args.command == "add" and not args.scope:
        args.scope = [project()]
    for number, scope in enumerate(args.scope):
        if scope.startswith(("/", "~")):  # another project
            path = os.path.expanduser(scope)
            if not os.path.isdir(path):
                entries.fail(f"no such folder: {scope}")
            args.scope[number] = project(path)


def where(scopes):
    """In which projects a todo with these scopes comes up, for the user to check."""
    given = there(saved_scopes())
    for scope in scopes:
        projects = sorted(path for path, covers in given.items() if keys([scope]) & covers)
        if scope.startswith("/"):
            print(f"It can come up in {', '.join([scope, *projects])}")
        elif projects:
            print(f'"{scope}" is covered by {", ".join(projects)}')
        else:
            print(f'No project covers "{scope}" yet, so this scope doesn\'t bring it up anywhere. Run `todos cover '
                  f'{shlex.quote(scope)}` in a project where it should, or `todos cover` to see the scopes in use.')


def say_when(file):
    """When a todo comes up, by what its file says now, for the user to check."""
    with entries.synced() as db:
        if values(db, file, "done"):
            print("It's marked as done, so it doesn't come up. A new --due opens it again.")
            return
        date = due(db, file)
        if not date:
            return
        lines, all_steps, is_about = reminds(db, file), steps(db, file, date), values(db, file, "about")
    unread = [text for text in lines if not pace(text)]
    if unread:
        print(f'Its line "Remind: {unread[0]}" can\'t be read, so it comes up weekly from now on. '
              f"Write it as in {entries.PACES}.")
        return

    now, today = begun(all_steps), datetime.date.today().toordinal()
    if lines:
        def often(every):
            return {WEEKLY: "weekly", EVERY_SESSION: "in every session"}.get(every, f"every {every} days")

        # Of two that begin on one day, the last one counts.
        to_come = {begins: every for begins, every in all_steps if begins > today}
        parts = [f"{often(now[1])} from now on"] if now else []
        parts += [f"{often(every)} from {datetime.date.fromordinal(begins)}" for begins, every in to_come.items()]
        when = ", and ".join(filter(None, [", ".join(parts[:-1]), parts[-1]]))
    else:
        when = "from now on, about once a week" if now else f"on {date}, and from then on about once a week"
    print(f"Where it can come up, it does so {when} until it's done.")
    if is_about and not now:
        print("Before then, a mention of the person or org it's about doesn't bring it up.")
    if not lines:
        name = shlex.quote(os.path.basename(file)[:-len(".md")])
        print("If much depends on it or it takes time, have it come up earlier and more often: "
              f'`todos update {name} --remind "3 weeks"`')


def cover(add, remove):
    # A folder stands for its project. One that was moved is still in the file.
    add, remove = ([project(scope) if scope.startswith("/") else scope for scope in scopes] for scopes in (add, remove))
    for scope in add + remove:
        if not entries.keys("scope", scope):
            entries.fail(f'"{scope}" doesn\'t look like a scope; use one word, such as club')
    here, given = own(project()), saved_scopes()
    if add or remove:
        os.makedirs(os.path.dirname(SCOPES), mode=0o700, exist_ok=True)
        with entries.synced():  # so that two sessions can't undo each other's change
            given = saved_scopes()
            missing = keys(remove) - given.get(here, set())
            if missing:
                entries.fail(f"this project doesn't cover {', '.join(sorted(missing))}")
            given[here] = (given.get(here, set()) | keys(add)) - keys(remove)
            for path in keys(add) & given.keys() - there(given).keys():
                given[here] |= given.pop(path)
            with open(SCOPES + ".tmp", "w", encoding="utf-8") as f:
                json.dump({path: sorted(scopes) for path, scopes in given.items()}, f, indent=2, ensure_ascii=False)
            os.replace(SCOPES + ".tmp", SCOPES)
    covers = given.get(here, set())
    print(f"{here} covers: {', '.join(['its own todos', *sorted(covers)])}")
    others = set().union(*there(given).values()) - covers
    if others:
        print(f"Other projects also cover: {', '.join(sorted(others))}")
    if entries.is_there("todos"):
        with entries.synced() as db:
            unused = {scope for todo in open_todos(db) for scope in keys(values(db, todo, "scope"))
                      if not scope.startswith("/")} - covers - others
        if unused:
            print(f"Open todos also have these scopes, which no project covers: {', '.join(sorted(unused))}")


def saved(entry, kind):
    """What a todo has of a kind, or None when there is no such todo."""
    if not entries.is_there("todos"):
        return None
    name = os.path.basename(entry)
    file = f"todos/{name}" + ("" if name.endswith(".md") else ".md")
    with entries.synced() as db:
        return values(db, file, kind) if entries.exists(db, file) else None


def done(files):
    before = []
    for file in files:
        dates = saved(file, "done")
        if dates:
            before.append(f"{file} was already done on {dates[0]}")
        else:
            today = [datetime.date.today().isoformat()]
            entries.save("todos", argparse.Namespace(command="update", entry=file, note=[], done=today))
    if before:
        entries.fail("\n".join(before))


def gone(db, todos):
    """The moved or deleted folders because of which open todos have no project left where they can come up."""
    given = saved_scopes()
    found, left = set(), set().union(*there(given).values())
    for todo in todos:
        scopes = keys(values(db, todo, "scope"))
        folders = {scope for scope in scopes if scope.startswith("/")}
        if not scopes & left and not any(map(os.path.isdir, folders)):
            found |= folders
            found |= {path for path, covers in given.items() if covers & scopes}
    return sorted(found)


def show(everything):
    if not entries.is_there("todos"):
        print("no open todos")
        return
    with entries.synced() as db:
        todos = open_todos(db)
        here = todos if everything else in_scope(db, todos)
        # Those with a date first, the earliest at the top.
        here.sort(key=lambda todo: values(db, todo, "due") or ["9999"])
        if here:
            print(f"In {entries.STORE}/:")
        for todo in here:
            print(f"- {todo}: {described(db, todo, 'due', 'remind', 'about', *(['scope'] if everything else []))}")
        if not here:
            print("no open todos" + ("" if everything else " that can come up in this project"))
        if len(todos) > len(here):
            print(f"{len(todos) - len(here)} in other scopes, see `todos list --all`")
        lost = sum(not values(db, todo, "scope") for todo in todos)
        if lost and not everything:
            print(f"{lost} of these never come up, because they have no scope that can be read")
        for path in gone(db, todos):
            print(f"{path} is gone. If it was moved, run `todos cover {shlex.quote(path)}` in the new folder "
                  "to have its todos come up there.")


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
        command.add_argument("--due", action="append", default=[], metavar="YYYY-MM-DD",
                             help="the day it's due; from then on it comes up about once a week")
        command.add_argument("--remind", action="append", default=[], metavar="PACE",
                             help='have it come up before that day too: "3 weeks" for more and more often, or steps '
                                  'such as "weekly from 6 weeks before, every session from 1 week before"')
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
        try:
            dispatch(parser.parse_args())
        except Damaged as error:
            entries.fail(error)

    entries.guarded(run)


def dispatch(args):
    if args.command == "list":
        show(args.all)
    elif args.command == "find":
        entries.find(" ".join(args.words), args.all)
    elif args.command == "cover":
        cover(args.scopes, [])
    elif args.command == "uncover":
        cover([], args.scopes)
    elif args.command == "done":
        done(args.files)
    else:
        prepare(args)
        file = entries.save("todos", args)
        where(args.scope)
        say_when(file)
