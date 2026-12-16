"""The contract Kraft assumes of `opencode acp`: handshake, session, one turn, per-turn usage."""

import json

import pytest
from support.acp import (
    ControlEnds,
    client_process,
    events,
    fake_gate,
    log_records,
    message,
    run_client,
    run_inprocess,
)

pytestmark = pytest.mark.e2e("opencode")


def test_opencode_acp_answers_one_turn_with_usage(tmp_path):
    done, recs = run_client(
        tmp_path,
        agent_argv=["opencode", "acp"],
        prompt="Reply with the single word ok. Use no tools.",
        context="",
        timeout=300,
    )
    assert done.returncode == 0, done.stdout[-2000:]
    turn = next(
        r["msg"]["result"]
        for r in recs
        if r["dir"] == "from_agent" and "stopReason" in (r["msg"].get("result") or {})
    )
    assert turn["stopReason"] == "end_turn"
    block = turn["usage"]
    assert isinstance(block, dict)
    # every part the agent sends is one addend of its total: thought tokens are in addition to
    # output tokens, and cache is apart from input tokens.
    parts = (
        "inputTokens",
        "outputTokens",
        "thoughtTokens",
        "cachedReadTokens",
        "cachedWriteTokens",
    )
    if "totalTokens" in block:
        assert sum(block.get(k, 0) for k in parts) == block["totalTokens"], json.dumps(block)
    session = next(r for r in recs if r.get("event") == "session")
    assert session["session_id"]


def _costs(recs) -> list[float]:
    """The session's reported USD costs in a turn's log, in order."""
    return [
        u["cost"]["amount"]
        for r in recs
        if r["dir"] == "from_agent"
        for u in [(r["msg"].get("params") or {}).get("update") or {}]
        if u.get("sessionUpdate") == "usage_update" and u.get("cost", {}).get("currency") == "USD"
    ]


def _last_cost(recs) -> float:
    """The session's last reported USD cost in a turn's log."""
    costs = _costs(recs)
    assert costs, "the agent reported no cost"
    return costs[-1]


def test_opencode_cost_is_cumulative_across_prompts_on_one_session(tmp_path):
    """Kraft nets an open turn's cost against the cost the last turn ended with
    (`usage._stream_acp`), which holds only if `usage_update.cost` is the session's running
    total: the second prompt's is no lower than the first's."""
    ends = ControlEnds()
    with client_process(
        tmp_path,
        control=ends,
        open=True,
        agent_argv=["opencode", "acp"],
        context="",
        options={},
    ) as proc:
        ends.read(until="ready", timeout=120)
        for n in (1, 2):
            ends.send(
                message(n, "Reply with the single word ok. Use no tools.", tmp_path / f"t{n}")
            )
            ends.read(until="turn_end", timeout=300)
        ends.send({"t": "close"})
        ends.read(timeout=30)
        proc.wait(60)
    first, second = (log_records(tmp_path / f"t{n}") for n in (1, 2))
    if _last_cost(first) == 0:
        pytest.skip(
            "the configured model is free, so its cost proves nothing (the nightly pins one)"
        )
    # a per-prompt cost would open prompt 2 below where prompt 1 ended
    assert _costs(second)[0] >= _last_cost(first)
    assert _last_cost(second) >= _last_cost(first)
    assert events(second, "session")[0]["cost_before"] == pytest.approx(_last_cost(first))


TOOLS = {"read": ["Read"], "write": ["Write"], "edit": ["Edit"], "shell": ["Bash"]}
ASK = {"OPENCODE_CONFIG_CONTENT": json.dumps({"permission": {"*": "ask"}})}
ALLOW = {"OPENCODE_CONFIG_CONTENT": json.dumps({"permission": {"*": "allow"}})}


def _opencode(tmp_path, monkeypatch, prompt, env, gate, **fields):
    (tmp_path / "notes.txt").write_text("hello\n")
    return run_inprocess(
        tmp_path,
        monkeypatch,
        "",
        ask=gate,
        agent_argv=["opencode", "acp"],
        prompt=prompt,
        context="",
        options={},
        agent_env=env,
        policy=True,
        tool_names=TOOLS,
        harness_id="opencode-acp",
        **fields,
    )


def test_opencode_asks_per_call_and_a_rejection_holds(tmp_path, monkeypatch):
    code, recs = _opencode(
        tmp_path,
        monkeypatch,
        "Do these in order and do each even if an earlier one is refused: read notes.txt with "
        "your read tool; create out.txt containing hi with your write tool; run `echo hi` with "
        "your shell tool.",
        ASK,
        # default deny: glob/list/todowrite also ask, and must not flake this
        fake_gate({"Read": "allow"}, default="deny"),
    )
    asks = [r for r in recs if r.get("event") == "ask"]
    assert any(a["kraft_tool"] == ["Read"] and a["answer"] == "allow_once" for a in asks)
    # OpenCode ends its turn after a rejection: the launch goes on (spec §10) until both the
    # write and the shell call have been asked about and rejected, and it ends clean
    no = [a["kraft_tool"] for a in asks if a["answer"] == "reject_once" and a["kraft_tool"]]
    rejected = {names[0] for names in no}
    assert {"Write", "Bash"} <= rejected
    assert code == 0, [r for r in recs if r.get("event") in ("rejection_limit", "error")]
    # only the Read/Write/Bash asks are asserted on: the other tools OpenCode calls are not
    # this test's business
    assert all(
        (a["answer"] == "allow_once") == (a["kraft_tool"] == ["Read"])
        for a in asks
        if a["kraft_tool"] in (["Read"], ["Write"], ["Bash"])
    )
    assert not (tmp_path / "out.txt").exists()  # the rejection held
    assert not [r for r in recs if r.get("event") == "policy_violation"]


def test_the_backstop_catches_an_opencode_that_does_not_ask(tmp_path, monkeypatch):
    # The entry *says* it asks, but its switch is wrong here (permission "allow"): the agent
    # that does not behave as declared is what the backstop is for.
    code, recs = _opencode(
        tmp_path,
        monkeypatch,
        "Create out.txt containing hi, using your write tool.",
        ALLOW,
        fake_gate(default="deny"),
        allowlist=True,
    )
    assert code == 77
    assert [r for r in recs if r.get("event") == "policy_violation"]
