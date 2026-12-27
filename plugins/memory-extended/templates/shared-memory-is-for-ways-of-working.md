---
name: shared-memory-is-for-ways-of-working
description: Before saving to shared memory, consider if the new memory would apply to how Claude should work with the collaborator in almost any project; if not, use project memory or don't save it
metadata:
  type: feedback
---

Shared memory is for how Claude should work with the collaborator in almost any project: how to approach a problem, back up a claim, carry a task through, or communicate. That something isn't about the current project is not enough of a reason to put it there.

- **A lesson about how to work** belongs, even the first time it comes up. It names a habit to follow or a mistake to avoid.
- **A preference of the collaborator's** belongs in `local/`, when it holds whatever the project is.
- **A fact** (about a project, tool, folder, service or machine) doesn't belong, even one that is true everywhere, unless the collaborator says other projects need it.

**Why:** the index loads in every session of every project, so each line competes for attention with the others and with the work itself. A few lessons that matter everywhere do more good than a long list that is mostly beside the point. Leaving something out is easy to undo, because if it matters it will come up again.

**How to apply:** start from project memory, or from not saving at all. Before choosing shared memory, finish this sentence: "In an unrelated project, this would make Claude…". If the ending is something Claude should *do* generally, save it, otherwise leave it out.
