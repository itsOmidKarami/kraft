"""The policy hash an open agent is checked against when a message reaches it
(`escalate.policy_hash`): what an agent runs under, and not what a thread fixes or a cap bounds."""

from __future__ import annotations

import dataclasses
from types import SimpleNamespace

import pytest
from support.escalate import _seed_needs_human, fixture_escalation_profile  # noqa: F401 -- autouse
from support.harness import entry_of, v1_resolved

from kraft import escalate, executor, harness, store
from kraft.policy import Budget, InstancePolicy, InstancePolicyInput
from kraft.templates.environment import WorkItemTarget

_NODES = [
    {
        "id": "implementation",
        "kind": "exec",
        "tasks": [{"id": "work", "kind": "subprocess", "command": "true"}],
    }
]


def _chain(run_dirs, **defaults):
    return v1_resolved(_NODES).materialize(
        target=WorkItemTarget.for_repository("target"),
        effective_policy=InstancePolicy.from_input(
            InstancePolicyInput.model_validate({"defaults": defaults})
        ),
    )


def _launch(**entry):
    return executor.LaunchContext(repo_entry=entry_of(entry), skills_dir=None)


@pytest.mark.parametrize(
    ("change", "differs"),
    [
        ("nothing", False),
        ("the-items-own-cap", False),
        ("a-cap-in-the-launch-budget", False),
        ("the-threads-runtime", False),
        ("a-grant", True),
        ("a-denied-tool", True),
        ("an-allowed-tool", True),
        ("a-steering-text", True),
        ("the-sandbox", True),
        ("an-env-value", True),
        ("an-env-passthrough-name", True),
        ("a-repos-yaml-name-added-after-filing", False),
        ("the-harness-file", True),
        ("an-unresolvable-sandbox", None),
        ("no-policy", None),
    ],
)
async def test_the_policy_hash_covers_the_rules_and_not_the_runtime_or_a_cap(
    monkeypatch, database, run_dirs, tmp_path, change, differs
):
    """The resolved policy (grants), the item's sandbox, the repository's `env` and the harness
    file change it. A raised cap and the runtime a thread fixed do not, so "Raise cap" never
    closes an agent. A policy that cannot be resolved has none, which reads as changed."""
    await _seed_needs_human(database, run_dirs, "w1", chain=_chain(run_dirs))
    row = lambda: database.read(  # noqa: E731
        lambda c: c.execute("SELECT * FROM work_items WHERE id = 'w1'").fetchone()
    )
    entry = {"path": "/repo", "env": {"A": "1"}, "env_passthrough": ["HOME"]}
    if change == "the-harness-file":
        # A harness read from a file of its own: the hash covers the file's bytes.
        file = tmp_path / "claude.yaml"
        file.write_text("kind: cli\n")
        h = dataclasses.replace(harness.load(None, addons=False).valid["claude"], path=file)
        resolved = (
            SimpleNamespace(
                harness="claude", deny_tools=(), allowed_tools=None, grants=(), steering_texts=()
            ),
            harness.HarnessSet(valid={"claude": h}, invalid={}),
        )
        monkeypatch.setattr(escalate, "_turn_runtime", lambda *a, **k: resolved)
    inv = SimpleNamespace(
        harness="claude",
        deny_tools=("Bash",),
        allowed_tools=("Read",),
        grants=(),
        steering_texts=("a",),
    )
    if change in ("a-denied-tool", "an-allowed-tool", "a-steering-text"):
        resolved = (inv, harness.load(None, addons=False))
        monkeypatch.setattr(escalate, "_turn_runtime", lambda *a, **k: resolved)
    before = escalate.policy_hash(database, row(), _launch(**entry))
    assert before is not None
    launch = _launch(**entry)
    if change == "the-items-own-cap":
        await database.write(lambda c: store.set_budget(c, "w1", 7.0))
    elif change == "a-cap-in-the-launch-budget":
        launch = executor.LaunchContext(
            repo_entry=launch.repo_entry,
            skills_dir=None,
            budget=Budget(work_item_usd=3),
        )
    elif change == "the-threads-runtime":
        await escalate._record_message(
            database, "w1", "s1", "m", False, 1, 1, {"model": "haiku", "effort": "low"}
        )
        await database.write(lambda c: store.set_escalation_session(c, "w1", "cli-1"))
    elif change == "a-denied-tool":
        inv.deny_tools = ("Bash", "Write")
    elif change == "an-allowed-tool":
        inv.allowed_tools = ("Read", "Grep")
    elif change == "a-steering-text":
        inv.steering_texts = ("a", "b")
    elif change == "a-grant":
        await database.write(
            lambda c: c.execute(
                "UPDATE work_items SET materialized_chain = ? WHERE id = 'w1'",
                (_chain(run_dirs, escalation_grants=["git-commit"]).to_json(),),
            )
        )
    elif change == "the-sandbox":
        monkeypatch.setattr(executor, "item_sandbox", lambda *_: {"kind": "docker", "image": "x"})
    elif change == "an-env-value":
        launch = _launch(**{**entry, "env": {"A": "2"}})
    elif change == "an-env-passthrough-name":
        launch = _launch(**{**entry, "env_passthrough": ["HOME", "PATH"]})
    elif change == "a-repos-yaml-name-added-after-filing":
        # Filed sandboxed with these names: the worker is given no others.
        filed = dataclasses.replace(_chain(run_dirs), repository_env_names={"/repo": ("A", "HOME")})
        await database.write(
            lambda c: c.execute("UPDATE work_items SET materialized_chain = ?", (filed.to_json(),))
        )
        before = escalate.policy_hash(database, row(), _launch(**entry))
        launch = _launch(**{**entry, "env": {"A": "1", "B": "2"}, "env_passthrough": ["HOME", "X"]})
    elif change == "the-harness-file":
        file.write_text("kind: cli\ncommand: [other]\n")
    elif change == "an-unresolvable-sandbox":

        def unresolved(*_):
            raise executor.SandboxUnresolved("no kit")

        monkeypatch.setattr(executor, "item_sandbox", unresolved)
    else:
        if change == "no-policy":
            await database.write(
                lambda c: c.execute("UPDATE work_items SET materialized_chain = NULL")
            )

    after = escalate.policy_hash(database, row(), launch)

    if differs is None:
        assert after is None
    else:
        assert (after != before) is differs
