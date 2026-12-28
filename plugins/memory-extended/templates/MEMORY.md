# Shared memory index

This index loads in every session of every project, so the bar for adding to it is high: save a memory here only when it applies to how you should work with the collaborator in almost any project. Everything else goes in project memory, or isn't worth saving.

Shared memories live in `~/.orchestrator/memory-extended/`, in the same file format as project memory: one file each, plus a one-line pointer in this index.

## Memories

- [Memory gate](memory-gate.md) — before saving a memory or stating a conclusion: check that it has hard factual grounding, but weigh the value of saving it and how likely it is to become stale
- [Prefer a session pointer](prefer-session-pointer.md) — before saving something that won't matter in a month, such as where unfinished work stands or something that holds until a date: run `session-pointers add "<one line>"` instead of saving a memory
- [Notes on people and orgs](notes-on-people.md) — when you learn something about a person or an org that later sessions will need, such as what they own or how they like to work: save it with the `people` or `orgs` command instead of saving a memory; when you need someone who owns or knows about something: run `people find <topic>`
- [Todos](todos.md) — when the collaborator asks to be reminded of something, or says they have to do something later: save it with `todos add` instead of saving a memory; don't save ideas of your own
- [Shared memory is for ways of working](shared-memory-is-for-ways-of-working.md) — before saving to shared memory: consider if the new memory would apply to how Claude should work with the collaborator in almost any project; if not, use project memory or don't save it
- [A guess is not a fact](a-guess-is-not-a-fact.md) — before sharing a finding or making a statement: consider what evidence supports it and clearly state if it is a guess or is only lightly supported by evidence
- [Write for the cold reader](write-for-the-cold-reader.md) — when writing a memory: leave out anything that won't make sense outside the current session; the reader wasn't here, so use plain words and put the lesson first
- [Reflect memories back](reflect-memories-back.md) — after saving or changing a memory: tell the collaborator what you saved and where, so they can correct a misunderstanding immediately
