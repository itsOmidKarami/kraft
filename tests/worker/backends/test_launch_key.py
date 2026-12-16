"""`LaunchKey` round-trips JSON, so a later change can persist it."""

import json

import pytest

from kraft.worker.backends import LaunchKey


@pytest.mark.parametrize(
    "key",
    [LaunchKey("w1-s1", 4242, 1234.5), LaunchKey("w1-s1")],
    ids=["every-field", "no-group-no-start"],
)
def test_a_launch_key_round_trips_through_json(key):
    assert LaunchKey.from_json(json.loads(json.dumps(key.to_json()))) == key
