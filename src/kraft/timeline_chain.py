"""The chain an item ran, as it stood at each event, and the gaps and changes that come with it.

A *change* is a write that replaced the chain the item runs: a retry's fork (`run_forks`, which
applies to events with `seq > after_seq`), a `chain_revised`, a `sandbox_reread`, or one that
recorded nothing of the chain it replaced (`chain_spliced`, outside today's vocabulary;
`chain_template_changed` and `attachments_changed`, which record only ids and kinds). The log
between two changes is a *span* with one chain. Pure: rows in, dicts out."""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from functools import lru_cache

from kraft import store
from kraft.vocab import ChainEvent, GateEvent, SandboxEvent, SettingsEvent

CHAIN_SPLICED = "chain_spliced"  # 92 old items; no longer in any vocabulary

NOTES = {
    "chain_not_recorded": (
        "The chain before this change wasn't recorded, so this stretch shows the chain as it was "
        "afterwards."
    ),
    "chain_partly_reconstructed": (
        "The chain before this revision is rebuilt from the changes it recorded (node order, "
        "added and removed nodes). Anything else is taken from the later chain."
    ),
    "node_overrides_unrecorded": (
        "The node overrides before their first change in this log aren't recorded; this stretch "
        "shows none."
    ),
    "policy_override_unrecorded": (
        "The policy override before its first change in this log isn't recorded; this stretch "
        "shows none."
    ),
    "agent_overrides_unrecorded": (
        "The agent overrides before their first change in this log aren't recorded; this stretch "
        "shows none."
    ),
    "status_inferred": (
        "The log doesn't name the item's status after this event, so it is worked out from its "
        "status before it."
    ),
}

_UNRECORDED = (
    CHAIN_SPLICED,
    SettingsEvent.CHAIN_TEMPLATE_CHANGED,
    SettingsEvent.ATTACHMENTS_CHANGED,
)
_KIND = {"fork": "fork", "revised": "revision", "sandbox": "reread", "spliced": "unrecorded"}


@dataclass(frozen=True)
class Span:
    seq: int  # the chain applies to events whose `seq` is at or after this
    chain: dict  # `store.chain_view` shape


class History:
    """The spans of one item (`spans[0].seq` is 0), the gaps found while building them, and its
    chain changes."""

    def __init__(self, spans: list[Span], gaps: list[dict], changes: Sequence[dict] = ()):
        self.spans = spans
        self.gaps = gaps
        self.changes = list(changes)
        self._starts = [s.seq for s in spans]  # once: `at` runs for every event

    def at(self, seq: int) -> Span:
        return self.spans[max(bisect_right(self._starts, seq) - 1, 0)]

    def rank(self, node: str, seq: int) -> int:
        """`node`'s place in the chain as it stood at `seq`; past the end when it was not in it."""
        nodes = self.at(seq).chain.get("nodes") or []
        return next((i for i, n in enumerate(nodes) if n["id"] == node), len(nodes))


def single(chain: dict) -> History:
    return History([Span(0, chain)], [])


@lru_cache(maxsize=64)
def view_of(raw: str | None) -> dict | None:
    """`store.chain_view` of one chain's JSON text; None when it is absent or unreadable.
    Memoised by text (a fork's copy is read for two changes), so the result is shared with every
    frame that holds it: never mutate a view."""
    if not raw:
        return None
    from kraft.templates.library import TemplateLibraryError
    from kraft.templates.models import MaterializedChain  # heavy: only when a chain is read

    try:
        return store.chain_view(None, MaterializedChain.from_json(raw))
    except (TemplateLibraryError, ValueError, TypeError, KeyError):
        return None


@dataclass(frozen=True)
class Log:
    """An item's events as gaps and changes name them: `seqs` and `stamps` (`created_at`), oldest
    first, and the place of each `run_forked` event by the fork it records."""

    seqs: list[int]
    stamps: list[str]
    forked: dict[str, int] = field(default_factory=dict)  # fork id -> position in `seqs`

    @classmethod
    def of(cls, evs: Sequence[Mapping]) -> Log:
        forked = {
            e["payload"]["fork"]: n
            for n, e in enumerate(evs)
            if e["type"] == ChainEvent.RUN_FORKED and e["payload"].get("fork")
        }
        return cls([e["seq"] for e in evs], [e["created_at"] for e in evs], forked)

    def span(self, start: int, end: int) -> dict | None:
        """The events with `start <= seq < end` as one span, or None when none falls there. It
        ends where `_spans` ends a visit: at the event after the last one covered (all `None` at
        the end of the log)."""
        lo, hi = bisect_left(self.seqs, start), bisect_left(self.seqs, end)
        if lo >= hi:
            return None
        more = hi < len(self.seqs)
        return {
            "start": self.stamps[lo],
            "end": self.stamps[hi] if more else None,
            "start_seq": self.seqs[lo],
            "end_seq": self.seqs[hi] if more else None,
            "start_index": lo + 1,
            "end_index": hi + 1 if more else None,
        }

    def change(self, change: Mapping) -> dict | None:
        """`{kind, seq, index, at}` of the first event at or after the change's `at` (a fork's
        first event is after its `after_seq`). A fork the log holds no later event for is read
        from its own `run_forked` event, so a retry always has its mark; None when the log has
        neither."""
        lo = bisect_left(self.seqs, change["at"])
        if lo >= len(self.seqs):
            lo = self.forked.get(change.get("id"), -1)
            if lo < 0:
                return None
        return {
            "kind": _KIND[change["kind"]],
            "seq": self.seqs[lo],
            "index": lo + 1,
            "at": self.stamps[lo],
        }


def gap(kind: str, span: dict | None) -> dict | None:
    return None if span is None else {"kind": kind, "note": NOTES[kind], **span}


def _changes(forks: Sequence, evs: Sequence[Mapping]) -> list[dict]:
    out: list[dict] = [
        {
            "at": f.after_seq + 1,
            "kind": "fork",
            "chain": f.materialized_chain,
            "id": getattr(f, "id", None),
            "override": bool(getattr(f, "override", None)),
        }
        for f in forks
    ]
    for e in evs:
        t, p = e["type"], e["payload"]
        if t == GateEvent.CHAIN_REVISED:
            out.append(
                {
                    "at": e["seq"],
                    "kind": "revised",
                    "replaced": p.get("replaced"),
                    "diff": p.get("diff"),
                }
            )
        elif t == SandboxEvent.REREAD:
            was = p.get("replaced")
            text = (
                (was.get("run_chain") or was.get("materialized_chain"))
                if isinstance(was, dict)
                else None
            )
            out.append({"at": e["seq"], "kind": "sandbox", "replaced": text})
        elif t in _UNRECORDED:
            out.append({"at": e["seq"], "kind": "spliced"})
    return sorted(
        out, key=lambda c: c["at"]
    )  # stable: a fork sorts before a write at its first seq


#: A node the log names but whose body it does not hold: drawn by name, with no steps inside.
_STUB = {
    "kind": None, "nodes": None, "unforked": None, "steps": None, "gate_after": None,
    "reject_to": None, "fix_loop": None, "auto_escalate": None, "on_failure": None,
    "covered_by": None, "artifact": None, "icon": None,
}  # fmt: skip


def _undone(after: dict, diff: Sequence) -> dict | None:
    """`after` with its nodes as the revision's `diff` lines say they were: `  id` kept, `- id`
    removed (it was there), `+ id` added (it was not). A `~` line (a policy or task field value)
    changes nothing a chain view holds. None when the diff names no node. A view is shared, so
    this builds new dicts and never changes `after`."""
    kept = {n["id"]: n for n in after.get("nodes") or []}
    nodes = [
        kept.get(line[2:]) or {"id": line[2:], **_STUB, "tasks": []}
        for line in diff
        if isinstance(line, str) and line[:2] in ("  ", "- ")
    ]
    return {**after, "nodes": nodes} if nodes else None


def _undo(change: Mapping, after: dict) -> tuple[dict, str | None]:
    """The chain before a write that recorded none, from the chain after it, and the gap kind it
    leaves. A revision's `diff` undoes node order and added and removed nodes, nothing else: when
    that gives the later chain's nodes in the same order the view is exact and there is no gap;
    any other write leaves the later chain and a `chain_not_recorded` gap."""
    diff = change.get("diff") if change["kind"] == "revised" else None
    if isinstance(diff, list) and (undone := _undone(after, diff)) is not None:
        if [n["id"] for n in undone["nodes"]] == [n["id"] for n in after.get("nodes") or []]:
            return after, None
        return undone, "chain_partly_reconstructed"
    return after, "chain_not_recorded"


def _before(change: Mapping, previous: Mapping | None, intake_raw: str | None) -> dict | None:
    """The chain before `change`, when something recorded it; None when nothing did. A revision or
    a reread says what it replaced, and that wins. Right after a fork, the fork's copy is the chain.
    A fork's own copy is the chain before it only when the retry changed nothing: with an override
    the copy has the override written in, so the chain before the first fork is the intake
    column's, and after a write that is not a fork it is not recorded."""
    if change["kind"] in ("revised", "sandbox") and (was := view_of(change.get("replaced"))):
        return was
    if previous is not None and previous["kind"] == "fork":
        return view_of(previous["chain"])
    if change["kind"] != "fork":
        return None
    if not change["override"]:
        return view_of(change["chain"])
    return view_of(intake_raw) if previous is None else None


def history(
    *,
    current: dict,
    current_raw: str | None,
    forks: Sequence,
    evs: Sequence[Mapping],
    intake_raw: str | None = None,
) -> History:
    """The chain at each event. `current` is the item's chain now (`store.chain_view(row)`),
    `current_raw` the JSON text of the column it came from (`run_chain` else `materialized_chain`)
    and `intake_raw` the intake column's (`materialized_chain`), the chain before a first retry that
    carried an override. A legacy row has none of them (all 92 items a splice touched are such
    rows), and its chain is `current` for every stretch no fork or recorded write says otherwise:
    a write that recorded nothing still leaves its gap and its change. The gaps come out oldest
    first."""
    changes = _changes(forks, evs)
    if not changes:
        return single(current)
    log = Log.of(evs)
    n = len(changes)
    # chains[j]: the span before change j; chains[n]: after the last
    chains: list[dict] = [current] * (n + 1)
    gaps: list[dict] = []
    for j in range(n - 1, -1, -1):
        c = changes[j]
        before = _before(c, changes[j - 1] if j else None, intake_raw)
        if before is None:
            before, kind = _undo(c, chains[j + 1])
            start = changes[j - 1]["at"] if j > 0 else 0
            if kind and (g := gap(kind, log.span(start, c["at"]))):
                gaps.append(g)
        chains[j] = before
    spans = [Span(0, chains[0])] + [Span(changes[j]["at"], chains[j + 1]) for j in range(n)]
    marks = [m for c in changes if (m := log.change(c)) is not None]
    return History(spans, gaps[::-1], marks)  # found last first
