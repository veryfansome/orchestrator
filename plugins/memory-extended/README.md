# memory-extended

Claude Code's auto memory is kept per project, so a lesson learned in one project is missing from all the others. This plugin adds a shared store that loads in every session of every project.

The store is for ways of working: lessons about how to approach problems and tasks that hold in almost any project. Everything in its index takes up room in every session, so most memories still belong in project memory. There is no pipeline: Claude judges that bar when it saves a memory, and tells you what it saved.

## Install

```
claude plugin install memory-extended@orchestrator
```

Restart Claude Code or run `/reload-plugins`, then ask Claude to run `memory-extended-init`. (Plugin commands are on Claude's PATH, not your terminal's. From a clone, `plugins/memory-extended/bin/memory-extended-init` also works.) It needs `python3`.

Setup does three things, and is safe to re-run:

- Creates the store, with six starter memories about what to save and how to write it. Edit or delete them freely.
- Imports the store's two indexes in `~/.claude/CLAUDE.md`, which is how they load in every session, subagents included.
- Adds rules to `~/.claude/settings.json` that let Claude read and edit the store, and run `session-pointers`, without asking.

## The store

```
~/.orchestrator/memory-extended/
├── MEMORY.md          index, one line per memory
├── <memory>.md        about how to work
├── MEMORY.local.md    personal index
└── local/
    ├── <memory>.md        about you or this machine
    └── session-pointers/  pointers to recent sessions, listed for 30 days
```

Of the memories, only the indexes are always loaded; Claude opens one when its line looks relevant. Memories are plain markdown in the same format as auto memory, so you can edit them by hand.

To share a store, make the directory a git repo. Its `.gitignore` keeps the personal half out. Anyone who can write to that repo can steer your sessions, so review what you pull.

## Session pointers

Some context matters for days rather than months, such as work left half done. It doesn't belong in a memory, and the session's transcript already has it, so Claude is asked to leave a one-line pointer to the transcript instead. Each new session lists the project's recent pointers.

```
session-pointers add "Moved auth to the new client; the CLI still uses the old one"
session-pointers list
session-pointers read <id>    # the conversation since the session's previous pointer
```

The list has the 20 newest pointers from the last 30 days, and leaves out those whose transcript Claude Code has deleted. A project is a git repo with its worktrees, or a directory outside one. To drop a pointer sooner, delete its line in `local/session-pointers/`.

The starter memory `prefer-session-pointer.md` is what tells Claude to leave one. Setup adds starter memories only to a new store, so if yours was created before version 0.2.0, copy that file and its line in `MEMORY.md` from `templates/`, and re-run `memory-extended-init` so the command runs without asking.

`read` depends on Claude Code's transcript format, which can change in any release. When it finds no conversation it says so, and either way it names the transcript file.

## Uninstall

Ask Claude to run `memory-extended-init --uninstall`, then:

```
claude plugin uninstall memory-extended@orchestrator
```

Your memories and pointers stay where they are.

## Tests

`tests/run`
