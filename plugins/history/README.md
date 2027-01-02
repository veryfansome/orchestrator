# history

The plugins of this repo keep what you have built up in plain files under `~/.orchestrator/`: notes on people, todos, shared memories, which scopes your projects cover, mail rules, how your calendars are wired. They're private, so they're in no repo, and each exists once. This plugin keeps earlier versions of them. When one is deleted, overwritten or badly edited, by you, by Claude or by a script, it can be put back as it was.

You don't have to think of it beforehand. Each session of Claude Code saves what changed when it starts, with each message, and after each step of Claude's work. When saving fails, or many files are gone at once, the session tells you.

It works with any of the other plugins, or for files of your own in that folder. It needs `python3` and `git` 2.28 or later, which on a Mac both come with Apple's command line tools.

## Install

```
claude plugin install history@orchestrator
```

Then restart Claude Code, or run `/reload-plugins` in each session that is open. There is nothing to set up. The next message saves what is there and says so.

Install it for all projects, as this does, even if you use the other plugins in one project. It saves in the sessions that have it, whichever project they're in.

## Put something back

Ask Claude: "what did my note on Dana say before?", "I deleted that todo by mistake", "what changed in my mail rules this week?" It looks for the version, shows you what differs, and waits for your yes. The commands for that:

```
versions list                                     # the 20 newest saves: when, and what changed
versions list mail/rules.md                       # those that changed a file or folder; --all for the older ones
versions diff mail/rules.md 3f2a91c               # what putting that version back would change
versions show 3f2a91c                             # what that save changed; with a file, in that file alone
versions restore mail/rules.md 3f2a91c            # puts it back
versions restore memory-extended/people/dana.md   # a file that is gone needs no version: the last one it had
versions restore --deleted-since "2027-01-09 14:05"         # lists what was deleted since then and is missing
versions restore --deleted-since "2027-01-09 14:05" --yes   # puts it back
versions status                                   # since when, how large, and what isn't kept
```

```
$ versions list mail
Jan 9, 14:05  88b0c1d  mail/config.json  deleted
                       mail/draft.md     deleted
Jan 9, 13:40  3f2a91c  mail/rules.md     +2 -1
Jan 9, 08:12  c41e770  mail/log.jsonl    +14
```

A version is the id of a save. The times are those of the saves, so a change can be older than its time says.

- **`restore` changes the file you name** and leaves the others alone. It saves first, so what it replaces can be put back too, and it says how. When the file as it is now can't be saved, it isn't replaced.
- **`--deleted-since` overwrites nothing.** A file that was deleted and made anew is named, with the command for its earlier version.
- **The mail log can go back too,** and the command says what that means: `inbox undo` and the mail job go by it, and an older one doesn't know what was done since. While the job or `inbox` is at work, `restore` waits for up to a minute.
- **There is no command that sets everything back to a time.** `README.txt` in the history's folder says how to get all of it as it was on a day, into a folder of its own.

Plugin commands are on Claude's PATH, not your terminal's. From a clone, `plugins/history/bin/versions` also works.

## What is kept

| Where | Kept |
|---|---|
| `mail/` | `rules.md`, `draft*.md`, `config.json` and `log.jsonl`. **Not the texts of your mail,** `answers.jsonl`, or anything else that is there. The log has the sender and subject of each message, the names of attachments from confirmed senders, and for a policy Claude's short reason, which can mention what the message was about |
| Everywhere else in `~/.orchestrator/` | Everything but names that begin with a dot or end in `.tmp` or `~`, `browse.html`, `session-pointers/`, and copies of what has mail or its senders in it (`mail*.json*`, `answers.jsonl*`, `senders*.json*`, `sent.jsonl*`, `outbox/`) |

- A new file in `mail/` stays out until this plugin knows it, since it's probably mail. A new file elsewhere is kept.
- Links are followed, so a note that is a link into another folder is kept with its text.
- A file of more than 50 MB isn't kept, and the session says so.
- `versions status` lists what isn't kept.

It's all in `~/.local/share/orchestrator-history/`, which only your user account can read: a git repository, and a `README.txt` that says how to list and put back files with git alone, for when the plugin is gone. The folder isn't in `~/.orchestrator/`, so that it survives when that one is deleted. A year of notes and mail takes some tens of MB (an estimate).

## When it speaks

| | |
|---|---|
| It has begun | once in each session of the first day |
| Changes aren't being saved, some files can't be saved, or the history can't be packed | once a day in each session, until it's fixed |
| One save lost five files or more, or one of `mail/rules.md`, `mail/config.json`, `mail/log.jsonl` and `memory-extended/MEMORY.md`, or the mail log became shorter | once in each session, for a week or until they're back |
| The history itself is gone, and a new one began | once in each session, for a week |

One deleted note isn't told, and neither are several that went one after another. `versions list` shows them.

## What you deleted on purpose

**It stays in the history.** To drop it for good, such as the notes on someone who asked for that, delete the whole history:

```
rm -rf ~/.local/share/orchestrator-history
```

That costs the earlier versions of the other files, and not the files. The next message begins a new history with what is there, and says that the old one is gone. A copy that you made elsewhere has to be deleted there.

## A copy off this machine

Nothing here sends the history anywhere. It's on the same disk as the files, so it doesn't help when that breaks or the machine is lost. Two ways to have a copy:

- **Time Machine or another backup of the whole machine,** on an encrypted disk. It takes the history along, and what this plugin leaves out.
- **A private repository,** by hand:

  ```
  git --git-dir ~/.local/share/orchestrator-history/history.git remote add copy <url>
  git --git-dir ~/.local/share/orchestrator-history/history.git push copy main
  ```

  The senders, the subjects and Claude's reasons in the mail log and your notes on others are then with a third party, also after you deleted them here. Nothing tells you when the last push was.

## Limits

- **It saves when Claude Code is used.** What you edit by hand, or what the mail job logs at night, is saved with the next message. When it's lost before that, it stays lost. So does what is written and lost within one step of Claude's work.
- **When the plugin isn't loaded, nothing is saved and nothing says so.** That is the case when it was uninstalled or turned off, when it was installed for another project, or while the clone that you installed it from is on a branch without it. The next session that has it saves what is there. If you work on this repo, keep the clone on `main` and use worktrees for branches.
- `~/.claude` isn't kept, and so neither is the memory that Claude Code has for each project.
- Text of a mail that you save under another name outside of `mail/` is kept like any other file.
- That Claude waits for your yes before it puts something back is an instruction to it. No code enforces it.
- Outside auto mode, Claude Code asks before `versions` runs. `Bash(versions list *)`, `Bash(versions diff *)`, `Bash(versions show *)` and `Bash(versions status)` change none of your files, and you can allow them under `/permissions`.
- When you use Claude Code's sandbox, a `versions` that Claude runs may not be able to write to both folders (a guess, from what its documentation says on other sandboxes). The hooks run outside of it.
- An editor can be caught in the middle of writing a file. That version is then half a file, and the next one is whole.

## Turn off or uninstall

```
claude plugin uninstall history@orchestrator
```

The history stays where it is. When you install the plugin again, it goes on with it.

## Tests

`tests/run` tests the command and the hooks in a temporary home directory, and on a Mac in a sandbox that keeps them away from your real files. What Claude does with them is tested in [evals](../evals/). `/verify` tries a change for real, following [its skill](.claude/skills/verify/SKILL.md) for this plugin.
