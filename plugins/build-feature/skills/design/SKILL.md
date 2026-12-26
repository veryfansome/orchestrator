---
name: design
description: Design a feature or a substantial change to the current repo and stop for the owner's approval with nothing built — a change inside an existing design gets one designer and a review; work that opens a new area gets brainstorms, competing proposals and a review of them first. Reviews run one round at a time, with the session deciding after each whether to fix, simplify, stop or ask. Use when the owner asks to design, plan or spec a feature or a substantial change before building it, to continue or revise a design this skill started, or when the build skill finds new-area work without a design. Not for small or mechanical edits, a quick question about an approach ("how should we…" gets an answer unless they ask for a design), investigations, or work another installed skill owns.
argument-hint: "[--new-area | --standing] <change>"
---

# build-feature:design — a reviewed design, ready to approve

Subagents write and review the design one step at a time; you decide what each step is for, verify, and talk to the owner. It writes under `<work dir>` and nowhere else: no branch, no edit to the repo, no commit. The build skill (`/build-feature:build`) builds what the owner approves.

`<plugin root>` is `${CLAUDE_PLUGIN_ROOT}`. If `Workflow` is not in your tool list, stop and tell the owner (on the Pro plan it is off until they turn on Dynamic workflows in `/config`).

## 1. Find or write the brief

Read `<plugin root>/reference/brief.md` and follow it. When `<work dir>/brief.md` exists, route by it:

- `Design: approved`: the design is settled. With `design.md` present, tell the owner that building is the next step; with it missing, ask them for the approved file and never regenerate it, because a rerun yields a different design. Reopening an approved design is the owner's call; when they make it, set the line back to `Design: pending` and carry out their changes as `approval.md` says, keeping `Owner's answers`.
- `Tier: new-area` or `Design: pending`: carry on from the last section of `<work dir>/reviews.md`. When it is a design round that says `Decision: done`, follow `<plugin root>/reference/approval.md`. With no `reviews.md`, go to step 2.
- `Tier: standing` without a `Design:` line: the build skill started this change. When `design.md` or `reviews.md` exists, or the brief's branch exists (`git show-ref --verify --quiet refs/heads/<branch>`, `git ls-remote --heads origin <branch>`) or has a PR, stop and tell the owner it belongs to the build skill. Otherwise add `Design: pending` and go to step 2.

For a new change, write the brief with the line `Design: pending` after the header lines, in either tier.

## 2. Check what the agents will read

`git fetch origin <main>`. When `git rev-parse HEAD` differs from `git rev-parse origin/<main>`, add a line `Read against: <HEAD sha>` to the brief and tell the owner the design is read from this checkout's code while the build will start from `origin/<main>`. Then `git status --porcelain --untracked-files=all -- <area path> <each read_first path>`: non-empty means the agents would read uncommitted edits as today's code, so stop and show the owner the paths; what to do with them is their call.

## 3. Design it, one step at a time

Read `<plugin root>/reference/rounds.md` and follow it for every call: it holds the call, and what you do with each result before the next.

**`Tier: standing`**: `step: "design"`, `round: 1`.

**`Tier: new-area`**:

1. `step: "brainstorm"`. Leave out the angles that have nothing to say about this change. Then read the brainstorms and choose: which ideas are the same idea, which are worth a proposal, and which are dropped. Record that as the `Brainstorm` section.
2. `step: "propose"`, with the `stances` worth comparing. When the brainstorms already point one way, skip this step and say so in the record. Otherwise decide which proposal, or which parts of several, the design is written from, and record it with the problems that stand as the `Proposals` section.
3. `step: "design"`, `round: 1`, `new_area: true`. Keep `new_area: true` on its later rounds.

Go on with design rounds until your decision is `done` or the owner has to answer something.

## 4. Stop for approval

Follow `<plugin root>/reference/approval.md`. Once the owner approves and wants it built, invoke the build skill, here or in a later session.
