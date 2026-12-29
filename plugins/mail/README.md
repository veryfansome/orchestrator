# mail

One set of rules for the email of all your accounts. A rule can be a plain match, such as a sender or a word in the subject, or a policy in your own words that Claude judges, or both. You write them by hand or tell Claude what you want, and try them on recent mail to see which messages they would filter, flag or keep.

Then a job in the background applies them to new mail. Unwanted mail goes to a folder called `Filtered`, what matters gets the flag of your mail app, and a rule can put what it keeps into a folder of its own. You can see what was done with each message and why, and undo it.

**Nothing in a mailbox changes until you start the job for an account.** Before that, the rules are only tried, and what is read for it stays unread.

It works over IMAP with iCloud, Gmail and other providers that accept a password there. It needs a Mac, for the keychain and the job, with the `python3` and `git` of Apple's command line tools. The job runs a copy of the plugin as it is on `main` in the clone that you installed it from, so it needs that clone. Once there is a job, `inbox` uses that copy too.

## Where to install it

The rules, the accounts and the passwords belong to you and not to a project, so you can install the plugin everywhere or in one project, and change that later without losing anything.

```
claude plugin install mail@orchestrator                  # everywhere
claude plugin install mail@orchestrator --scope local    # in this project
```

| | Everywhere (`--scope user`, the default) | In one project (`--scope local`) |
|---|---|---|
| Filtering in the background | The same | The same |
| Changing and trying rules, asking why, undo | In any project | In that project, its subfolders and its worktrees. Elsewhere Claude doesn't know of the rules |
| Warnings that it stopped | In any session | In sessions of that project, so it suits a project that is open most days |
| Context | The skill's description is loaded in each session, and a small hook runs on each message | In that project alone |
| Transcripts with senders and subjects | Spread over the projects where mail came up | Together in one project |

`--scope project` writes the choice to a file that is usually committed, which would install it for everyone who works on that repo. To move it, uninstall it with the scope it has and install it with the other.

## Set up

Restart Claude Code or run `/reload-plugins`, then ask Claude to run `mail-init` with your addresses. Plugin commands are on Claude's PATH, not your terminal's. From a clone, `plugins/mail/bin/mail-init` also works.

```
mail-init you@icloud.com you@gmail.com
mail-init you@club.example --host imap.club.example
```

This creates `~/.orchestrator/mail/` with two rules to start from, one about advertising and one for everything else. **With these, the first trial has Claude read each message of the last 7 days in the inbox and the Trash.** If you don't want that, take out the second one first; [What Claude gets](#what-claude-gets) says more.

It then tells you, for each account:

1. Where to create an app-specific password. For iCloud that's [account.apple.com](https://account.apple.com), under Sign-In and Security, and for Gmail [myaccount.google.com/apppasswords](https://myaccount.google.com/apppasswords). Both need two-factor authentication.
2. The `security` command that puts the password in your login keychain. Run it in your own terminal, so that the password doesn't get into a conversation.

To correct a server, run `mail-init` again with the address and `--host`.

`inbox check` then says whether each account can be reached and what its server offers, whether Claude answers if a rule has a policy, and whether the rules can be read.

When [trials](#try-them) show what you want, start the job, one account at a time if you like:

```
mail-init --start you@icloud.com
```

This checks the account and the rules, and has macOS run the job every ten minutes while you're logged in. It handles mail that comes from then on. What is in the inbox already stays there. macOS may tell you that something can run in the background now.

After an update of the clone, run `mail-init --start` again, which gives the job the new version. A Claude Code session says when that is due. `mail-init --stop` stops the job, and `mail-init --start` goes on with what came meanwhile. To take out one account of several, remove its `started` from `config.json`.

## Rules

The rules are in `~/.orchestrator/mail/rules.md`, a section for each. Edit the file yourself, or tell Claude what you want ("I never want to see mail from them again").

```
## Parcels
- From: @parcels.example
- Subject: out for delivery
- Subject: arriving today
- Do: filter
- After: 1 day

## Lakeshore Gym
- Text: Lakeshore
- Do: filter
- Note: I took one trial class there.

Anything the gym sends, whoever signs it, trainers included.
A personal message that only mentions the gym doesn't count.

## Tickets
- Subject: your tickets
- Do: keep
- Folder: Tickets

## Choir
- From: Dana Whitlock
- Do: filter, flag, keep

- **filter**: ticket sales, reviews, photos
- **flag**: a rehearsal that moves, music to learn by a date

## Marketing
- Text: unsubscribe
- Do: filter, keep

- **filter**: advertising from shops and services, whoever they are
- **keep**: a bill, an order, a booking, a newsletter I read, news from a school or a club

## Everything else
- Do: flag

A person writing to me who expects an answer, or anything I'd be sorry to see a week late.
```

| Line | Meaning |
|---|---|
| `From`, `To` | `ann@example.com` is that address, and `@example.com` that domain with its subdomains. Anything else is a phrase in the name next to the address. `To` covers Cc |
| `List` | The mailing list's id (its List-Id header), or the end of it |
| `Subject`, `Text` | Contains this phrase. `Text` looks at the subject and the text |
| `Do` | `filter`, `flag` or `keep`: moved to `Filtered`, marked with your mail app's flag, or left alone. With a policy, several: the ones it may choose from |
| `Folder` | The folder for what the rule keeps, instead of the inbox. It's created when it's missing. Its name can have the letters a to z, digits, spaces, `-` and `_` |
| `After` | `12 hours` or `1 day`: how long a message stays before it's moved, for one that you need for a while, such as news of a parcel |
| `Note` | For whoever reads the file |
| Text below the lines | The policy. Without one, the rule is a plain match |

- **The first rule that fits decides.** An exception is a rule above, or a sentence in the policy. When Claude finds that a policy isn't about a message, the next rule gets its turn.
- **Lines of the same kind are alternatives, and different kinds have to fit together.**
- **Phrases match whole words,** whatever their case and spacing: `sale` fits "Big SALE!" and not "wholesale". Quotes around a phrase don't count.
- **The last rule can do without match lines.** It then gets each message that no other rule decided. It needs a policy, and can flag or keep but not move anything. Without such a rule, that mail is left alone and Claude doesn't see it.
- **An error stops the whole file,** and `inbox try` names its line. New mail then stays in the inbox until the file is fixed. Skipping one broken rule could drop the exception that protects something.
- **The job reads the file each time,** so a change counts within ten minutes. For more than a small edit, change a copy and try it first.

## Try them

```
inbox try                                       # the last 7 days
inbox try --days 14
inbox try ~/.orchestrator/mail/draft.md         # what a changed copy would do differently
inbox try --download                            # get the mail again
inbox try --fresh                               # ask Claude again about messages it has judged
```

The first trial downloads the inbox and the Trash of each account, because the Trash has what you threw away yourself, and the folders that the job moved mail to. That can take a few minutes. Later trials run on that copy, without asking the servers, so a difference between two trials comes from the rules and not from new mail. Each says when the mail was downloaded. It's downloaded again with `--download`, and when you ask for more days or have added an account.

A trial lists the messages by what would happen to them. The costly mistakes come first: what would be filtered, or go to a folder, and is still in your inbox. Then come those that Claude was unsure about and those that couldn't be judged, which stay where they are. The last line says whether the job applies the rules, and to which accounts.

With a changed copy it shows the lines that differ and the messages that would end up differently.

A trial changes nothing, neither in a mailbox nor for the job. When you change a rule, mail that was handled before stays where it is.

Claude's answers are saved, so trying again asks only what it hasn't answered yet: about new messages, and where a rule's name, `Do`, `Folder` or policy changed or a message reaches it for the first time. A note that you add on someone counts for mail that hasn't been judged yet, unless you use `--fresh`.

When you tell Claude to change a rule, it writes a draft, tries it, and shows you both before it changes `rules.md`.

## What the job does

- **Each new message is decided on once.** One that waits because of `After` is decided on again when its time has come, by the rules as they are then.
- **What you flagged or answered stays** in the inbox, whatever a rule would move.
- **Moving is copying, looking for the copy, and then removing the original.** So when something is cut off, the message is in both folders at worst, and the next run finishes it. It keeps its date and stays unread.
- **Nothing empties `Filtered`** but you.
- **What can't be read, judged or moved stays in the inbox.** After three tries the job leaves it alone. When Claude can't be reached or there is more than a minute of judging to do, the rest waits for the next run.

To put a message back, drag it to the inbox in your mail app. The job leaves it there. For more than a few, and to see what was done:

```
inbox status                                     # 30 days: by rule, what is unsure, what waits, what you put back
inbox log                                        # each message with its number, what was done and why
inbox log 214                                    # all that happened to one
inbox undo 214
inbox undo --since 2027-01-09 --rule Parcels     # says how many that is; with --yes it does it
```

`undo` puts messages back, takes away a flag that the job set, and keeps one that waits. What was undone stays as it is, also when the rule doesn't change.

## When it stops

If an account hasn't been checked for six hours, if messages have waited that long for Claude, if three were given up in a day, or if the job runs an older version than your clone has on `main`, Claude Code says so in the next session that you start or type in, once a day in each. Ask Claude to fix it, or run `inbox status` and `inbox check`.

After a refused password, the job tries again once an hour. With a new password in the keychain, `mail-init --start` has it go on at once.

A session that nobody types in shows nothing. To hear of it there, leave a loop running, such as `/loop 12h run inbox status and tell me if something is wrong`.

## What Claude gets

If no rule has a policy, nothing goes to Claude. Otherwise, for each message that reaches a rule with one, `inbox try` and the job start `claude -p`, without tools, with that rule, the message, and your notes on people and orgs if you use [memory-extended](../memory-extended/). Of the message it gets the sender, the recipients, the date, the subject, the names of attachments and the first 15,000 characters of the text, but not images or attachments. Claude can only pick one of the rule's own answers, or say that the rule doesn't fit or that it's unsure.

This counts towards your plan's usage, at less than a cent per message at list price when the notes are short. The model is a line in `config.json`.

To send less, put plain rules above the policies, and leave out the last rule without match lines.

## What is stored

```
~/.orchestrator/mail/
├── rules.md        your rules
├── draft.md        a changed copy that Claude is trying
├── config.json     the accounts, when each was started, and the model that judges
├── mail.json       the mail that trials run on; can be deleted
├── answers.jsonl   what Claude answered and why, by a hash of the question; can be deleted
├── log.jsonl       what the job did with each message and why
├── state.json      when each account was last checked, and what is wrong
├── noticed.json    which session was told of what
├── job.err         what the last run printed when something was wrong
├── lock            so that a run and an undo don't meet
└── app/            the copy of the plugin that the job runs
~/Library/LaunchAgents/io.github.veryfansome.orchestrator.mail.plist
```

The passwords are in the login keychain, under `orchestrator-mail`. `mail.json` has the senders, recipients, subjects, texts and names of attachments of the days you last tried rules on, in plain text that only your user account can read. It stays until the next download replaces it or you delete it, and backups such as Time Machine include it. `log.jsonl` keeps the sender and the subject of each message, and not its text. Undo and `inbox status` go by it, so what you delete there can't be undone. Claude's reasons in both files can mention what a message was about, and what `inbox` prints in a conversation is in that session's transcript.

## Limits

- Whatever runs as you can read the passwords from the keychain and the mail in `mail.json`, Claude's sessions included. The skill tells Claude not to open that file, and no code enforces it. An app-specific password can be revoked and isn't the one of your account.
- That Claude waits for your yes before it changes `rules.md` or undoes many things at once is an instruction to it. No code enforces it.
- Outside auto mode, Claude Code asks before a draft is written or tried. To stop that for trials, add `Bash(inbox try *)` under `/permissions`. `inbox undo` and `inbox run` change mailboxes, so leave them out.
- The job runs while you're logged in. When the Mac was off or asleep for more than six hours, a session that opens before the first run says so once.
- For rules that move mail, the server has to be able to remove a single message (UIDPLUS). When it can't, or when a rule names a folder that the server marks as its Trash, Junk, Sent or Drafts, the job leaves that account alone, and `inbox check` says why.
- A copy that you make of a message in your mail app counts as that message. In the inbox, it's left alone like one that you put back.
- A message that you flag or answer in the very second in which it's moved can still go. And when a move was cut off, one that you drag back before the next run can be moved once more.
- Mail that you move to the inbox, for example out of Junk, is left alone when it came before the last check.
- `inbox status` doesn't know of a message that you put back and deleted before you ran it.
- The log knows an account by its name in `config.json`. With another name, mail since its start would be handled again.
- A policy is about one message. "Until a newer one arrives" can't be judged.
- Senders can be forged, so a flag means "look at this" and not "this is genuine".
- Phrases are found between spaces and punctuation, so not inside a Chinese or Japanese sentence.
- Junk isn't read. Where no folder is marked as the Trash, `inbox check` says so and trials go without it.

## Uninstall

To put back what was moved, run `inbox undo --since` with the day you started, first. Then ask Claude to run `mail-init --uninstall`. It stops the job and removes the passwords from the keychain and everything above except for `rules.md` and `log.jsonl`. `Filtered` and the folders of your rules stay in your mailbox. Then uninstall the plugin, with the scope it has:

```
claude plugin uninstall mail@orchestrator --scope local
```

If the plugin is gone already, `~/.orchestrator/mail/app/bin/mail-init --uninstall` does the same. Revoke the app-specific passwords at your provider.

## Tests

`tests/run` tests the commands against a server on localhost, without a mailbox or a model. `tests/sequences` makes up sequences of events, such as a run that is killed and a message that you drag back while the next one finishes its work, and looks for one in which mail gets lost. It needs [uv](https://docs.astral.sh/uv/), which gets [Hypothesis](https://hypothesis.readthedocs.io/) for it. `tests/live <account>` moves one made-up message to a folder and back in a real mailbox, and removes it. How well Claude judges, and what it does when you ask for a change, is tested in [evals](../evals/). `/verify` tries a change for real, following [its skill](.claude/skills/verify/SKILL.md) for this plugin.
