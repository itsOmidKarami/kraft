"""`kraft agent`: asking for a role, reading the decision, listing and revoking grants."""

from __future__ import annotations

import asyncio
import json
import re

import pytest

from kraft import cli, client


@pytest.fixture
def asker(app, monkeypatch):
    """The caller headers `transport.http()` sends, which `app`'s client leaves out, from
    an agent's environment."""
    monkeypatch.setenv("KRAFT_AGENT", "harness=claude-code")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "c1")
    wired = client.transport.http

    def http():
        conn = wired()
        conn.headers.update(client.transport._caller_headers())
        return conn

    monkeypatch.setattr(client.transport, "http", http)


def _ask(capsys) -> str:
    cli.main(
        [
            "agent",
            "request-role",
            "reviewer",
            "--kind",
            "gate_review",
            "--reason",
            "plans",
            "--gate",
            "*",
        ]
    )
    return capsys.readouterr().out


def _as_a_person(monkeypatch, verb: str, rid: str) -> dict:
    with monkeypatch.context() as m:
        m.delenv("KRAFT_AGENT")
        m.setenv("KRAFT_CLIENT", "cli")
        return asyncio.run(client.transport._act(f"/agents/role-requests/{rid}/{verb}", {}))


def _revoke_as_a_person(monkeypatch, argv: list[str]) -> None:
    with monkeypatch.context() as m:
        m.delenv("KRAFT_AGENT")
        m.setenv("KRAFT_CLIENT", "cli")
        cli.main(["agent", "revoke", *argv])


def test_request_role_prints_the_request_and_the_identity_to_watch_as(app, capsys, asker):
    out = _ask(capsys)
    assert re.search(r"^request rr_[0-9a-f]{12} pending$", out, re.M)
    assert "as: reviewer/c1" in out


def test_role_request_reads_what_a_person_decided(app, capsys, monkeypatch, asker):
    rid = re.search(r"rr_[0-9a-f]{12}", _ask(capsys))[0]
    grant = _as_a_person(monkeypatch, "approve", rid)["grant"]["id"]
    cli.main(["agent", "role-request", rid])
    out = capsys.readouterr().out
    assert f"{rid} approved" in out and grant in out


@pytest.mark.parametrize("revoked", [False, True], ids=["listed", "all-shows-revoked"])
def test_grants_lists_and_revoke_revokes(app, capsys, monkeypatch, asker, revoked):
    rid = re.search(r"rr_[0-9a-f]{12}", _ask(capsys))[0]
    gid = _as_a_person(monkeypatch, "approve", rid)["grant"]["id"]
    if revoked:
        _revoke_as_a_person(monkeypatch, [gid])
        assert capsys.readouterr().out.strip() == f"revoked {gid}"
    cli.main(["agent", "grants", *(["--all"] if revoked else [])])
    out = capsys.readouterr().out
    assert gid in out and "reviewer" in out and "advises" in out
    assert ("REVOKED" in out) is revoked


def test_every_agent_verb_prints_json(app, capsys, monkeypatch, asker):
    cli.main(
        ["agent", "request-role", "reviewer", "--kind", "questions", "--reason", "q", "--json"]
    )
    asked = json.loads(capsys.readouterr().out)
    rid = asked["request_id"]
    gid = _as_a_person(monkeypatch, "approve", rid)["grant"]["id"]
    for argv, call in (
        (["role-request", rid], client.get_role_request(rid)),
        (["grants"], client.list_grants()),
    ):
        cli.main(["agent", *argv, "--json"])
        assert json.loads(capsys.readouterr().out) == asyncio.run(call)
    _revoke_as_a_person(monkeypatch, [gid, "--json"])
    assert json.loads(capsys.readouterr().out)["id"] == gid


def test_channel_is_run_by_claude_code_and_takes_no_json(capsys):
    from kraft.cli import agent

    assert cli.build_parser().parse_args(["agent", "channel"]).func is agent._cmd_channel
    with pytest.raises(SystemExit) as refused:
        cli.build_parser().parse_args(["agent", "channel", "--json"])
    assert refused.value.code == 2
