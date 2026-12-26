export const meta = {
  name: 'build-feature-round',
  description: 'One step of a feature, then back to the session: a writing pass and one review of it (reviewers, one deduper, one refuter per distinct problem), or a set of brainstorms',
  phases: [
    { title: 'Write', detail: 'brainstorms, proposals, or one agent that designs, plans, revises, implements or fixes' },
    { title: 'Review', detail: 'one reviewer per lens' },
    { title: 'Dedupe', detail: 'one agent groups the findings that are the same problem' },
    { title: 'Refute', detail: 'one refuter per distinct problem' },
  ],
}

// One call is one step. Nothing here loops: the session reads what comes back and decides what runs next (reference/rounds.md).
//
// args: { step, root, app, dir, brief, framework, read_first?: string[], lenses?: string[],
//         brainstorm:     angles?: (string | {key, prompt})[]
//         propose:        stances?: (string | {key, prompt})[]
//         design, build:  round, apply?, review_only?, owner_agreed?, new_area?, approved?
//         build:          base, may_edit: string[], checks: [{name, command, when?}] }
// step: 'brainstorm' writes dir/brainstorm-*.md; 'propose' writes dir/proposal-*.md and reviews them; 'design' writes design.md and reviews it; 'build' implements it and reviews that.
// round: 1 for the first review of this design or build, one more for each later call.
// apply: the heading in dir/reviews.md whose decisions this pass carries out; without it the pass writes from scratch. review_only skips the pass.
// new_area: design.md is written from the brainstorms and proposals. approved: the owner approved design.md, so 'design' plans the stage to build and 'build' builds that stage.
// lenses, angles and stances take keys from the lists below, to run fewer than all of them; angles and stances also take new ones.
// base: the branch's merge-base with the default branch, so the change under review is everything since it, committed or not.
// framework: the absolute path of reference/design-framework.md, since a script cannot find its own path.
const A = args
const MAX_ROUNDS = 3
const MAX_REFUTERS = 16
const need = (ok, why) => { if (!ok) throw new Error(why) }
const REVIEWED_IN_ROUNDS = A.step === 'design' || A.step === 'build'
need(['brainstorm', 'propose', 'design', 'build'].includes(A.step), 'step is one of brainstorm, propose, design, build')
need(A.framework, 'framework is required: pass "<plugin root>/reference/design-framework.md"')
need(!REVIEWED_IN_ROUNDS || (Number.isInteger(A.round) && A.round > 0), 'round is required for design and build: 1 for the first review, then one more each call')
need(!REVIEWED_IN_ROUNDS || A.round <= MAX_ROUNDS || A.owner_agreed, `round ${A.round} is past the ${MAX_ROUNDS}-round limit: ask the owner whether another round is worth it, and pass owner_agreed: true when they say so`)
need(!(A.apply && A.review_only), 'apply runs a writing pass and review_only skips it: pass one of them')
need(A.step !== 'build' || A.base, 'base is required for build: pass the output of `git merge-base origin/<default branch> HEAD`')

// app and read_first are relative to root; an absolute path is kept as is.
const abs = (p) => (p.startsWith('/') ? p : `${A.root}/${p}`)
const APP = A.app ? abs(A.app) : A.root
const DESIGN = `${A.dir}/design.md`
const RECORD = `${A.dir}/reviews.md`
const FRAMEWORK = A.framework
const EDITABLE = (A.may_edit || [A.app || '.']).map(abs)
// The brief carries this line when the owner wants to build on work the branch already has.
const CONTINUING = /^\s*(?:#{1,6}\s*|\*\*)?Already on the branch:/m.test(A.brief || '')
// A check's log is what proves it passed, so a check without one is refused up front.
const logOf = (c) => {
  const m = c.command.match(/--log[=\s]+(\S+)/)
  need(m, `check "${c.name}" has no --log <path> in its command; every check is a run_suite.py call with --log`)
  return m[1]
}
const CHECKS = (A.checks || []).map((c, i) => `${i + 1}. ${c.name}: run exactly \`${c.command}\`; it writes ${logOf(c)} with \`exit <status>\` as the last line, and the check passed only when that line is \`exit 0\`${c.when ? ` (only when ${c.when}; otherwise report "not needed" and why)` : ''}`).join('\n')

// The owner's standing design policy, read by every agent.
const PRINCIPLES = `DESIGN PRINCIPLES (the owner's standing policy for designs, plans, reviews and fixes):
- Aim for simplicity, intuitiveness, maintainability and elegance. The solution should be no more complicated than the problem needs, easy for a future human collaborator to understand, and should not make the overall system noticeably harder to maintain. Judge simplicity by the system after the change, not by the size of the diff: when the best-practice, maintainable, performant and efficient solution touches many files and a workaround would touch few, take the solution that puts the project in the best posture for future work, whether that means putting code or config where it belongs, fixing a problem at its source instead of at each place it shows up, or doing it the sound way rather than copying an existing pattern that falls short.
- Weigh new machinery by its value against the complexity it adds, edge-case handling especially. Machinery that carries a lot of value stays, even when it draws review findings that take more rounds to settle; address those findings. Machinery that adds a lot of complexity for little value, or where a simpler and more elegant solution exists, gets simplified; a rare edge case is often better served by a clear failure or a documented limit than by new machinery.
- Describe the intent and behaviour of what is designed rather than absolutes. Avoid words such as "all", "only", "never", "always" and "every" unless the owner stated that constraint in their own words: later sessions read them as hard owner-declared constraints, they tend to reach past what the owner meant, and they make later work harder. Where a firm limit is needed, say what it protects.
- Read the owner's direction as direction. What the owner asked for in the brief, and a design the owner approved, set a general direction: approval means nothing stood out as a problem, not that every detail and turn of phrase was weighed, and in exploratory work a detail's implications often show up only once the design is fleshed out or built. A detail that adds a lot of complexity for little value is cut or left for the owner to decide, and either way it reaches the owner as an open question naming the detail, why and the simpler alternative; it is not built around round after round. The core intention stands (the outcome the brief's goal names, not each part listed to reach it), and so do the lines under the brief's "Requirements:" heading and the decisions recorded under "Owner's decisions", which the owner made with the open findings or the proposed cut in front of them.`

const BOUNDS = A.step === 'build'
  ? `FILES: edits are allowed only under ${EDITABLE.join(', ')}, and under ${A.dir}. Never touch other paths, or untracked files that are not yours; the paths the brief lists under "Already on the branch:" are this change's earlier work and are yours to continue.

CHECKS (only the implementer runs them, one at a time; \`mkdir -p ${A.dir}/checks\` first; each run overwrites its log; a check that runs once per target, such as a package or a platform, logs each run to ${A.dir}/checks/<check name>-<target>.log). Run each with the Bash tool's maximum timeout (600000 ms) or in the background and wait for it: a "waiting for …/heavy-run.flock" line is a normal wait for another run on this machine, and a log without an \`exit\` line means the call was cut off, so run that check again:
${CHECKS || '(none given)'}`
  : `FILES: nothing is built in this step: edit nothing under ${A.root}, run no test suite, start nothing long-running, and write under ${A.dir} only the file your task names.`
const CONTEXT = `Repo ${A.root}; the area of work is ${APP}. Run no git command that changes state (no add, commit, stash, checkout, reset); read-only git is fine. Never touch remote systems. Before acting, read: ${(A.read_first || []).map(abs).join(', ') || 'the CLAUDE.md files nearest the area'} and follow their rules. Prose is concise, describes only the present, and follows the line-wrapping of the file or repo it is in. Verify claims about today's behaviour against the code and cite the file, and state guesses as guesses. In files under ${A.dir} cite paths relative to the repo root, because they are read later from other checkouts.

THE BRIEF (its core intention, the lines under its "Requirements:" heading and its "Owner's decisions" stand; the rest of what the owner asked for in it is direction, read as the design principles say):
${A.brief}

${BOUNDS}

ENGINEERING RULES${A.step === 'build' ? '' : ' for the later build (plan for them; carry out none of them now)'}: mutation-test every new assertion (reintroduce the defect it targets, see the test fail, restore the file byte for byte, and leave no cached build of the defective version behind). Update the docs the change makes untrue in the same change. Where existing data, callers or released versions depend on what changes, account for how they keep working.

${PRINCIPLES}`

const strings = (description) => ({ type: 'array', items: { type: 'string' }, description })
const object = (properties) => ({ type: 'object', properties, required: Object.keys(properties) })
const SEVERITY = { type: 'string', enum: ['MAJOR', 'MINOR'] }
const QUESTIONS = strings('questions only the owner can answer, each with a recommendation; empty when none')
const NOT_DONE = strings('anything the task asked for that you did not do, a part of the design left unbuilt included, each with the reason; empty when none')
const WRITTEN = object({ report: { type: 'string' }, open_questions: QUESTIONS, not_done: NOT_DONE })
const BUILT = object({
  report: { type: 'string' }, open_questions: QUESTIONS, not_done: NOT_DONE,
  files_changed: strings('every file in the change so far'),
  checks: { type: 'array', items: object({ name: { type: 'string', description: 'exactly as listed under CHECKS, one entry per check' }, result: { type: 'string' } }) },
  mutations: { type: 'string', description: 'per new assertion: the defect reintroduced, the failing output, and that the file was restored' },
  deviations: strings('what was built differently from the design, each with the reason; empty when none'),
})
const FINDINGS = object({ findings: { type: 'array', items: object({
  severity: SEVERITY,
  target: { type: 'string', description: 'the section, or file:line in the repo' },
  claim: { type: 'string' }, evidence: { type: 'string' }, suggestion: { type: 'string' },
}) } })
const GROUPS = object({ groups: { type: 'array', items: object({
  problem: { type: 'string', description: 'the one problem these findings describe, in a sentence' },
  findings: { type: 'array', items: { type: 'integer' }, description: 'the numbers of the findings in this group' },
}) } })
const VERDICT = object({ refuted: { type: 'boolean' }, reason: { type: 'string' }, severity: SEVERITY })

const ANGLES = [
  { key: 'framing', prompt: 'Problem framing. What is the job to be done, who does it, what does "better" mean and for whom, and what would a person do by hand today? Name the hidden assumptions in the brief.' },
  { key: 'evidence', prompt: 'Evidence. How would we know it works and is worth having? What can be checked today, what would have to be built to check it, and what nobody can know until people use it.' },
  { key: 'mechanism', prompt: 'Mechanism and structure. The concrete ways to build it, each with its data, interfaces, main flow, and how it is released and undone, tied to the files that constrain it.' },
  { key: 'risk', prompt: 'How it quietly goes wrong. Silent failure, wrong results that look right, misuse, breakage that shows up later, and the guard for each.' },
  { key: 'ownership', prompt: 'Cost and ownership. What it costs to build, run and keep, its moving parts and dependencies, what its owners can maintain, and how a failure is noticed.' },
  { key: 'experience', prompt: 'The people using it, and what not to build. Walk through what they see, call or run today, show where the change surfaces, name choices it asks of people that they cannot make, and the smallest change that would teach the owner whether to continue.' },
]
const STANCES = [
  { key: 'smallest', prompt: 'The smallest version worth shipping, whose value shows soon.' },
  { key: 'full', prompt: 'The complete design the brainstorms point to, staged so each stage is useful and can be tested alone.' },
  { key: 'risk', prompt: 'Risk first. Start from how it could quietly make things worse and keep only ideas that survive the guards.' },
  { key: 'prior-art', prompt: 'Method first. Start from the strongest prior art inside this repo and outside it, and adapt it to this setting; say what carries over and what does not.' },
]
const PROPOSAL_LENSES = [
  { key: 'feasibility', prompt: "Feasibility against the code. Does what it relies on exist, does it fit the code around it, and is every assumption about today's behaviour right?" },
  { key: 'validity', prompt: 'Validity. Attack every number, assumption and claimed benefit: what has to be true for it to hold, and would the proposed tests or measurements show it?' },
  { key: 'product', prompt: "Product fit. Attack from the users' side: choices nobody can make, noise, interference with what works today, and anything that goes against the brief's core intention or the project's stated goals." },
  { key: 'cost', prompt: 'Cost and complexity. Attack the cost to build and run, moving parts, dependencies, maintenance for its owners, and anything whose value nobody could show.' },
]
const DESIGN_LENSES = [
  ...(A.new_area ? [{ key: 'intent', prompt: 'Intent and requirements. Does the design do what the brief asks, meet every requirement, and neither overreach nor stop short?' }] : []),
  { key: 'feasibility', prompt: 'Feasibility against the code. Every file, function and existing behaviour it names is as it says; the flow is complete from input to result; everything that uses or shows the thing is covered; how it is released and undone holds, and what people and data already rely on keeps working; nothing in the brief is left undesigned.' },
  { key: 'simplicity', prompt: "Simplicity and the project's written rules. Does it follow the rules, does it reuse existing patterns where they are sound instead of inventing parallel ones, is it the simplest design that does the job, and is each stage, where it has stages, the smallest that is useful and can be tested alone?" },
  { key: 'failure', prompt: `Failure and operations, for the cases that matter in this setting: existing data, concurrent use, permissions, empty, malformed or stale inputs, interrupted or repeated runs, and how each surfaces to a person; and the Size, Failure and Operations questions of ${FRAMEWORK} where its "Applying it" section says they apply. Weigh each case's likelihood and harm against the complexity of handling it, and suggest the simplest handling that is enough.` },
]
const BUILD_LENSES = [
  { key: 'correctness', prompt: 'Correctness against design.md and the brief. Walk every path in the change, trace each, and find bugs, missing cases and anything that worked before and no longer does.' },
  { key: 'conventions', prompt: "Conventions and docs, new files included: the project's written rules, the patterns of the code around each change, and every changed doc sentence true against the code." },
  { key: 'tests', prompt: "Tests and what people see. Does each new behaviour have a test that fails without it, judged from the test code and the implementer's mutation report (never by editing a file yourself), are the project's other kinds of test updated where they should be, and does what people see, call or run read right to them?" },
]
const choose = (all, wanted, what, open) => (wanted ? wanted.map((w) => {
  const found = typeof w === 'string' ? all.find((x) => x.key === w) : open && w
  need(found, `unknown ${what} ${JSON.stringify(w)}; it is one of ${all.map((x) => x.key).join(', ')}`)
  return found
}) : all)

const result = (fields) => ({ step: A.step, round: A.round || null, incomplete: [], report: null, open_questions: [], not_done: [], raised: 0, kept: [], unchecked: [], refuted: [], ...fields })
const isMajor = (x) => x.severity === 'MAJOR'

// Group the findings that are one problem. The deduper returns numbers, so no wording is lost, and a number it leaves out becomes a group of its own.
async function dedupe(findings) {
  let groups = []
  const left = new Set(findings.map((_, i) => i + 1))
  if (findings.length > 1) {
    phase('Dedupe')
    const answer = await agent(
      `${CONTEXT}\n\nReviewers working independently raised the numbered findings below, so several may describe one problem in different words. READ-ONLY: edit nothing. Put findings in one group when they describe the same problem, or when they share a cause that a single change would fix. Keep findings apart when they only touch the same file or topic. Open the text or code they cite only where you need it to tell whether two are the same. Do not judge whether a finding is right, and leave none out: a finding like no other is a group of one. Order the groups by how much harm the problem would do if it is real, worst first.\n\nFINDINGS: ${JSON.stringify(findings.map((f, i) => ({ number: i + 1, ...f })))}`,
      { label: 'dedupe', phase: 'Dedupe', schema: GROUPS },
    )
    if (!answer) return null
    // delete() is true once per known number, so a number given twice stays in its first group and an invented one is ignored.
    groups = answer.groups.map((g) => ({ problem: g.problem, numbers: g.findings.filter((n) => left.delete(n)) })).filter((g) => g.numbers.length)
    if (left.size) log(`the deduper left out ${left.size} finding(s); each is checked on its own`)
  }
  for (const n of left) groups.push({ problem: findings[n - 1].claim, numbers: [n] })
  return groups
    .map((g) => ({ problem: g.problem, reports: g.numbers.map((n) => findings[n - 1]) }))
    .map((g) => ({ severity: g.reports.some(isMajor) ? 'MAJOR' : 'MINOR', ...g }))
    .sort((a, b) => Number(isMajor(b)) - Number(isMajor(a)))
}

// One review: a reviewer per lens, one deduper, one refuter per distinct problem. A problem no refuter judged comes back as unchecked, never as confirmed or dropped.
async function review(lenses, subject) {
  phase('Review')
  const answers = await parallel(lenses.map((lens) => () => agent(
    `${CONTEXT}\n\nYou are a reviewer. READ-ONLY: edit nothing, not even temporarily${A.step === 'build' ? '; a single small test file may be run, never a full suite or anything long-running' : ''}. ${subject} Read ${RECORD} first when it exists: it holds the earlier rounds' findings and what was decided about each and why. A decided point is raised again only with new evidence, and a question waiting for the owner is not raised.\nLens: ${lens.prompt}\nReport real problems only, each with evidence. MAJOR = it would not work, would ship a bug, lose or corrupt data, break existing users or callers, mislead the owner, miss a doc or test the project requires, or go against the core intention, a requirement or one of the "Owner's decisions"; MINOR = everything else worth fixing. No style nits. Complexity the design principles count as low value is itself a finding, a detail the brief or an approved design asks for included, with a simpler alternative as its suggestion. Before raising a missing case, weigh whether handling it is worth its complexity.`,
    { label: `review:${lens.key}`, phase: 'Review', schema: FINDINGS },
  )))
  const findings = answers.flatMap((a, i) => (a ? a.findings.map((f) => ({ reviewer: lenses[i].key, ...f })) : []))
  const unsorted = (why) => findings.map((f) => ({ severity: f.severity, problem: f.claim, why, reports: [f] }))
  const lost = lenses.filter((_, i) => !answers[i]).map((l) => l.key)
  if (lost.length) return { raised: findings.length, unchecked: unsorted('the round stopped before this was checked'), incomplete: [`review: no answer from ${lost.join(', ')}`] }

  const problems = await dedupe(findings)
  if (!problems) return { raised: findings.length, unchecked: unsorted('the round stopped before this was checked'), incomplete: ['dedupe: no answer'] }
  if (problems.length) phase('Refute')
  const verdicts = await parallel(problems.slice(0, MAX_REFUTERS).map((p, i) => () => agent(
    `${CONTEXT}\n\nYou are a refuter. READ-ONLY: edit nothing. ${subject} Try to refute the problem below against the brief, the code and the project's rules: refuted=true if it cannot happen as described, is already handled, contradicts the core intention, a requirement or one of the "Owner's decisions", is style, or asks for machinery whose complexity outweighs its value under the design principles. A problem saying that a detail of the brief or of an approved design adds a lot of complexity for little value is judged on that value, not refuted because the detail was asked for. Default to refuted=true when the evidence does not hold. When several reports are listed, they were judged to be one problem: refuted=true only when none of them holds; otherwise say in reason which ones do. If it holds, set the severity by what it changes: MAJOR only when it changes what is built now or how its result is read; a true problem about a later stage or about wording is MINOR.\n\nPROBLEM: ${JSON.stringify(p)}`,
    { label: `refute:${i + 1}`, phase: 'Refute', schema: VERDICT },
  )))
  const out = { raised: findings.length, kept: [], unchecked: [], refuted: [] }
  problems.forEach((p, i) => {
    const v = verdicts[i]
    if (!v) out.unchecked.push({ ...p, why: i < MAX_REFUTERS ? 'its refuter returned nothing' : `past the limit of ${MAX_REFUTERS} refuters a round` })
    else if (v.refuted) out.refuted.push({ problem: p.problem, reason: v.reason })
    else out.kept.push({ ...p, severity: v.severity, refuter: v.reason })
  })
  log(`${findings.length} finding(s), ${problems.length} distinct problem(s): ${out.kept.length} held up (${out.kept.filter(isMajor).length} major), ${out.refuted.length} refuted, ${out.unchecked.length} unchecked`)
  return out
}

// ---- brainstorm, propose: the way into a new area, before there is a design ----
const writeAll = async (items, task) => {
  phase('Write')
  const answers = await parallel(items.map((item) => () => agent(`${CONTEXT}\n\n${task(item)}`, { label: `${A.step}:${item.key}`, phase: 'Write', schema: WRITTEN })))
  const lost = items.filter((_, i) => !answers[i]).map((i) => i.key)
  return {
    incomplete: lost.length ? [`${A.step}: no answer from ${lost.join(', ')}`] : [],
    report: items.map((item, i) => ({ key: item.key, summary: answers[i] && answers[i].report })),
    open_questions: [...new Set(answers.filter(Boolean).flatMap((a) => a.open_questions))],
    not_done: answers.filter(Boolean).flatMap((a) => a.not_done),
  }
}
if (A.step === 'brainstorm') {
  const angles = choose(ANGLES, A.angles, 'angle', true)
  return result(await writeAll(angles, (a) => `You are one of ${angles.length} brainstormers working independently. Your angle: ${a.prompt}\nWrite ${A.dir}/brainstorm-${a.key}.md: ideas with their mechanism, how each would be shown to work, failure modes and cost, each tied to file paths where today's code constrains it. Be generous with ideas and honest about which are weak. Return a 150-word summary.`))
}
if (A.step === 'propose') {
  const lenses = choose(PROPOSAL_LENSES, A.lenses, 'lens')
  const stances = choose(STANCES, A.stances, 'stance', true)
  const written = await writeAll(stances, (s) => `You write one proposal. Read every ${A.dir}/brainstorm-*.md, and ${RECORD} for the direction decided after them. Your stance: ${s.prompt}\nWrite ${A.dir}/proposal-${s.key}.md: the proposal, which brainstorm ideas it takes and drops and why, conflicts between the brainstorms and how you resolve them, how it meets each requirement, and open questions. Return a 150-word summary.`)
  if (written.incomplete.length) return result(written)
  return result({ ...written, ...await review(lenses, `Review the proposals ${stances.map((s) => `${A.dir}/proposal-${s.key}.md`).join(', ')} (the ${A.dir}/brainstorm-*.md files are their background), naming the proposal and section in each target.`) })
}

// ---- design, build: one writing pass, then one review ----
const STAGE = 'the stage named on the "Stage to build now:" line of its "Owner\'s answers" section'
const PLAN = '"Implementation plan — <that stage>"'
const COVERS = 'any change to stored data or interfaces (exactly), the changes by file and function, how it is released and undone, the docs to update, and the test plan (at the levels the project tests at, with the mutation each new assertion must catch)'
const DEPTH = `Answer the questions in the design framework ${FRAMEWORK} at the depth its "Applying it" section sets for the scope of this change`
const CUTS = 'A detail of the owner\'s direction or of an approved design that adds a lot of complexity for little value is left out, recorded with the reason and the simpler alternative, and returned as an open question.'
const APPLY = `Carry out the decisions under the heading "${A.apply}" in ${RECORD}: the session decided there, for each problem, whether it is fixed, designed away, declined or deferred, and how. Do what it decided and nothing it declined or deferred. Where a decision turns out to be wrong once you meet the code, do not work around it: leave that part and return it in not_done with what you found.`
const PLAN_ONLY = `${DESIGN} is approved by the owner: change only its ${PLAN} section, for ${STAGE}. Where another section conflicts with the code or with a decision, leave it and return the conflict as an open question.`

function designTask() {
  if (A.apply) return `You are the designer, revising ${DESIGN}. ${APPLY} ${A.approved ? PLAN_ONLY : 'Keep design.md describing only the design, never its history.'} Give each choice its reason in one clause where it is made. Return a short summary of the whole ${A.approved ? 'plan' : 'design'} as it now stands.`
  if (A.approved) return `You are the designer. ${PLAN_ONLY} ${CONTINUING ? `Revise that section for what the brief now asks for, keeping the decisions the work under "Already on the branch:" embodies; write it fresh when there is none.` : 'Write that section, replacing one of the same title.'} It covers ${COVERS}, for that stage only. Check what the approved sections say about today's code, since it may have moved, and point to them instead of restating them. Keep it implementable by another engineer without guessing. ${CUTS} ${DEPTH}, for what the plan adds. Return a short summary.`
  if (A.new_area) return `You are the designer. Read every brainstorm-*.md and proposal-*.md under ${A.dir}, and ${RECORD}, which records the direction the session chose and which problems with the proposals stand. Write ${DESIGN}: 1. problem and principles (the requirements as design rules); 2. today's behaviour, with the exact data it leaves behind; 3. the design, by component, with its data, its interfaces, sizing, failure and operations, how it is released and undone, and, for an area the design creates, its layout and the exact commands that check it; 4. how we will know it works: the tests and any measurements, and what they cannot show; 5. phasing, each stage with its own success test and the decision it enables, and what is explicitly not built; 6. cost and the owner's time; 7. open questions for the owner, each with a recommendation; 8. alternatives considered and why they lost. Give each choice its reason in one clause where it is made. ${CUTS} ${DEPTH}, inside those sections. Return a 200-word summary.`
  return `You are the designer. Study the code and docs, then ${CONTINUING ? `revise ${DESIGN} for what the brief now asks for, keeping the decisions the work under "Already on the branch:" embodies (write it from the brief and that work when it does not exist), so that it covers` : `write ${DESIGN}:`} the problem, the owner's direction it builds on, ${COVERS}, and every decision with its reason and the rejected alternative. Keep it implementable by another engineer without guessing. ${CUTS} ${DEPTH}, inside those sections. Return a short summary.`
}
function buildTask() {
  const spec = A.approved ? `the ${PLAN} section of ${DESIGN}, for ${STAGE}, and nothing from other stages` : DESIGN
  const task = A.apply
    ? `You are the implementer. The implementation is already in the worktree. ${APPLY} Where a decision changes what is built, bring ${A.approved ? 'the plan section' : DESIGN} to match.`
    : `You are the implementer. Build ${spec}${CONTINUING ? ', continuing the work the brief lists under "Already on the branch:"' : ''}: code, tests and docs, within the allowed paths.`
  return `${task} ${A.approved ? PLAN_ONLY : `Where the design is wrong once you meet the code, fix the design too and report it as a deviation.`} Run targeted tests as you go, mutation-test every new assertion, then run every check listed above in order, one at a time; a check's condition is judged over the whole change. Report the whole build, not this pass: every file changed since ${A.base}, each check's summary line, the mutation result of every new assertion, and the deviations that still stand.`
}
const EDITED = EDITABLE.join(' ')
const buildSubject = (built) => `Review the implementation against ${A.approved ? `the ${PLAN} section of ${DESIGN}, for ${STAGE} (a later stage left unbuilt is not a finding)` : DESIGN} and the brief. The change: run \`git diff ${A.base} --name-status -- ${EDITED}\` and \`git status --porcelain --untracked-files=all -- ${EDITED}\` (\`??\` marks a new file); read a new file whole and any other through \`git diff ${A.base} -- <path>\`. Paths outside those are not part of it.${built ? ` The implementer's report: ${JSON.stringify({ files_changed: built.files_changed, deviations: built.deviations, not_done: built.not_done, mutations: built.mutations })}. A changed path it omits is itself a finding, unless the brief lists it under "Already on the branch:".` : ''}`
const designSubject = A.approved
  ? `Review only the ${PLAN} section of ${DESIGN}, for ${STAGE}, against the rest of that file, the brief and the code. The approved sections are the owner's direction: a decision there is a finding only when a detail of it adds a lot of complexity for little value. Judge what the plan adds against the design framework ${FRAMEWORK}, at the depth its "Applying it" section sets.`
  : `Review ${DESIGN} against the brief and the code. Judge it against the design framework ${FRAMEWORK} for what your lens covers, at the depth its "Applying it" section sets for the scope of this change.`

const building = A.step === 'build'
const lenses = choose(building ? BUILD_LENSES : DESIGN_LENSES, A.lenses, 'lens')
let written = null
if (!A.review_only) {
  phase('Write')
  written = await agent(`${CONTEXT}\n\n${building ? buildTask() : designTask()}${building ? '' : ` Edit nothing but ${DESIGN}.`}`, { label: `${A.step}:${A.apply ? 'revise' : 'write'}`, phase: 'Write', schema: building ? BUILT : WRITTEN })
  // Whatever the writer left behind is unknown, so nothing reviews it.
  if (!written) return result({ incomplete: [`${A.step}: the writer returned nothing`] })
}
const reviewed = await review(lenses, building ? buildSubject(written) : designSubject)
return result({
  ...(written || {}),
  ...reviewed,
  // A check nobody reported did not run.
  ...(building && written ? { missing_checks: (A.checks || []).map((c) => c.name).filter((n) => !written.checks.some((c) => c.name === n)) } : {}),
})
