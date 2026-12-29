---
name: verify
description: How to see a change to the history plugin work without the user's files or their history. Use to verify a change in plugins/history.
---

# Verify a change to history

A change shows in what `versions` prints and puts back, in what the hooks save and say, or in what Claude does when the user wants something back. Check the parts that the diff touches. Paths are from the repo root.

**Work in a worktree.** An installed plugin is read from the clone, and its hooks run on each message, so an edit in the clone acts on the user's real files at once. The clone stays on a branch that has the plugin, or saving stops.

## Commands and hooks

They read and write `~/.orchestrator/` and `~/.local/share/orchestrator-history/`. Give them another home in the same call as each command, and call `versions` by its path, because a bare one runs the installed plugin:

```
T=$(mktemp -d); V=$PWD/plugins/history/bin/versions
HOME=$T $V status
```

The hooks run `versions save --hook`, with the event on stdin and a data folder that Claude Code names:

```
echo '{"session_id": "a", "hook_event_name": "UserPromptSubmit"}' | HOME=$T CLAUDE_PLUGIN_DATA=$T/data $V save --hook
```

Replay the loss that this plugin is for:

1. Put a few made-up files into `$T/.orchestrator/`, such as `mail/config.json`, `mail/rules.md` and some notes in `memory-extended/people/`, and run the hook. It says once that it began.
2. Change `mail/config.json`, and run the hook again. It says nothing.
3. Delete `mail/config.json`, and run it with `PostToolBatch`. It says that the file is gone, once for each `session_id`.
4. `HOME=$T $V restore mail/config.json`. Compare the bytes, and look at the mode, which is 0600.
5. Delete all of `$T/.orchestrator/`, run the hook, and put it back with the command that it names.

To see a failure, put a file called `main.lock` into `$T/.local/share/orchestrator-history/history.git/refs/heads/`, change a file and run the hook.

`plugins/history/tests/run` has these and more. It runs in a temporary home. On a Mac it also refuses to run where it could write to the real files. Elsewhere the temporary home is the only guard. `PYTHON=/usr/bin/python3` tries the Python that comes with macOS, and `/usr/bin` first on the PATH its git.

## Which files are kept

`lib/files.py` has the two lists. After a change to them, or to what another plugin keeps under `~/.orchestrator/`, run `plugins/history/tests/run -p test_files.py`. It reads the trees of `~/.orchestrator/` in the READMEs of the plugins, and asks for a decision on each file in them.

## What Claude does

```
plugins/evals/run --tag history --keep-temp   # one case, three runs, at about $0.12 to $0.25 of the user's plan each
```

Run it when the skill or what `versions` prints changes. Read what Claude did, as `plugins/evals/README.md` describes, and then delete the folders that `--keep-temp` left. When the runner says that the folder isn't trusted, stop and tell the user. Trusting it is their decision.

## Before committing

Check the diff, the commit message and the PR text against [REVIEW.md](../../../../../REVIEW.md), which says what counts as private data. Looking at a real history can put the user's own notes and mail on screen, and a pushed branch is public before anyone reviews it.
