import { at, type Meta, type Seg } from './shared.ts'

export const meta: Meta = { loop: 15, still: 10.6, height: 362 }

// One turn of an ACP session (docs: reference/harnesses/harness-files, "ACP entries" and "How a tool limit is held
// over ACP"; method names from acp/client.py). Kraft's client starts the agent with `initialize`, opens a session with
// `session/new`, which answers with its config options, and sends the task with `session/prompt`. With
// `asks_everything` the agent sends `session/request_permission` before every tool call; Kraft names the tool through
// the entry's `tool_names` (shell is Bash) and its permission gate answers by the task's policy, only ever
// `allow_once` or `reject_once`. OpenCode ends its turn when a tool is rejected, so Kraft prompts the same session
// again, saying the tool isn't available. Cost comes in a `session/update` (`usage_update`), tokens in the
// `session/prompt` result's `usage`, and both count against the item's caps (config/policy.yaml: $10 a work item).
// The file, the tests and the numbers are made up; the line under the animation says so.

// What the task's policy denies: the Kraft card shows it, and the gate rejects it.
export const DENY = 'WebFetch'

export type Row = {
  at: number
  dir: 'out' | 'in'
  method: string
  detail: string
  // An ask: the tool as Kraft names it, and the gate's answer, given ANSWER seconds after the ask arrives.
  ask?: { tool: string, verdict: 'allow_once' | 'reject_once' }
}

export const ANSWER = 0.9
export const ROWS: Row[] = [
  { at: 0.3, dir: 'out', method: 'initialize', detail: '' },
  { at: 0.9, dir: 'out', method: 'session/new', detail: '' },
  { at: 1.4, dir: 'in', method: 'session/new result', detail: 'config: model' },
  { at: 2, dir: 'out', method: 'session/prompt', detail: 'implement task 3' },
  { at: 3, dir: 'in', method: 'session/request_permission', detail: 'read src/parser.py', ask: { tool: 'Read', verdict: 'allow_once' } },
  { at: 4.5, dir: 'in', method: 'session/request_permission', detail: 'shell npm test', ask: { tool: 'Bash', verdict: 'allow_once' } },
  { at: 6, dir: 'in', method: 'session/request_permission', detail: 'webfetch docs.example.com', ask: { tool: DENY, verdict: 'reject_once' } },
  { at: 7.3, dir: 'in', method: 'session/prompt result', detail: 'end_turn' },
  { at: 7.9, dir: 'out', method: 'session/prompt', detail: `${DENY} isn't available` },
  { at: 9, dir: 'in', method: 'session/update', detail: 'usage_update · $0.04' },
  { at: 10, dir: 'in', method: 'session/prompt result', detail: 'end_turn · 15.8k tokens' },
]

const COST: Seg<[number]>[] = [[0, 0], [9, 0.04]]

export function acpAt(t: number) {
  const rows = ROWS.filter(r => t >= r.at).map(r => ({
    ...r,
    answer: r.ask ? (t >= r.at + ANSWER ? r.ask.verdict : 'asking') : '',
  }))
  const asking = rows.some(r => r.answer === 'asking')
  const agent = t < 0.3 ? 'todo' : t >= 10 ? 'done' : 'run'
  return { rows, asking, agent, cost: at(COST, t)[1] }
}
