---
name: verify
description: How to see a change to the calendar plugin work without the user's calendars or their file on them. Use to verify a change in plugins/calendar.
---

# Verify a change to calendar

The plugin is a skill and the file that it keeps, `~/.orchestrator/calendar/calendars.md`. It has no commands and no hooks, so a change shows in what Claude does. Paths are from the repo root.

## What Claude does

```
plugins/calendar/tests/run                       # the skill's first line, and what it may do without asking
plugins/evals/run --tag calendar --keep-temp     # five cases, three runs each, at about $0.15 of the user's plan per run
```

- The cases have an invented user with a connector that is never started: the runner answers for it from `plugins/evals/cases/calendar/mocks/`. Run only the cases that the change can affect, with `--case <name>`, and read what Claude did, as `plugins/evals/README.md` describes. Then delete the folders that `--keep-temp` left.
- **Try adding an event there, and don't add, move or delete one in a session of yours.** A session can have the user's real connector, and the change would land in their calendar.
- The mocks answer the same each time, and have no tool that moves or deletes an event. For a change to that part of the skill, read its text against what the connector's tools say that they can do.
- When the runner says that the folder isn't trusted, stop and tell the user. Trusting it is their decision.

## The first line, and `allowed-tools`

Outside auto mode, Claude Code drops the whole skill when its first line isn't allowed. No eval shows that: in a run, what a skill allows itself doesn't count, and `plugins/evals/run` allows reading the file. So try it there, in an empty folder:

```
claude -p --plugin-dir <checkout>/plugins/calendar --setting-sources project --strict-mcp-config --permission-mode manual \
    --no-session-persistence --output-format stream-json --verbose --allowedTools "Skill(calendar:manage)" -- \
    "Which of my calendars do rehearsals go on?"
```

`--strict-mcp-config` keeps the real connector out, and `--setting-sources project` the user's own rules. **It reads the user's real file,** so don't copy its output anywhere. The output has to have the text of the skill, with the file or with "There is no calendars.md yet", and no "permission check failed". Do it again with `/calendar:manage` as the prompt.

## Before committing

`plugins/mail/tests/run -p test_repo.py` looks for addresses, home folders and private links in this plugin and its evals too. It can't see whether an example is somebody's real life in other words.

Check the diff, the commit message and the PR text against [REVIEW.md](../../../../../REVIEW.md), which says what counts as private data. How the user's calendars are wired counts, also with other names, and so does a part of a private link. A pushed branch is public before anyone reviews it.
