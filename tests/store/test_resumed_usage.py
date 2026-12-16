"""A session that resumes an earlier one's CLI session records only its own
spend (Kraft-s7c04.62). The CLI reports cost, and `modelUsage` tokens,
cumulatively over every invocation of one session id, so the resumed row's
envelope repeats what the rows before it already recorded."""

from __future__ import annotations

import json

import pytest
from support.store_fixtures import mk_item

from kraft import store
from kraft import usage as _usage


@pytest.fixture
async def database(database):
    await mk_item(database)
    return database


def _log(path, cli: str | None, *envelopes: dict) -> str:
    lines = [{"type": "system", "subtype": "init", "session_id": cli}] if cli else []
    lines += [{"type": "result", "session_id": cli, **e} for e in envelopes]
    path.write_text("".join(json.dumps(line) + "\n" for line in lines))
    return str(path)


def _envelope(own_in, own_out, total_in, total_out, cost):
    """`usage` is this invocation's; `modelUsage` and the cost are the CLI
    session's running totals."""
    env = {
        "usage": {"input_tokens": own_in, "output_tokens": own_out},
        "modelUsage": {"claude-opus-5": {"inputTokens": total_in, "outputTokens": total_out}},
    }
    return env | ({"total_cost_usd": cost} if cost is not None else {})


async def _turn(
    database, tmp_path, sid, cli, *envelopes, hook="implementation.main.build", paused=False
):
    """One session on `hook`, exited through the real usage reader -- after an
    operator paused it, when `paused`."""
    log = _log(tmp_path / f"{sid}.log", cli, *envelopes)
    await database.write(
        lambda c: store.create_session(
            c,
            id=sid,
            work_item_id="w1",
            node_id="implementation",
            hook_point=hook,
            log_path=log,
            result_path=str(tmp_path / f"{sid}.json"),
        )
    )
    if paused:
        await database.write(lambda c: store.pause_work_item(c, "w1", [sid]))
    seen = _usage.read(tmp_path / f"{sid}.log", tmp_path / f"{sid}.json", "claude-stream-json")
    await database.write(
        lambda c: store.session_exited(c, sid, "done", None, seen, work_item_id="w1")
    )


def _spent(database, sid):
    row = database.read(
        lambda c: c.execute(
            "SELECT tokens_in, tokens_out, cost_usd FROM worker_sessions WHERE id = ?", (sid,)
        ).fetchone()
    )
    return row["tokens_in"], row["tokens_out"], row["cost_usd"]


async def test_a_resumed_session_records_only_what_it_spent_itself(database, tmp_path):
    """`a-resumed-cli-session-is-counted-once`: the task spent $1.00 and 120
    input tokens before a pause, was resumed and paused again at $1.30 and 150
    for the whole CLI session, and finished at $1.50 and 170. Each row records
    its own share, and the item's rollup is the CLI session's total, not
    $3.80."""
    await _turn(database, tmp_path, "a", "cli-x", _envelope(0, 0, 120, 12, 1.00), paused=True)
    await _turn(database, tmp_path, "b", "cli-x", _envelope(0, 0, 150, 15, 1.30), paused=True)
    await _turn(database, tmp_path, "c", "cli-x", _envelope(20, 2, 170, 17, 1.50))

    assert _spent(database, "b") == (30, 3, pytest.approx(0.30))
    assert _spent(database, "c") == (20, 2, pytest.approx(0.20))
    total = database.read(lambda c: store.usage_rollup(c, "w1"))["total"]
    assert (total["tokens_in"], total["tokens_out"]) == (170, 17)
    assert total["cost_usd"] == pytest.approx(1.50)
    assert total["cost_complete"] is True


async def test_a_resumed_escalation_turn_skips_a_refused_turn_between(database, tmp_path):
    """Escalation turns resume one CLI session turn after turn; a turn refused
    before launch (no CLI session in its log) sits between them and must not
    hide the turn the next one resumed."""
    esc = {"hook": "escalation"}
    await _turn(database, tmp_path, "t1", "cli-x", _envelope(40, 4, 40, 4, 0.40), **esc)
    await _turn(database, tmp_path, "t2", None, **esc)
    await _turn(database, tmp_path, "t3", "cli-x", _envelope(10, 1, 50, 5, 0.55), **esc)

    assert _spent(database, "t3") == (10, 1, pytest.approx(0.15))


async def test_an_unknown_earlier_cost_leaves_the_resumed_cost_unknown(database, tmp_path):
    """Unknown cost is never free: the paused turn flushed no envelope, so
    what the resumed one added cannot be told apart from what came before,
    and the rollup says it is a floor."""
    await _turn(database, tmp_path, "a", "cli-x")
    await _turn(database, tmp_path, "b", "cli-x", _envelope(30, 3, 150, 15, 1.30))

    assert _spent(database, "b")[2] is None
    assert database.read(lambda c: store.usage_rollup(c, "w1"))["total"]["cost_complete"] is False


async def test_a_paused_estimate_is_not_doubled_by_a_resumed_reset(database, tmp_path):
    """Kraft-wz83s review round 2: pausing a running session now leaves an
    estimate on the row (round 1's `_settle_cost`). Resuming that session must
    not price the same spend again off the CLI session's *cumulative* tokens
    when the paused turn's own log carries no envelope to net the resume
    against -- `net_of_earlier`'s `netting_failed` -- or the item's rollup
    counts that spend twice: once in the paused row's estimate, again in the
    resumed row's."""
    log_a = _log(tmp_path / "a.log", "cli-x")  # init only: no result envelope ever lands
    await database.write(
        lambda c: store.create_session(
            c,
            id="a",
            work_item_id="w1",
            node_id="implementation",
            hook_point="implementation.main.build",
            log_path=log_a,
            result_path=str(tmp_path / "a.json"),
        )
    )
    await database.write(lambda c: store.session_running(c, "a", 1, 1.0, work_item_id="w1"))
    # claude-opus-5: $5/M input (prices.json) -- 100,000 input tokens is $0.50.
    await database.write(
        lambda c: store.session_progress(
            c,
            "a",
            _usage.Usage(tokens_in=100_000, tokens_out=None, model="claude-opus-5"),
            work_item_id="w1",
        )
    )
    await database.write(lambda c: store.pause_work_item(c, "w1", ["a"]))
    seen_a = _usage.read(tmp_path / "a.log", tmp_path / "a.json", "claude-stream-json")
    assert seen_a is None  # no envelope at all -- the live tick's numbers stand
    await database.write(
        lambda c: store.session_exited(c, "a", "failed", None, seen_a, work_item_id="w1")
    )

    a_cost, a_estimated = database.read(
        lambda c: c.execute(
            "SELECT cost_usd, cost_estimated FROM worker_sessions WHERE id = 'a'"
        ).fetchone()
    )
    assert a_cost == pytest.approx(0.5)
    assert a_estimated == 1

    # The resume: an envelope carrying the whole CLI session's cumulative
    # totals, but "a"'s log has nothing for the netting to subtract.
    await _turn(database, tmp_path, "b", "cli-x", _envelope(30, 3, 150_000, 15, None))
    assert _spent(database, "b")[2] is None

    total = database.read(lambda c: store.usage_rollup(c, "w1"))["total"]
    # Only "a"'s estimate counts. Before this fix, "b" priced its cumulative
    # 150,000 input tokens on top of it: 0.5 + 0.75 = 1.25, not 0.5.
    assert total["cost_usd"] == pytest.approx(0.5)


async def test_a_new_cli_session_is_not_netted_against_an_earlier_one(database, tmp_path):
    """A retry restarts the task in a fresh CLI session: nothing in its
    envelope was recorded before, so nothing comes off."""
    await _turn(database, tmp_path, "a", "cli-x", _envelope(120, 12, 120, 12, 1.00))
    await _turn(database, tmp_path, "b", "cli-y", _envelope(30, 3, 30, 3, 0.30))

    assert _spent(database, "b") == (30, 3, pytest.approx(0.30))


async def test_a_resumed_session_nets_each_kind_of_token(database, tmp_path):
    """The cache kinds are running totals too (Ruling 211): each one nets
    against what the earlier turn recorded, not just the uncached input."""

    def cached(write, read, cost):
        return {
            "modelUsage": {
                "claude-opus-5": {
                    "inputTokens": 10,
                    "outputTokens": 1,
                    "cacheCreationInputTokens": write,
                    "cacheReadInputTokens": read,
                }
            },
            "total_cost_usd": cost,
        }

    await _turn(database, tmp_path, "a", "cli-x", cached(100, 1000, 1.0), paused=True)
    await _turn(database, tmp_path, "b", "cli-x", cached(130, 1600, 1.2))

    row = database.read(
        lambda c: c.execute(
            "SELECT tokens_cache_write, tokens_cache_read FROM worker_sessions WHERE id = 'b'"
        ).fetchone()
    )
    assert tuple(row) == (30, 600)


async def test_a_resumed_codex_thread_is_netted_by_codex_s_reader(database, tmp_path):
    """Kraft-wge0e: codex's `turn.completed` usage is the thread's running
    total, so a session resuming a codex thread records only what it added --
    read with the session's own harness's reader, whose thread id and totals
    a claude reader cannot see."""

    async def codex_turn(sid, total_in, total_out, paused=False):
        log = tmp_path / f"{sid}.log"
        log.write_text(
            json.dumps({"type": "thread.started", "thread_id": "thread-1"})
            + "\n"
            + json.dumps(
                {
                    "type": "turn.completed",
                    "usage": {"input_tokens": total_in, "output_tokens": total_out},
                }
            )
            + "\n"
        )
        await database.write(
            lambda c: store.create_session(
                c,
                id=sid,
                work_item_id="w1",
                node_id="implementation",
                hook_point="escalation",
                log_path=str(log),
                result_path=str(tmp_path / f"{sid}.json"),
            )
        )
        if paused:
            await database.write(lambda c: store.pause_work_item(c, "w1", [sid]))
        seen = _usage.read(log, tmp_path / f"{sid}.json", "codex-json")
        await database.write(
            lambda c: store.session_exited(
                c, sid, "done", None, seen, reader="codex-json", work_item_id="w1"
            )
        )

    await codex_turn("a", 100, 10, paused=True)
    await codex_turn("b", 160, 14)

    assert _spent(database, "b") == (60, 4, None)


async def test_an_open_acp_turn_s_cost_is_netted_once(database, tmp_path):
    """The ACP reader nets an open turn's cost by the `cost_before` its own log names, so the
    store, which nets running totals again for a reader that has them, must not net it twice."""
    from kraft.acp import log

    def usd(amount):
        return {"amount": amount, "currency": "USD"}

    def update(amount):
        return log.message(
            "from_agent",
            {
                "jsonrpc": "2.0",
                "method": "session/update",
                "params": {
                    "sessionId": "acp-s",
                    "update": {"sessionUpdate": "usage_update", "cost": usd(amount)},
                },
            },
        )

    result = log.message(
        "from_agent",
        {"jsonrpc": "2.0", "id": 3, "result": {"stopReason": "end_turn", "usage": {}}},
    )

    async def acp_turn(sid, *lines, paused=False):
        path = tmp_path / f"{sid}.log"
        path.write_text("".join(x + "\n" for x in lines))
        await database.write(
            lambda c: store.create_session(
                c,
                id=sid,
                work_item_id="w1",
                node_id="implementation",
                hook_point="escalation",
                log_path=str(path),
                result_path=str(tmp_path / f"{sid}.json"),
            )
        )
        if paused:
            await database.write(lambda c: store.pause_work_item(c, "w1", [sid]))
        seen = _usage.read(path, tmp_path / f"{sid}.json", "acp")
        await database.write(
            lambda c: store.session_exited(
                c, sid, "done", None, seen, reader="acp", work_item_id="w1"
            )
        )

    session = log.event("session", session_id="acp-s", model="m", turn=1)
    later = log.event("session", session_id="acp-s", model="m", turn=2, cost_before=0.5)
    await acp_turn("a", session, update(0.5), result, paused=True)
    await acp_turn("b", later, update(0.8), result)

    costs = [_spent(database, sid)[2] for sid in ("a", "b")]
    assert costs == [pytest.approx(0.5), pytest.approx(0.3)]
    assert sum(costs) == pytest.approx(0.8)
