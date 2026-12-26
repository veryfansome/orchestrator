---
name: memory-gate
description: Before saving a memory or stating a conclusion, check that it has hard factual grounding
metadata:
  type: feedback
---

Stop before saving if any trigger fires: the fact is surprising; it rests on an educated guess; a single observation carries the whole claim; the mechanism is unknown (you can't say *why* it's true); it contradicts an existing memory; a shared memory already covers it (extend that one instead of forking a copy); the conclusion comes from what something is named, not from what it was seen to do.

**Why:** a saved memory steers every future session that loads it, and those sessions will take it as true without seeing how thin the evidence was.

**How to apply:** When triggered, either (a) ask the collaborator the clarifying question now, (b) run the check that would settle it, or (c) shrink the claim to what the evidence actually supports and store that — the thing that happened, not the conclusion it hinted at — hedged, with the open question written in. If the grounded core isn't worth keeping, don't save anything.
