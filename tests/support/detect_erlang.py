"""The rebar3 (Erlang) repos `kraft repo connect` proposes commands for.

The cases live here, not in `tests/test_detect.py`, so that file stays within
its line budget: `tests/test_detect_erlang.py` checks each one, and
`test_every_packaged_detector_has_a_case` reads them beside its own table.
"""

from __future__ import annotations

#: (id, files, test command, setup command), as `tests/test_detect.py`'s KINDS.
REBAR3_KINDS = [
    (
        "rebar3",
        {"rebar.config": "{deps, []}.\n", "test/x_SUITE.erl": "", "test/x_tests.erl": ""},
        "rebar3 do eunit, ct",
        "rebar3 as test get-deps",
    ),
    (
        "rebar3-common-test",
        {"rebar.config": "{deps, []}.\n", "test/x_SUITE.erl": ""},
        "rebar3 ct",
        "rebar3 as test get-deps",
    ),
    (
        "rebar3-eunit",
        {"rebar.config": "{deps, []}.\n", "test/x_tests.erl": ""},
        "rebar3 eunit",
        "rebar3 as test get-deps",
    ),
    (
        "rebar3-without-tests",
        {"rebar.config": "{deps, []}.\n", "src/x.erl": ""},
        None,
        "rebar3 as test get-deps",
    ),
]
