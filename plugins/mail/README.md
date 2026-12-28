# mail

One set of rules for the email of all your accounts. A rule can be a plain match, such as a sender or a word in the subject, or a policy in your own words that Claude judges, or both. You write them by hand or tell Claude what you want, and try them on recent mail to see which messages they would filter, flag or keep.

**It shows what the rules would do, and doesn't do it.** Nothing in a mailbox changes, new mail stays unread, and nothing runs in the background.

It reads mail over IMAP and works with iCloud, Gmail and other providers that accept a password there. It needs a Mac, for the keychain, and `python3`.

## Where to install it

The rules, the accounts and the passwords belong to you and not to a project, so you can install the plugin everywhere or in one project, and change that later without losing anything.

```
claude plugin install mail@orchestrator                  # everywhere
claude plugin install mail@orchestrator --scope local    # in this project
```

| | Everywhere (`--scope user`, the default) | In one project (`--scope local`) |
|---|---|---|
| Changing and trying rules | In any project | In that project, its subfolders and its worktrees. Elsewhere Claude doesn't know of the rules |
| Context | The skill's description is loaded in each session | In that project alone |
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

`inbox check` then says whether each account can be reached and what its server offers, whether Claude answers, and whether the rules can be read.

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
| `Do` | `filter`, `flag` or `keep`: out of the inbox, marked as important, or left alone. With a policy, several: the ones it may choose from |
| `After` | `12 hours` or `1 day`: how long a message stays before it's filtered, for one that you need for a while, such as news of a parcel. It has no effect yet, since nothing is moved, and a trial shows it next to the message |
| `Note` | For whoever reads the file |
| Text below the lines | The policy. Without one, the rule is a plain match |

- **The first rule that fits decides.** An exception is a rule above, or a sentence in the policy. When Claude finds that a policy isn't about a message, the next rule gets its turn.
- **Lines of the same kind are alternatives, and different kinds have to fit together.**
- **Phrases match whole words,** whatever their case and spacing: `sale` fits "Big SALE!" and not "wholesale". Quotes around a phrase don't count.
- **The last rule can do without match lines.** It then gets each message that no other rule decided. It needs a policy, and can flag or keep but not filter. Without such a rule, that mail is left alone and Claude doesn't see it.
- **An error stops the whole file,** and `inbox try` names its line. Skipping one broken rule could drop the exception that protects something.

## Try them

```
inbox try                                       # the last 7 days
inbox try --days 14
inbox try ~/.orchestrator/mail/draft.md         # what a changed copy would do differently
inbox try --download                            # get the mail again
inbox try --fresh                               # ask Claude again about messages it has judged
```

The first trial downloads the inbox and the Trash of each account, because the Trash has what you threw away yourself. That can take a few minutes. Later trials run on that copy, without asking the servers, so a difference between two trials comes from the rules and not from new mail. Each says when the mail was downloaded. It's downloaded again with `--download`, and when you ask for more days or have added an account.

A trial lists the messages by what would happen to them. The costly mistakes come first: what would be filtered and is still in your inbox. Then come those that Claude was unsure about and those that couldn't be judged, which stay where they are.

With a changed copy it shows the lines that differ and the messages that would end up differently.

Claude's answers are saved, so trying again asks only what it hasn't answered yet: about new messages, and where a rule's name, `Do` or policy changed or a message reaches it for the first time. A note that you add on someone counts for mail that hasn't been judged yet, unless you use `--fresh`.

When you tell Claude to change a rule, it writes a draft, tries it, and shows you both before it changes `rules.md`.

## What Claude gets

For each message that reaches a rule with a policy, `inbox try` starts `claude -p`, without tools, with that rule, the message, and your notes on people and orgs if you use [memory-extended](../memory-extended/). Of the message it gets the sender, the recipients, the date, the subject, the names of attachments and the first 15,000 characters of the text, but not images or attachments. Claude can only pick one of the rule's own answers, or say that the rule doesn't fit or that it's unsure.

This counts towards your plan's usage, at less than a cent per message at list price when the notes are short. The model is a line in `config.json`.

To send less, put plain rules above the policies, and leave out the last rule without match lines.

## What is stored

```
~/.orchestrator/mail/
├── rules.md        your rules
├── draft.md        a changed copy that Claude is trying
├── config.json     the accounts, and the model that judges
├── mail.json       the mail that trials run on; can be deleted
└── answers.jsonl   what Claude answered and why, by a hash of the question; can be deleted
```

The passwords are in the login keychain, under `orchestrator-mail`. `mail.json` has the senders, recipients, subjects, texts and names of attachments of the days you last tried rules on, in plain text that only your user account can read. It stays until the next download replaces it or you delete it, and backups such as Time Machine include it. Claude's reasons in `answers.jsonl` can mention what a message was about, and what `inbox try` prints in a conversation is in that session's transcript.

## Limits

- Whatever runs as you can read the passwords from the keychain and the mail in `mail.json`, Claude's sessions included. The skill tells Claude not to open that file, and no code enforces it. An app-specific password can be revoked and isn't the one of your account.
- That Claude waits for your yes before it changes `rules.md` is an instruction to it. No code enforces it.
- Outside auto mode, Claude Code asks before a draft is written or tried. To stop that for trials, add `Bash(inbox *)` under `/permissions`.
- A policy is about one message. "Until a newer one arrives" can't be judged.
- Senders can be forged, so a flag means "look at this" and not "this is genuine".
- Phrases are found between spaces and punctuation, so not inside a Chinese or Japanese sentence.
- Junk and folders other than the inbox and the Trash aren't read. Where no folder is marked as the Trash, `inbox check` says so and the inbox is read alone.

## Uninstall

Ask Claude to run `mail-init --uninstall`. It removes the passwords from the keychain, and everything above except for `rules.md`. Then uninstall the plugin, with the scope it has:

```
claude plugin uninstall mail@orchestrator --scope local
```

Revoke the app-specific passwords at your provider. Your mailboxes are as they were.

## Tests

`tests/run` tests the commands against a server on localhost, without a mailbox or a model. How well Claude judges, and what it does when you ask for a change, is tested in [evals](../evals/). `/verify` tries a change for real, following [its skill](.claude/skills/verify/SKILL.md) for this plugin.
