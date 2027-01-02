# Plugins

Claude Code plugins, served from this repo as a local marketplace.

## What's here

- **[build-feature](build-feature/)**: takes a feature from request to reviewed PR, with a design skill that stops for your approval and a build skill that implements, reviews and ships it.
- **[memory-extended](memory-extended/)**: extends auto memory with shared memories, session pointers, notes on people and orgs, and todos, each of which comes up when it matters.
- **[mail](mail/)**: one set of rules for the email of all your accounts, from plain matches to policies in ordinary words that Claude judges: try them on recent mail, then have them applied to new mail in the background. Claude can also read, write, answer, forward and send email with you, and you're asked before one goes out.
- **[calendar](calendar/)**: keeps a file on how your calendars are wired: which one is for what, who sees it, and what copies to what. Claude goes by it when an event is added, moved or looked up, also with a connector such as the one for Google Calendar.
- **[history](history/)**: keeps earlier versions of the private files that these plugins have in `~/.orchestrator/`, so that one that was deleted or badly edited can be put back.

The plugins' effect on what Claude does is tested in [evals](evals/).

## Install

From the root of a clone of this repo:

```
claude plugin marketplace add "$PWD"          # once per machine
claude plugin install <plugin>@orchestrator
```

Then restart Claude Code or run `/reload-plugins`. Some plugins have a setup step; see the plugin's README.

## Add a plugin

Paths are from the repo root.

1. Create `plugins/<name>/.claude-plugin/plugin.json` with a `name`, `description` and `version`.
2. Add whatever the plugin needs next to it: `skills/`, `hooks/hooks.json`, `agents/`, `bin/`. Code that more than one plugin uses goes into `plugins/shared/`, and [its README](shared/README.md) says how.
3. Add an entry to `plugins` in `.claude-plugin/marketplace.json`, with `"source": "./plugins/<name>"`.
4. When it keeps files under `~/.orchestrator/`, show them as a tree in its README, as `mail` does, decide in `plugins/history/lib/files.py` whether earlier versions of them are kept, and run `plugins/history/tests/run`, which asks for that decision.
5. Check it with `claude plugin validate .` and `claude plugin validate plugins/<name>`.
6. Run `claude plugin marketplace update orchestrator`, then install it as above.

Installed plugins are read straight from this clone, so an edit takes effect in the next session or after `/reload-plugins`. The exception is `mail` once its job was started: the job and the `inbox` command run a copy of what is on `main`, which `mail-init --start` updates, so that work on a branch doesn't act on anyone's mail. `history` acts on your real files from whatever is checked out, so work on it in a worktree, and keep the clone on a branch that has it. Moving the clone means adding the marketplace again.
