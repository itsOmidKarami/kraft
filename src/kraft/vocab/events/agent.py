"""Agents asking for roles, never recorded on an item, and the asks Kraft
gives a granted agent, recorded on the item they are about."""

from __future__ import annotations

from enum import StrEnum

from kraft.vocab.events.traits import EventTraits
from kraft.vocab.total import total

__all__ = ["AgentEvent", "AGENT_EVENT_TRAITS"]


class AgentEvent(StrEnum):
    ROLE_REQUESTED = "agent_role_requested"
    #: Kraft gave a gate (PR 5: a question) to a listening, granted agent.
    ROLE_ASK_STARTED = "agent_role_ask_started"
    #: The agent read the ask (`get_ask`); kept so "taken" survives a restart.
    ROLE_ASK_TAKEN = "agent_role_ask_taken"
    ROLE_ASK_CLOSED = "agent_role_ask_closed"
    #: The person is told the agent let it go: this one pages.
    ROLE_ASK_HANDED_TO_PERSON = "agent_role_ask_handed_to_person"


_PLAIN = EventTraits()

AGENT_EVENT_TRAITS = total(
    AgentEvent,
    {e: _PLAIN for e in AgentEvent},
    name="AGENT_EVENT_TRAITS",
)
