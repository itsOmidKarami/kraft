"""`kraft admin doctor` warns once per repo and grant where a granted agent
meets a repo whose workers can reach Kraft unsandboxed: never a failure."""

from __future__ import annotations

import asyncio

import pytest

from kraft import client, doctor

THIS, OTHER = "/repos/this", "/repos/other"


def _grant(gid, scope, repo=None, revoked=None):
    return {
        "id": gid,
        "name": "reviewer",
        "harness": "claude-code",
        "scope": scope,
        "repo": repo,
        "work_item_id": None,
        "revoked_at": revoked,
    }


ALL = _grant("gr_all", "all")
REPO_OTHER = _grant("gr_other", "repo", OTHER)
REPO_THIS = _grant("gr_this", "repo", THIS)
REVOKED = _grant("gr_gone", "all", revoked="2026-12-16T00:00:00+00:00")


@pytest.mark.parametrize(
    ("grants", "rows"),
    [
        pytest.param([ALL], 1, id="all-scope-warns"),
        pytest.param([REPO_OTHER], 0, id="other-repo-silent"),
        pytest.param([ALL, REVOKED], 1, id="revoked-silent"),
        pytest.param([ALL, REPO_THIS], 2, id="once-per-repo-and-grant"),
    ],
)
def test_doctor_warns_per_unsandboxed_repo_and_grant(monkeypatch, grants, rows):
    async def list_grants(include_revoked=False):
        return {"grants": grants}

    async def repos():
        return [{"path": THIS}]

    monkeypatch.setattr(client, "list_grants", list_grants)
    monkeypatch.setattr(client, "repos", repos)
    checks = asyncio.run(doctor._agent_grant_checks())
    assert len(checks) == rows
    assert all(c["ok"] and c["warn"] and c["name"].startswith("agent grant ") for c in checks)
    if checks:
        assert checks[0]["detail"] == (
            f"{THIS} runs with no sandbox, and grant {checks[0]['name'][12:]} (reviewer,"
            " says it is Claude Code) covers it: a worker there can drop its worker header and"
            " wear the grant"
        )
