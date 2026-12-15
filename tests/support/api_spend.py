"""Spend and chat facts `_in_state` makes true of an item: a budget stop's
breach (`_spend_to`), a cap raised since, a person's message waiting."""

from __future__ import annotations

import os
import sqlite3
from contextlib import closing
from pathlib import Path

from kraft import store


def _spend_to(client, wid: str, breach: dict):
    """Make a budget stop's breach true of the item, as the pre-turn check reads
    it: a finished session that spent `spent_usd`, under the item's own cap at
    `cap_usd` (scope `work_item`) or the instance's `budget.daily_usd` there
    (scope `daily`, set on the running server's policy). Returns what undoes
    it: the spend is the whole instance's today, so a server shared by other
    items must not keep it."""
    import dataclasses

    from kraft.policy import Budget

    db = Path(os.environ["KRAFT_RUN_DIR"]) / "orchestrator.db"
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.row_factory = sqlite3.Row
        sid = f"spent-{wid}"
        store.create_session(
            conn,
            id=sid,
            work_item_id=wid,
            node_id="implementation",
            hook_point="implementation.run.impl",
            log_path=f"/tmp/{sid}.log",
            result_path=f"/tmp/{sid}.json",
        )
        conn.execute(
            "UPDATE worker_sessions SET status = 'done', tokens_in = 1, tokens_out = 1, "
            "cost_usd = ? WHERE id = ?",
            (breach["spent_usd"], sid),
        )
        if breach["scope"] == "work_item":
            store.set_budget(conn, wid, breach["cap_usd"])
    st = client.app.state
    policy = st.policy
    if breach["scope"] == "daily":
        st.policy = dataclasses.replace(policy, budget=Budget(daily_usd=breach["cap_usd"]))

    def undo() -> None:
        st.policy = policy
        with closing(sqlite3.connect(db)) as conn, conn:
            conn.execute("UPDATE worker_sessions SET cost_usd = 0 WHERE id = ?", (sid,))

    return undo


def chat_state(client, wid: str, state: dict) -> None:
    """The door-table state's spend and chat fields, made true of `wid`: the
    budget stop's breach (`_spend_to`), the cap raised past it since
    (`raised_to`), the daily cap spent with no budget stop (`daily_spent`), a
    person's message waiting to start or refused (`message`). A daily spend is the whole
    instance's: `undo_spend` takes it back."""
    db = Path(os.environ["KRAFT_RUN_DIR"]) / "orchestrator.db"
    if daily := state.get("daily_spent"):
        client.app.state.spend_undo = [
            *getattr(client.app.state, "spend_undo", []),
            _spend_to(client, wid, {"scope": "daily", **daily}),
        ]
    if state.get("spend"):
        client.app.state.spend_undo = [
            *getattr(client.app.state, "spend_undo", []),
            _spend_to(client, wid, state["budget"]),
        ]
        if "raised_to" in state:
            with closing(sqlite3.connect(db)) as c, c:
                c.row_factory = sqlite3.Row
                store.set_budget(c, wid, state["raised_to"])
    if state.get("message") in ("waiting", "refused"):
        from kraft.store import chat

        with closing(sqlite3.connect(db)) as c, c:
            if state["message"] == "waiting":
                chat.create(c, wid, thread=1, text="help", sender="human")
            else:
                chat.refuse(c, wid, reason="cap", breach=None, text="help", sender="human")


def undo_spend(client) -> None:
    """Take back every spend `_in_state` made true on this server."""
    for undo in getattr(client.app.state, "spend_undo", []):
        undo()
    client.app.state.spend_undo = []
