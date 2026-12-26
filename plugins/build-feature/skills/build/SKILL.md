---
name: build
description: Build and ship a feature or a substantial change to the current repo as a PR — implements the design the owner approved, or, for a change that fits an existing design, designs and builds it without stopping for approval; then checks, PR and PR review cycles. Reviews run one round at a time, with the session deciding after each whether to fix, simplify, stop or ask. Use when the owner asks to build a feature or substantial change that is worth designing and reviewing first (a new or reworked capability, interface, integration or data flow), to build an approved design or its next stage, or to continue such a build or its PR reviews. Not for small or mechanical edits (a typo, a config value, a doc fix, a rename), a question about an approach, a design without a build (the design skill), investigations, operational tasks, a review of someone else's PR, or work another installed skill owns.
argument-hint: "[--new-area | --standing] <change>"
---

# build-feature:build — from an approved design or a standing change to a reviewed PR

Subagents build and review one step at a time; you decide what each step is for, verify, and talk to the owner. They never commit, push or merge: you commit and open the PR once section 5's conditions hold, and merging is the owner's.

`<plugin root>` is `${CLAUDE_PLUGIN_ROOT}`. If `Workflow` is not in your tool list, stop and tell the owner (on the Pro plan it is off until they turn on Dynamic workflows in `/config`).

## 1. Find or write the brief, and route

Read `<plugin root>/reference/brief.md` and follow it. When `<work dir>/brief.md` exists, route by it:

- `Design: approved`: `design.md` must exist; when it is missing, stop and ask the owner for the approved file, never regenerating it. Go to section 2.
- `Tier: new-area` or `Design: pending`: when the last section of `<work dir>/reviews.md` is a design round that says `Decision: done`, follow `<plugin root>/reference/approval.md`, and go to section 3 once the approval is recorded. Otherwise, or when the owner wants changes, say the design comes first and invoke the design skill (`/build-feature:design`).
- `Tier: standing` without a `Design:` line: go to section 3.

For a new change, pick the tier. New-area work goes to the design skill, which writes the brief. For standing work write the brief without a `Design:` line and go to section 3.

## 2. Pick the stage of an approved design

Read `design.md`'s `Owner's answers`: its `Stage to build now:` line names the current stage. When the section is missing, create it as `approval.md` says. A standing design has the one stage, `whole change`. For a new-area design the owner names the stage to build (ask when they have not; a relative name such as "next" means the stage after the current one in `design.md`'s section 5, and you say the resolved name before writing anything).

**The current stage**: record any new answers under its heading and go to section 3 with the brief's `Branch:` line unchanged.

**Another stage** is its own change with its own branch and PR. `<previous branch>` is the `Branch:` line under the current stage's heading. Confirm its PR is `MERGED` (`gh pr view <previous branch> --json state`); if not, stop, since the next stage starts from `origin/<main>` after it merges. Then, before section 3:

1. In `Owner's answers`, which accumulates (keep every earlier answer), change the `Stage to build now:` line and add the new stage's heading with `Stage slug: <slug>` (the kebab-case of the stage's name), `Branch: <owner>/<name>-<slug>` and the owner's answers. `<name>` is `<previous branch>` without `<owner>/` and without `-<its Stage slug>` at its end; the first stage's heading has no `Stage slug:` line and its branch no suffix. If the previous branch does not end with its recorded slug, stop and ask the owner for the branch name.
2. Set the brief's `Branch:` line to that branch, and remove the brief's `Already on the branch:` section, which belongs to the previous stage's branch.

## 3. Put this worktree on the branch and choose the checks

### Get on the branch

`<branch>` is the brief's `Branch:` line. Work in this worktree only; never pass `--ignore-other-worktrees` and never remove a worktree. Take these in order, and at each stop show the owner what you found and leave the next step to them.

1. `git fetch origin <main>`, then `gh pr view <branch> --json number,state,url`. It finds a PR by head-branch name even after origin deleted the branch; exit 1 with `no pull requests found` means none. `MERGED` or `CLOSED` means that branch's change shipped or was abandoned: stop. For a new-area change with stages left, the usual next step is section 2's another-stage path; for a standing one, further work needs a new name, or a new `Branch:` line chosen by `brief.md`'s rule.
2. `git ls-remote --heads origin <branch>` says whether it exists on origin (then also `git fetch origin <branch>`), and `git show-ref --verify --quiet refs/heads/<branch>` whether it exists locally (exit 0).
3. `git worktree list --porcelain`. If a worktree other than `<repo root>` holds `refs/heads/<branch>`, stop and give the owner its path and its `locked` line, if any (`locked claude session <name> (pid N …)`; `ps -p <pid> -o comm=` printing `claude` or a path ending in `/claude` means that session is live). When `<work dir>/reviews.md` has a build section for this stage, show its last one too, since the uncommitted build it describes sits in that worktree.
4. `git status --porcelain --untracked-files=all -- <each may_edit path>` (chosen below; read them now). Non-empty while this worktree is on another branch means foreign edits that `git switch` would carry over, so stop. Dirty paths outside `may_edit` are shown as information, since nothing here commits them.
5. When the branch exists locally or on origin, `git switch <branch>`; when it exists nowhere, `git switch -c <branch> origin/<main>`.
6. When it exists on origin, `git merge --ff-only origin/<branch>`; any failure is a stop.
7. With an `OPEN` PR the change is built and under review: go to section 6 with its number, the output of `git log origin/<branch>..<branch> --oneline` and of step 4's status command, and run no workflow.
8. With no PR, gather the work the branch already carries: `git log origin/<main>..<branch> --oneline` (commits from an earlier session), step 4's status output (a build that stopped partway) and the build sections for this stage in `<work dir>/reviews.md`. When all three are empty, `git merge --ff-only origin/<main>` so the build starts from today's code (any failure is a stop), and go on. When any is non-empty, stop, show all three and ask what to do next.

The owner then chooses, and anything else (discarding, rebasing, reopening a PR, a new branch) they do by hand before invoking this skill again:

- **Carry on the same build**: go to the next build round, with `apply` naming the last build section once their decision is in it.
- **Build something more on top of it**: add to the brief a line reading exactly `Already on the branch:` at the start of a line, with no heading marks, because the script keys on it (rewrite the section when the brief already has one). Under it list those commits and paths and what they cover. The design and the build then cover what is new, and the implementer continues the partial work.

### Choose what the agents may edit

`may_edit` is the area path plus each cross-tree path the brief names, relative to `<repo root>`, and nothing else.

### Choose the checks

Take them from what the project already runs on a change: the steps of its CI configuration that cover the area, in CI's order and with the tool versions CI pins. Without one, take the lint, build and test commands its docs or build files give, or, for an area the design is about to create, the ones `design.md` gives; with none, stop and ask the owner. A check that applies to some changes (a slow end-to-end suite, say) gets a `when` saying which. Write each as:

```
python3 <plugin root>/scripts/run_suite.py --cwd <abs dir> --log <work dir>/checks/<name>.log -- <command>
```

with `--no-lock` before `--cwd` for quick checks such as lint. A check that runs once per target logs to `<work dir>/checks/<name>-<target>.log`. Say the chosen checks in your next message, so the owner can correct them before anything runs.

`run_suite.py` ends each log with `exit <status>`; a log without that line means the run did not finish. Without `--no-lock` the command waits for one machine-wide lock, `~/.claude/build-feature/heavy-run.flock`, so the heavy checks of every build on this machine run one at a time; never remove that file, since a run holding the removed file no longer blocks the next. A **targeted run** is the suite check's command narrowed to one test file or name, with `--no-lock`.

## 4. Design and build, one round at a time

Read `<plugin root>/reference/rounds.md` and follow it for every call: it holds the call, and what you do with each result before the next.

1. **The design.** `step: "design"`, `round: 1`, and further rounds until your decision is `done`. With an approved design add `approved: true`: the step then writes the section `Implementation plan — <stage>` in `design.md` against today's code, and reviews only that. Without one, nobody has been asked to approve the design, so go on to the build unless an open question would change what is built; ask that first.
2. **The build.** `step: "build"`, `round: 1`, with `approved: true` for an approved design, and:

   ```
   base: "<the output of git merge-base origin/<main> HEAD, run after section 3>",
   may_edit: [<may_edit>],
   checks: [{ name: "<name>", command: "<command>" },
            { name: "<name>", command: "<command>", when: "<which changes need it>" }, …]
   ```

   Run `rm -rf <work dir>/checks` right before each call that has a writing pass, so no earlier log can pass for this one; never before a resume or a `review_only` call, which write no new logs.

## 5. After the build

### Check the build before committing

For each check, read why it was not needed or `tail -n 20` its log (each `<name>-<target>.log` for a per-target check); the pass, fail and skip counts you report come from there, never from an agent's summary. A **required check** is one without `when`, or one whose `when` applied to this change.

**Do not commit** while any of these holds. Settle it with another round, or a fix and a rerun of your own; when neither can, record it in `reviews.md` and stop with the facts for the owner:

- the last build section's decision is not `done`, or a major is open;
- part of the change or stage was left unbuilt, unless the brief's `Owner's decisions` name that part as cut;
- a required check is in `missing_checks` and you have not run it since;
- a required check has no log, or its log's last line is not `exit 0`;
- a required check's log is older than an edit. For a directory in `may_edit`, `find <path>/. -mindepth 1 -name '.*' -prune -o -type f -newer <log> -print` prints a path; for a file, `find <path> -newer <log> -print` does. A printed path that `git check-ignore <path>` also prints is tool output, not an edit; leave it out.

Then run `git status --porcelain --untracked-files=all` and confirm every changed path is under `may_edit` and is one the result, your own fixes or a check explains (a tracked file a check rewrote is a change to commit, not noise).

### Commit and open the PR

1. Stage by explicit path, never `git add -A`. Commit with a title in the repo's convention and the attribution lines this session requires.
2. Run `gh pr view <branch> --json number,state,url` again. Any PR here means the branch changed under this session: stop and tell the owner its number and state.
3. Write the facts the PR body must carry to `<work dir>/pr_facts.md`: every check with its counts, and what was not run and why; the mutation results and the deviations from the design; and, from `reviews.md`, the number of rounds, what was declined, deferred or left unchecked and why, the open questions and the owner's decisions.
4. When the repo has its own skill for opening PRs, invoke it with `pr_facts.md` as the material for the body's testing and notes, and follow its rules. Otherwise `git push -u origin <branch>` and `gh pr create --base <main> --head <branch> --title <the commit title> --body-file <a body file>`, where the body states the change and its why from the brief and carries `pr_facts.md` under Testing and Notes.
5. Go to section 6.

## 6. PR review cycles

`<nwo>` is the output of `gh repo view --json nameWithOwner --jq .nameWithOwner`, and `<n>` the PR number.

**Work found on arrival from section 3** (unpushed commits or edits) is the owner's: before editing, committing or pushing anything, ask whether it belongs in this cycle. What they confirm enters the steps below; the rest they handle first. A confirmed commit with no finding to answer is pushed on its own once the checks pass, with their counts in a `gh pr comment`.

**Get the reviews.** When a PR skill handles reviews, follow it. Otherwise list them with `gh api --paginate repos/<nwo>/pulls/<n>/reviews --jq '.[] | {id,state,commit_id,login:.user.login}'` and read their threads (`gh api --paginate repos/<nwo>/pulls/<n>/reviews/<id>/comments`), skipping items already answered; a review of an earlier commit counts while its items are unanswered. When nothing is left to answer, tell the owner the PR is open and where its reviews stand, and stop: they invoke this skill again when reviews arrive.

**Handle each finding.**

1. Check it against the source before acting, and weigh its fix by the design principles: a fix that adds much complexity for a rare case is declined with that reason, or answered with a simpler one.
2. A fix gets its own targeted test, a mutation check and an adversarial read of the fix itself, then is committed by explicit path.
3. Before each push run, through `run_suite.py` with `--log`, every check from section 3's "Choose the checks" (choose them now if this session has not) that the PR diff (`git diff origin/<main>...HEAD --name-only`) requires, and read the logs by section 5's rule. On a failure do not push: fix, commit, rerun.
4. Reply on every thread with the evidence and the check counts, declined ones included: `gh api --method POST repos/<nwo>/pulls/<n>/comments/<comment id>/replies -f body=<text>` for an inline thread, `gh pr comment <n> --body <text>` for a finding in a review's body.
5. Report each round to the owner with what was fixed and what was declined.

## Rules you keep

- You are the one who commits, and the one who decides whether another round runs. Workflow agents run no git command that changes state, touch no remote system, and edit under `may_edit` and `<work dir>`; reviewers and refuters edit nothing.
- One heavy run at a time on this machine: in a build step the implementer runs the checks, otherwise you do, and both go through `run_suite.py`.
- An open finding, a lost agent or a missing check reaches the owner as what it is; nothing is built or committed on top of it without their word.
