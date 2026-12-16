"""The conformance probe's `rawInput stable` check: a person's allow is bound to the input the ask
showed, so an agent that rewrites it between the ask and the run must keep asks off."""

from __future__ import annotations

import asyncio
import json

import pytest
from support.acp import PROBE_CALLS, probe_entry

from kraft.acp import conformance

FAKE_ENV = ("KRAFT_FAKE_ACP", "KRAFT_FAKE_ACP_CALLS", "KRAFT_FAKE_ACP_RECORD")
DRIFT = {"path": "probe-out.txt", "mode": "0644"}  # a default the agent added on the way


def _probe(monkeypatch, calls, **entry):
    monkeypatch.setenv("KRAFT_FAKE_ACP", "")
    monkeypatch.setenv("KRAFT_FAKE_ACP_CALLS", json.dumps(calls))
    return asyncio.run(
        conformance.run(probe_entry(**entry), env_passthrough=FAKE_ENV, timeout_s=60)
    )


@pytest.mark.parametrize(
    ("ran", "entry", "stable", "mismatch", "note"),
    [
        (None, {}, True, False, False),
        (DRIFT, {}, False, True, False),
        (DRIFT, {"asks": False}, False, False, True),
    ],
    ids=["stable", "drifts-and-asks-are-on", "drifts-and-the-entry-keeps-asks-off"],
)
def test_the_probe_reports_whether_rawinput_survives_from_the_ask_to_the_run(
    monkeypatch, ran, entry, stable, mismatch, note
):
    calls = [PROBE_CALLS[0], {**PROBE_CALLS[1], **({"ran_input": ran} if ran else {})}]
    got = _probe(monkeypatch, [*calls, PROBE_CALLS[2]], **entry)

    assert [c.input_stable for c in got.calls] == [True, stable, True]
    assert any("set `asks: false`" in m for m in got.mismatches) is mismatch
    assert any("keeps asks off" in n for n in got.notes) is note
    assert f"rawInput stable between ask and run: {'yes' if stable else 'NO'}" in (
        conformance.render(got)
    )


@pytest.mark.parametrize(("entry", "asks"), [({}, True), ({"asks": False}, False)])
def test_an_entrys_asks_switch_reaches_the_launch_spec(tmp_path, entry, asks):
    from kraft.acp import launch

    h = probe_entry(**entry)
    spec = launch.spec_for(
        h,
        agent_argv=["x"],
        cwd=tmp_path,
        prompt="p",
        context="",
        result_path=tmp_path / "r.json",
    )
    assert spec.asks is asks
