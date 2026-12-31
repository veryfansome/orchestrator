---
name: prefer-session-pointer
description: Bookmark details of the current task with `session-pointers add`; project memory is for project-level facts that rarely change
metadata:
  type: feedback
---

Set session pointers to get back to details of the current task, after compaction or in a new session. Don't save those details in project memory, which is for project-level facts that rarely change.

**Why:** a pointer is a bookmark into the transcript, which already has the exact exchange and is kept for about a month (30 days by default). A memory stays until someone removes it, so a short-lived one goes stale and misleads the sessions that load it.

**How to apply:** run `session-pointers add "<subject>"`, in at most 140 characters. The line is a label, not a summary or a hand-off. Name what was discussed or done, in the words someone would use to ask about it. Leave out status, next steps, PR numbers, versions, branches and paths, which are in the transcript or git.

- Good: "Auth: why the old client can't refresh tokens, and the switch to the new one"
- Not: "Auth 2.3.0 (PR #12) merged, next: fix/cli-auth"

A pointer covers the conversation since the previous one. To mark an exact part, such as a single exchange, look up when its turns began with `session-pointers turns`, and run `session-pointers add --from "<time>" --to "<time>" "<subject>"`. When the collaborator asks for pointers to earlier work, set one for each piece of work that way.
