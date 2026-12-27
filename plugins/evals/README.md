# Evals

Tests of what Claude does with these plugins: whether it saves, looks up and uses the right things when nobody tells it to. The plugins' own `tests/` cover the commands and hooks; these cover the wording and the hooks' effect on Claude. So far they cover `memory-extended`.

## Run them

```
plugins/evals/run                               # everything, 3 runs per case
plugins/evals/run --tag people                  # one group: setup, people, pointers or guess
plugins/evals/run --case save-a-contact --runs 5
plugins/evals/run --ablation with-without       # each case without the plugins as well
```

This needs `git`, Python 3 and a logged-in Claude Code, and uses [`claude plugin eval`](https://code.claude.com/docs/en/plugin-evals.md). The runs count towards your plan's usage: about $0.12 each at list price, so about $7 for everything. That's too much for every commit, so run them when you change a memory's wording, an index line or a hook.

Look at `index-is-loaded` first. When it fails, Claude didn't have the index, and the other results mean nothing.

A score of 1.00 means that every check passed in every run. Claude doesn't do the same thing each time, so one failed run out of three isn't yet a problem, and three good ones aren't proof. Before believing a result, good or bad, read what Claude did: add `--keep-temp`, and open the `trace.jsonl` named in `cases/results/<time>/aggregate-result.json`. The runner can also publish its report on claude.ai; `run` turns that off.

## What happens in a run

1. The runner makes a temporary home directory with an empty project in it. Your own store, settings, memories and `CLAUDE.md` aren't loaded or changed.
2. The case's `setup.sh` fills it. [setup/store.sh](setup/store.sh) creates the store with the real `memory-extended-init`, [setup/people.sh](setup/people.sh) adds seven invented people with the real `people` command, and [setup/nightly.sh](setup/nightly.sh) writes the logs of an invented job. Files that only one case needs are in its own `setup.sh`.
3. Claude starts with `memory-extended` from this checkout. Runs don't load `CLAUDE.md` files, which is how the index normally reaches Claude, so [index-loader](index-loader/load), a small plugin, passes on the index from the new store.
4. Claude gets the `prompt` in `case.yaml`, once, and works until it's done. It may use the commands and edit the store, as after a normal install.
5. The `graders` in `case.yaml` check the answer and the trace, which has every tool call and result.

## Cases

Each folder in `cases/` is a case. The descriptions in the `case.yaml` files say what each is for.

- **setup**: the index is loaded.
- **people**: someone is named in the request, in passing, in a file or in a log; two people have the same name; "Will" isn't a person; saving someone, a contact, a new owner or nobody; finding who owns something.
- **pointers**: whether unfinished work, something temporary, a preference and a decision each go to the right place.
- **guess**: a cause that the logs don't show, a claim by the user that they don't support, and a plain question that needs no caution.

To add one, copy a folder. The runner's documentation has the [fields of `case.yaml`](https://code.claude.com/docs/en/plugin-evals.md). Then:

- Put something in the data that Claude can't know without reading it, such as "Reads only #staging", and look for that in the answer.
- Check how Claude got there too. A right answer can come from another route than the one you're testing.
- See the case fail before you trust it. `--ablation with-without` shows whether it passes without the plugins.
- Use invented people. This repo is public.

## Compare two versions

Run the cases, change the wording or the hook, and run them again with the same `--runs`. The plugins are read from this checkout, so it can also be another branch. If you have installed the plugins from this clone, your own sessions use the changed version meanwhile. A second clone or a worktree avoids that; the runner asks once whether you trust the new folder.

## What they can't show

- **Saving a session pointer or a project memory.** The runner blocks Claude's access to transcripts and project memory, so those cases check what Claude tried to do.
- **More than one message.** Picking up work in a later session, or getting a hint once per session, isn't covered.
- **`git` on macOS** can fail in the runner's sandbox, so the log in `author-in-a-log` is a file.
- **Your setup.** Other plugins, your own memories and a longer index may change what Claude does.

## Timing

The runner can't measure speed. Two scripts do:

- `timing/people-speed` times the people hooks and searches with 2,000 and 50,000 invented people.
- `timing/terminal-delay` has Claude write 50 lines in two real terminal sessions, with and without the people hooks, and compares when the lines appear.

## Results

On 2026-12-27, with Claude Code 2.1.358 and Claude Opus 5.6:

- **All 20 cases, 3 runs each:** every check passed in 57 of the 60 runs. In the other three Claude did the right thing and the check was wrong: one didn't allow any search after the notes had been read, and one insisted on a write that the runner blocks. Both are corrected. The recorded runs pass the corrected checks, and so do 6 more runs of `named-in-a-file` and 5 of `a-lasting-decision`.
- **Without the plugins, 1 run each:** 14 of the 20 cases fail, among them all where someone's notes are needed or someone has to be saved. The other six are the two people cases where nothing should happen, `a-lasting-decision`, and the three guess cases.
- **The guess cases make no case for the memory.** Claude was as careful without `a-guess-is-not-a-fact` as with it, in 9 of 9 runs each. Either the memory isn't needed for this, or the cases are too easy to show its effect.
- **Speed**, on a Mac mini: a hook takes about 25 ms for a short message. For 100 KB of text it takes 60 to 80 ms with 2,000 people and 220 to 250 ms with 50,000. Building the index takes 0.1 s and 3.3 s, once.
- **Terminal:** with the hooks the last line appeared 0.05 s after the reply was complete, and without them right away. The 50 lines took about 12 s either way.

### Earlier tests

Before these cases existed, the wording and the hooks were tested with scripts that weren't kept in the repo. Most made a throwaway project, put the index in its `CLAUDE.md`, and ran `claude -p --setting-sources project` in it, with prompts like the ones in these cases. For people, the store held 2,000 invented ones. What Claude did was read from the output.

**Those sessions had a flaw.** Claude Code didn't load that `CLAUDE.md`, so Claude saw the index only when it happened to open the file. This went unnoticed until people were saved in the wrong place 3 times out of 3. It affects every comparison of wording made that way, including one that was used to argue for the people hooks: "with only an index line, Claude looked someone up in 0 of 11 sessions". Don't rely on those numbers. Results that came from hooks still hold, since hooks reached Claude either way.

The comparison was then repeated with the index loaded, between the hooks and a stronger index line without hooks ("when someone other than the collaborator comes up, by name, handle or email: run `people find <name>`"). It shows how often Claude used the person's notes:

| Where the person comes up | Hooks | Index line alone |
|---|---|---|
| Named up front, or a handle in the file to answer | 6 of 6 | 6 of 6 |
| In passing in the request | 2 of 2 | 2 of 2 |
| In a file read on the way | 2 of 2 | 1 of 2 |
| Author in a git log | 2 of 2 | 0 of 2 |

So an index line does work when someone is named up front, and the hooks help most when the name only turns up along the way. These are few runs. The cases above repeat the hooks' side; for the other side, take the hooks out as described in [Compare two versions](#compare-two-versions).
