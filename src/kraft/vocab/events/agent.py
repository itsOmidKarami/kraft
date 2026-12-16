"""Agents asking for roles; never recorded on an item."""

from __future__ import annotations

from enum import StrEnum

from kraft.vocab.events.traits import EventTraits
from kraft.vocab.total import total

__all__ = ["AgentEvent", "AGENT_EVENT_TRAITS"]


class AgentEvent(StrEnum):
    ROLE_REQUESTED = "agent_role_requested"


_PLAIN = EventTraits()

AGENT_EVENT_TRAITS = total(
    AgentEvent,
    {AgentEvent.ROLE_REQUESTED: _PLAIN},
    name="AGENT_EVENT_TRAITS",
)
