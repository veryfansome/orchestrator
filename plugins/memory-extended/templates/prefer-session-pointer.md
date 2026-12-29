---
name: prefer-session-pointer
description: When a later session will want something that won't matter in a month, leave a pointer to this conversation with `session-pointers add` instead of saving a memory
metadata:
  type: feedback
---

When a later session in this project will want something that won't matter in a month, leave a pointer to this conversation instead of saving a memory. That covers where unfinished work stands, what was just changed and why, and anything that holds until a date.

**Why:** a memory stays until someone removes it, so a short-lived one goes stale and misleads the sessions that load it. The transcript of this session already has the details, and is kept for about a month (30 days by default). A pointer says where to look, and drops off the list on its own.

**How to apply:** run `session-pointers add "<what happened and where it stands, in one line>"`. Write the line for someone who wasn't here, with dates in full. When things change, leave another pointer. New sessions in the project list the recent ones, and `session-pointers read <id>` prints the conversation behind one.

When the collaborator asks for pointers to what was done earlier in this session, leave one for each piece of work, where it ended: `session-pointers turns` lists when each turn began, and `session-pointers add --at "<time>" "<what happened, in one line>"` points there.
