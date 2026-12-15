import { at, type Look, type Meta, type Seg } from './shared.ts'

export const meta: Meta = { loop: 17, still: 6.4, height: 400 }

// `kraft item takeover` on a paused item (docs: guides/day-to-day/take-over-an-item). The item is paused at
// implementation; the takeover forks the worker's Claude Code session into your terminal (cli/item.py prints
// "forking your session from s2"), and while you hold it the board row reads "taken over since 14:02"
// (board/rowText.ts), in the warn tone (item/status.ts), and its node "taken over" (item/graph.ts). When you exit,
// Kraft frees the item first, so it is paused again, then prints how to hand it back (cli/item.py `_after_takeover`,
// for a paused item whose session it recorded); `resume` runs the step again on your commit, and the chain goes on
// to the final review's gate ("approve final review"). The item's words are the app's; the task, the commit and the
// times are made up, and the line under the animation says so.
export const ID = 'a91c'

// A command types itself out over this long, from the moment its line appears.
export const TYPING = 1.2

export type Line = { at: number, kind: 'cmd' | 'kraft' | 'you' | 'agent' | 'hint', text: string }
const EXIT = 7
const FREED = EXIT + TYPING + 0.2
const RESUME = FREED + 0.8
const RUNS = RESUME + TYPING + 0.3
export const LINES: Line[] = [
  { at: 0.6, kind: 'cmd', text: `kraft item takeover ${ID}` },
  { at: 2.2, kind: 'kraft', text: 'forking your session from s2' },
  { at: 3.2, kind: 'you', text: 'The parser test fails on empty input. Fix it and commit.' },
  { at: 4.6, kind: 'agent', text: 'Edited src/parser.py · tests pass' },
  { at: 5.6, kind: 'agent', text: 'Committed 3f2c1a9 fix(parser): accept empty input' },
  { at: EXIT, kind: 'cmd', text: '/exit' },
  { at: FREED, kind: 'hint', text: `kraft item resume ${ID} [--steer "..."]   runs the step again with your commits and continues your conversation.` },
  { at: FREED, kind: 'hint', text: `kraft item skip ${ID}   if you finished the step yourself.` },
  { at: RESUME, kind: 'cmd', text: `kraft item resume ${ID}` },
]

// The board row: its status, its tone and the words after it.
const ROW: Seg<[string, 'paused' | 'taken' | 'run' | 'you', string]>[] = [
  [0, 'paused', 'paused', 'paused at implementation'],
  [2.2, 'taken over', 'taken', 'taken over since 14:02'],
  [FREED, 'paused', 'paused', 'paused at implementation'],
  [RUNS, 'running', 'run', 'implementation'],
  [RUNS + 1.8, 'running', 'run', 'verification'],
  [RUNS + 3.6, 'needs you', 'you', 'approve final review'],
]
const IMPL: Seg<[Look]>[] = [[0, 'paused'], [RUNS, 'run'], [RUNS + 1.8, 'done']]
const VERIF: Seg<[Look]>[] = [[0, 'todo'], [RUNS + 1.8, 'run'], [RUNS + 3.6, 'done']]

export function takeoverAt(t: number) {
  const [, status, tone, tail] = at(ROW, t)
  const lines = LINES.filter(l => t >= l.at).map((l) => {
    if (l.kind !== 'cmd') return { ...l, shown: l.text }
    const n = Math.floor(l.text.length * Math.min(1, (t - l.at) / TYPING))
    return { ...l, shown: l.text.slice(0, n) }
  })
  const gate: Look = t >= RUNS + 3.6 ? 'amber' : 'todo'
  return { status, tone, tail, impl: at(IMPL, t)[1], verif: at(VERIF, t)[1], gate, lines, held: tone === 'taken' }
}
