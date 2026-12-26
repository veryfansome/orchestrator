# Design framework

Six questions a design answers, and checks to run while answering them, at the depth "Applying it" sets for the change's scope.

## The questions

1. **Requirements: what are we building, and for whom?** Who uses it, the one or two core operations, and what is out of scope. Settle behaviour, not just scale: can things be edited or deleted, does a repeat request get the same result, what is promised to users. These answers often settle the design.
2. **Size: how big is it?** Where scale could decide a choice, get rough numbers (how much data, how many users or calls, how often, how fast it grows), do the arithmetic, and say what it means: "a few thousand records, so reading them all into memory is enough." Don't design for scale the numbers don't justify.
3. **Properties: what has to be true?** Pick the properties that matter most here (correctness, speed, durability, compatibility, security, cost) and say which ones are given up and why.
4. **Simplest design: what is the simplest thing that works?** The interface, the data and the main flow end to end, complete and plain, before any optimisation.
5. **Failure: how does it break?** Part by part: what happens when it fails, gets bad input or is interrupted, how that is noticed, and what recovers on its own.
6. **Operations: how is it released, run and kept?** How people get it and how it is undone, what happens to those already using the old version and to existing data, how someone can tell it is working, and what its owners have to maintain.

## Checks while answering

- **Use the facts at hand:** a past failure, a measurement or an existing limit is evidence; let it shape the design.
- **Decide, then state the assumption:** lead with a choice and the assumption it rests on, so a reader can correct the assumption instead of reopening the question; where nothing decides it, pick a reasonable default and say it is one.
- **Define your terms:** words like "healthy", "stale" or "done" get a concrete meaning: what is measured, against what, and what happens next.
- **Name the trade-off you didn't pick:** the rejected option and why, beside the chosen one.
- **Think one step past the first instinct:** ask what the first pick costs. A cache has to be invalidated; a retry repeats whatever the first attempt already did.
- **Contain a problem before adding room for it:** first keep one bad input, user or part from hurting the rest, then make the whole bigger or faster.
- **Attack the design:** check each part against the decisions already made, assume an adversary who adapts, and make sure each fix doesn't undo an earlier one.
- **Recovery that doesn't depend on what broke:** name the layers: automatic repair, a manual tool, and a last resort.
- **Blast radius:** judge impact by how much breaks, for how long, and whether running work is lost, and release in steps small enough to match.
- **Operations start from users:** lead with what users feel; when a number looks off, check what it measures before assuming something broke.
- **Be exact:** say precisely how a mechanism works: "retry twice, then fail with the original error", not "handle errors".
- **When stuck, go back to the requirements and the numbers,** and design first for what is most likely to fail.

## Applying it

- **Which questions apply:** a question applies when its answer could change a choice in this change, or when the change adds something that can fail or has to be run or maintained on its own. A question that doesn't apply gets a line saying why, or nothing when that is obvious.
- **Depth by scope:** a change inside one existing part answers the requirements and the simplest design, often in a line each; a new part adds sizing where scale matters and the failure and operations passes for that part; a new system or data flow answers all six in full.
- **Reviewing against it:** a missing answer matters when it would change the design: a choice resting on numbers nobody stated, a failure that loses data or work or that nobody would notice, or a new part with no way to tell that it has broken. Answers that decide nothing, failure modes with no plausible trigger and numbers that change no choice are padding; asking for them adds work and complexity for no value.
