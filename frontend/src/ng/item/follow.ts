import type { ChainNode } from "../../types";
import { visitAt } from "./barLayout";
import { findNode } from "./cursor";
import type { Mark, Timeline, Whole } from "./timeline";

/** A slice group's body node is `slices.implementation`: the focused view follows the group (`slices`). */
export const topOf = (id: string) => id.split(".")[0];

/** The node the focused view stands on at frame `f` (Omid's rule): the gate waiting then, else the node being visited,
 *  else the last one visited before ("a folded stretch: stay on the last node the item was in"), else `stay`. Only nodes
 *  the frame's own chain has count. A lookup over the server's timeline; no status rule. */
export function followNode(tl: Timeline, f: Whole, stay?: string): string | undefined {
  const nodes = (f.chain?.nodes ?? []) as ChainNode[];
  const known = (id: string | null | undefined) => (id && findNode(nodes, topOf(id)) ? topOf(id) : undefined);
  const last = [...tl.visits].reverse().find((v) => v.start_seq <= f.seq);
  return known(f.pending_gate) ?? known(visitAt(tl, f.seq)?.node_id) ?? known(last?.node_id) ?? known(stay);
}

/** A mark of the node's own step tasks. The fix loop's repair, an escalation turn and a gate's reviewer are marks too, but
 *  the repair carries the round it leads into (so the first mark of round index n - 1 can be the repair, which ran before
 *  round n began), and none of the three is where a round's own tasks begin. */
const ownTask = (m: Mark, node: string) => m.node_id === node && !/(^|\.)(fix_loop|escalation|auto_review)(\.|$)/.test(m.hook_point ?? "");

/** The first frame of a run of `node` the pickers name: its pass (the node's first visit for pass 1, else the first frame
 *  that lists that many passes), its fix-loop round inside that pass (the first task of the node's own with
 *  `round === n - 1`, the index the graphs use), or a gate's round (the first frame that lists that many). Undefined when
 *  the timeline holds no such run. */
export function runStart(frames: Whole[], tl: Timeline, node: string, pick: { pass?: number; round?: number; gateRound?: number }): Whole | undefined {
  const at = (seq: number) => frames.find((x) => x.seq >= seq);
  if (pick.gateRound) return frames.find((x) => ((x.gate_rounds?.[node] as unknown[] | undefined)?.length ?? 0) >= pick.gateRound!);
  const pass = pick.pass ?? 1;
  const first = tl.visits.find((v) => v.node_id === node);
  const passStart = pass <= 1 ? (first ? at(first.start_seq) : undefined) : frames.find((x) => ((x.node_passes?.[node] as unknown[] | undefined)?.length ?? 0) >= pass);
  if (!passStart) return undefined;
  if (!pick.round || pick.round <= 1) return passStart;
  const mark = tl.visits.flatMap((v) => v.marks).find((m) => ownTask(m, node) && m.round === pick.round! - 1 && m.start_seq >= passStart.seq);
  return mark ? at(mark.start_seq) : passStart;
}

/** The address shows what `settle` wrote a beat late (navigation runs in a transition): with fast key repeats it can show
 *  an older `at` after the bar has written a newer one, and the address-to-moment effect would pull the moment back. A value
 *  the bar itself wrote and the address has not shown yet is an echo; `rest` is what is still in flight. */
export function echoOf(wrote: readonly (number | undefined)[], at: number | undefined): { echo: boolean; rest: (number | undefined)[] } {
  const i = wrote.indexOf(at);
  return i < 0 ? { echo: false, rest: [...wrote] } : { echo: true, rest: wrote.slice(i + 1) };
}
