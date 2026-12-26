# memory-extended

Claude Code's auto memory is kept per project, so a lesson learned in one project is missing from all the others. This plugin adds a shared store that loads in every session of every project.

There is no pipeline. When something worth remembering isn't specific to the current project, Claude saves it to the shared store instead of project memory, and tells you.

## Install

```
claude plugin install memory-extended@orchestrator
```

Restart Claude Code or run `/reload-plugins`, then ask Claude to run `memory-extended-init`. (Plugin commands are on Claude's PATH, not your terminal's. From a clone, `plugins/memory-extended/bin/memory-extended-init` also works.) It needs `python3`.

Setup does three things, and is safe to re-run:

- Creates the store, with four starter memories about writing good memories. Edit or delete them freely.
- Imports the store's two indexes in `~/.claude/CLAUDE.md`, which is how they load in every session, subagents included.
- Adds rules to `~/.claude/settings.json` that let Claude read and edit the store without asking.

## The store

```
~/.orchestrator/memory-extended/
├── MEMORY.md          index, one line per memory
├── <memory>.md        about the work or the world
├── MEMORY.local.md    personal index
└── local/<memory>.md  about you or this machine
```

Only the indexes are always loaded; Claude opens a memory when its line looks relevant. The files are plain markdown in the same format as auto memory, so you can edit them by hand.

To share a store, make the directory a git repo. Its `.gitignore` keeps the personal half out. Anyone who can write to that repo can steer your sessions, so review what you pull.

## Uninstall

Ask Claude to run `memory-extended-init --uninstall`, then:

```
claude plugin uninstall memory-extended@orchestrator
```

Your memories stay where they are.

## Tests

`tests/run`
