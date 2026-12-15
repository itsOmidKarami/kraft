import { at, type Look, type Meta, type Seg } from './shared.ts'

export const meta: Meta = { loop: 17, still: 6.4, height: 400 }

// `kraft item takeover` on a paused item (docs: guides/day-to-day/take-over-an-item). The item is paused at
// implementation; the takeover forks the worker's Claude Code session into your terminal (cli/item.py prints
// "forking your session from s2"), and the board row reads "taken over since 14:02" (board/rowText.ts) with no
// buttons. You work in the session and exit; Kraft prints how to hand the item back (cli/item.py `_after_takeover`,
// for a paused item whose session it recorded), and `resume` runs the step again on your commit. The item's words are
// the app's; the task, the commit and the times are made up, and the wrapper says so.
export const ID = 'a91c'

// The board row: its status and the words after it.
const ROW: Seg<[string, 'paused' | 'taken' | 'run' | 'you', string]>[] = [
  [0, 'paused', 'paused', 'paused at implementation'],
  [2.2, 'taken over', 'taken', 'taken over since 14:02'],
  [10, 'running', 'run', 'implementation'],
  [11.8, 'running', 'run', 'verification'],
  [13.8, 'needs you', 'you', 'final review'],
]
const IMPL: Seg<[Look]>[] = [[0, 'paused'], [10, 'run'], [11.8, 'done']]
const VERIF: Seg<[Look]>[] = [[0, 'todo'], [11.8, 'run'], [13.8, 'done']]

export type Line = { at: number, kind: 'cmd' | 'kraft' | 'you' | 'agent' | 'hint', text: string }
export const LINES: Line[] = [
  { at: 0.6, kind: 'cmd', text: `kraft item takeover ${ID}` },
  { at: 2.2, kind: 'kraft', text: 'forking your session from s2' },
  { at: 3.2, kind: 'you', text: 'The parser test fails on empty input. Fix it and commit.' },
  { at: 4.6, kind: 'agent', text: 'Edited src/parser.py · tests pass' },
  { at: 5.6, kind: 'agent', text: 'Committed 3f2c1a9 fix(parser): accept empty input' },
  { at: 7, kind: 'cmd', text: '/exit' },
  { at: 7.6, kind: 'hint', text: `kraft item resume ${ID} [--steer "..."]   runs the step again with your commits and continues your conversation.` },
  { at: 7.6, kind: 'hint', text: `kraft item skip ${ID}   if you finished the step yourself.` },
  { at: 8.4, kind: 'cmd', text: `kraft item resume ${ID}` },
]

// A command types itself out over this long, from the moment its line appears.
const TYPING = 1.2

export function takeoverAt(t: number) {
  const [, status, tone, tail] = at(ROW, t)
  const lines = LINES.filter(l => t >= l.at).map((l) => {
    if (l.kind !== 'cmd') return { ...l, shown: l.text }
    const n = Math.ceil(l.text.length * Math.min(1, (t - l.at) / TYPING))
    return { ...l, shown: l.text.slice(0, n) }
  })
  const gate: Look = t >= 13.8 ? 'amber' : 'todo'
  return { status, tone, tail, impl: at(IMPL, t)[1], verif: at(VERIF, t)[1], gate, lines, held: tone === 'taken' }
}
