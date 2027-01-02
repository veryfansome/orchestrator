# Review instructions

## Private data

This repo is public, and its plugins work with private data: notes on people and orgs, todos, memories, transcripts, calendars. The sessions that change the code often have such data in front of them.

Report it as Important when the change, a commit message or the PR text has what looks like the data of a real person, wherever it is: code, comments, docs, tests, fixtures or eval cases. That includes:

- a name, an email address, a phone number, a street address or an account name
- a memory, a note, a todo, a rule or a message that someone wrote or received, even reworded
- an event, its title or its place, or how someone's calendars are wired
- a private calendar link, or a part of one, such as what follows `/private-` in Google's
- a command's output or part of a transcript that shows any of these, or the path of someone's home folder

These are fine:

- invented people and orgs, and addresses in `example.com`, `example.org`, `example.net`, `.example` and `.test`
- `veryfansome` as the owner of this repo, in links, the license and commits
- the co-author and session lines at the end of commit messages and PR texts

When you can't tell whether someone is invented, report it as a question. Say where the data is and what kind it is, without repeating it, since review comments are public too. If it has been pushed, add that a new commit doesn't take it out of the history, and that a calendar link also has to be reset at the provider.
