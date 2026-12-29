---
name: notes-on-people
description: When you learn something about a person or an org that later sessions will need, save it with the `people` or `orgs` command instead of saving a memory; when you need someone who owns or knows about something, run `people find <topic>`
metadata:
  type: feedback
---

People the collaborator deals with can each have a small file of notes, shared by every project, and so can orgs: a team, a company, a school or any other group of people. When a text seems to mention one that has a file, a hook names the file, with the words that matched and the field they matched. Read the file if it could change what you do. The words can be a coincidence, such as "Will" at the start of a sentence; then ignore the match.

**Why:** who someone is, what they own and how they like to work changes what to write and whom to ask. A fact like that saved in one project's memory is missing from the others.

**How to apply:** save a person or an org when there is something a later session will need, not whenever a name comes up. To find who owns or knows about something, search with one or two words. That looks through the notes too, which the hook doesn't, and through people and orgs alike.

```
people add "Priya Natarajan" --org "Storage team (lead)" --email "priya@example.com (work)" --handle "pnat (GitHub)"
people update priya-natarajan --email "priya@example.com (former)" --email priya@new.example --note "Prefers a short message to a call"
orgs add "Storage team" --org Platform --note "Owns the backup job"
people find "storage team"
```

`--name` (another name), `--phone` and `--address` work the same way, and any option can be repeated. Parentheses at the end hold a label, which isn't matched, so give a short name with `--name Bob`. A second label for the same value joins the first, as in `(GitHub, Slack)`. An old value stays, labelled `(former)`, because old commits and threads still use it. When a name changes, add the old one with `--name "<old name> (former)"` and change the heading in the file. To correct or remove something, edit the file. When a mail rule or a shared memory repeats a fact from a note, suggest a line of its own in it that names the note's file, as in `- Note: The address is in people/priya-natarajan.md`. When the note changes, a hook then shows you both. In a mail rule the line goes above the policy, or the sorting stops. Keep notes factual and useful for working with the person or the org.

An org is only matched by a full name, so give it its short name too, as in `--name NMS`. `--org` says which org a person or a smaller org belongs to, with their role as the label; the larger org's file doesn't list them, and `find` does. What stays true when people change goes in the org's file. Someone's role goes in their own file, as the label of `--org`, even when it's all there is to save. Otherwise the org's list is missing them.
