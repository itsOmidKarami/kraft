"""`kraft doctor`'s rows about connected repos: their paths, setup
commands, keys, forges, steering, and duplicates. The rest: tests/cli/test_doctor.py."""

from __future__ import annotations

import asyncio
import os
import subprocess

import pytest
import yaml
from support.harness import make_repo

from kraft import client, config, doctor
from kraft import forges as forges_mod

# `app` fixture: tests/conftest.py. It wires client.transport.http() to the ASGI app.


def _names(rows):
    return [row["name"] for row in rows]


def _by_name(rows, name):
    return next(row for row in rows if row["name"] == name)


def test_a_disconnected_repo_path_fails(app, tmp_path, monkeypatch):
    repo = make_repo(tmp_path, name="gone")
    asyncio.run(client.ensure_repo(str(repo)))
    (repo / ".git").rename(repo / "not-git")
    rows = asyncio.run(doctor.run_checks())
    row = next(r for r in rows if r["name"].startswith("repo ") and r["name"] != "repo libraries")
    assert not row["ok"]
    assert "no longer a git repo" in row["detail"]


def test_doctor_reports_a_connected_repo_with_no_setup_command(app, tmp_path):
    """Section 1 removes the Python default deliberately, so every connected
    repo needs a declaration. Finding that out from doctor beats finding it
    out from a parked work item."""
    repo = make_repo(tmp_path, name="undeclared")
    asyncio.run(client.ensure_repo(str(repo)))
    row = next(r for r in asyncio.run(doctor.run_checks()) if r["name"].startswith("setup "))
    assert not row["ok"]
    assert "setup_command" in row["detail"]
    assert "turn on No setup needed under Settings › Repos" in row["detail"]


@pytest.mark.parametrize(
    ("order", "clone_managed", "flagged"),
    [
        ("member-first", False, True),
        ("clone-first", False, True),
        ("member-first", True, False),
    ],
    ids=["member-first", "clone-first", "two-clones-a-person-connected"],
)
def test_doctor_warns_on_a_member_and_its_detected_stub(
    app, tmp_path, order, clone_managed, flagged
):
    """Kraft-d7aj3: a member connected on its own and a detected stub of it
    (the root's submodule checkout) already both in repos.yaml. Either order:
    the stub's origin is the member. Two clones a person connected are
    deliberate, and not flagged."""
    member = make_repo(tmp_path, name="member")
    clone = tmp_path / "clone"
    subprocess.run(["git", "clone", "-q", str(member), str(clone)], check=True)
    for repo in (member, clone) if order == "member-first" else (clone, member):
        asyncio.run(client.ensure_repo(str(repo)))
    path = tmp_path / "templates" / "repos.yaml"
    data = yaml.safe_load(path.read_text())
    next(r for r in data["repos"] if r["name"] == "clone")["managed"] = clone_managed
    path.write_text(yaml.safe_dump(data))

    rows = [r for r in asyncio.run(doctor.run_checks()) if r["name"].startswith("duplicate ")]

    assert len(rows) == flagged
    if flagged:
        assert rows[0]["warn"], rows[0]
        assert str(member.resolve()) in rows[0]["detail"]
        assert str(clone.resolve()) in rows[0]["detail"]


@pytest.mark.parametrize(
    "key, ok, says",
    [
        ("legacy_widget", False, "remove them"),
        ("default_model", True, "per harness profile"),
        ("submodules", True, "repos.yaml entry of its own"),
    ],
    ids=["an-unknown-key-fails", "a-retired-key-warns-naming-its-successor", "submodules"],
)
def test_doctor_fails_a_repo_entry_carrying_an_unrecognised_key(app, tmp_path, key, ok, says):
    """Kraft-4hn34: a key that binds nothing is a failing check, naming it. A
    key an older Kraft wrote is no typo: a warning saying what replaced it,
    not a failure every upgraded home's `doctor && ...` trips on."""
    repo = make_repo(tmp_path, name="stale")
    asyncio.run(client.ensure_repo(str(repo)))
    path = tmp_path / "templates" / "repos.yaml"
    data = yaml.safe_load(path.read_text())
    data["repos"][0][key] = 1
    path.write_text(yaml.safe_dump(data))

    row = next(r for r in asyncio.run(doctor.run_checks()) if r["name"].startswith("keys "))

    assert (row["ok"], row.get("warn", False)) == (ok, ok)
    assert key in row["detail"] and says in row["detail"]


def test_doctor_passes_a_repo_entry_carrying_a_renamed_key(app, tmp_path):
    """A 1.x `default_chain_template` is read as `default_chain` with a
    warning of its own, so doctor's unrecognised-key check never sees it and
    must not fail on it; the `moved keys` row is where it is named."""
    repo = make_repo(tmp_path, name="older")
    asyncio.run(client.ensure_repo(str(repo)))
    path = tmp_path / "templates" / "repos.yaml"
    data = yaml.safe_load(path.read_text())
    data["repos"][0]["default_chain_template"] = "default"
    path.write_text(yaml.safe_dump(data))

    checks = asyncio.run(doctor.run_checks())

    assert not [r for r in checks if r["name"].startswith("keys ")]
    assert any(
        r["name"].startswith("repo ") and r["name"] != "repo libraries" and r["ok"] for r in checks
    )


def test_doctor_warns_when_a_forge_task_has_no_forge_recorded(app, tmp_path):
    """make_repo never adds an origin, so `probe_repo` records forge: None —
    the state every pre-forge repos.yaml entry is already in. Such a repo may
    run only chains that need no forge, so the row warns and leaves the exit
    code alone, and still says how to record one."""
    repo = make_repo(tmp_path, name="noforge")
    asyncio.run(client.ensure_repo(str(repo)))

    row = _by_name(asyncio.run(doctor.run_checks()), "forge noforge")

    assert row["ok"] and row["warn"]
    assert "repos.yaml" in row["detail"]


def test_doctor_still_fails_a_recorded_forge_whose_cli_is_missing(app, tmp_path, monkeypatch):
    """Only a repo with no forge recorded warns: one that records `github`
    and has no `gh` cannot run its forge nodes, so the row still fails."""
    repo = make_repo(tmp_path, name="nogh")
    subprocess.run(
        ["git", "remote", "add", "origin", "git@github.com:group/repo.git"],
        cwd=repo,
        check=True,
    )
    asyncio.run(client.ensure_repo(str(repo)))
    which = doctor.shutil.which

    def no_gh(cmd, *args, **kwargs):
        return None if cmd == "gh" else which(cmd, *args, **kwargs)

    monkeypatch.setattr(doctor.shutil, "which", no_gh)

    row = _by_name(asyncio.run(doctor.run_checks()), "forge nogh")

    assert not row["ok"]
    assert "`gh` is not on PATH" in row["detail"]


def test_doctor_reports_the_resolved_forge_cli(app, tmp_path, monkeypatch):
    repo = make_repo(tmp_path, name="onforge")
    subprocess.run(
        ["git", "remote", "add", "origin", "git@gitlab.com:group/repo.git"],
        cwd=repo,
        check=True,
    )
    asyncio.run(client.ensure_repo(str(repo)))
    stub_dir = tmp_path / "bin"
    stub_dir.mkdir()
    glab = stub_dir / "glab"
    glab.write_text("#!/bin/sh\nexit 0\n")
    glab.chmod(0o755)
    monkeypatch.setenv("PATH", f"{stub_dir}:{os.environ['PATH']}")

    row = _by_name(asyncio.run(doctor.run_checks()), "forge onforge")

    assert row["ok"]
    assert row["detail"] == "gitlab · glab"


@pytest.mark.parametrize(
    ("accounts", "named", "ok", "detail"),
    [
        (
            {"a": {"forge": "gitlab", "web_url": "https://gitlab.com", "default_for_host": True}},
            None,
            True,
            "gitlab · glab · account a",
        ),
        (
            {"a": {"forge": "github", "web_url": "https://gitlab.com", "default_for_host": True}},
            None,
            True,
            "gitlab · glab · default account a skipped: it says forge: github, "
            "the repo says forge: gitlab",
        ),
        ({}, None, True, "gitlab · glab"),
        (
            {"a": {"forge": "gitlab", "web_url": "https://gitlab.example"}},
            "a",
            True,
            "gitlab · glab · account a",
        ),
        (
            {},
            "ghost",
            False,
            "repo ${path}: forge_account 'ghost' names no account in forges.yaml",
        ),
        (
            {"a": {"forge": "github", "web_url": "https://github.com"}},
            "a",
            False,
            "repo ${path}: forge_account 'a' says forge: github, the repo says forge: gitlab",
        ),
    ],
    ids=[
        "names-the-account",
        "default-other-forge-skipped",
        "no-account-as-today",
        "named-account",
        "unknown-forge-account-fails",
        "named-account-on-the-wrong-forge-fails",
    ],
)
def test_the_forge_row_names_the_account_or_why_the_default_was_skipped(
    app, tmp_path, monkeypatch, accounts, named, ok, detail
):
    repo = make_repo(tmp_path, name="onforge")
    subprocess.run(
        ["git", "remote", "add", "origin", "git@gitlab.com:group/repo.git"], cwd=repo, check=True
    )
    asyncio.run(client.ensure_repo(str(repo)))
    (tmp_path / "templates" / "forges.yaml").write_text(yaml.safe_dump({"accounts": accounts}))
    if named:
        path = tmp_path / "templates" / "repos.yaml"
        data = yaml.safe_load(path.read_text())
        next(r for r in data["repos"] if r["name"] == "onforge")["forge_account"] = named
        path.write_text(yaml.safe_dump(data))
    stub_dir = tmp_path / "bin"
    stub_dir.mkdir()
    glab = stub_dir / "glab"
    glab.write_text("#!/bin/sh\nexit 0\n")
    glab.chmod(0o755)
    monkeypatch.setenv("PATH", f"{stub_dir}:{os.environ['PATH']}")

    row = _by_name(asyncio.run(doctor.run_checks()), "forge onforge")

    assert row["ok"] is ok and row["detail"] == detail.replace("${path}", str(repo))


_SEES = {"project": "group/repo", "visible": True}
_BLIND = {"project": "group/repo", "visible": False, "detail": "group/repo: HTTP 404"}
_SSO = {**_BLIND, "sso_url": "https://sso.example/x"}
_NO_PROJECT = {"project": "", "visible": False, "detail": "origin names no project"}


@pytest.mark.parametrize(
    ("forge", "probe", "ok", "warn", "says"),
    [
        ("gitlab", {"state": "ok", "seen": _SEES}, True, False, " · sees group/repo"),
        (
            "gitlab",
            {"state": "ok", "seen": _BLIND},
            False,
            False,
            " · cannot see group/repo (group/repo: HTTP 404)",
        ),
        (
            "gitlab",
            {"state": "ok", "seen": _SSO},
            False,
            False,
            " · cannot see group/repo (group/repo: HTTP 404) · authorize it: https://sso.example/x",
        ),
        (
            "gitlab",
            {"state": "ok", "seen": _NO_PROJECT},
            False,
            False,
            " · cannot see its project (origin names no project)",
        ),
        ("gitlab", "unreadable", True, True, " · not probed: the forge accounts could not be read"),
        ("gitlab", None, True, True, " · not probed yet"),
        ("gitlab", {"state": "ok"}, True, True, " · project not probed yet"),
        ("gitlab", {"state": "refused"}, False, False, " · token refused"),
        ("github", {"state": "ok", "seen": _SEES}, True, False, " · sees group/repo"),
        (
            "github",
            {"state": "ok", "seen": _SSO},
            False,
            False,
            " · cannot see group/repo (group/repo: HTTP 404) · authorize it: https://sso.example/x",
        ),
        (
            "github",
            "unreadable",
            True,
            True,
            " · not probed: the forge accounts could not be read",
        ),
    ],
    ids=[
        "gitlab-api-sees-the-project",
        "gitlab-api-cannot-see-it",
        "gitlab-sso-link-reaches-the-row",
        "gitlab-api-no-project-names-the-reason",
        "gitlab-api-accounts-unreadable",
        "gitlab-api-not-probed",
        "gitlab-api-project-not-probed",
        "gitlab-api-token-refused",
        "github-api-sees-the-project",
        "github-api-sso-link-reaches-the-row",
        "github-api-accounts-unreadable-warns",
    ],
)
def test_the_forge_row_says_whether_an_api_token_sees_the_project(
    tmp_path, forge, probe, ok, warn, says
):
    repo = make_repo(tmp_path, name="onforge")
    web = f"https://{forge}.com"
    subprocess.run(
        ["git", "remote", "add", "origin", f"{web}/group/repo.git"], cwd=repo, check=True
    )
    forges = forges_mod.ForgesFile.model_validate(
        {"accounts": {"a": {"forge": forge, "web_url": web, "client": "api"}}}
    )
    entry = config.RepoEntry(path=str(repo), forge=forge, forge_account="a")
    if probe == "unreadable":
        accounts = None
    else:
        seen = (probe or {}).get("seen")
        body = None if probe is None else {"state": probe["state"]}
        if body and seen:
            body["projects"] = {str(repo): seen}
        accounts = {"a": {"client": "api", "probe": body}}
    row = doctor._forge_check(entry, forges, accounts)
    assert (row["ok"], bool(row.get("warn"))) == (ok, warn), row
    assert row["detail"].endswith(says), row
    assert f"{forge}-api · account a" in row["detail"]


def test_doctor_warns_on_a_repo_on_the_dev_only_fake_forge(app, tmp_path):
    """Ruling 147: `forge: fake` resolves to the in-process `FakeForge`, so
    there is no `fake` binary to look for on PATH -- failing the check would
    tell a `just dev` user their forge is broken when it is not. But green
    would hide a real repo left on a forge that opens nothing and merges
    nothing (review finding 5), so it is a visible warning."""
    repo = make_repo(tmp_path, name="devforge")
    asyncio.run(client.ensure_repo(str(repo)))
    path = tmp_path / "templates" / "repos.yaml"
    data = yaml.safe_load(path.read_text())
    next(r for r in data["repos"] if r["name"] == "devforge")["forge"] = "fake"
    path.write_text(yaml.safe_dump(data))

    row = _by_name(asyncio.run(doctor.run_checks()), "forge devforge")

    assert row["warn"], row
    assert "fake" in row["detail"] and "dev only" in row["detail"]
    assert "nothing" in row["detail"]


def test_no_forge_check_when_no_chain_runs_a_forge_task(app, tmp_path):
    """The check is about forge work the operator's chains actually do: a
    library whose chains run no forge task must not grow a row per repo telling
    them to fix something they are not using. `quick-task` runs none."""
    repo = make_repo(tmp_path, name="quiet")
    asyncio.run(client.ensure_repo(str(repo)))
    assert "forge quiet" in _names(asyncio.run(doctor.run_checks()))
    (tmp_path / "templates" / "chains" / "default.yaml").unlink()

    names = _names(asyncio.run(doctor.run_checks()))

    assert "repo quiet" in names
    assert "forge quiet" not in names


def test_doctor_fails_a_repo_naming_a_steering_profile_the_library_lacks(app, tmp_path):
    """Kraft-v7u1f: repo save, intake, and a library save removing a named
    profile all refuse a repos.yaml `steering:` name the library does not
    define -- but a hand-edited repos.yaml (or a library edited outside
    Kraft) reached those refusals only at the next intake's 422. Doctor
    needs its own row, naming the repo and the missing name, reusing the
    same resolution those refusals use."""
    repo = make_repo(tmp_path, name="unsteered")
    asyncio.run(client.ensure_repo(str(repo)))
    path = tmp_path / "templates" / "repos.yaml"
    data = yaml.safe_load(path.read_text())
    next(r for r in data["repos"] if r["name"] == "unsteered")["steering"] = ["gone"]
    path.write_text(yaml.safe_dump(data))

    row = _by_name(asyncio.run(doctor.run_checks()), "steering unsteered")

    assert not row["ok"]
    assert "gone" in row["detail"]
    assert "unsteered" in row["detail"] or str(repo) in row["detail"]


def test_doctor_passes_a_repo_naming_a_steering_profile_the_library_defines(app, tmp_path):
    repo = make_repo(tmp_path, name="steered")
    library_path = tmp_path / "templates" / "library.yaml"
    library_path.write_text(
        library_path.read_text().replace(
            "steering:\n", "steering:\n  house:\n    instructions: x\n", 1
        )
    )
    asyncio.run(client.ensure_repo(str(repo)))
    path = tmp_path / "templates" / "repos.yaml"
    data = yaml.safe_load(path.read_text())
    next(r for r in data["repos"] if r["name"] == "steered")["steering"] = ["house"]
    path.write_text(yaml.safe_dump(data))

    row = _by_name(asyncio.run(doctor.run_checks()), "steering steered")

    assert row["ok"], row


def _set_entry(tmp_path, **values):
    """Overwrite the first repos.yaml entry's keys, as a 1.4 install left them."""
    path = tmp_path / "templates" / "repos.yaml"
    data = yaml.safe_load(path.read_text())
    data["repos"][0].update(values)
    path.write_text(yaml.safe_dump(data))


@pytest.mark.parametrize(
    "unset",
    [("user.name",), ("user.email",), ("user.name", "user.email")],
    ids=["no-name", "no-email", "neither"],
)
def test_doctor_fails_a_repo_with_no_git_identity(app, tmp_path, monkeypatch, unset):
    """A repo whose git config resolves no user.name or user.email passes
    connect, then its first work item stops at `_pin_identity`. Doctor says so
    first, and names the key and the command that sets it."""
    repo = make_repo(tmp_path, name="anon")
    asyncio.run(client.ensure_repo(str(repo)))
    empty = tmp_path / "empty-gitconfig"
    empty.write_text("")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(empty))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for key in unset:
        subprocess.run(["git", "-C", str(repo), "config", "--unset", key], check=True)

    row = _by_name(asyncio.run(doctor.run_checks()), "identity anon")

    assert not row["ok"], row
    for key in unset:
        assert f"no {key}" in row["detail"] or f"or {key}" in row["detail"], row
        assert f"git -C {repo} config {key} " in row["detail"], row
    for key in {"user.name", "user.email"} - set(unset):
        assert key not in row["detail"], row


def test_doctor_passes_a_repo_with_a_git_identity(app, tmp_path):
    repo = make_repo(tmp_path, name="named")
    asyncio.run(client.ensure_repo(str(repo)))

    row = _by_name(asyncio.run(doctor.run_checks()), "identity named")

    assert row["ok"] and not row["warn"], row


def test_doctor_says_an_empty_test_command_runs_no_tests(app, tmp_path):
    """1.4 stopped such a repo's items at verify; now they pass it with no test
    run, and nothing a person looks at said so."""
    repo = make_repo(tmp_path, name="emptytest")
    asyncio.run(client.ensure_repo(str(repo)))
    _set_entry(tmp_path, test_command="", test_scopes=None)

    row = _by_name(asyncio.run(doctor.run_checks()), "tests emptytest")

    assert row["warn"], row
    assert 'test_command ""' in row["detail"]
    assert "pass verify without running a test" in row["detail"]


def test_doctor_names_an_entry_from_before_the_probe_and_says_to_connect_again(app, tmp_path):
    """An entry connected before this release's probe can leave both commands
    undecided where the probe now finds them; connecting again saves them."""
    repo = make_repo(tmp_path, name="older")
    (repo / "Makefile").write_text("setup:\n\ttrue\ntest:\n\ttrue\n")
    subprocess.run(["git", "-C", str(repo), "add", "Makefile"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", "make"], check=True)
    asyncio.run(client.ensure_repo(str(repo)))
    _set_entry(tmp_path, test_command=None, test_scopes=None, setup_command=None)

    rows = asyncio.run(doctor.run_checks())

    again = f"run `kraft repo connect {repo}` again to save it"
    tests = _by_name(rows, "tests older")
    assert tests["warn"] and "stop at verify" in tests["detail"], tests
    assert "`make test`" in tests["detail"] and again in tests["detail"]
    assert again in _by_name(rows, "setup older")["detail"]


def _seed_silent_reviews(run_dir, bot: str, count: int) -> None:
    """`count` items in one repo, each whose review wait settled with `bot`
    never posting: written before the server boots on `run_dir`."""
    from support.harness import v1_chain, v1_item

    from kraft import db as kdb
    from kraft import events
    from kraft.paths import RunDirs
    from kraft.vocab import ForgeEvent

    nodes = [
        {"id": "n", "kind": "exec", "tasks": [{"id": "t", "kind": "subprocess", "command": "true"}]}
    ]

    async def seed():
        database = await kdb.Database.open(RunDirs(run_dir).ensure().db)
        try:
            for n in range(1, count + 1):
                await v1_item(database, v1_chain(nodes, repo="/r"), repo="/r", wid=f"w{n}")
                payload = {"repo": "/r", "mount": None, "heard": [], "silent": [bot]}
                await database.write(
                    lambda c, w=f"w{n}", p=payload: events.append(
                        c, w, ForgeEvent.AUTOMATED_REVIEW_SETTLED, p
                    )
                )
        finally:
            await database.close()

    asyncio.run(seed())


_BOT_REPO = {"path": "/r", "automated_review": {"bot": "ccr"}}


@pytest.mark.parametrize(
    "silences, repo, says, state",
    [
        (3, _BOT_REPO, "`ccr` on /r has never posted (items w3, w2, w1)", "warn"),
        (2, _BOT_REPO, "no review bot silent across 3 items", "ok"),
    ],
    ids=["silent-on-three-items", "silent-on-two"],
)
def test_doctor_names_a_review_bot_that_may_not_be_reviewing(
    app, tmp_path, monkeypatch, silences, repo, says, state
):
    _seed_silent_reviews(tmp_path / "run", "ccr", silences)
    monkeypatch.setattr(client, "repos", _returning([repo]))

    row = _by_name(asyncio.run(doctor.run_checks()), "review bots")

    assert row["ok"] and (row["warn"], row["skipped"]) == (state == "warn", state == "skipped")
    assert says in row["detail"]


def test_doctor_skips_the_review_bots_row_on_a_server_without_its_route(app, monkeypatch):
    async def older(*_, **__):
        raise client.transport.status_error(404, "Not Found")

    monkeypatch.setattr(client, "silent_reviewers", older)

    row = _by_name(asyncio.run(doctor.run_checks()), "review bots")

    assert row["ok"] and row["skipped"] and "the server cannot say" in row["detail"]


def _returning(value):
    async def answer(*_, **__):
        return value

    return answer
