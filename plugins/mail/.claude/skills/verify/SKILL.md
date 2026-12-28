---
name: verify
description: How to see a change to the mail plugin work without the user's mailbox, keychain or rules. Use to verify a change in plugins/mail.
---

# Verify a change to mail

A change shows in what `inbox` and `mail-init` print, in how Claude judges an email, or in what Claude does when the user wants a rule changed. Check the parts that the diff touches. Paths are from the repo root.

## Commands

They sign in to real mailboxes, read the login keychain and write to `~/.orchestrator/mail/`. Give them another home, a server on localhost, and stand-ins for `security` and `claude`:

```
python3 plugins/mail/tests/fake_imap.py
```

Run it in the background. It serves a few invented messages and prints the lines to set and to run. Set `HOME`, `SSL_CERT_FILE` and `PATH` in each call. Call the commands by their path, as printed, because a bare `inbox` runs the installed plugin.

- To see other mail, change the messages in `serve()` for the moment, or write rules in the `rules.md` of that home.
- The stand-in for `claude` answers as `claude.json` in that home says. Claude isn't logged in under another `HOME`, so the real one can't be tried there.
- Stop the server when you're done. Its folder is a temporary one of the system and can stay. Don't delete it by way of `$HOME`: where that isn't set as printed, it's the user's own home.

## How Claude judges

```
plugins/evals/judge/run                       # about 20 invented emails, a few cents of the user's plan
```

Run it when `lib/judge.md`, `lib/judge.py`, the way a message is read or the model changes. Read the reasons as well as the score.

## What Claude does when a rule should change

```
plugins/evals/run --tag mail --keep-temp      # three runs, about $0.23 each
```

Run it when the skill or what `inbox try` prints changes. Read what Claude did, as `plugins/evals/README.md` describes, and then delete the folders that `--keep-temp` left. When the runner says that the folder isn't trusted, stop and tell the user. Trusting it is their decision.

## Before committing

Check the diff, the commit message and the PR text against [REVIEW.md](../../../../../REVIEW.md), which says what counts as private data. Working on this plugin can put the user's own mail, rules and addresses on screen, and a pushed branch is public before anyone reviews it.
