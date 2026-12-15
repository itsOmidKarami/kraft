import { at, type Meta, type Seg } from './shared.ts'

export const meta: Meta = { loop: 15, still: 10.4, height: 362 }

// One turn of an ACP session (docs: reference/harnesses/harness-files, "How a tool limit is held over ACP"). Kraft's
// client starts the agent and learns what it offers at `initialize`, then sends the task. With `asks_everything` the
// agent asks before every tool call; Kraft names the tool through the entry's `tool_names` (shell is Bash) and its
// permission gate answers by the task's policy, only ever `allow_once` or `reject_once`. The agent reports tokens and
// cost (`reports: [tokens, cost]`), which count against the item's cap (config/policy.yaml: $10 a work item). The
// file, the tests and the cost are made up; the wrapper says so.
export type Row = {
  at: number
  dir: 'out' | 'in'
  method: string
  detail: string
  // An ask: the tool as Kraft names it, and the gate's answer, given `answer` seconds after the ask arrives.
  ask?: { tool: string, verdict: 'allow_once' | 'reject_once', why: string }
}

const ANSWER = 0.9
export const ROWS: Row[] = [
  { at: 0.4, dir: 'out', method: 'initialize', detail: '' },
  { at: 1.1, dir: 'in', method: 'initialize', detail: 'offers model · resume' },
  { at: 2, dir: 'out', method: 'session/prompt', detail: 'implement task 3' },
  { at: 3.2, dir: 'in', method: 'request_permission', detail: 'read src/parser.py', ask: { tool: 'Read', verdict: 'allow_once', why: 'allowed' } },
  { at: 5, dir: 'in', method: 'request_permission', detail: 'shell npm test', ask: { tool: 'Bash', verdict: 'allow_once', why: 'allowed' } },
  { at: 6.8, dir: 'in', method: 'request_permission', detail: 'webfetch docs.example.com', ask: { tool: 'WebFetch', verdict: 'reject_once', why: 'deny_tools' } },
  { at: 8.8, dir: 'in', method: 'usage_update', detail: '15.8k tokens · $0.04' },
  { at: 10, dir: 'in', method: 'stopReason', detail: 'end_turn' },
]

const COST: Seg<[number]>[] = [[0, 0], [8.8, 0.04]]

export function acpAt(t: number) {
  const rows = ROWS.filter(r => t >= r.at).map((r) => {
    const answered = r.ask && t >= r.at + ANSWER
    return { ...r, answer: r.ask ? (answered ? r.ask.verdict : 'asking') : '' }
  })
  // The gate is at work while an ask waits for its answer.
  const asking = rows.some(r => r.answer === 'asking')
  const agent = t < 0.4 ? 'todo' : t >= 10 ? 'done' : 'run'
  return { rows, asking, agent, cost: at(COST, t)[1] }
}
