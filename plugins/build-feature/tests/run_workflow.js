// Runs one workflow script with stubbed agents: node run_workflow.js <script> <scenario.json>
// scenario: { args, replies: [[label regex, reply or null], ...] }, first match wins; a list under `sequence` is consumed one reply per call.
// Prints { result, error, calls: [{label, prompt}] }.
const fs = require('fs')
const [script, scenarioPath] = process.argv.slice(2)
const { args, replies } = JSON.parse(fs.readFileSync(scenarioPath, 'utf8'))
const source = fs.readFileSync(script, 'utf8').replace('export const meta', 'const meta')
const calls = []
const agent = async (prompt, opts = {}) => {
  calls.push({ label: opts.label, prompt })
  for (const entry of replies) {
    if (!new RegExp(entry[0]).test(opts.label)) continue
    const reply = entry[1]
    return reply && reply.sequence ? reply.sequence.shift() : reply
  }
  throw new Error(`no stubbed reply for ${opts.label}`)
}
const parallel = (thunks) => Promise.all(thunks.map((t) => t().catch(() => null)))
const AsyncFunction = (async () => {}).constructor
new AsyncFunction('args', 'agent', 'parallel', 'phase', 'log', source)(args, agent, parallel, () => {}, () => {})
  .then((result) => ({ result }), (e) => ({ error: e.message }))
  .then((out) => console.log(JSON.stringify({ ...out, calls })))
