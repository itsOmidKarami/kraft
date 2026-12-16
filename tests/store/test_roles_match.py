from __future__ import annotations

import pytest
from support.store_fixtures import mk_item

from kraft import store
from kraft.identity import AgentIdentity
from store.test_roles import NOW, grant


@pytest.mark.parametrize(
    ("pattern", "chain", "gate", "hit"),
    [
        ("*", "default", "plan_approval", True),
        ("*:plan_approval", "quick-task", "plan_approval", True),
        ("default:plan_approval", "default", "spec_approval", False),
        ("default:plan_approval", None, "plan_approval", True),
        ("myrepo:default:plan_approval", "myrepo:default", "plan_approval", True),
        ("default:plan_approval", "myrepo:default", "plan_approval", False),
    ],
    ids=[
        "star",
        "star-chain",
        "other-gate",
        "null-chain-is-default",
        "repo-library-chain",
        "colon-chain-differs",
    ],
)
def test_a_gate_pattern_matches(pattern, chain, gate, hit):
    assert store.gate_matches(pattern, chain, gate) is hit


def _always(_who):
    return 1.0


def _match(database, *, item="w1", gate="plan_approval", repos=("/r",), listening=_always):
    return database.read(
        lambda c: store.match_grant(
            c,
            kind="gate_review",
            chain="default",
            gate=gate,
            work_item_id=item,
            repos=list(repos),
            listening=listening,
        )
    )


COVERS = [
    ("all", {}, {}, True),
    ("item-same", {"scope": "item", "work_item_id": "w1"}, {}, True),
    ("item-slice-child", {"scope": "item", "work_item_id": "w0"}, {"item": "w2"}, True),
    ("item-other", {"scope": "item", "work_item_id": "w9"}, {}, False),
    ("repo-single", {"scope": "repo", "repo": "/r"}, {}, True),
    ("repo-multi-repo-item", {"scope": "repo", "repo": "/r"}, {"repos": ("/r", "/s")}, False),
    ("once-unused", {"scope": "once"}, {}, True),
    ("once-bound-same-gate-next-round", {"scope": "once"}, {"use": "plan_approval"}, True),
    ("once-bound-other-gate", {"scope": "once"}, {"use": "spec_approval"}, False),
    ("once-bound-other-item", {"scope": "once"}, {"use": "plan_approval", "item": "w2"}, False),
    (
        "questions-once-spent",
        {"scope": "once", "kind": "questions", "gates": None, "uses": 1},
        {"kind": "questions"},
        False,
    ),
    ("revoked", {"revoked_at": NOW.isoformat()}, {}, False),
    ("kind-mismatch", {"kind": "questions", "gates": None}, {}, False),
    ("session-grant-not-listening", {"session": "s1"}, {"listening": "s2"}, False),
    ("agent-grant-any-session-listening", {}, {"listening": "any"}, True),
]


@pytest.mark.parametrize(
    ("cols", "item", "hit"), [c[1:] for c in COVERS], ids=[c[0] for c in COVERS]
)
async def test_a_grant_covers_by_scope(database, cols, item, hit):
    for wid in ("w0", "w1", "w2"):
        await mk_item(database, wid)
    await database.write(
        lambda c: c.execute("UPDATE work_items SET parent_id = 'w0' WHERE id = 'w2'")
    )
    await grant(database, **cols)
    if "use" in item:
        await database.write(
            lambda c: store.use_grant(
                c, "gr_seeded", work_item_id="w1", chain="default", gate=item["use"]
            )
        )
    asked: list[AgentIdentity] = []

    def listening(who):
        asked.append(who)
        if item.get("listening") == "s2":
            return 1.0 if who.session == "s2" else None
        return 1.0

    found = database.read(
        lambda c: store.match_grant(
            c,
            kind=item.get("kind", "gate_review"),
            chain="default",
            gate="plan_approval",
            work_item_id=item.get("item", "w1"),
            repos=list(item.get("repos", ("/r",))),
            listening=listening,
        )
    )
    assert (found is not None) is hit
    if item.get("listening") == "any":
        assert asked == [AgentIdentity("claude-code", "reviewer", None)]


@pytest.mark.parametrize(
    ("grants", "heard", "winner"),
    [
        ([{"id": "gr_a"}, {"id": "gr_b", "name": "b"}], {"reviewer": 1.0, "b": 2.0}, "gr_b"),
        (
            [{"id": "gr_a"}, {"id": "gr_b", "name": "b", "decides": 1}],
            {"reviewer": 1.0, "b": 1.0},
            "gr_b",
        ),
        (
            [
                {"id": "gr_b", "name": "b", "granted_at": "2026-12-16T13:00:00+00:00"},
                {"id": "gr_a"},
            ],
            {"reviewer": 1.0, "b": 1.0},
            "gr_a",
        ),
    ],
    ids=["most-recently-heard", "decides-over-advises-when-heard-equal", "oldest-when-tied"],
)
async def test_match_grant_picks_by_listening_then_decides_then_age(
    database, grants, heard, winner
):
    await mk_item(database, "w1")
    for g in grants:
        await grant(database, **g)
    found = _match(database, listening=lambda who: heard[who.name])
    assert found["id"] == winner
    assert found["heard_at"] == heard[found["name"]]
