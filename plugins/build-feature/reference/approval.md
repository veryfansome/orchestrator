# The design approval stop

Shared by the `design` and `build` skills. It applies to a design whose brief is `Tier: new-area` or carries a `Design:` line, once the last design section of `<work dir>/reviews.md` says `Decision: done` and until the brief carries `Design: approved`. A design with a major open is not ready to approve.

## Give the owner the digest

1. Read `<work dir>/design.md` yourself and check its claims about today's code where they drive a decision.
2. Give the owner, in plain words: what the design does, stage by stage; how we will know it works; the risks and their guards; the cost; what is deliberately not built; the open questions, each with a recommendation; and, from `reviews.md`, how many rounds it took, what was declined or deferred and why, and anything left unchecked.
3. **Stop and wait for approval.** Asking for the build after being given this digest is approval; asking for it before seeing the digest is not.

When the owner wants the design changed, write what they want into the brief under `Owner's decisions` and into `reviews.md` as a new section, then run another design round with `apply` naming that section, as `<plugin root>/reference/rounds.md` says. The request is their agreement to that round, so pass `owner_agreed: true` when it is past the third.

## Record the approval

Write everything the owner decided before any branch work, so a later session loses nothing:

1. In `design.md`, a section `Owner's answers` with the line `Stage to build now: <stage>`, then a heading for that stage with the brief's `Branch:` line and the owner's answers under it. For `Tier: new-area` the stage is a name from `design.md`'s section 5, and the owner names it (ask when they have not); for `Tier: standing` it is `whole change`.
2. In the brief, the line `Design: approved`, replacing `Design: pending`.
