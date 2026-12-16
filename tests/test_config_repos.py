"""`config`'s repos.yaml helpers: load/save, the submodule-edge migration, and
the probe `POST /repos` is built on (moved out of tests/api/test_repos.py: none
of these goes through the API)."""

from __future__ import annotations

import logging
import subprocess
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError
from support.harness import commit_all, make_repo, write

from kraft import config
from kraft.policy import SandboxPolicy


def _load(tmp_path, *entries):
    path = tmp_path / "repos.yaml"
    path.write_text(yaml.safe_dump({"repos": list(entries)}))
    return config.load_repos(path)


def _set_origin(repo, url):
    subprocess.run(["git", "remote", "add", "origin", url], cwd=repo, check=True)


_SANDBOX = {"kind": "docker", "image": "kraft-worker:node"}


@pytest.mark.parametrize(
    ("entry", "expected"),
    [
        ({"gitlab_project": "group/repo"}, {"forge": "gitlab", "project": "group/repo"}),
        ({"forge": "github", "project": "o/r"}, {"forge": "github", "project": "o/r"}),
        (
            {"forge": "github", "project": "o/r", "gitlab_project": "g/r"},
            {"forge": "github", "project": "o/r"},
        ),
        # a hand-edited half-migrated entry: `project` set, `forge` absent
        (
            {"project": "group/kept", "gitlab_project": "group/legacy"},
            {"forge": None, "project": "group/kept"},
        ),
        ({}, {"forge": None, "project": None}),
        ({"forge_account": "acme-gh"}, {"forge_account": "acme-gh"}),
        ({}, {"forge_account": None}),
        ({"forge": "gitea", "project": "t/r"}, {"forge": "gitea"}),
        ({}, {"sandbox": None}),
        ({"sandbox": _SANDBOX}, {"sandbox": SandboxPolicy(**_SANDBOX)}),
        ({"sandbox": False}, {"sandbox": False}),
        ({}, {"worktrees": True}),
        ({"worktrees": False}, {"worktrees": False}),
        ({}, {"models": {}, "areas": {}}),
        (
            {"areas": {"api": {"paths": ["a/**"], "setup": "uv sync"}}},
            {"areas": {"api": {"paths": ["a/**"], "setup": "uv sync"}}},
        ),
        ({"models": {"claude": "opus"}}, {"models": {"claude": "opus"}}),
        # Anything already in a repos.yaml was connected by a human --
        # auto-connect did not exist when it was written. Defaulting to False
        # would hide every repo behind the Detected section on first load.
        ({}, {"managed": True}),
        ({"managed": False}, {"managed": False}),
        ({}, {"local_files": []}),
        ({"local_files": [".python-version"]}, {"local_files": [".python-version"]}),
        ({}, {"carry": []}),
        (
            {"carry": [".testmondata", ".testmondata-wal"]},
            {"carry": [".testmondata", ".testmondata-wal"]},
        ),
        ({}, {"setup_command": None, "env": {}, "env_passthrough": []}),
        ({}, {"intent_dir": None}),
        ({"intent_dir": "docs/intent"}, {"intent_dir": "docs/intent"}),
        # Ruling 212: an absent `enabled` is enabled, not disabled.
        ({}, {"enabled": True}),
        ({"enabled": False}, {"enabled": False}),
        ({}, {"post_merge_publish_jobs": []}),
        (
            {"post_merge_publish_jobs": ["deploy", "deploy-*"]},
            {"post_merge_publish_jobs": ["deploy", "deploy-*"]},
        ),
        ({}, {"name": None, "default_chain": None}),
        (
            {"name": "r", "default_chain": "quick"},
            {"name": "r", "default_chain": "quick"},
        ),
    ],
    ids=[
        "reads-a-legacy-gitlab-project",
        "passes-through-the-new-shape",
        "the-new-shape-wins-over-legacy",
        "an-explicit-project-survives-a-legacy-key",
        "forge-and-project-default-to-none",
        "keeps-an-unknown-forge",
        "keeps-a-forge-account",
        "forge-account-defaults-to-none",
        "sandbox-defaults-to-none",
        "passes-through-a-well-formed-sandbox",
        "passes-through-an-explicit-sandbox-off",
        "worktrees-default-on",
        "worktrees-off",
        "models-and-areas-default-to-empty",
        "keeps-an-area-as-written",
        "keeps-a-per-profile-model",
        "managed-defaults-true-for-a-pre-existing-entry",
        "keeps-an-explicit-managed-false",
        "local-files-default-to-empty",
        "keeps-a-declared-local-file",
        "carry-defaults-to-empty",
        "keeps-carry",
        "defaults-setup-command-env-and-env-passthrough",
        "intent-dir-defaults-to-none",
        "keeps-an-intent-dir",
        "an-absent-enabled-is-enabled",
        "keeps-an-explicit-enabled-false",
        "post-merge-publish-jobs-default-to-empty",
        "keeps-post-merge-publish-jobs",
        "name-and-default-chain-default-to-none",
        "keeps-a-declared-name-and-default-chain",
    ],
)
def test_load_repos_reads_an_entry(tmp_path, entry, expected):
    (repo,) = _load(tmp_path, {"path": "/r", **entry})
    assert {key: getattr(repo, key) for key in expected} == expected
    assert "gitlab_project" not in repo.model_dump()


def test_model_dump_repo_keeps_an_unset_enabled_name_and_default_chain_absent(tmp_path):
    """Ruling 212: `enabled: bool = True` (and `name`, `default_chain`)
    carry a typed default so every reader can use the attribute, but a save or
    a `GET /repos` must not fill an absent key in with it -- that would turn a
    read into a write, flipping nothing but appearing to opt every existing
    entry into "enabled" on disk."""
    (repo,) = _load(tmp_path, {"path": "/r"})
    dumped = repo.model_dump_repo()
    assert "enabled" not in dumped
    assert "name" not in dumped
    assert "default_chain" not in dumped


def test_model_dump_repo_keeps_an_explicit_value(tmp_path):
    (repo,) = _load(
        tmp_path,
        {"path": "/r", "enabled": False, "name": "r", "default_chain": "quick"},
    )
    dumped = repo.model_dump_repo()
    assert dumped["enabled"] is False
    assert dumped["name"] == "r"
    assert dumped["default_chain"] == "quick"


@pytest.mark.parametrize(
    ("entry", "match"),
    [
        ({"sandbox": {"kind": "docker"}}, "image"),
        ({"sandbox": "docker"}, "sandbox: must be a mapping, not 'docker'"),
        ({"sandbox": {"kind": "podman", "image": "y"}}, r"known: \['docker', 'kit', 'os'\]"),
        ({"sandbox": {**_SANDBOX, "network": "none"}}, "'network'"),
        ({"worktrees": False, "sandbox": _SANDBOX}, "cannot be sandboxed"),
        ({"worktrees": False, "policy": {"sandbox": _SANDBOX}}, "cannot be sandboxed"),
        ({"managed": "yes"}, "'managed' must be a boolean"),
        ({"local_files": ".python-version"}, "'local_files' must be a list"),
        ({"local_files": ["/etc/passwd"]}, "must be a relative path"),
        ({"local_files": ["../secrets"]}, "must be a relative path"),
        ({"local_files": [".venv/"]}, "must name a file"),
        ({"local_files": ["*.pyc"]}, "must be a literal path, not a glob"),
        ({"local_files": ["**/*.env"]}, "must be a literal path, not a glob"),
        ({"carry": ".testmondata"}, "'carry' must be a list"),
        ({"carry": ["/etc/x"]}, "must be a relative path"),
        ({"carry": ["../x"]}, "must be a relative path"),
        ({"carry": [".testmon/"]}, "must name a file"),
        ({"carry": [".testmon*"]}, "must be a literal path, not a glob"),
        ({"carry": [".env"], "local_files": [".env"]}, r"\.env.*both 'carry' and 'local_files'"),
        ({"setup_command": ["uv", "sync"]}, "setup_command"),
        ({"env": {"A": 1}}, "'env'"),
        ({"env_passthrough": ["", "OK"]}, "env_passthrough"),
        ({"models": {"Claude Review": "opus"}}, "models"),
        ({"models": {"claude": 4}}, "models"),
        ({"areas": {"api": {"paths": []}}}, "areas"),
        ({"areas": {"api": {"paths": ["a/**"], "forge": {"kind": "github"}}}}, "areas"),
        ({"test_scopes": [{"paths": ["src/**"]}]}, "command"),
        ({"intent_dir": "/abs/intent"}, "must be a relative path inside the repo"),
        ({"intent_dir": "../intent"}, "must be a relative path inside the repo"),
        ({"intent_dir": 3}, "intent_dir"),
        ({"intent_dir": ""}, "intent_dir"),
    ],
    ids=[
        "a-malformed-sandbox",
        "a-sandbox-that-is-no-mapping",
        "a-sandbox-of-an-unknown-kind",
        "a-sandbox-key-nothing-reads",
        "in-place-with-a-sandbox",
        "in-place-with-a-policy-sandbox",
        "a-non-boolean-managed",
        "a-non-list-local-files",
        "an-absolute-local-file",
        "a-local-file-escaping-the-repo",
        "a-local-files-directory-entry",
        "a-local-files-glob-star",
        "a-local-files-glob-double-star",
        "a-non-list-carry",
        "an-absolute-carry-file",
        "a-carry-file-escaping-the-repo",
        "a-carry-directory-entry",
        "a-carry-glob",
        "a-file-in-carry-and-local-files",
        "a-non-string-setup-command",
        "a-non-flat-string-map-env",
        "an-empty-env-passthrough-entry",
        "a-models-key-that-is-no-profile-id",
        "a-non-string-model",
        "an-area-covering-no-path",
        "an-area-naming-a-forge",
        "a-test-scope-with-no-command",
        "an-absolute-intent-dir",
        "an-intent-dir-escaping-the-repo",
        "a-non-string-intent-dir",
        "an-empty-intent-dir",
    ],
)
def test_load_repos_rejects_an_entry(tmp_path, entry, match):
    with pytest.raises(config.ConfigError, match=match):
        _load(tmp_path, {"path": "/r", **entry})


def test_steering_names_are_checked_against_the_library_profiles_given(tmp_path):
    """`repository-steering-names-library-profiles`: a save passes the
    library's profiles and a name outside them is refused, naming it; a
    reader passes none, so a profile removed since cannot lock it out."""
    path = tmp_path / "repos.yaml"
    path.write_text(yaml.safe_dump({"repos": [{"path": "/r", "steering": ["missing"]}]}))
    with pytest.raises(config.ConfigError, match="repos.yaml: /r: steering 'missing' is not"):
        config.load_repos(path, steering={"house": "x"})
    assert config.load_repos(path)[0].steering == ["missing"]


def test_repo_entry_keeps_the_messages_the_hand_rolled_loader_gave(tmp_path):
    """Thirteen of repos.yaml's fourteen ConfigError messages name the offending key.
    A model that says 'Input should be a valid boolean' instead is a regression
    an operator pays for at 3am. (Characterization: pinned before the rewrite.)"""
    p = tmp_path / "repos.yaml"
    p.write_text("repos:\n  - path: /r\n    managed: sometimes\n")
    with pytest.raises(config.ConfigError) as exc:
        config.load_repos(p)
    assert "managed" in str(exc.value)
    assert "repos.yaml" in str(exc.value)


@pytest.mark.parametrize("field", ["env_passthrough", "local_files", "carry"])
def test_repo_entry_empty_string_items_use_pydantic_inner_constraints(field):
    with pytest.raises(ValidationError) as exc:
        config.RepoEntry.model_validate({"path": "/a", field: [""]})
    assert exc.value.errors()[0]["type"] == "string_too_short"


def test_save_repos_round_trip_drops_legacy_key(tmp_path):
    path = tmp_path / "repos.yaml"
    config.write_yaml(path, {"repos": [{"path": "/r", "gitlab_project": "group/repo"}]})
    config.save_repos(path, [r.model_dump() for r in config.load_repos(path)])
    assert "gitlab_project" not in path.read_text()
    assert "forge: gitlab" in path.read_text()


def test_load_repos_hands_over_the_model_not_a_dump_of_it(tmp_path):
    """Kraft-5d510.6: every reader gets `RepoEntry`, its nested fields typed,
    so no caller re-parses a dict the loader already validated."""
    from kraft.automated_review import BotReviewer

    (entry,) = _load(
        tmp_path,
        {
            "path": "/r",
            "test_scopes": [{"paths": ["**"], "command": "just test"}],
            "automated_review": {"bot": "coderabbitai", "check": None},
        },
    )

    assert isinstance(entry, config.RepoEntry)
    assert isinstance(entry.automated_review, BotReviewer)
    assert isinstance(entry.test_scopes[0], config.TestScope)


def test_a_malformed_sandbox_is_refused_naming_its_entry(tmp_path):
    """Kraft-5d510.1: typed as `SandboxPolicy`, refused in its words, not as
    a three-way union error."""
    with pytest.raises(config.ConfigError) as refused:
        _load(tmp_path, {"path": "/r", "sandbox": {"kind": "podman", "image": "y"}})

    assert str(refused.value) == (
        "repos.yaml: /r: sandbox: kind 'podman' is not supported; known: ['docker', 'kit', 'os']"
    )


@pytest.mark.parametrize(
    ("entry", "expected"),
    [
        ({}, None),
        ({"sandbox": _SANDBOX}, _SANDBOX),
        ({"sandbox": False}, None),
        ({"policy": {"sandbox": _SANDBOX}}, _SANDBOX),
    ],
    ids=["sets-none", "sets-one", "says-off", "sets-one-in-its-policy-block"],
)
def test_an_entrys_sandbox_is_whichever_key_set_it(tmp_path, entry, expected):
    """One answer for both spellings (`_one_sandbox` refuses both at once):
    what the repository layer folds in is what a live launch reads."""
    (repo,) = _load(tmp_path, {"path": "/r", **entry})

    assert repo.effective_sandbox == (SandboxPolicy(**expected) if expected else None)
    layer = repo.repository_override()
    assert (layer.sandbox if layer else None) == repo.effective_sandbox


# ── probe_repo ──


def test_probe_of_a_missing_folder_names_the_path(tmp_path):
    with pytest.raises(config.ConfigError, match=r"^No folder at .*missing$"):
        config.probe_repo(tmp_path / "missing")


@pytest.mark.parametrize(
    ("origin", "forge", "project"),
    [
        (None, None, None),
        ("git@gitlab.com:group/repo.git", "gitlab", "group/repo"),
        ("https://gitlab.com/group/sub/repo.git", "gitlab", "group/sub/repo"),
        ("git@github.com:owner/repo.git", "github", "owner/repo"),
        ("https://github.com/owner/repo", "github", "owner/repo"),
        ("git@git.example.com:team/repo.git", None, None),
        ("git@gitlab.example.com:team/repo.git", "gitlab", "team/repo"),
        ("ssh://git@gitlab.corp.io:2222/team/sub/repo.git", "gitlab", "team/sub/repo"),
        ("https://github.example.com/org/repo.git", "github", "org/repo"),
        ("https://notgithub.io/github.com/repo.git", None, None),
        ("git@gitlab.com:123/repo.git", "gitlab", "123/repo"),
    ],
    ids=[
        "no-remote",
        "gitlab-ssh",
        "gitlab-https",
        "github-ssh",
        "github-https",
        "an-unknown-host-is-not-an-error",
        "self-hosted-gitlab",
        "self-hosted-gitlab-ssh-url-with-a-port",
        "github-enterprise",
        "a-forge-name-in-the-path-is-not-the-host",
        "a-numeric-gitlab-group-is-not-a-port",
    ],
)
def test_probe_detects_the_forge(tmp_path, origin, forge, project):
    repo = make_repo(tmp_path)
    if origin:
        _set_origin(repo, origin)
    probed = config.probe_repo(repo)
    assert (probed["forge"], probed["project"]) == (forge, project)
    assert "gitlab_project" not in probed
    assert probed["name"] == "sample"


def test_probe_survives_a_repo_whose_remote_was_removed(tmp_path):
    """Distinct from test_probe_detects_the_forge[no-remote]: make_repo never
    adds an origin, so without this the `git remote remove` was a silent no-op
    and both tests exercised the same never-had-a-remote state."""
    repo = make_repo(tmp_path)
    _set_origin(repo, "git@gitlab.com:group/repo.git")
    subprocess.run(["git", "remote", "remove", "origin"], cwd=repo, check=True)
    probed = config.probe_repo(repo)
    assert probed["forge"] is None
    assert probed["project"] is None
    assert "gitlab_project" not in probed
    assert Path(probed["path"]) == repo.resolve()


def test_probe_survives_a_gitmodules_that_is_not_utf8(tmp_path):
    """`.gitmodules` is read best-effort — a repo whose submodule list cannot be
    parsed still probes, with no submodules. read_text() raises UnicodeDecodeError,
    a ValueError, which `except OSError` does not catch."""
    repo = make_repo(tmp_path)
    (repo / ".gitmodules").write_bytes(b'[submodule "\xff\xfe libs/x"]\n\tpath = libs/x\n')
    assert config.probe_repo(repo)["submodules"] == []


def test_the_working_copys_beads_config_is_read_only_as_a_small_regular_file(tmp_path):
    """Read on the way to "already connected": a symlink to a FIFO there
    blocked the server until something wrote to it, and a YAML merge bomb
    froze it for seconds."""
    import os
    import threading

    repo = make_repo(tmp_path)
    beads = repo / ".beads"
    beads.mkdir()
    fifo = tmp_path / "fifo"
    os.mkfifo(fifo)
    (beads / "config.yaml").symlink_to(fifo)
    out: list[dict] = []
    reader = threading.Thread(target=lambda: out.append(config.probe_repo(repo, detect=False)))
    reader.daemon = True
    reader.start()
    reader.join(5)
    stuck = reader.is_alive()
    if stuck:  # let the stuck read finish, so the test can
        with open(os.open(fifo, os.O_WRONLY | os.O_NONBLOCK), "w"):
            pass
    assert not stuck, "the read blocked on a FIFO"
    assert out[0]["has_beads"] and not out[0]["beads_export_auto"]
    (beads / "config.yaml").unlink()
    bomb = ["a0: &a0 {export: {auto: true}}"]
    bomb += [f"a{i}: &a{i} {{<<: [{', '.join([f'*a{i - 1}'] * 9)}]}}" for i in range(1, 10)]
    (beads / "config.yaml").write_text("\n".join(bomb) + "\nexport: {auto: true}\n")
    assert config.probe_repo(repo, detect=False)["beads_export_auto"] is False
    # Parsed in the server: past what a beads config needs, it is not read.
    (beads / "config.yaml").write_text("export: {auto: true}\n" + "#" * (64 << 10) + "\n")
    assert config.probe_repo(repo, detect=False)["beads_export_auto"] is False


def test_bounded_yaml_refuses_a_document_past_its_budget_before_building_it():
    assert config.bounded_yaml("a: [1, 2]\n", [10]) == {"a": [1, 2]}
    with pytest.raises(config.YamlTooLarge):
        config.bounded_yaml("a: [1, 2, 3, 4, 5, 6, 7, 8, 9]\n", [10])


def test_probe_from_a_worktree_reports_the_main_checkout(tmp_path):
    """An agent's cwd IS a linked worktree, and `/kraft:handoff` tells it to call
    `ensure_repo()` every time. Without this, every handoff registers the
    worktree as a repo of its own — observed live in repos.yaml."""
    repo = make_repo(tmp_path)
    worktree = tmp_path / "wt"
    subprocess.run(
        ["git", "worktree", "add", "-q", str(worktree), "-b", "wt-branch"],
        cwd=repo,
        check=True,
        capture_output=True,
    )
    assert Path(config.probe_repo(worktree)["path"]) == repo.resolve()


def test_probe_of_a_submodule_stays_the_submodule(tmp_path):
    """A submodule's common dir is `<super>/.git/modules/<path>`, whose parent is
    `<super>/.git/modules` — not a repo at all. The `.git` guard keeps a
    submodule on the `--show-toplevel` answer it has always had."""
    lib = make_repo(tmp_path, name="lib")
    super_repo = make_repo(tmp_path, name="super")
    subprocess.run(
        ["git", "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(lib), "libs/sub"],
        cwd=super_repo,
        check=True,
        capture_output=True,
    )
    sub = super_repo / "libs" / "sub"
    assert Path(config.probe_repo(sub)["path"]) == sub.resolve()


@pytest.mark.parametrize(
    ("lockfile", "expected"), [(True, "uv sync"), (False, None)], ids=["uv-lock", "no-uv-lock"]
)
def test_probe_repo_suggests_a_setup_command(tmp_path, lockfile, expected):
    repo = make_repo(tmp_path)
    (repo / "pyproject.toml").write_text("[project]\nname='x'\n")
    if lockfile:
        (repo / "uv.lock").write_text("version = 1\n")
    commit_all(repo)
    assert config.probe_repo(repo)["setup_command"] == expected


def test_probe_repo_reads_the_operators_detectors_file(tmp_path):
    """`templates_dir` is where the operator's `detectors.yaml` lives; probing
    without it is the packaged table alone."""
    repo = make_repo(tmp_path)
    (repo / "pyproject.toml").write_text("[project]\nname='x'\n")
    templates = tmp_path / "templates"
    templates.mkdir()
    (templates / "detectors.yaml").write_text(
        "detectors:\n  - id: pyproject\n    tier: toolchain\n    files: [pyproject.toml]\n"
        "    setup: [{run: pip install -e .}]\n"
    )
    commit_all(repo)
    assert config.probe_repo(repo, templates_dir=templates)["setup_command"] == "pip install -e ."
    assert config.probe_repo(repo)["setup_command"] is None, "the packaged one stops"


def test_probe_repo_names_the_marker_each_test_command_came_from(tmp_path):
    """Kraft-enc5z: the operator is told what the proposal was read from."""
    repo = make_repo(tmp_path)
    (repo / "justfile").write_text("test:\n    pytest\n")
    (repo / "frontend").mkdir()
    (repo / "frontend" / "package.json").write_text('{"scripts": {"test": "jest"}}')
    commit_all(repo)
    probed = config.probe_repo(repo)
    assert probed["test_command"] == "just test"
    assert probed["test_markers"] == ["justfile", "frontend/package.json"]


@pytest.mark.parametrize(
    ("expected_failure", "warns"),
    [(True, False), (False, True)],
    ids=["an-expected-failure-logs-at-debug", "an-unhandled-failure-still-warns"],
)
def test_a_git_failure_logs_by_whether_the_caller_expects_it(caplog, expected_failure, warns):
    """`remote get-url origin` failing is a normal probe outcome -- _detect_forge
    returns (None, None) and the probe succeeds -- so it must not warn.
    git_read's warning stays for failures no caller handles."""
    kw = {"expected_failure": True} if expected_failure else {}
    with caplog.at_level(logging.DEBUG, logger="kraft.config"):
        assert config.git_read(Path.cwd(), "remote", "get-url", "nope", **kw) is None
    assert any(r.levelno >= logging.WARNING for r in caplog.records) is warns
    if not warns:
        assert any(r.levelno == logging.DEBUG for r in caplog.records)


# ── config file IO ──


def test_an_atomic_write_leaves_no_half_file_behind(tmp_path):
    target = tmp_path / "policy.yaml"
    config.write_yaml(target, {"default": {"attempts": 3}})
    assert yaml.safe_load(target.read_text()) == {"default": {"attempts": 3}}
    assert [p.name for p in tmp_path.iterdir()] == ["policy.yaml"]


def test_a_broken_config_file_raises_rather_than_reading_as_empty(tmp_path):
    bad = tmp_path / "repos.yaml"
    bad.write_text("repos: [not-a-mapping]")
    with pytest.raises(config.ConfigError):
        config.load_repos(bad)
    bad.write_text("{{{")
    with pytest.raises(config.ConfigError):
        config.load_repos(bad)
    assert config.load_repos(tmp_path / "missing.yaml") == []


# --- unrecognised keys (Kraft-4hn34) --------------------------------------------


def _entry(tmp_path, **extra):
    path = tmp_path / "repos.yaml"
    path.write_text(yaml.safe_dump({"repos": [{"path": "/r", "setup_command": "", **extra}]}))
    return path


@pytest.mark.parametrize(
    "key, says",
    [("legacy_widget", "remove it"), ("default_model", "per harness profile")],
    ids=["unknown", "retired-names-its-successor"],
)
def test_an_unrecognised_key_loads_with_a_warning_naming_it_and_the_repo(
    tmp_path, caplog, monkeypatch, key, says
):
    """Refusing every unknown key would break installs carrying retired ones,
    but none may pass silently: an operator reading the log learns it binds
    nothing, once per process (the file is re-read on every request), and a
    key an older Kraft wrote is told what replaced it."""
    monkeypatch.setattr(config, "_RENAME_WARNED", set())
    with caplog.at_level(logging.WARNING, logger="kraft.config"):
        (entry,) = config.load_repos(_entry(tmp_path, **{key: 1}))
        config.load_repos(_entry(tmp_path, **{key: 1}))

    assert entry.path == "/r"
    said = [r.message for r in caplog.records if key in r.message and "/r" in r.message]
    assert len(said) == 1 and says in said[0], said


def test_a_caller_that_reports_unrecognised_keys_itself_gets_no_warning(caplog):
    """`kraft admin doctor` retypes `GET /repos` and fails a row per key; the
    loader's own warning would say it twice, on a terminal."""
    with caplog.at_level(logging.WARNING, logger="kraft.config"):
        config.RepoEntry.model_validate(
            {"path": "/r", "legacy_widget": 1}, context={"unrecognised_keys_reported": True}
        )

    assert not caplog.records


def test_the_keys_kraft_itself_writes_are_not_unrecognised(tmp_path, caplog):
    """`name`, `enabled` and `default_chain` are written on connect
    and read elsewhere; they are no operator's typo."""
    with caplog.at_level(logging.WARNING, logger="kraft.config"):
        config.load_repos(_entry(tmp_path, name="r", enabled=True, default_chain="default"))

    assert not caplog.records


@pytest.mark.parametrize(
    "typo, meant",
    [("automated_reviews", "automated_review"), ("setup_comand", "setup_command")],
)
def test_a_key_one_typo_from_a_field_is_refused_naming_the_field(tmp_path, typo, meant):
    """`automated_reviews:` would otherwise read as "no reviewer configured" --
    the one outcome Ruling 171 records as a deliberate choice."""
    with pytest.raises(config.ConfigError, match=f"did you mean '{meant}'"):
        config.load_repos(_entry(tmp_path, **{typo: {}}))


# ── workspaces (`workspace-declares-root-and-members`) ──


_WS_REPOS = [{"path": "/ws", "id": "ws"}, {"path": "/ws/libs/a", "id": "lib-a"}]


def test_a_workspace_is_read_from_repos_yaml_by_repository_id(tmp_path):
    """The daemon's `repos.yaml` declares workspaces in the V1 shape, beside
    the repository list: a root and each member with its mount path, both
    naming a connected repository by `id`."""
    workspaces = {
        "ws": {
            "root": "ws",
            "root_pointer_default": "bump",
            "members": {
                "a": {"repository": "lib-a", "path": "libs/a"},
                # A name prefix of `libs/a`, not inside it.
                "ab": {"repository": "lib-a", "path": "libs/ab"},
            },
        }
    }
    path = write(
        tmp_path, "repos.yaml", yaml.safe_dump({"repos": _WS_REPOS, "workspaces": workspaces})
    )
    (ws,) = config.load_workspaces(path).values()
    assert (ws.id, ws.root, ws.root_pointer_default) == ("ws", "ws", "bump")
    assert ws.members["a"].repository == "lib-a"
    assert ws.members["a"].path == "libs/a"
    path.write_text(yaml.safe_dump({"repos": _WS_REPOS, "workspaces": None}))
    assert config.load_workspaces(path) == {}


@pytest.mark.parametrize(
    ("repos", "workspaces", "match"),
    [
        (_WS_REPOS, {"ws": {"root": "nope"}}, "root 'nope'"),
        (
            _WS_REPOS,
            {"ws": {"root": "ws", "members": {"a": {"repository": "gone", "path": "libs/a"}}}},
            "'gone'",
        ),
        (_WS_REPOS, {"ws": {"root": "ws", "members": {"a": {"repository": "lib-a"}}}}, "path"),
        ([{"path": "/a", "id": "x"}, {"path": "/b", "id": "x"}], None, "'x'"),
        ([{"path": "/a", "id": "Not An Id"}], None, "id"),
        (
            _WS_REPOS,
            {
                "ws": {
                    "root": "ws",
                    "members": {
                        "a": {"repository": "lib-a", "path": "libs/a"},
                        "x": {"repository": "lib-a", "path": "./libs/a/vendor/x/"},
                    },
                }
            },
            "member 'x' at 'libs/a/vendor/x' is inside member 'a' at 'libs/a'",
        ),
        (
            _WS_REPOS,
            {
                "ws": {
                    "root": "ws",
                    "members": {
                        "a": {"repository": "lib-a", "path": "libs/a"},
                        "b": {"repository": "lib-a", "path": "./libs/a/"},
                    },
                }
            },
            "member 'b' at 'libs/a' is mounted where member 'a' is",
        ),
    ],
    ids=[
        "an-unknown-root",
        "an-unknown-member-repository",
        "a-member-with-no-mount-path",
        "two-repositories-with-one-id",
        "an-id-no-reference-can-name",
        "a-member-nested-inside-another",
        "two-members-at-one-mount",
    ],
)
def test_a_workspace_that_cannot_assemble_is_refused_at_load(tmp_path, repos, workspaces, match):
    path = write(tmp_path, "repos.yaml", yaml.safe_dump({"repos": repos, "workspaces": workspaces}))
    with pytest.raises(config.ConfigError, match=match):
        config.load_workspaces(path)


@pytest.mark.parametrize("sandboxed", ["ws", "lib-a"], ids=["root", "member"])
def test_a_sandboxed_workspace_with_members_loads(tmp_path, sandboxed):
    """Kraft-ju36l: members are checked out from their connected repositories,
    so a sandbox on the root or on a member no longer refuses the workspace,
    and the entry keeps its sandbox."""
    sandbox = {"kind": "docker", "image": "img"}
    repos = [{**r, "sandbox": sandbox} if r["id"] == sandboxed else r for r in _WS_REPOS]
    workspaces = {"ws": {"root": "ws", "members": {"a": {"repository": "lib-a", "path": "libs/a"}}}}
    path = write(tmp_path, "repos.yaml", yaml.safe_dump({"repos": repos, "workspaces": workspaces}))
    assert set(config.load_workspaces(path)) == {"ws"}
    (entry,) = [r for r in config.load_repos(path) if r.id == sandboxed]
    assert entry.sandbox.model_dump() == sandbox


def test_save_repos_keeps_the_workspaces_section(tmp_path):
    """Every Settings write goes through `save_repos` with the repository list
    alone; it must not drop the workspaces declared beside it."""
    workspaces = {"ws": {"root": "ws", "members": {"a": {"repository": "lib-a", "path": "libs/a"}}}}
    path = write(
        tmp_path, "repos.yaml", yaml.safe_dump({"repos": _WS_REPOS, "workspaces": workspaces})
    )
    config.save_repos(path, [r.model_dump() for r in config.load_repos(path)])
    assert yaml.safe_load(path.read_text())["workspaces"] == workspaces


def test_a_top_level_repositories_key_fails_loudly(tmp_path):
    """Kraft-iep21 (Ruling 177): `repositories:` is not read, and a file keyed
    that way used to load 0 repositories without a word -- then blame a
    workspace for naming a repository that was right there."""
    path = tmp_path / "repos.yaml"
    path.write_text("repositories:\n  api: { path: /r }\n")
    with pytest.raises(config.ConfigError, match="did you mean 'repos:'"):
        config.load_repos(path)
    with pytest.raises(config.ConfigError, match="did you mean 'repos:'"):
        config.load_workspaces(path)


def test_the_seeded_repos_yaml_connects_nothing():
    """Kraft-tsh75: a fresh install starts with no repository, not a phantom
    smoke-test one at a path that does not exist on the machine."""
    seeded = Path(__file__).resolve().parents[1] / "config" / "repos.yaml"
    assert config.load_repos(seeded) == []


@pytest.mark.parametrize(
    ("origin_a", "origin_b"),
    [
        ("git@example.com:o/pkg.git", "git@example.com:o/pkg"),
        ("https://example.com/o/pkg/", "https://example.com/o/pkg.git"),
        ("{link}", "{real}"),
        ("file://{real}", "{real}/.git"),
    ],
    ids=["dot-git", "trailing-slash", "symlinked-path", "file-url"],
)
def test_two_spellings_of_one_origin_are_the_same_repository(tmp_path, origin_a, origin_b):
    """Kraft-d7aj3: a root's submodule checkout is matched to the member
    connected on its own by origin, however the clone command spelled it."""
    real = tmp_path / "pkg.git"
    real.mkdir()
    (tmp_path / "link").symlink_to(real)
    a, b = make_repo(tmp_path, name="a"), make_repo(tmp_path, name="b")
    for repo, url in ((a, origin_a), (b, origin_b)):
        subprocess.run(
            ["git", "remote", "add", "origin", url.format(link=tmp_path / "link", real=real)],
            cwd=repo,
            check=True,
        )

    assert config.same_repository(config.repository_identity(a), config.repository_identity(b))


def test_default_chain_template_is_read_as_default_chain_and_saved_under_the_new_name(
    tmp_path, caplog
):
    """2.0 renamed the key; a 1.x `repos.yaml` still loads, the warning names
    the new key, and the next save writes it. A file naming both keeps the
    new one."""
    with caplog.at_level(logging.WARNING, logger="kraft.config"):
        old, both = _load(
            tmp_path,
            {"path": "/r", "default_chain_template": "quick"},
            {"path": "/s", "default_chain_template": "quick", "default_chain": "mine"},
        )
    assert (old.default_chain, both.default_chain) == ("quick", "mine")
    assert "'default_chain' since 2.0" in caplog.text
    assert "unrecognised" not in caplog.text
    config.save_repos(tmp_path / "repos.yaml", [r.model_dump_repo() for r in (old, both)])
    text = (tmp_path / "repos.yaml").read_text()
    assert "default_chain_template" not in text
    assert "default_chain: quick" in text


@pytest.mark.parametrize(
    ("sandbox", "unsandboxed"),
    [
        (None, True),
        (False, True),
        (_SANDBOX | {"network": {"runtime": {}}}, False),
        (_SANDBOX | {"unrestricted_network": True}, True),
    ],
    ids=["absent", "false", "network", "unrestricted"],
)
def test_a_repo_runs_unsandboxed(sandbox, unsandboxed):
    entry = config.RepoEntry(path="/r", **({} if sandbox is None else {"sandbox": sandbox}))
    assert entry.unsandboxed is unsandboxed
