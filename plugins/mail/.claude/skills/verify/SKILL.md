---
name: verify
description: How to see a change to the mail plugin work without the user's mailbox, keychain, rules or job. Use to verify a change in plugins/mail, or in plugins/shared/job, whose code it uses.
---

# Verify a change to mail

A change shows in what `inbox` and `mail-init` print, in where messages end up, in how Claude judges an email, or in what Claude does when the user wants a rule changed, or an email read, written, forwarded or sent. Check the parts that the diff touches. Paths are from the repo root.

Some files in `lib/` are links to `plugins/shared/job/`, so a change there is one to `mail`. `plugins/shared/tests/run` checks the links.

A test that calls the code in its own process sets `HOME` to a temporary folder. Replacing `store.path` isn't enough: what writes the files calls `path` in `lib/folder.py`, and would write to the user's own.

## Commands

They sign in to real mailboxes and move mail there, read the login keychain, write to `~/.orchestrator/mail/`, and load a job into launchd. Give them another home, a server on localhost, and stand-ins for `security`, `launchctl` and `claude`:

```
python3 plugins/mail/tests/fake_imap.py
```

Run it in the background. It serves a few invented messages and the mailbox in `tests/mailbox.py`, which has mail of three months, a folder for sent mail, four notes, a rule that reads files and one whose mail takes a second look, and prints the lines to set and to run. Set all of them in each call, and check that `command -v launchctl` prints the stand-in before you run `mail-init --start`, `--stop` or `--uninstall`. Call the commands by their path, as printed, because a bare `inbox` runs the installed plugin.

- `INBOX_FROM_CLONE=1` is among the lines because `inbox` otherwise hands over to the copy that a job runs, once there is one.
- To see other mail, change the messages in `serve()` for the moment, or write rules in the `rules.md` of that home.
- `inbox run` is what the job does. Afterwards look at `inbox status`, `inbox log` and `inbox try --download`, and undo something.
- `inbox apply` lists the mail that is there already, and `inbox apply --yes <list>` does it. Kill that in between and give it again, and take it back with `inbox undo --list <list> --yes`. Then `inbox find`, `move`, `flag` and `undo` for one message, and `inbox run` after each, which has to leave it alone.
- `inbox read <message>` prints one of these emails, and `inbox answer <message> <<< "Hi."` writes an answer that waits. Change it with `inbox change`, look at it with `inbox read` and `inbox status`, and hand it over with `inbox to-drafts`. Then `inbox find --drafts` has it. `claude.jsonl` in that home shows what Claude was asked before the email was read, and it's asked once. The pair `["Last seats", "suspicious"]` in `claude.json` has the email with that subject held back when it wasn't asked about before, so delete `answers.jsonl` of that home first. `inbox read <message> --anyway` prints it all the same.
- The Drafts folder there has a formatted draft, with a picture in it, a file and hidden words. `inbox find --drafts` names it, and `inbox from-drafts <draft>` takes it over. Give that again, which changes nothing. Change a word with a block, as the skill `write` shows it, and have it sent as in the next point: the mail server prints both versions of the text, and "(a file)" for what is in base64. Hand another one over with `inbox to-drafts` and take it back, and `inbox find --drafts` and `inbox status` say where it is after each. To see another layout, put one of `tests/layouts.py` into `serve()` for the moment.
- To see an email sent, take the answer from above, ask the hook about it, and run the command that the hook gives back. The last lines that the server printed do both. `fake_imap.py` has a mail server beside it, and prints what that takes. Then look at `inbox find --sent`, `inbox status` and `sent.jsonl`, and give `inbox send <email>` again, which sends nothing. In a subagent, and in a mode in which nobody is asked, the hook refuses: put `"agent_id": "a"` or `"permission_mode": "dontAsk"` beside `tool_input`.
- "Books for cold evenings" there has formatting, a picture, a file and a calendar entry. Make a file in that home, and give `inbox forward <message> --to dana@example.org --attach ~/<file>` with a few words on stdin. Change one of them with a block, try one of the original's, which is refused, and take the file out with `inbox change <email> --attach`. Then have it sent in the same way. In what the mail server prints, your words and the lines on the original stand behind `<body>`, and no line of the original's header is there.
- `inbox senders` shows what became of each sender's mail, and goes by the count that is there for a day. To have it count again after a change, move `at` in `senders.json` of that home back by a day, or delete the file.
- For attachments, look at the mail of the rule "Files" with `inbox try --days 41` and `inbox apply --days 41`. The files of Dana are opened because the user wrote to her, those of the canteen because its address is saved. Tobias's stays closed because his address is a former one, and so does a forged menu. The other Dana, who has one answer, shows what Claude is told of someone like that: `claude.jsonl` in that home has each question. For another case, add a line to `CAME` or `WROTE` in `tests/mailbox.py`. To see what a sender's note changes, write into the notes in `.orchestrator/memory-extended/` of that home and run `inbox apply` again.
- For a second look, see the mail of the rule "Letters" in `inbox try --days 2`, or in `inbox run` and then `inbox status`: a letter is filtered after 4 earlier emails, an answer in a conversation of the user is kept, and a letter from someone new stays unsure. `claude.jsonl` has the second questions, with `<earlier>`, and `answers.jsonl` what each went by. The stand-in answers them by the pairs in `ANSWERS` of `tests/mailbox.py`, such as `["thrown away by the person", "filter"]`, which are in front of the others in `claude.json`. For another past, add a line to `LETTERS_CAME` there.
- For addresses that may belong to someone in the notes, `inbox run` there finds two, those of Tobias and the rowing club, and then `inbox status` lists them and the hook tells of them. Dana's isn't among them, since her last email is older than the start of the account. For a yes, write `- Email: <address>` into the note of that home, and for a no, a sentence with the address below `## Notes`. `inbox status` leaves that one out at once, and `state.json` after the next `inbox run`. To see them again, take that out of the notes and delete `state.json`, `noticed.json` and `log.jsonl` of that home.
- For a rule that names a note, write `orgs/lakeside-singers.md` beside `people/`, with the heading `# Lakeside Singers`, put `- Org: Lakeside Singers` into the note of someone who writes, and `- From: orgs/lakeside-singers.md` into a rule. `inbox try` and `inbox check` say how many addresses that is. Put `(former)` behind the org, or take the org's note away, and see what `inbox run` does then.
- `mail-init --start` there takes the plugin from `main` and not your change, so try a changed job with `inbox run`.
- The hooks at the start of a session and on each message run `inbox notice --hook`, with the event on stdin. In that home it says that the job's copy is gone, once per session. `inbox notice` prints the same each time:

  ```
  echo '{"session_id": "a", "hook_event_name": "UserPromptSubmit"}' | plugins/mail/bin/inbox notice --hook
  ```

  To see what it says of suspicious mail, have the stand-in answer `suspicious` for one of the messages, and run `inbox run`. Then one session is told, once, and no other one. `inbox notice` prints it for as long as the job lists the email. After `inbox undo <id>` and another `inbox run` it's gone.

  A rule with today's date in a line `- Review: <date>, <what to do>` is told once in each session. To have a week pass, move its times in `noticed.json` of that home back by 7 days.
- The stand-in for `claude` answers as `claude.json` in that home says: `filter`, `flag` or `keep`, as far as the rule allows it, and `pass`, `unsure` or `suspicious` for each rule. Whether a file may be opened is a question of its own, which it answers with `open`. Add a pair such as `["Subject: Menu 5", "leave"]` to have a file stay closed, and use `inbox try --fresh` when it was asked about before. Claude isn't logged in under another `HOME`, so the real one can't be tried there.
- Stop the server when you're done. Its folder is a temporary one of the system and can stay. Don't delete it by way of `$HOME`: where that isn't set as printed, it's the user's own home.

## Whether mail can get lost

```
plugins/mail/tests/sequences                  # about a minute, with uv
```

Run it when something changes in how mail is moved, undone or logged, in what tells one message from another, or in how `inbox senders` tells the user's doing from a rule's. It makes up sequences of runs, lists that are applied, commands, undos, kills, refusals and what the user does meanwhile, and prints the shortest one it finds in which something is wrong. That includes a count that says "by hand" of mail that the user neither touched, named to a command nor undid.

- That can be the code, or what the script expects. Decide which by what the README promises. When it's the code, add the sequence to `tests/test_run.py`, `test_apply.py`, `test_single.py`, `test_undo.py` or `test_senders.py` as well, where it's tried each time.
- It finds only what is among its steps. For a new way to move or undo mail, add a step or a check.
- After a change to the script, put a bug back in a copy of the plugin, made with `cp -RL`, and see that it's found, such as `if original:` or `INBOX` for `entry.source` in `settle`, or `is_in` without `lower()` for the count. A script that finds nothing looks the same as code that has nothing wrong.

## The question before an email is sent

No test shows Claude Code's own prompt. Look at it when the hook, the view of an email or the command line of `inbox send` changes, and after an update of Claude Code that changes something on hooks or permission prompts:

1. Start `INBOX_FROM_CLONE=1 claude` in the clone that the plugin is installed from. Claude isn't logged in under another home, so this is the user's own, and needs their word.
2. Have a made-up email to `nobody@example.com` written and sent.
3. See that the prompt shows all of it, with Yes and No, and press No.
4. Have the email dropped, or it stays in the user's `outbox/` for a week.

With `claude -p`, the same is refused.

## A real server

`plugins/mail/tests/live <account>` puts one made-up message into the inbox of an account that is set up, moves it to a folder, to the Trash and back with the plugin's own code, and removes it again. It uses the user's real mailbox and keychain, so run it only when they allow it, for a change to how mail is moved or for a provider that is new.

With `--send`, it sends a made-up email from that account to itself and answers it, and forwards another one with a picture and files that it puts into the inbox. It says what arrived and what is in Sent, and puts all of them into the Trash. It takes no other recipient. Run it for a change to what goes out or to what is done afterwards, and for a provider that is new, with their word as well.

With `--drafts`, it puts a made-up draft with a picture and a file into the Drafts folder, takes it over, hands it back and takes it over again, says where it was each time and whether it stayed the same, and removes it from there and from the Trash. It sends nothing. Run it for a change to how a draft is taken over or handed over, with their word as well.

It doesn't show what a mail app makes of a draft in between. For that, the user changes one there and hands it back.

## How Claude judges

```
plugins/evals/judge/run                       # about 95 invented emails, about 75 cents of the user's plan
plugins/evals/judge/run --runs 5 menu shop-order 'choir-*'  # some of them, by the names of their files
plugins/evals/judge/run --runs 5 'look-*'     # those on whether a file may be opened
plugins/evals/judge/run --runs 5 'again-*'    # those that take a second look
plugins/evals/judge/run --runs 3 'read-*'     # those on whether a conversation may have the email
```

Run it when `lib/judge.md`, `lib/look.md`, `lib/again.md`, `lib/judge.py`, with `about_whole` and `BEFORE` in it, `lib/claude.py`, `told` and `fate` in `lib/past.py`, the way a message is read or the model changes. Try a change of wording on a few emails first. Read the reasons as well as the score.

## What Claude does when a rule should change or did something, and with an email

```
plugins/evals/run --tag mail --keep-temp      # eighteen cases, three runs each, about $12 in all
```

Run it when one of the two skills, what the hook tells Claude, or what `inbox try`, `status`, `log`, `senders`, `find`, `read`, `write`, `answer`, `forward`, `change`, `from-drafts` or `send` prints changes. Read what Claude did, as `plugins/evals/README.md` describes, and then delete the folders that `--keep-temp` left. When the runner says that the folder isn't trusted, stop and tell the user. Trusting it is their decision.

## A new file in the store

The plugin `history` keeps earlier versions of the files under `~/.orchestrator/`, but not of each one. When a change adds a file there, put it into the tree in the README, decide in `plugins/history/lib/files.py` whether it's kept, and run `plugins/history/tests/run`, which asks for that decision.

## Before committing

Check the diff, the commit message and the PR text against [REVIEW.md](../../../../../REVIEW.md), which says what counts as private data. Working on this plugin can put the user's own mail, rules and addresses on screen, and a pushed branch is public before anyone reviews it.
