"""The resolve result: every schema error with its path and line, the last
valid model under a YAML error, the change list, impact, and the comment
warning."""

from __future__ import annotations

import re
from types import SimpleNamespace

import pytest
from support.drafts import draft_state

from kraft.drafts import authored, resolve
from kraft.policy import InstancePolicy, InstancePolicyInput
from kraft.templates import catalogue
from kraft.templates.library import TemplateLibrary

CHAIN = "chains/scratch.yaml"
SCRATCH = """id: scratch
nodes:
  - id: run
    kind: exec
    tasks:
      - {id: t, kind: subprocess, command: "true"}
"""


@pytest.fixture
def st(templates_dir, database):
    return draft_state(templates_dir, database)


def scratch(st, text, *, published=None, **kw):
    return resolve.resolve(st, "chains", "scratch", {CHAIN: text}, {CHAIN: published}, **kw)


async def test_every_schema_error_is_a_problem_with_its_path_and_line(st):
    text = SCRATCH.replace('command: "true"}', 'command: "true", bogus: 1}') + (
        "  - {id: gate, kind: gate, message: 3}\n"
    )
    problems = scratch(st, text)["problems"]
    assert [(p["path"], p["field"], p["file"], p["line"]) for p in problems] == [
        ("run.main.t", "bogus", CHAIN, 6),
        ("gate", "message", CHAIN, 7),
    ]


async def test_a_chain_level_edit_is_a_change_and_a_new_chains_blank_description_is_not(st):
    edited = SCRATCH.replace("id: scratch\n", "id: scratch\ndescription: Runs the thing.\n")
    assert scratch(st, edited, published=SCRATCH)["changes"] == [
        {"path": "", "kind": "change", "summary": "description", "fields": ["description"]}
    ]
    assert scratch(st, SCRATCH, published=SCRATCH)["changes"] == []
    blank = SCRATCH.replace("id: scratch\n", 'id: scratch\ndescription: ""\n')
    assert scratch(st, blank, published=SCRATCH)["changes"] == []


async def test_a_yaml_error_keeps_the_newest_model_that_parses(st):
    good = SCRATCH.replace("id: run", "id: kept")
    history = [{"files": {CHAIN: good}}, {"files": {CHAIN: "nodes: [\n"}}]
    result = scratch(st, "id: scratch\nnodes:\n  - {id: [\n", published=SCRATCH, history=history)
    assert result["model"][CHAIN] == authored.load(good)
    assert result["yaml_error"]["file"] == CHAIN
    assert (result["yaml_error"]["line"], result["yaml_error"]["col"]) == (4, 1)


def chain(*nodes):
    return {"nodes": list(nodes)}


def node(id, *tasks, **fields):
    return {"id": id, "kind": "exec", "tasks": list(tasks), **fields}


def test_changes_are_adds_field_changes_removes_and_moves():
    t = {"id": "t", "kind": "agent"}
    before = chain(node("a", t), node("b"), node("c", t), node("gone", t, {"id": "u"}))
    after = chain(
        node("c", {**t, "model": "opus"}, retry="x"),
        node("a", t, {"id": "new"}),
        node("b"),
    )
    got = resolve.changes(resolve._flat(before), resolve._flat(after))
    assert got == [
        {"path": "c", "kind": "change", "summary": "retry, moved", "fields": ["retry"]},
        {"path": "c.main.t", "kind": "change", "summary": "model", "fields": ["model"]},
        {"path": "a.main.new", "kind": "add", "summary": "added"},
        # its tasks fold into the removed node
        {"path": "gone", "kind": "remove", "summary": "removed"},
    ]


async def test_impact_counts_running_items_and_the_repos_that_default_to_the_chain(st):
    def insert(c):
        for wid, template, status in [
            ("w1", "quick-task", "active"),
            ("w2", "quick-task", "completed"),
            ("w3", None, "paused"),  # no chain named runs `default`
        ]:
            c.execute(
                "INSERT INTO work_items (id, title, repo, chain_template, chain_definition, "
                "status, created_at, updated_at) VALUES (?, 't', '/r', ?, '{}', ?, 'now', 'now')",
                (wid, template, status),
            )

    await st.db.write(insert)
    (st.templates_dir / "repos.yaml").write_text(
        "repos:\n  - {path: /a, default_chain_template: quick-task}\n  - {path: /b}\n"
    )
    assert resolve._impact(st, "quick-task") == {"running": 1, "repos": ["/a"], "extended_by": []}
    assert resolve._impact(st, "default") == {
        "running": 1,
        "repos": ["/b"],
        "extended_by": ["hands-off"],
    }


@pytest.mark.parametrize(
    ("published", "serialized", "warned"),
    [
        ("# mine\n" + SCRATCH, [CHAIN], True),
        (SCRATCH.replace("id: run", "id: run  # mine"), [CHAIN], True),
        ("# mine\n" + SCRATCH, [], False),
        (SCRATCH, [CHAIN], False),
    ],
    ids=["serialized-comment", "trailing-comment", "typed", "no-comment"],
)
async def test_a_serialized_file_warns_when_its_published_text_has_a_comment(
    st, published, serialized, warned
):
    result = scratch(st, SCRATCH, published=published, serialized=serialized)
    assert bool(result["warnings"]) is warned


async def test_sources_name_the_layer_each_value_comes_from(st):
    st.instance_policy = InstancePolicy.from_input(
        InstancePolicyInput.model_validate({"defaults": {"tasks": {"budget_usd": 2}}})
    )
    name = "chains/default.yaml"
    files = resolve.published(st.templates_dir, [name])
    own = files[name].replace(
        "extends: spec_author\n", "extends: spec_author\n        prompt: Mine.\n"
    )
    sources = resolve.resolve(st, "chains", "default", {name: own}, files)["sources"]
    task = sources["implementation.main.implement"]
    assert sources["spec.main.author"]["prompt"] == {"value": "Mine.", "source": "chain"}
    assert sources["spec_approval"]["reject_to"] == {"value": "spec", "source": "chain"}
    assert task["harness"] == {"value": "claude", "source": "library:tasks.implementer"}
    assert task["policy.time_cap_minutes"] == {"value": 120, "source": "library:tasks.implementer"}
    assert task["policy.budget_usd"] == {"value": 2, "source": "policy"}
    assert task["model"] == {"value": None, "source": "default"}
    # The nearest ancestor that sets it: the library node, not the judge's own base.
    assert sources["verification.fix_loop.judge"]["id"]["source"] == "library:nodes.verification"
    assert sources["verification.fix_loop.judge"]["skill"]["source"] == "library:tasks.strict_judge"


AGENT_ONLY = {
    "steering",
    "policy.allowed_harnesses",
    "policy.token_budget",
    "policy.budget_usd",
    "policy.allowed_tools",
    "policy.deny_tools",
    "policy.grants",
}


@pytest.mark.parametrize(
    ("task", "own"),
    [
        ('kind: subprocess, command: "true"', {"command", "outputs", "reads"}),
        ("kind: builtin, ref: kraft.mr_rebase", {"ref", "execution", "suite"}),
        ("kind: forge, target: mr.sync", {"target", "wait"}),
        (
            "kind: forge, target: mr.automated_review",
            {
                "target",
                "wait",
                "config.reviewers",
                "config.watch_ci",
                "config.grace_period",
                "policy.reply_timeout_minutes",
            },
        ),
        (
            'kind: forge, target: ci.pipeline, config: {pipeline: "1"}',
            {"target", "wait", "reads", "config.pipeline"},
        ),
    ],
    ids=["subprocess", "builtin", "forge", "review-wait", "pipeline-wait"],
)
async def test_a_task_that_runs_no_agent_lists_no_agent_only_field(st, task, own):
    text = SCRATCH.replace('kind: subprocess, command: "true"', task)
    fields = scratch(st, text)["sources"]["run.main.t"]
    assert set(fields) == {
        "id",
        "kind",
        "scope",
        "skippable",
        "icon",
        *own,
        "policy.sandbox",
        "policy.time_cap_minutes",
        "policy.total_time_cap_minutes",
    }


async def test_an_agent_only_field_a_task_sets_anyway_is_still_listed(st):
    text = SCRATCH.replace('command: "true"}', 'command: "true", policy: {budget_usd: 3}}')
    fields = scratch(st, text)["sources"]["run.main.t"]
    assert fields["policy.budget_usd"] == {"value": 3, "source": "chain"}
    assert AGENT_ONLY - set(fields) == AGENT_ONLY - {"policy.budget_usd"}


async def test_a_steering_a_task_sets_anyway_is_still_listed(st):
    text = SCRATCH.replace('command: "true"}', 'command: "true", steering: [project-standards]}')
    fields = scratch(st, text)["sources"]["run.main.t"]
    assert fields["steering"] == {"value": ["project-standards"], "source": "chain"}


async def test_a_task_with_a_recovery_lists_the_caps_its_repair_agent_runs_under(st):
    # The recovery runs under the task's own policy scope, so its caps bind
    # the repair agent: listed, and marked as the recovery's. Steering is not.
    recovery = "on_failure: {tasks: [{id: fix, kind: agent, harness: claude, prompt: Fix.}]}"
    text = SCRATCH.replace('command: "true"}', f'command: "true", {recovery}}}')
    result = scratch(st, text)
    assert result["problems"] == []
    fields = result["sources"]["run.main.t"]
    assert "steering" not in fields
    caps = AGENT_ONLY - {"steering"}
    assert caps <= set(fields)
    assert {k for k, v in fields.items() if v.get("recovery")} == caps


async def test_an_agent_task_lists_every_agent_only_field(st):
    text = SCRATCH.replace(
        'kind: subprocess, command: "true"', "kind: agent, harness: claude, prompt: Go."
    )
    fields = scratch(st, text)["sources"]["run.main.t"]
    assert AGENT_ONLY <= set(fields)
    assert not any(v.get("recovery") for v in fields.values())


@pytest.mark.parametrize(
    ("policy", "values"),
    [
        (None, {"auto_escalate_delay_s": 0, "auto_review_attempts": 1}),
        (
            SimpleNamespace(auto_escalate_delay_s=30, auto_review_attempts=2),
            {"auto_escalate_delay_s": 30, "auto_review_attempts": 2},
        ),
    ],
    ids=["defaults", "configured"],
)
async def test_policy_values_are_the_instances(st, policy, values):
    st.policy = policy
    assert scratch(st, SCRATCH)["policy_values"] == values


async def test_every_result_carries_the_closed_sets_the_editors_offer(st):
    """A field whose values are a closed set is offered as a list to pick
    from, read from here, not typed and refused (or hard-coded in the UI)."""
    assert scratch(st, SCRATCH)["choices"] == catalogue.choices()
    assert library(st)["choices"] == catalogue.choices()


# ── the library ──

LIBRARY = "library.yaml"


def library(st, *replacements):
    published = resolve.published(st.templates_dir, [LIBRARY])
    text = published[LIBRARY]
    for old, new in replacements:
        assert re.search(old, text)
        text = re.sub(old, new, text)
    return resolve.resolve(st, "library", "library", {LIBRARY: text}, published)


async def test_a_library_edit_that_breaks_a_chain_names_it_its_path_and_the_component(st):
    problems = library(st, ("skill: kraft:code-review", "skill: kraft:no-such"))["problems"]
    p, inherited = problems
    assert inherited["chain"] == "hands-off"  # which extends `default`
    assert (p["chain"], p["repo"], p["path"], p["component"], p["file"]) == (
        "default",
        None,
        "verification.review.code_review",
        "tasks.code_review",
        "chains/default.yaml",
    )


async def test_a_library_edit_that_breaks_a_repo_names_the_repo(st):
    (st.templates_dir / "repos.yaml").write_text(
        "repos:\n  - {path: /b}\n  - {path: /a, steering: [project-standards]}\n"
    )
    problems = library(st, ("  project-standards:", "  standards:"))["problems"]
    [p] = [p for p in problems if p["repo"] is not None]
    assert (p["repo"], p["path"], p["component"], p["file"], p["line"]) == (
        "/a",
        "steering",
        "steering.project-standards",
        "repos.yaml",
        3,
    )


async def test_library_changes_carry_the_chains_each_reaches(st):
    (st.templates_dir / "repos.yaml").write_text(
        "repos:\n  - {path: /a, steering: [project-standards]}\n  - {path: /b}\n"
    )
    result = library(
        st,
        ("Keep changes focused.", "Stay focused."),
        ("prompt: Implement the approved plan.", "prompt: Implement it."),
        # The verification node's own `code_review` task, at its indent.
        (r"( +)extends: code_review\n", r"\1extends: code_review\n\1prompt: Look harder.\n"),
        ("  describe_mr:", "  describe:"),
    )
    assert [(c["path"], c["reaches"]) for c in result["changes"]] == [
        ("steering.project-standards", ["default", "hands-off"]),
        ("tasks.implementer", ["default", "hands-off", "quick-task"]),
        ("tasks.describe", []),
        ("nodes.verification.review.code_review", ["default", "hands-off"]),
        # What the published library reached.
        ("tasks.describe_mr", ["default", "hands-off"]),
    ]
    assert result["impact"] == {"chains": ["default", "hands-off", "quick-task"], "repos": ["/a"]}


@pytest.mark.parametrize("case", ["delete", "rename", "edit-breaks-a-child"])
async def test_a_chain_others_extend_reports_them(st, templates_dir, case):
    team = "id: team\nextends: default\nremove: [external_approval]\n"
    (templates_dir / "chains" / "team.yaml").write_text(team)
    st.library = TemplateLibrary.from_yaml_dir(templates_dir)
    name = "chains/default.yaml"
    published = resolve.published(templates_dir, [name])
    text = published[name]
    renamed = text.replace("id: default", "id: standard", 1)
    files = {
        "delete": {name: None},
        "rename": {name: None, "chains/standard.yaml": renamed},
        "edit-breaks-a-child": {
            name: text.replace("- id: external_approval", "- id: outside_approval")
        },
    }[case]

    result = resolve.resolve(st, "chains", "default", files, published)

    messages = [p["message"] for p in result["problems"]]
    assert any("chain team extends it" in m for m in messages), messages
    assert result["impact"]["extended_by"] == ["hands-off", "team"]


IMPLEMENT = "implementation.main.implement"
TEAM = """id: team
extends: default
remove: [external_approval]
add:
  - after: verification
    node:
      id: security_scan
      kind: exec
      tasks:
        - {id: scan, kind: subprocess, command: "true"}
  - after: verification
    node: {id: build, extends: implementation}
overrides:
  implementation.main.implement: {prompt: Implement it carefully.}
"""


#: team3 replaces lists: verification's steps, implementation's main tasks
#: (the shorthand), and fills one slot, verification's judge.
TEXTS = {
    "team2": "id: team2\nextends: team\n",
    "team3": """id: team3
extends: default
overrides:
  verification:
    steps:
      - id: tests
        tasks:
          - {id: again, kind: subprocess, command: make test}
    fix_loop: {judge: {prompt: Judge strictly.}}
  implementation:
    tasks:
      - {id: implement, extends: spec_author, prompt: Build it.}
""",
}


def team(st, text=TEAM, *, published=TEAM, key="team"):
    name = f"chains/{key}.yaml"
    return resolve.resolve(st, "chains", key, {name: text}, {name: published})


@pytest.mark.parametrize(
    ("key", "path", "field", "source"),
    [
        ("team", "final_review", "message", "chain:default"),
        ("team", "implementation.main.implement", "prompt", "chain"),
        ("team", "security_scan.main.scan", "command", "chain"),
        ("team", "build.main.implement", "prompt", "library:tasks.implementer"),
        ("team2", "implementation.main.implement", "prompt", "chain:team"),
        ("team3", "verification.tests.again", "command", "chain"),
        ("team3", "implementation.main.implement", "prompt", "chain"),
        ("team3", "verification.fix_loop.judge", "prompt", "chain"),
        ("team3", "implementation.main.implement", "harness", "library:tasks.spec_author"),
    ],
    ids=[
        "inherited",
        "overridden",
        "added",
        "added-from-the-library",
        "two-levels",
        "in-a-replaced-list",
        "in-a-replaced-main-step",
        "in-an-overridden-slot",
        "the-replacing-items-own-parent",
    ],
)
async def test_an_extending_chains_sources_name_the_parent(
    templates_dir, database, key, path, field, source
):
    (templates_dir / "chains" / "team.yaml").write_text(TEAM)
    st = draft_state(templates_dir, database)
    text = TEAM if key == "team" else TEXTS[key]
    result = team(st, text, published=text, key=key)
    assert result["sources"][path][field]["source"] == source


async def test_the_draft_places_removed_parent_nodes(st):
    # Two in a row: both follow the last node the chain still runs.
    text = TEAM.replace("remove: [external_approval]", "remove: [merge, external_approval]")
    extending = team(st, text)["extending"]
    assert extending["parent"] == "default"
    assert extending["removed"] == [
        {"id": "external_approval", "kind": "exec", "after": "mark_ready"},
        {"id": "merge", "kind": "exec", "after": "mark_ready"},
    ]


async def test_an_unfinished_extending_draft_still_lists_its_nodes(st):
    # An exec node with no step yet, as `add_node` writes it: a problem, so no `resolved`.
    added = "add:\n  - after: spec\n    node: {id: lint, kind: exec, steps: []}\n"
    result = team(st, TEAM.replace("add:\n", added))
    assert result["resolved"] is None
    assert [n["id"] for n in result["extending"]["nodes"]][:2] == ["spec", "lint"]
    assert result["extending"]["origins"]["lint"] == "added"


@pytest.mark.parametrize(
    ("edit", "path"),
    [
        ("overrides:\n  final_review: {kind: exec}\n", "final_review"),
        ("add:\n  - after: nope\n    node: {id: scan, kind: gate}\n", "scan"),
        ("remove: [nope]\n", "nope"),
        ("overrides:\n  final_review: {message: 3}\n", "final_review"),
        (
            "add:\n  - after: verification\n    node: {id: scan, kind: exec, tasks: "
            "[{id: t, kind: subprocess, command: 'true', bogus: 1}]}\n",
            "scan.main.t",
        ),
        ("overrides:\n  implementation.main.implement: {icon: no-such-icon}\n", IMPLEMENT),
        (
            "add:\n  - after: verification\n    node: {id: scan, kind: exec, tasks: "
            "[{id: t, kind: subprocess, command: 'true', icon: no-such-icon}]}\n",
            "scan.main.t",
        ),
    ],
    ids=[
        "override",
        "added-node",
        "remove",
        "override-schema",
        "added-node-schema",
        "override-icon",
        "added-node-icon",
    ],
)
async def test_a_problem_in_an_edit_lands_on_its_component(st, edit, path):
    problems = team(st, f"id: team\nextends: default\n{edit}")["problems"]
    assert path in [p["path"] for p in problems]


@pytest.mark.parametrize(
    ("text", "summary"),
    [
        ("id: team\nnodes:\n  - {id: n, kind: gate}\n", "detached from default"),
        ("id: team\nextends: quick-task\n", "extends default → quick-task"),
    ],
    ids=["detached", "changed"],
)
async def test_a_parent_change_is_a_draft_change(st, text, summary):
    rows = team(st, text)["changes"]
    assert {"path": "", "kind": "change", "summary": summary, "fields": ["extends"]} in rows
