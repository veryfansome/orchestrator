# The work dir and the brief

Shared by the `design` and `build` skills. A **continuation** is later work on the same change (an existing work dir or branch, possibly in a later session); a **resume** is a re-invocation of one `Workflow` call with `resumeFromRunId`, in the session that made the call.

## Names

- `<repo root>`: the output of `git rev-parse --show-toplevel`.
- `<repo>`: the output of `basename -s .git "$(git remote get-url origin)"`.
- `<main>`: the default branch, the output of `gh repo view --json defaultBranchRef --jq .defaultBranchRef.name`.
- `<key>`: the kebab-case name of the change, or the issue or ticket ID when the request gives one.
- `<work dir>`: the absolute path `echo ~/.claude/build-feature/<repo>/<key>` prints. It sits outside every worktree and is the same in every session, so the brief and the design survive the approval stop.
- `<area path>`: the area the change works in, relative to `<repo root>`.

## Find the key

List `~/.claude/build-feature/<repo>/`: when the request continues a change one of those briefs describes, use that dir's name. Otherwise name the key as above.

## Header lines and where they route

`<work dir>/brief.md` starts with these lines, and every later session takes the branch, the area and the tier from them:

```
Branch: <owner>/<name>
Area: <area path>
Tier: standing | new-area
```

A `Design:` line, anywhere in the brief at the start of a line, records the approval stop: `Design: pending` when the owner wants to approve the design before it is built, `Design: approved` once they have. A `new-area` brief without the line counts as pending. A `standing` brief without it is a change the build skill designs and builds without an approval stop, whose `design.md` nobody was asked to approve.

When `brief.md` exists, confirm it describes this change; if not, stop and ask the owner. Without one the change is new, and you say so in your next message, since the owner knows whether earlier work exists elsewhere.

## Pick the tier

This applies while the brief is being written; a continuation takes its tier from the brief. **New area** when there is no settled design to change inside: a new concept, subsystem, data flow or integration whose shape is open. **Standing** when the change fits an existing design: a new option, command, method or rule that follows an existing pattern. The owner can force it with `--new-area` or `--standing`. When unsure, say which tier you chose and why in your first message, and proceed.

## Write the brief

`mkdir -p <work dir>`, then write `<work dir>/brief.md`. In the `Branch:` line, `<owner>` is the output of `gh api user --jq .login`, and `<name>` is the kebab-case name of the change, chosen so that `gh pr view <owner>/<name> --json state` finds no PR and `git show-ref --verify --quiet refs/heads/<owner>/<name>` fails; when a name has a past PR or branch, pick another and say so.

After the header lines, in this order:

1. The goal in one paragraph, naming the outcome the owner wants and why rather than the parts that reach it, because agents hold to it as the core intention.
2. `Owner's direction`: what they asked for and approved, the parts that reach the goal included, quoting their words only where they wrote them and marking your own wording as yours. An approval approves the general direction, not every detail.
3. What is in and out of scope.
4. The cross-tree paths this change must touch beyond the area (shared configuration, docs, another package that uses it), as paths.
5. Constraints the agents cannot see in the code: who the users are, how it is released, what has to keep working.
6. Questions the owner has already answered.
7. For `Tier: new-area`, the requirements every proposal must meet, one per line under a heading `Requirements:`, so every later call carries the same list.

Agents read the brief as the spec, so everything the owner asked for or decided belongs in it. Write what you add in terms of intent and behaviour, not absolutes: keep the owner's own "all", "only" or "never" verbatim where they said it and avoid adding such words yourself, because agents read them as hard owner-declared constraints, which grows designs past what the owner meant. Agents hold every requirement as hard, so keep the requirements to what the change needs; a detail the owner asked for that the core intention does not need stays under `Owner's direction`.

## Choose `read_first`

The area's `CLAUDE.md` chain (each `CLAUDE.md` from the repo root down to the area) plus the area's README and any doc that sets its rules or records its design, as paths relative to `<repo root>`.

## Principles you keep too

`round.js` gives every agent the owner's standing design policy (`PRINCIPLES` in the script). Apply it yourself when you write the brief, check findings and handle PR reviews: prefer simple, maintainable designs judged by the posture they leave the project in, not by diff size; keep machinery whose value is high and simplify machinery that adds much complexity for little value; describe intent rather than absolutes; read the owner's direction as direction. A detail of that direction that costs a lot of complexity for little value is cut or left for the owner, and reaches them as an open question with a simpler alternative either way. When they answer such a question, keeping the detail or accepting the cut, write the answer into the brief under `Owner's decisions`, so later rounds read it as settled.
