# build-feature

A Claude Code plugin that takes a feature or a substantial change from request to reviewed PR. Subagents design, review, implement and review again; findings have to survive an independent attempt to refute them before anyone acts on them; and the decisions that matter come back to you.

Work runs one round at a time. After each round the session reads the results, looks for shared causes and scope creep, and decides whether another round is worth it, so agents are not spent on a plan fixed in advance.

## The two skills

- **`/build-feature:design`** ends at a reviewed `design.md` awaiting your approval, with nothing built. A **standing** change (one that fits an existing design) gets one designer; work that opens a **new area** gets brainstorms from several angles, then competing proposals and a review of them. The design is then reviewed.
- **`/build-feature:build`** implements an approved design, one stage per PR, or, when a standing change has no design, designs and builds it without stopping for approval. It reviews the implementation the same way, runs the repo's checks, opens the PR and handles its reviews. New-area work without a design is sent to the design skill first.

```
/build-feature:design add offline mode               # stops for approval
/build-feature:build                                 # builds what you approved
/build-feature:build add a --json flag to export     # a standing change, no approval stop
```

`--new-area` or `--standing` forces the tier. It works with any language or stack: the checks come from what the project already runs.

## When it stops for you

- The design is ready to approve, or has open questions.
- A major problem is still open after three rounds, or the simpler version would drop something you asked for. You get a recommendation and choose.
- A required check did not run or did not pass, part of the change was left unbuilt, an agent was lost, or the branch or worktree holds work it did not expect.
- The PR is open and no review is waiting for an answer. Run `/build-feature:build` again when reviews arrive.

It never merges.

## Layout

- `skills/design`, `skills/build`: the two entry points.
- `reference/`: what both share. `brief.md` (the work dir, tiers and the brief every agent reads), `rounds.md` (the workflow call, and what the session does between rounds), `approval.md`, and `design-framework.md` (the questions a design answers, in proportion to its scope; it reads on its own).
- `scripts/round.js`: the `Workflow` script. One call is one step: a writing pass and one review of it, or a set of brainstorms. It also holds `PRINCIPLES`, the design policy every agent works by.
- `scripts/run_suite.py`: runs one check, logs it with its exit status, and keeps heavy runs on the machine from overlapping.

State lives in `~/.claude/build-feature/<repo>/<change>/`, outside any worktree, so a design can be approved and built in a later session. `reviews.md` there records each round and what was decided.

## How many agents a round uses

A review is one reviewer per lens (3 or 4), one deduper that groups findings describing the same problem, and one refuter per distinct problem. The deduper is skipped when there are fewer than two findings.

| Step | With no findings | At most |
|---|---|---|
| Design or build round | 4 | 21 |
| New-area design round | 5 | 22 |
| Brainstorm | 6 | 6 |
| Proposals | 8 | 25 |

A step never starts another one. The script refuses a fourth round of the same design or build unless you have agreed to it.

## Install

Requires macOS or Linux, Claude Code with the `Workflow` tool (on the Pro plan it is off until you turn on Dynamic workflows in `/config`), `python3`, `git`, and an authenticated `gh`, in a repo whose GitHub `origin` you can push to and open PRs against (not a fork of the target repo). State under `~/.claude/` may prompt for write permission, depending on the session's permission mode. Each round spawns several subagents on the session's model and effort, so expect a full build to use a lot of tokens. From a clone of this repo:

```
claude plugin marketplace add "$PWD"   # once per machine
claude plugin install build-feature@orchestrator
/reload-plugins                        # inside the session, or restart Claude Code
```

## Developing the plugin

Installed from a clone, the plugin is read straight from it, so an edit takes effect in the next session or after `/reload-plugins`. `plugins/build-feature/tests/run` runs the offline tests (no model calls); they need `node`, which runs the workflow script against stubbed agents, and take under a minute.
