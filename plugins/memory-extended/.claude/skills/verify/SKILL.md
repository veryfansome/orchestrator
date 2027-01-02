---
name: verify
description: How to see a change to memory-extended work without touching the user's own store. Use to verify a change in plugins/memory-extended, or in plugins/shared/scopes or plugins/shared/bin, whose code it uses.
---

# Verify a change to memory-extended

A change shows in what a command prints or writes, in what a hook tells Claude, or in what Claude then does. Check the parts that the diff touches. Paths are from the repo root.

## Commands and hooks

They write to `~/.orchestrator/` and `~/.claude/`, which hold the user's real memories and settings. Give each one another home, and call it by its path, because a bare `people` runs the installed plugin:

```
T=$(mktemp -d); P=$PWD/plugins/memory-extended/bin
HOME=$T $P/memory-extended-init
```

- **`session-pointers`** needs the transcript of a session. This one uses yours, which it only reads, and `read <id>` should then print this conversation:

  ```
  env HOME=$T CLAUDE_CONFIG_DIR="${CLAUDE_CONFIG_DIR:-$HOME/.claude}" $P/session-pointers add "Trying it"
  ```

  With `turns` in place of `add`, it lists the turns of this conversation. `add` with the times of two earlier ones as `--from` and `--to` should name these turns, and `read` should then print from the one to the other.

  `session-pointers remind` is what the hooks run, with the event on stdin. With `"hook_event_name": "UserPromptSubmit"`, a `session_id` of your own and the `transcript_path` of a long session, it prints a reminder once. To see what Claude does with one, run `claude -p` with `--setting-sources project`, hooks in `--settings` that call a copy of the plugin (`cp -RL`, since some of its files are links) with a small `REMIND`, and `HOME=$T` for that copy alone.
- **`people recall`** is what the hooks run, with the event on stdin. It tells each match once per `session_id`.
- **`todos`** depends on the project, which is the repo or folder it runs in. To see scopes work, run it in two folders under `$T`, with `scopes cover <scope>` in one of them. `todos` also comes up through `people recall`, on `SessionStart` too, and what the user sees is in `systemMessage`. To let a week pass, move back the date in its `Due` line and the day on which it was last shown:

  ```
  sqlite3 $T/.orchestrator/memory-extended/.index.sqlite3 "UPDATE shown SET day = date(day, '-7 days')"
  ```
- **`scopes`** is a link to `plugins/shared/`, as some files in `lib/` are, and its list is `$T/.orchestrator/scopes.json`. A change there goes through `plugins/shared/tests/run` and the suite of each plugin that has a link to it. `LINKS` in `plugins/shared/tests/test_links.py` lists these, and `plugins/shared/README.md` says what else to mind.
- **What rests on a note** is told by `people recall` too, in the session that changed the note. Put a rule with a line such as `- Note: The studio is in people/dana-whitlock.md` into `$T/.orchestrator/mail/rules.md`, save that person, and then:

  ```
  HOME=$T CLAUDE_CODE_SESSION_ID=a $P/people update dana-whitlock --note "Rehearsals are in Studio 7"
  echo '{"session_id": "a", "hook_event_name": "UserPromptSubmit", "prompt": "go on"}' | HOME=$T $P/people recall
  ```
- **`memory-extended-init`** leaves the memories and index of an existing store alone, so a change in `templates/` only reaches new ones.
- **`memory-browse`** opens the page in the user's browser, unless `BROWSER` is `/usr/bin/true`. The tests don't cover the page itself, so look at it in a headless browser and try the search and the links.
- **`plugins/evals/timing/people-speed`** shows in 20 seconds whether matching or the index got slower.

## What Claude does

A changed memory, index line, hint or `hooks.json` has to be tried on Claude. The cases in `plugins/evals/` do that in a temporary home:

```
plugins/evals/run --tag people --keep-temp      # notes on people, what rests on them, and the hooks
plugins/evals/run --tag pointers --keep-temp    # session pointers, and what belongs in shared memory
plugins/evals/run --tag todos --keep-temp       # todos: which are saved, with which scope, and one coming up
```

- Each case runs three times, at about $0.12 of the user's plan per run. Run only the cases that the change can affect, with `--case <name or pattern>`, once per call: when it's repeated, only the last one counts. Ask the user before going over 20 runs.
- Read what Claude did in a few runs, as `plugins/evals/README.md` describes. A case can pass for the wrong reason. Then delete the folders that `--keep-temp` left.
- When a case fails, run it with the old version too before you blame the change.
- When no case fits, write a temporary one for the situation that the change is about, and compare the old and new versions.
- When the runner says that the folder isn't trusted, stop and tell the user. Trusting it is their decision.

## A new file in the store

The plugin `history` keeps earlier versions of the files under `~/.orchestrator/`, but not of each one. When a change adds a file there, put it into the tree in the README, decide in `plugins/history/lib/files.py` whether it's kept, and run `plugins/history/tests/run`, which asks for that decision.

## Before committing

Check the diff, the commit message and the PR text against [REVIEW.md](../../../../../REVIEW.md), which says what counts as private data. Trying a change can put the user's own people, todos and memories on screen, and a pushed branch is public before anyone reviews it.
