"""`executor.gates.pending_gate` over events the caller already fetched: the newest
`gate_requested` with no gate-closing event after it. A sibling of test_gates.py, which is at
its line budget."""

from __future__ import annotations

import pytest

from kraft.executor.gates import pending_gate
from kraft.vocab import GATE_CLOSED, GateEvent


@pytest.mark.parametrize("closing", sorted(GATE_CLOSED))
def test_every_gate_closing_event_ends_the_wait_it_follows(closing):
    evts = [
        {"type": GateEvent.REQUESTED, "payload": {"gate": "g"}},
        {"type": closing, "payload": {"gate": "g"}},
    ]
    assert pending_gate(None, "w1", evts) is None
    assert pending_gate(None, "w1", evts[:1]) == "g"
