# memory-extended

Claude Code's auto memory is kept per project, so a lesson learned in one project is missing from all the others. This plugin adds a shared store that loads in every session of every project.

The store is for ways of working: lessons about how to approach problems and tasks that hold in almost any project. Everything in its index takes up room in every session, so most memories still belong in project memory. There is no pipeline: Claude judges that bar when it saves a memory, and tells you what it saved.

It can also keep notes on the people you work with, and reminds Claude of them when someone comes up; see [People](#people).

## Install

```
claude plugin install memory-extended@orchestrator
```

Restart Claude Code or run `/reload-plugins`, then ask Claude to run `memory-extended-init`. (Plugin commands are on Claude's PATH, not your terminal's. From a clone, `plugins/memory-extended/bin/memory-extended-init` also works.) It needs `python3`.

Setup does three things, and is safe to re-run:

- Creates the store, with starter memories about what to save and how to write it. Edit or delete them freely.
- Imports the store's index in `~/.claude/CLAUDE.md`, which is how it loads in every session, subagents included.
- Adds rules to `~/.claude/settings.json` that let Claude read and edit the store, and run `session-pointers`, `people`, `orgs` and `todos`, without asking.

## The store

```
~/.orchestrator/memory-extended/
├── MEMORY.md          index, one line per memory
├── <memory>.md
├── people/            notes on people, one file each
├── orgs/              notes on orgs, one file each
├── todos/             what you have to do, one file each
├── browse.html        the page of the last `/memory-extended:browse`
└── session-pointers/  pointers to recent sessions, listed for 30 days
```

Only the index is always loaded; Claude opens a memory when its line looks relevant. Memories are plain markdown in the same format as auto memory, so you can edit them by hand.

Setup adds starter memories only to a new store. If yours is older, copy what it lacks from `templates/` with its line in `MEMORY.md` (`prefer-session-pointer.md` came with 0.2.0, `notes-on-people.md` with 0.4.0, `todos.md` with 0.7.0), and re-run `memory-extended-init` so the commands run without asking.

After an update, run `/reload-plugins` in open sessions. Until then an old and a new version can each rebuild the other's index, and hints come twice or get lost.

Before version 0.3.0 the store also had a personal index, `MEMORY.local.md`, for the memories in `local/`. Re-running setup stops loading it, so first move any lines it has to `MEMORY.md`, and their files up out of `local/`.

## Session pointers

Some context matters for days rather than months, such as work left half done. It doesn't belong in a memory, and the session's transcript already has it, so Claude is asked to leave a one-line pointer to the transcript instead. Each new session lists the project's recent pointers.

```
session-pointers add "Moved auth to the new client; the CLI still uses the old one"
session-pointers list
session-pointers read <id>    # the conversation since the session's previous pointer
```

The list has the 20 newest pointers from the last 30 days, and leaves out those whose transcript Claude Code has deleted. A project is a git repo with its worktrees, or a directory outside one. To drop a pointer sooner, delete its line in `session-pointers/`.

The starter memory `prefer-session-pointer.md` is what tells Claude to leave one.

`read` depends on Claude Code's transcript format, which can change in any release. When it finds no conversation it says so, and either way it names the transcript file.

## People and orgs

Notes on the people you work with and on orgs, one file each, shared by every project. An org is any group of people: a team, a company, a school. When words in your message, a tool result or Claude's own reply match someone's name, email, phone number, handle or address, Claude is told what matched and which file it is, and decides whether to read it:

```
Text here matched notes on people and orgs, in /Users/x/.orchestrator/memory-extended/:
- "Priya" matched name: people/priya-natarajan.md, people/priya-shah.md
- "Storage team" matched name: orgs/storage-team.md
```

The same words are reported once per session, and again after a compaction. Other words for the same person, such as a full name after a first name, are reported as well.

Claude saves a person or an org when there is something a later session will need, and searches when it needs someone who owns or knows about something:

```
people add "Priya Natarajan" --email "priya@example.com (work)" --handle "pnat (GitHub)" --note "Owns billing"
people update priya-natarajan --email "priya@example.com (former)" --email priya@new.example
orgs add "Storage team" --name "Team 7" --org Platform --note "Runs the backup job"
people find billing
```

The file has a line per value, and then the notes. Parentheses at the end of a value hold a label, which isn't matched, so give a short name with `--name Bob`. A second label for the same value joins the first:

```
# Priya Natarajan

- Email: priya@example.com (work, former)
- Email: priya@new.example
- Handle: pnat (GitHub)

## Notes
- Owns billing
```

You can edit or delete these files by hand; the next session, or the next `people` or `orgs` command, picks it up. Claude's own edits count at once. When someone's name changes, edit the heading and keep the old name as `- Name: Priya Natarajan (former)`. `.index.sqlite3` is built from the files and can be deleted at any time.

`people find` and `orgs find` are the same search, through everything in the files of both, notes included; the automatic reports don't look at notes. This needs SQLite's text search (FTS5), which macOS's own Python has. Without it, `find` finds whole names and contact details and says so.

For a person, a first name is enough. In tool results it has to be capitalised. Names that are also ordinary words, such as Will or Grace, have to be capitalised in a message and need the full name in tool results, and a few, such as Can or Do, need the full name everywhere.

An org needs its full name, or another name saved with `--name`, such as an abbreviation. "Northgate" alone doesn't match Northgate Music School. In tool results it has to have the capitals of the saved name.

`--org` says which org a person or a smaller org belongs to, with their role as the label: `--org "Storage team (lead)"`. It is saved only there, and `find` with an org's name lists what belongs to it. It isn't matched, so a mention of a company doesn't bring up everyone in it, and the org doesn't need a file of its own.

Names are found between spaces and punctuation, so not inside a Chinese or Japanese sentence.

Until something is saved there is no `people/`, `orgs/` or `todos/` folder and the hooks do nothing. To turn this off and keep the notes, move the folders out of the store and delete the "Notes on people and orgs" and "Todos" lines from `MEMORY.md`. The files stay on this machine, and what Claude reads from them becomes part of the conversation.

## Todos

What you have to do, kept until it's done. Ask Claude to remind you of something, or say that you have to do it later:

```
todos add "Try the new page in Safari"
todos add "Ask about the holiday schedule" --about priya-natarajan --scope personal
todos add "Renew the car registration" --due 2027-03-01 --scope personal
todos done renew-the-car-registration
```

**Where a todo comes up** depends on its scope and on what the project covers. A todo without `--scope` belongs to the project it was added in, and comes up only there. A scope is any word you like. A project gets the todos of a scope once you run this in it:

```
todos cover personal club
```

Every project covers its own todos and nothing else until you do that, so private todos don't come up at work. `todos cover` shows what a project covers and which other scopes are in use, and `todos uncover` stops it. If you move a project's folder, run `todos cover <old folder>` in the new one to take its todos along.

**When it comes up** in those projects:

- **With `--about`**, when that person or org is mentioned.
- **With `--due`**, at the start of each session from that date on. You see these yourself, before you type anything.
- **With neither**, at the start of each session, for Claude to mention when it fits.

Nothing runs between sessions, so this isn't an alarm. `todos list` shows the open todos that can come up in this project, and `todos list --all` shows every one. Done todos keep their file, and `todos find` still finds them. `todos update <file> --due <date>` opens one again. The files can be edited by hand, like those of people. What a project covers is in `todos/scopes.json`.

## Browse

`/memory-extended:browse` opens a page in your browser with the shared memories, the notes on people and orgs, and the current project's memories, todos and session pointers. You can search and filter it, read each record, and copy its file's path to edit it. An org also shows who and what belongs to it, and people and orgs show the open todos about them. Memories of other projects are left out, and so are todos that can't come up in this one.

It also marks memories that `MEMORY.md` doesn't list, which Claude may not find, and lines in `MEMORY.md` whose file is gone.

The page is a snapshot, so run it again after a change. It is one file, `~/.orchestrator/memory-extended/browse.html`, which only you can read and which loads nothing from elsewhere. It is replaced each time, and you can delete it.

## Uninstall

Ask Claude to run `memory-extended-init --uninstall`, then:

```
claude plugin uninstall memory-extended@orchestrator
```

Your memories, pointers and notes on people stay where they are.

## Tests

`tests/run` tests the commands and hooks. What Claude does with them is tested in [evals](../evals/). `/verify` tries a change for real, following [its skill](.claude/skills/verify/SKILL.md) for this plugin.
