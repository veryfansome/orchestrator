# One round at a time

Shared by the `design` and `build` skills. Each call of `round.js` runs one step and comes back to you. It cannot loop, so nothing more runs until you have read the result and decided that more is worth it. Its agents each see one piece of the work; you are the only one who sees all of it, so the strategy is yours.

## The call

```
Workflow({
  scriptPath: "<plugin root>/scripts/round.js",
  args: {
    step: "<brainstorm | propose | design | build>",
    root: "<repo root>", app: "<area path>", dir: "<work dir>",
    brief: "<the contents of brief.md, read again before each call>",
    framework: "<plugin root>/reference/design-framework.md",
    read_first: [<read_first>],
    <the step's own arguments>
  }
})
```

| Step | What runs | Its own arguments |
|---|---|---|
| `brainstorm` | one agent per angle, 6 at most by default; no review | `angles` |
| `propose` | one proposal per stance, 4 by default, then a review of them | `stances`, `lenses` |
| `design` | one designer, then a review of `design.md` | `round`, `apply`, `review_only`, `lenses`, `new_area`, `approved` |
| `build` | one implementer, then a review of the change | `round`, `apply`, `review_only`, `lenses`, `approved`, `base`, `may_edit`, `checks` |

A review is one reviewer per lens (3 or 4), one deduper that groups findings describing the same problem, and one refuter per distinct problem, 16 at most.

- `round`: 1 for the first review of this design, plan or build, then one more each call. The script refuses round 4 without `owner_agreed: true`, which you pass only when the owner has agreed to another round.
- `apply`: the heading in `<work dir>/reviews.md` whose decisions the pass carries out. Leave it out on the first pass.
- `review_only: true`: review what is there without a writing pass, for example after edits of your own.
- `angles`, `stances`, `lenses`: the keys to run, from the lists in `round.js`; without them all run. An angle or stance can also be your own `{ key, prompt }`.

## After every call

### 1. Take in the result

- **`incomplete` non-empty**: an agent returned nothing and the step stopped there. Call again once with the same arguments and `resumeFromRunId` from the tool result; finished agents replay from cache. When it is still non-empty, stop and give the owner the list and the run's transcript directory, whose `journal.jsonl` names the agents. After a lost implementer also run `git status --porcelain --untracked-files=all` and report the paths under `may_edit` as partial edits.
- **`kept`**: problems that survived a refuter. Each carries every report the deduper put in it.
- **`unchecked`**: problems no refuter judged. Check one against the source yourself before acting on it.
- **`not_done`, `open_questions`, `missing_checks`**: what the writing pass left undone, what it wants the owner to answer, and the checks it did not report.

Check a kept problem against the source too when a decision rests on it.

### 2. Step back

Answer these for yourself before choosing what runs next:

- **Do the open majors stop this work?** For each: is it real here, how big is the fix, what goes wrong if the work goes on with it open, and did the last pass introduce it?
- **Do several problems share one cause?** Then one change to the design settles them, and patching each one adds complexity.
- **Has the work grown past the core intention?** Name the constraint or boundary driving the complexity and whether it is hard (a requirement, a rule, a fact) or a choice made along the way. Dropping a choice can dissolve several problems at once.
- **Is it converging?** Fewer and smaller problems than last round means it is. As many again, or new majors in what was just fixed, means the approach is the problem.

### 3. Decide

- **Done**: no major is open and what is left is not worth another round. Make the small fixes that are worth making yourself, and leave the rest listed as declined with the reason.
- **Another round**: the changes are big enough to need a fresh review. Decide each problem first (fix, design away, decline or defer, and how), prefer the change that settles several at once, and run only the lenses those changes could affect.
- **Ask the owner**, with your recommendation, when a major is still open after round 3; when the simpler version drops something they asked for, decided or required; when an open question would change what is built; or when the work no longer looks worth its cost. Then stop until they answer.

A major is fixed, designed away or put to the owner; you do not decline it on your own. A fix you made yourself gets the same care as an agent's: a test that fails without it, and the checks it affects run again.

### 4. Record it

Append a section to `<work dir>/reviews.md` before anything else runs. The next agents read it, and a later session picks the work up from its last section.

```
## <heading>
<raised> findings, <n> distinct problems: <n> held up, <n> refuted, <n> unchecked.
1. [MAJOR] <the problem, and where> — fix: <how>
2. [MINOR] <the problem, and where> — declined: <why>
Left undone: <from not_done and missing_checks, or none>
Open questions: <each with your recommendation, or none>
Decision: <done | another round | ask the owner> — <why>
```

The heading is `Brainstorm`, `Proposals`, `Design round <n>` or `Build round <n>`; for a stage of an approved design it is `Plan round <n>: <stage>` or `Build round <n>: <stage>`. After a brainstorm the section holds the direction you chose, and what you dropped, instead of findings.

What the owner decides goes in the same section and in the brief under `Owner's decisions`, so that later agents read it as settled.
