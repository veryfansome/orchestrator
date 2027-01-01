---
name: create-pr
description: How to write the title and description of a pull request in this repo, and open it. Use when opening a pull request here, or when writing or changing the description of one.
---

# Open a pull request

Write the description for someone who sees this repo for the first time. From the description alone, they should understand what was wrong or missing, and what is different now.

## 1. Before you write

- **Run the checks for what changed:** the tests of each plugin that the diff touches, `claude plugin validate .`, and the plugin's `verify` skill if it has one. Tell the user what you ran, what it showed and what you didn't try. That belongs in the conversation, and not in the description.
- **Read the whole diff,** with `git diff origin/main...HEAD`. The description is about the diff. Leave out how you got there: earlier versions, what reviews found, what was tried and dropped.

If `build-feature` hands you a `pr_facts.md`, the same goes for what is in it. Use what a reader of the description needs, and tell the user the rest.

## 2. The title

Say what changes, in a few plain words, with the plugin in front: `mail: count senders on Gmail too`. If the change is about the whole repo, leave the plugin out. Someone who reads only the list of pull requests should get the idea.

## 3. The description

Use these parts, in this order. Only the opening is always there. Leave out each part that has nothing to say.

| Part | What it says | When |
|---|---|---|
| Opening, without a heading | What the thing is, in half a sentence. What was wrong or missing. What this changes about it | Always |
| What changes | What someone now sees or can do, the most important first. Show a command or its output if there is one | When the opening doesn't say it all |
| `## How it works` | The idea behind the code, and the reason for a choice that a reviewer may question | When the diff is hard to follow without it |
| `## After the update` | What someone who already uses it has to do, or will notice | When there is something |
| `## Limits` | What a reader would expect to work, and doesn't. Also what nobody has tried, if they should know that before they rely on it | When there is something |
| `## Tests` | What the new tests cover | When the change adds or changes tests |

**The size follows the change:**

- **Small,** such as a fix or a new wording: the opening, in up to about 100 words, and `After the update` or `Tests` if they apply.
- **Ordinary:** the opening and a short list of what changes, in up to about 300 words.
- **Large,** such as a new plugin: up to about 600 words. "What changes" can have a heading for each topic. Details belong in the plugin's README, so link to it.

### Tests

This part is about the tests that the change adds: unit tests, eval cases, or a new way to test. Say which behavior they protect, in the words of the rest of the description.

- **Write:** "New tests cover a reply in the Sent folder, a forwarded email that isn't a reply, and an account that hides All Mail."
- **Don't write:** "437 tests pass on Python 3.12 and 3.9. 21 bugs were put back one at a time, and the tests noticed each."

If a reader would expect tests and there are none, say why in one sentence. If the whole change is about tests, the rest of the description covers them, and this part isn't needed.

A measurement can be the reason for the change, such as "Claude got this right in 22 of 40 runs, and with the new sentence in all 40". Then it belongs in the opening or under "What changes".

### Words

- **Use everyday words.** Explain a term of the plugin where it first comes up, or say it in other words: "the background job that sorts new mail" and not "the job".
- **"You" is the person who uses the plugin.**
- **Say what an earlier pull request did** when you need it, and link to it. Don't start with it.
- **No private data.** [REVIEW.md](../../../REVIEW.md) says what counts. Make up the people, addresses and emails in examples.

### Read it again

Read it as someone who knows only the title and the repo's front page. Explain or cut whatever they would have to ask about. Then cut what they could do without.

## 4. Open it

1. Commit by explicit path on a branch, and push it.
2. Write the description to a file outside the repo, with the attribution lines of this session at the end. Then run `gh pr create --base main --title "<title>" --body-file <file>`.
3. Give the user the link. Merging is up to them.

When later commits change what the pull request does, rewrite the description with `gh pr edit`, so that it describes the whole change as it is now. Don't add a section on what was fixed since.

## An example

Title: `mail: count senders on Gmail too`

```markdown
The `mail` plugin sorts your email by rules that you write. To help you decide on a rule, `inbox senders` shows what became of each sender's mail: what you read, answered or threw away. Until now it refused Gmail accounts, because Gmail keeps archived mail only in "All Mail", which the command didn't read. A sender whose mail you archive would have looked unwanted.

Now Gmail accounts are counted too:

- **Archived mail shows as "archived".**
- **Your replies are found in the Sent folder.** Gmail doesn't seem to mark an email as answered when you reply on its website, so the mark alone isn't enough.
- **Mail that you wrote yourself isn't counted,** on any account.
- **If Gmail's settings hide "All Mail",** the account is left out, and the message names the setting.

## After the update

Run `mail-init --start`, which updates the copy of the plugin that the background job runs.

## Tests

New tests cover an account with "All Mail", one that hides it, and a Sent folder that can't be read. They also cover what counts as a reply: a forwarded email or an unfinished draft doesn't.
```
