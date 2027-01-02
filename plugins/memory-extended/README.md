# memory-extended

Claude Code's auto memory suits what Claude learns about one project. It suits other things less: a lesson that holds everywhere, what exactly was said yesterday, who owns billing, what you have to do next week. This plugin gives each of those its own place, and its own way of coming up and going away:

| | Comes up | Goes away |
|---|---|---|
| [**Shared memory**](#shared-memories): a way of working that holds in almost any project | in every project, when its index line fits | when it's removed |
| [**Session pointer**](#session-pointers): a bookmark into a recent conversation | in new sessions of the same project | after 30 days |
| [**Person or org**](#people-and-orgs): who they are, what they own | when they're mentioned | when it's removed |
| [**Todo**](#todos): what you have to do | in the projects you choose, by date, by mention or at session start | when it's done |

Auto memory keeps working as before. Everything is kept in plain files on your machine, and most of it stays out of the conversation until it's needed.

You don't have to run the commands below yourself. Claude does, when something is worth keeping or you ask for it. `/memory-extended:browse` shows you what it has saved.

## Install

It needs `python3`.

```
claude plugin install memory-extended@orchestrator
```

Restart Claude Code or run `/reload-plugins`, then ask Claude to run `memory-extended-init`. Plugin commands are on Claude's PATH, not your terminal's. From a clone, `plugins/memory-extended/bin/memory-extended-init` also works.

Setup does three things, and is safe to re-run:

- Creates the store, with starter memories.
- Imports the index of shared memories in `~/.claude/CLAUDE.md`, which is how it loads in every session, subagents included.
- Adds rules to `~/.claude/settings.json` that let Claude read and edit the store, and run `session-pointers`, `people`, `orgs`, `todos` and `scopes`, without asking.

## The store

```
~/.orchestrator/memory-extended/
├── MEMORY.md          index of the shared memories, one line each
├── <memory>.md
├── session-pointers/  one file per session
├── people/            one file per person
├── orgs/              one file per org
├── todos/             one file per todo
├── .index.sqlite3     built from people/, orgs/ and todos/
├── usage.json         how often people and orgs came up, and whether it helped
└── browse.html        the last page made by /memory-extended:browse
```

The list of what each project [covers](#scopes) lies beside it:

```
~/.orchestrator/
└── scopes.json   which scopes each project covers
```

You can edit or delete any of it by hand. Changes to people, orgs and todos count from the next session or the next command, and Claude's own edits count at once. `.index.sqlite3` and `browse.html` are made again when needed. The index also has the day on which each todo was last shown. `usage.json` is made again too, but only from the transcripts that Claude Code still has.

A new session loads the index of the shared memories, the project's recent session pointers, and its open todos that [come up that day](#when-it-comes-up). The rest is read when it comes up.

The files stay on this machine. What Claude reads from them becomes part of the conversation.

With [history](../history/), earlier versions of the notes, todos, memories, `usage.json` and `scopes.json` are kept, also of what you delete, and can be put back.

## Shared memories

Shared memories are lessons about how to approach problems and tasks. Their index takes up room in every session, so the bar is high, and what Claude learns about one project still belongs in that project's memory. Claude judges this when it saves a memory, and tells you what it saved.

They have the same format as auto memory: one file each, and a line in `MEMORY.md` that says when it applies. Claude opens a memory when its line fits.

The starter memories say what to save and how to write it. Three of them are what makes Claude use the rest of this plugin: `prefer-session-pointer.md`, `notes-on-people.md` and `todos.md`.

## Session pointers

A session pointer is a bookmark into a transcript. After compaction, or in a new session, Claude can go back to exactly what was said, without a summary of it or a search through whole transcripts. New sessions in the project list the recent pointers, and Claude reads the conversation behind one that looks relevant.

```
session-pointers add "Auth: why the old client can't refresh tokens, and the switch to the new one"
session-pointers list
session-pointers read <id>    # the conversation that it covers
```

The line is a label of up to 140 characters. It isn't a hand-off: a status or a next step is soon out of date, and the transcript has it.

A pointer covers the conversation since the session's previous one, unless you say where it begins, where it ends, or both. One with `--from` doesn't cut short what others cover. So it can also mark a single exchange, or work from earlier in the session. Claude sets pointers on its own, and you can ask for them, as in "5% until compaction, set pointers now":

```
session-pointers turns        # when each turn of this session began, and where its pointers are
session-pointers add --from "2026-03-14 14:20" --to "2026-03-14 15:09" "Auth: what we tried before the new client"
```

This works for the session you are in. After `/clear` you are in another one.

Claude is also reminded to set pointers as the conversation grows: when 60,000 tokens came after the last pointer or reminder, with your next message, and at 80,000 in the middle of its work. It sets one only if something is worth finding again. The reminders stop when you delete `prefer-session-pointer.md` from the store and its line from `MEMORY.md`.

The list has the 30 newest pointers from the last 30 days, and leaves out those whose transcript Claude Code has deleted. To drop one sooner, delete its line in `session-pointers/`. `read` adds a line there too, so that the [browse page](#browse) can say how often a pointer was followed, and so does a reminder. A project is a git repo with its worktrees, or a directory outside one.

`read`, `turns`, `--from`, `--to` and the reminders depend on Claude Code's transcript format, which can change in any release. When the commands find no conversation they say so and name the transcript file, and the reminders stay away. `add` without a time works either way.

## People and orgs

Notes on the people you deal with, and on orgs: a team, a company, a school or any other group of people. When one of them is mentioned in your message, a tool result or Claude's own reply, Claude is told which file matches, and decides whether to read it:

```
Text here matched notes on people and orgs, in /Users/x/.orchestrator/memory-extended/:
- "Priya" matched name: people/priya-natarajan.md, people/priya-shah.md
- "Storage team" matched name: orgs/storage-team.md
```

The same words are reported once per session, and again after a compaction.

### Saving

Claude saves a person or an org when there is something a later session will need:

```
people add "Priya Natarajan" --email "priya@example.com (work)" --handle "pnat (GitHub)" --note "Owns billing"
people update priya-natarajan --email "priya@example.com (former)" --email priya@new.example
orgs add "Storage team" --name "Team 7" --org Platform --note "Runs the backup job"
```

The file has a line per value, and then the notes. Parentheses at the end of a value hold a label, and a second label for the same value joins the first:

```
# Priya Natarajan

- Email: priya@example.com (work, former)
- Email: priya@new.example
- Handle: pnat (GitHub)

## Notes
- Owns billing
```

`--name` adds another name, such as a short one. When someone's name changes, edit the heading and keep the old name as `- Name: Priya Natarajan (former)`.

`--org` says which org a person or a smaller org belongs to, with their role as the label: `--org "Storage team (lead)"`. It is saved only there, and that org doesn't need a file of its own. For someone who left, `--org "Storage team (former)"` adds that to the label.

### What matches

| | In your messages and Claude's replies | In tool results |
|---|---|---|
| A person | any part of the name | any part, capitalised |
| A person, by a name that is also an ordinary word, such as Will or Grace | that name capitalised, or the full name | the full name, capitalised |
| An org | the full name, or another saved with `--name` | the same, with its capitals |
| An email, phone number, handle or address | always | always |

A few words, such as Can or Do, never count as a name on their own. "Northgate" alone doesn't match Northgate Music School, so give an org its short name too. Names are found between spaces and punctuation, so not inside a Chinese or Japanese sentence.

Labels, notes and `--org` don't match, so a mention of a company doesn't bring up everyone in it.

### Finding

```
people find billing
```

`people find`, `orgs find` and `todos find` are the same search, through the files of all three, notes included. With an org's name it lists who and what belongs to it. Todos that can't come up in this project are only counted; `todos find --all` lists them too.

It needs SQLite's text search (FTS5), which macOS's own Python has. Without it, `find` finds whole names and contact details and says so.

### When a note changes

A [mail rule](../mail/#rules) or a shared memory can repeat something from a note, such as where a choir rehearses. When it names the note's file in a line that begins with `- Note:`, Claude looks at it again once the note changes:

```
## Lakeside Singers
- Text: Studio 4
- Do: flag
- Note: The studio is in people/dana-whitlock.md
```

Claude then gets the lines of the note that went and came, together with the rule or memory. If it no longer fits, Claude suggests the edit and makes it after your yes. If the change doesn't matter to it, Claude shouldn't mention it. Both are instructions to Claude, and no code enforces them.

A mail rule can also [go by the addresses in a note](../mail/#a-group-from-your-notes), and names it in a line `- From:` or `- To:` then. Such a line counts like `- Note:`. The rule follows a change by itself, and Claude tells you when the note is gone, since no mail is sorted until that is fixed.

- **It's told in the session that made the change.** A change by hand, or one whose session has ended, is noticed when the next session starts, and the next message you send in any session then brings it up. A subagent isn't told, since it can't ask you.
- **The text of the rule and the changed lines of the note get into that conversation,** whatever project it's in.
- **It works in mail rules and shared memories,** so in `~/.orchestrator/mail/rules.md`, where the line goes above the policy, and in the `.md` files directly in the store. A file that is named in a sentence is no link, since a memory that says "look there first" doesn't rest on what the note says.
- **For the rules and memories you have,** ask Claude once to go through them and add such a line where one repeats a note.

A change by hand goes unnoticed when the index is built again before the next session, for example by an [update](#update). And a session that a script runs, with `claude -p`, can be the one that is told, and then no other is.

## Todos

What you have to do, kept until it's done. Ask Claude to remind you of something, or say that you have to do it later:

```
todos add "Try the new page in Safari"
todos add "Ask about the holiday schedule" --about priya-natarajan --scope personal
todos add "Renew the car registration" --due 2027-03-01 --scope personal
todos add "File the tax return" --due 2027-04-15 --remind "3 weeks" --scope personal
todos done renew-the-car-registration
```

### Where a todo comes up

A todo without `--scope` belongs to the project it was added in, and comes up only there. With one, it comes up in each project that covers that [scope](#scopes), and `todos add` says which those are.

### When it comes up

- **With `--due`**, by its date, at the start of a session. You see these yourself, before you type anything.
- **With `--about`**, when that person or org is mentioned.
- **With neither**, at the start of each session, for Claude to mention when it fits.

How often one with a date comes up follows from what is at stake. `--due` is the day it's due, and `--remind` says how early it begins:

| | Before it begins | Then | From the date on |
|---|---|---|---|
| **Little is at stake:** without `--remind` | silent | | on one day a week until it's done |
| **Much is at stake, or it takes time:** with `--remind` | silent | step by step more often | the last step goes on until it's done |

A length such as `3 weeks` stands for steps: weekly from then on, every 3 days in the last third, and every session in the last ninth. The command writes the steps into the file:

```
# File the tax return

- Scope: personal
- Due: 2027-04-15
- Remind: weekly from 3 weeks before, every 3 days from 7 days before, every session from 2 days before
```

To tune it, edit that line, or tell Claude, which runs `todos update file-the-tax-return --remind "weekly from 6 weeks before, every session from 1 week before"`. A step is `weekly`, `every <n> days` or `every session`, and begins `from <n> days before` or `from <n> weeks before`, or on the date when that isn't there. Of the steps that have begun, the last one counts. A line that can't be read has the todo come up weekly from now on, and the list says so.

- **It counts days and not sessions.** On a day on which a todo comes up, each session shows it. A session counts even when nobody looks at it, such as one that a script runs with `claude -p`.
- **With a person and a date,** a mention brings it up only once it has begun to come up by its date. For the next mention, leave the date out.
- **`todos add` and `todos update` say when it will come up,** so a wrong guess can be corrected at once.

Nothing runs between sessions, so this isn't an alarm.

`todos list` shows the open todos that can come up in this project, with their dates and steps, and `todos list --all` shows every one. Done todos keep their file, and `todos update <file> --due <date>` opens one again.

## Scopes

A scope says in which projects a todo comes up. It's a word of your choice, such as `personal`, or a project's folder. **A project covers its own folder, and the words that you give it:**

```
scopes                        # what this project covers, and which other scopes are in use
scopes cover personal club    # have the todos with these scopes come up here
scopes uncover club           # stop that
```

```
$ scopes
/Users/x/house covers: its own, personal
Other projects also cover: club
In use, and no project covers them: garden (2 todos)
```

Until a project covers a word, the todos with that scope don't come up there. So private ones don't come up at work.

- **When you move a project's folder,** run `scopes cover <old folder>` in the new one. It takes its todos along, and what it covered.
- **The list is `~/.orchestrator/scopes.json`,** with the folder of each project and its scopes. You can edit it by hand. When it can't be read, a project's own todos still come up, and the session says so.
- **With Claude Code's sandbox on,** `scopes cover` and `scopes uncover` need write access to `~/.orchestrator/`, or have to run outside of it.

## Browse

`/memory-extended:browse` opens a page in your browser with the shared memories, people and orgs, and the current project's memories, todos and session pointers. You can search and filter it, read each record, and copy its file's path to edit it. An org also shows who and what belongs to it, and people and orgs show the open todos about them. A session pointer shows in how many sessions Claude followed it with `session-pointers read`, and when that was last. It counts from version 0.11.0 on. Memories of other projects are left out, and so are todos that can't come up in this one.

Under **Problems** it lists memories that `MEMORY.md` doesn't list, which Claude may not find, lines in `MEMORY.md` whose file is gone, lines `- Note:`, `- From:` and `- To:` in mail rules and shared memories with a [note](#when-a-note-changes) that isn't there, and memories and notes that mention a date that has passed since they were last changed.

The page is a snapshot, so run it again after a change. Only you can read the file, and it loads nothing from elsewhere.

### Usage

Under **Usage** you can see whether hints help: how many there were and how many were used, words that keep matching but never help, and people and orgs that Claude looked up by name though no hint had come up in that session. It also shows how many todos Claude saved, and how many of those are done, deleted or still open. Each person and org shows its own hints.

A hint counts as used when Claude opens or changes the file later in the session. One that isn't used can still have been right.

All of this is counted from Claude Code's transcripts, of every project, when you open the page. Of the sessions, only times, file names and the words that matched are kept, in `usage.json`. Claude Code deletes transcripts after 30 days unless you set it otherwise, so open the page at least once a month to have them all counted. The format of the transcripts can change in any release. When five sessions had hints that can't be found in their transcripts, the page says so instead of showing counts.

## Update

After an update, run `/reload-plugins` in every open session. Until then an old and a new version can each rebuild the other's index, and hints come twice or get lost. When the index is built again, todos that were shown this week can show once more.

Setup leaves the starter memories of a store you already have alone, and adds none to it. After an update, ask Claude to compare them with `templates/`. When there is a new one, copy it from there with its line in `templates/MEMORY.md`, and run `memory-extended-init` again so that new commands run without asking.

## Turn off or uninstall

To turn off people, orgs and todos but keep what you saved, move their folders out of the store and delete the "Notes on people and orgs" and "Todos" lines from `MEMORY.md`. Without those folders their hooks do nothing. When a mail rule [names a note](../mail/#a-group-from-your-notes) in `From` or `To`, put the addresses there first, or no mail is sorted.

To uninstall, ask Claude to run `memory-extended-init --uninstall`, then:

```
claude plugin uninstall memory-extended@orchestrator
```

The store stays where it is, and so do `scopes.json` and earlier versions that [history](../history/) kept.

## Tests

`tests/run` tests the commands and hooks, and `PYTHON=/usr/bin/python3 tests/run` does so with the Python that comes with macOS. `scopes` is tested in [shared](../shared/), where its code is. What Claude does with them is tested in [evals](../evals/). `/verify` tries a change for real, following [its skill](.claude/skills/verify/SKILL.md) for this plugin.
