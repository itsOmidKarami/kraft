"""How `kraft repo connect` sets up a rebar3 (Erlang) project: Common Test,
EUnit or both, and the test profile's dependencies, fetched without writing a
rebar.lock the repo does not commit."""

from __future__ import annotations

import pytest
from support.detect_erlang import REBAR3_KINDS
from support.probe import propose as _propose
from support.probe import repo_with as _repo


@pytest.mark.parametrize(
    ("files", "test", "setup"),
    [k[1:] for k in REBAR3_KINDS],
    ids=[k[0] for k in REBAR3_KINDS],
)
def test_each_kind_of_rebar3_repo_gets_its_own_commands(tmp_path, files, test, setup):
    p = _propose(_repo(tmp_path, files))
    assert (p.test_command, p.setup_command) == (test, setup)
