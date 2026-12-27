---
name: notes-on-people
description: When you learn something about a person that later sessions will need, save it with the `people` command instead of saving a memory; when you need someone who owns or knows about something, run `people find <topic>`
metadata:
  type: feedback
---

People the collaborator works with can each have a small file of notes, shared by every project. When a text seems to mention someone who has one, a hook names the file, with the words that matched and the field they matched. Read the file if who they are could change what you do. The words can be a coincidence, such as "Will" at the start of a sentence; then ignore the match.

**Why:** who someone is, what they own and how they like to work changes what to write and whom to ask. A fact like that saved in one project's memory is missing from the others.

**How to apply:** save someone when there is something a later session will need, not whenever a name comes up. To find who owns or knows about something, search with one or two words. That looks through the notes too, which the hook doesn't.

```
people add "Priya Natarajan" --email "priya@example.com (work)" --handle "pnat (GitHub)" --note "Owns billing"
people update priya-natarajan --email "priya@example.com (former)" --email priya@new.example --note "Prefers a short message to a call"
people find billing
```

`--name` (another name), `--phone` and `--address` work the same way, and any option can be repeated. Parentheses at the end hold a label, which isn't matched, so give a short name with `--name Bob`. A second label for the same value joins the first, as in `(GitHub, Slack)`. An old value stays, labelled `(former)`, because old commits and threads still use it. When someone's name changes, add the old one with `--name "<old name> (former)"` and change the heading in the file. To correct or remove something, edit the file. Keep notes factual and useful for working with the person.
