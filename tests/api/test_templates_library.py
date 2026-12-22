"""The template library as its own resource: every reusable component
`library.yaml` declares, which chains use it, the lint issues that name it,
and a save of the whole file that refuses an edit leaving any chain
unresolvable (Kraft-6xkkm, `template-library-api-lists-its-components`)."""

from __future__ import annotations

from functools import partial
from pathlib import Path

import pytest
import yaml

#: A chain whose only task extends `lonely`, the task `_with_extras` adds.
LONELY_CHAIN = {
    "id": "lonely-chain",
    "nodes": [{"id": "run", "kind": "exec", "tasks": [{"id": "t", "extends": "lonely"}]}],
}


def snapshot(root: Path) -> dict[str, bytes]:
    """Every file under `root` with its bytes: equal before and after means
    nothing was written."""
    return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def _with_extras(templates_dir):
    """Components the shipped library does not have: `unused`, which no chain
    references, and `lonely`, which selects a method that does not exist and is
    used by `lonely-chain` only -- so lint has an issue that names it."""
    path = templates_dir / "library.yaml"
    library = yaml.safe_load(path.read_text())
    library["tasks"]["unused"] = {"kind": "subprocess", "command": "true"}
    # A prefix of `lonely`, in two sections: an issue naming `tasks.lonely`
    # does not name it, and the bare name `lone` is ambiguous.
    library["tasks"]["lone"] = {"kind": "subprocess", "command": "true"}
    library["nodes"]["lone"] = {"kind": "exec", "tasks": [{"id": "t", "extends": "lone"}]}
    library["tasks"]["lonely"] = {
        "kind": "agent",
        "harness": "codex",
        "prompt": "p",
        "skill": "kraft:no-such-method",
    }
    path.write_text(yaml.safe_dump(library, sort_keys=False))
    (templates_dir / "chains" / "lonely-chain.yaml").write_text(yaml.safe_dump(LONELY_CHAIN))


def _components(client) -> dict[str, dict]:
    response = client.get("/api/templates/library")
    assert response.status_code == 200, response.text
    return {c["id"]: c for c in response.json()["components"]}


# ── GET /templates/library ──


def test_the_library_lists_every_component_with_the_chains_that_use_it(client, templates_dir):
    body = client.get("/api/templates/library").json()
    components = {c["id"]: c for c in body["components"] if "kraft-default:" not in c["id"]}
    shipped = yaml.safe_load((templates_dir / "library.yaml").read_text())

    assert body["file"] == str(templates_dir / "library.yaml")
    assert body["text"] == (templates_dir / "library.yaml").read_text()
    # Every section, every name, nothing invented.
    assert set(components) == {
        f"{section}.{name}" for section in shipped for name in shipped[section]
    }
    implementer = components["tasks.implementer"]
    assert implementer["kind"] == "tasks"
    assert implementer["name"] == "implementer"
    # As written: no defaults filled in, no `id` injected.
    assert implementer["definition"] == shipped["tasks"]["implementer"]
    # `default` reaches it through its `implementation` node, `quick-task` directly.
    assert implementer["used_by"] == ["default", "hands-off", "quick-task"]
    # `hands-off` extends `default`, so it reaches whatever that does.
    assert components["nodes.verification"]["used_by"] == ["default", "hands-off"]
    # Selected by name from `spec_author`, which `quick-task` does not use.
    assert components["steering.project-standards"]["used_by"] == ["default", "hands-off"]
    assert all(c["issues"] == [] for c in components.values())


def _with_an_override(templates_dir):
    """A chain whose task extends `implementer` and sets its own prompt."""
    chain = {"id": "own", "nodes": [{"id": "run", "kind": "exec", "tasks": [
        {"id": "t", "extends": "implementer", "prompt": "Mine."}
    ]}]}  # fmt: skip
    (templates_dir / "chains" / "own.yaml").write_text(yaml.safe_dump(chain))


@pytest.mark.api_client(edit_templates=_with_an_override)
def test_used_by_paths_name_each_using_component_and_the_node_it_comes_through(client):
    implementer = _components(client)["tasks.implementer"]
    assert implementer["used_by_paths"] == [
        # Reached through the library's `implementation` node, which `default` extends.
        {"chain": "default", "path": "implementation.main.implement", "overrides": False,
         "via": "implementation"},
        {"chain": "hands-off", "path": "implementation.main.implement", "overrides": False,
         "via": "implementation"},
        {"chain": "own", "path": "run.main.t", "overrides": True},
        {"chain": "quick-task", "path": "implementation.main.implement", "overrides": False},
    ]  # fmt: skip
    assert implementer["used_by"] == ["default", "hands-off", "own", "quick-task"]


@pytest.mark.api_client(edit_templates=_with_extras)
def test_a_component_no_chain_uses_is_listed_used_by_none(client):
    assert _components(client)["tasks.unused"]["used_by"] == []


@pytest.mark.api_client(edit_templates=_with_extras)
def test_a_lint_issue_is_listed_on_the_component_it_names(client):
    components = _components(client)
    [issue] = components["tasks.lonely"]["issues"]
    assert issue["chain"] == "lonely-chain"
    assert "kraft:no-such-method" in issue["message"]
    assert components["tasks.lonely"]["used_by"] == ["lonely-chain"]
    # Named by that issue only: not the component whose name it prefixes.
    assert all(c["issues"] == [] for id, c in components.items() if id != "tasks.lonely")


@pytest.mark.parametrize(
    "ref", ["tasks.implementer", "implementer"], ids=["qualified-id", "unique-bare-name"]
)
def test_one_component_by_id(client, ref):
    response = client.get(f"/api/templates/library/{ref}")
    assert response.status_code == 200
    assert response.json()["id"] == "tasks.implementer"
    assert response.json()["used_by"] == ["default", "hands-off", "quick-task"]


@pytest.mark.api_client(edit_templates=_with_extras)
def test_a_bare_name_two_sections_share_is_409_naming_each_id_and_each_id_answers(client):
    """Not a 404: "no library component 'lone'" sent an operator looking for
    a component that is there twice."""
    response = client.get("/api/templates/library/lone")
    assert response.status_code == 409
    assert response.json()["detail"] == "'lone' is ambiguous: tasks.lone, nodes.lone"
    assert client.get("/api/templates/library/nodes.lone").json()["kind"] == "nodes"


def test_an_unknown_component_is_404(client):
    response = client.get("/api/templates/library/tasks.nope")
    assert response.status_code == 404
    assert "tasks.nope" in response.json()["detail"]


def test_each_chain_names_the_library_components_each_node_uses(client):
    """What the Chains screen links a node to its components by."""
    chains = {c["id"]: c for c in client.get("/api/templates/chains").json()}
    uses = chains["default"]["uses"]
    assert uses["implementation"] == ["nodes.implementation", "tasks.implementer"]
    assert uses["spec"] == ["steering.project-standards", "tasks.spec_author"]
    assert uses["spec_approval"] == ["tasks.gate_reviewer"]  # its reviewer


# ── PUT /templates/library ──


def test_a_library_save_that_breaks_a_chain_is_refused_and_writes_nothing(client, templates_dir):
    path = templates_dir / "library.yaml"
    text = path.read_text().replace("  implementer:\n", "  implementer_renamed:\n")
    before = snapshot(templates_dir)

    response = client.put("/api/templates/library", json={"text": text})

    assert response.status_code == 422
    assert "implementer" in response.json()["detail"]
    assert snapshot(templates_dir) == before
    # And the running library is the old one.
    assert "tasks.implementer" in _components(client)


@pytest.mark.parametrize(
    "text, reason",
    [
        ("tasks: [unclosed\n", "not YAML"),
        ("- a list\n", "mapping"),
        ("tasks:\n  t: {kind: forge, target: mr.ci, wait: {timeout: 5}}\n", "retired"),
    ],
    ids=["not-yaml", "not-a-mapping", "retired-key"],
)
def test_a_library_save_refuses_what_the_chain_save_refuses(client, templates_dir, text, reason):
    before = snapshot(templates_dir)
    response = client.put("/api/templates/library", json={"text": text})
    assert response.status_code == 422
    assert reason in response.json()["detail"]
    assert snapshot(templates_dir) == before


def _expanding_to(nodes: int) -> str:
    """A few lines of YAML that expand to about `nodes` nodes through one alias."""
    return (
        "a: &a [" + ",".join(["1"] * 1000) + "]\nb: [" + ",".join(["*a"] * (nodes // 1000)) + "]\n"
    )


@pytest.mark.parametrize(
    ("nodes", "refused"),
    [
        pytest.param(30_000, False, id="past-a-one-off-bound"),
        pytest.param(300_000, True, id="bomb"),
    ],
)
@pytest.mark.parametrize("url", ["/api/templates/library", "/api/templates/chains/scratch"])
def test_a_save_is_bounded_far_above_a_one_off_chain(client, templates_dir, url, nodes, refused):
    response = client.put(url, json={"text": _expanding_to(nodes)})
    assert response.status_code == 422
    assert ("too large" in response.json()["detail"]) is refused


def test_a_library_save_is_written_verbatim_and_live(client, templates_dir):
    path = templates_dir / "library.yaml"
    text = path.read_text() + "\n# a comment survives\n"
    text = text.replace(
        "tasks:\n", "tasks:\n  added:\n    kind: subprocess\n    command: 'true'\n", 1
    )

    response = client.put("/api/templates/library", json={"text": text})

    assert response.status_code == 200, response.text
    assert path.read_text() == text
    assert "tasks.added" in {c["id"] for c in response.json()["components"]}
    assert "tasks.added" in _components(client)


@pytest.mark.api_client(edit_templates=_with_extras)
def test_a_chain_already_broken_does_not_block_an_unrelated_save(client, templates_dir):
    """`lonely-chain` did not resolve before the edit and does not after: the
    edit is not what broke it, so it is not refused for it."""
    path = templates_dir / "library.yaml"
    text = path.read_text() + "# unrelated\n"
    assert client.put("/api/templates/library", json={"text": text}).status_code == 200
    assert path.read_text() == text


# ── GET /templates/steering/preview (B23) ──


def _demo_repo(templates_dir, **extra):
    """A repository `demo` that selects a steering profile of its own."""
    entry = {
        "path": "/srv/demo",
        "name": "demo",
        "steering": ["never-signal-processes-you-didnt-start"],
        "intent_dir": "docs/intent",
    } | extra
    (templates_dir / "repos.yaml").write_text(yaml.safe_dump({"repos": [entry]}))


def _preview(client, **query):
    params = {"chain": "default", "task": "spec.main.author", "repo": "demo"} | query
    return client.get("/api/templates/steering/preview", params=params)


@pytest.mark.parametrize(
    "checkout",
    [
        pytest.param(
            "git worktree cut for this work item",
            marks=pytest.mark.api_client(edit_templates=_demo_repo),
            id="worktree",
        ),
        pytest.param(
            "a person's own checkout",
            marks=pytest.mark.api_client(edit_templates=partial(_demo_repo, worktrees=False)),
            id="in-place",
        ),
    ],
)
def test_the_steering_preview_shows_a_task_launch_section_by_section(client, checkout):
    response = _preview(client)
    assert response.status_code == 200, response.text
    sections = response.json()["sections"]

    assert [(s["kind"], s["source"]) for s in sections] == [
        ("contract", "kraft"),
        ("document", "spec"),
        ("skill", "kraft:spec"),
        ("intent", "docs/intent"),
        ("steering", "repo:never-signal-processes-you-didnt-start"),
        ("steering", "task:project-standards"),
    ]
    contract, *_, task_steering = (s["text"] for s in sections)
    assert "Work item: <work item id>" in contract and "Worker session: <session id>" in contract
    assert checkout in contract
    assert "Keep changes focused." in task_steering


def _reviewed_chain(templates_dir, mode):
    """`reviewed`: the default chain, its `spec_approval` reviewer set to `mode`."""
    _demo_repo(templates_dir)
    gate = {"auto_review_mode": mode}
    chain = {"id": "reviewed", "extends": "default", "overrides": {"spec_approval": gate}}
    (templates_dir / "chains" / "reviewed.yaml").write_text(yaml.safe_dump(chain))


@pytest.mark.parametrize(
    ("read_only", "chain", "task"),
    [
        pytest.param(
            True,
            "reviewed",
            "spec_approval.auto_review",
            marks=pytest.mark.api_client(
                edit_templates=partial(_reviewed_chain, mode="checks_first")
            ),
            id="checks-first",
        ),
        pytest.param(
            False,
            "reviewed",
            "spec_approval.auto_review",
            marks=pytest.mark.api_client(edit_templates=partial(_reviewed_chain, mode="decides")),
            id="decides",
        ),
        pytest.param(
            True,
            "default",
            "verification.review.code_review",
            marks=pytest.mark.api_client(edit_templates=_demo_repo),
            id="a-read-only-step",
        ),
    ],
)
def test_the_steering_preview_shows_a_gate_reviewer_what_it_launches_with(
    client, read_only, chain, task
):
    response = _preview(client, chain=chain, task=task)
    assert response.status_code == 200, response.text
    contract = response.json()["sections"][0]["text"]
    told = ("Commit everything you change" in contract, "Kraft compares it after you" in contract)
    assert told == (not read_only, read_only)


@pytest.mark.api_client(edit_templates=_demo_repo)
@pytest.mark.parametrize(
    "query",
    [{"chain": "no-such-chain"}, {"task": "spec.main.nobody"}, {"repo": "elsewhere"}],
    ids=["chain", "task", "repo"],
)
def test_the_steering_preview_404s_what_it_cannot_find(client, query):
    assert _preview(client, **query).status_code == 404


@pytest.mark.api_client(edit_templates=_demo_repo)
def test_the_steering_preview_refuses_a_task_that_is_not_an_agent(client):
    response = _preview(client, task="verification.tests.test_changed_scopes")
    assert response.status_code == 422
    assert "not an agent task" in response.json()["detail"]


@pytest.mark.parametrize(
    "previewed, status", [("app", 200), ("web", 422)], ids=["own-repo", "another-repo"]
)
def test_the_steering_preview_reads_a_repo_library_only_for_its_repo(
    client, templates_dir, tmp_path, previewed, status
):
    """app's chain previewed in app; in web it is refused, as its intake is."""
    from support.addons import accept_repo_library, repo_with_library

    from kraft.api import deps

    st = client.app.state
    app = repo_with_library(tmp_path)
    accept_repo_library(templates_dir, st.run_dirs.addons, app, "app")
    repos = yaml.safe_load((templates_dir / "repos.yaml").read_text())
    repos["repos"].append({"path": "/srv/web", "name": "web", "id": "web"})
    (templates_dir / "repos.yaml").write_text(yaml.safe_dump(repos))
    deps._reload_templates(st)

    repo = str(app) if previewed == "app" else "web"
    response = _preview(client, chain="app:ship", task="n.main.t", repo=repo)

    assert response.status_code == status, response.text
    if status == 422:
        assert response.json()["detail"].endswith("visible only to items in app")
