"""Escalation: an agent asked to help with a stop."""

from __future__ import annotations

from enum import StrEnum

from kraft.vocab.events.traits import EventTraits
from kraft.vocab.total import total

__all__ = ["EscalationEvent", "ESCALATION_EVENT_TRAITS"]


class EscalationEvent(StrEnum):
    ESCALATION_MESSAGE = "escalation_message"
    STUCK_ESCALATION_STARTED = "stuck_escalation_started"
    STUCK_ESCALATION_FINISHED = "stuck_escalation_finished"
    WORK_ITEM_AUTO_ESCALATE_SKIPPED = "work_item_auto_escalate_skipped"
    WORK_ITEM_AUTO_ESCALATE_CAPPED = "work_item_auto_escalate_capped"
    WORK_ITEM_SELF_RETRY_REQUESTED = "work_item_self_retry_requested"
    WORK_ITEM_SELF_RETRY_DROPPED = "work_item_self_retry_dropped"
    #: An open agent closed for its own reasons (`{reason: idle|restart|watchdog|job|exit}`): the
    #: chat's divider. A person's action (a retry, a new thread) closes it with its own event.
    OPEN_AGENT_CLOSED = "open_agent_closed"
    #: A message found the agent running under rules that have changed, and opened a new one
    #: (`{why: rules}`).
    OPEN_AGENT_REOPENED = "open_agent_reopened"
    #: An ACP agent put a tool call to the person (`{ask_id, session_id, node_id}`, never the
    #: arguments): the chat shows the card, and a notification can send.
    AGENT_ASKING = "agent_asking"
    #: A person's turn ended without a Stop or a restart (`{session_id, status, thread, turn}`, no
    #: text): written with the exit, so the chat already shows the answer when a notification
    #: fires. A failed turn counts: a person waiting on a locked phone should hear that too.
    AGENT_REPLIED = "agent_replied"


_PLAIN = EventTraits()

ESCALATION_EVENT_TRAITS = total(
    EscalationEvent,
    {
        EscalationEvent.ESCALATION_MESSAGE: _PLAIN,
        EscalationEvent.STUCK_ESCALATION_STARTED: _PLAIN,
        EscalationEvent.STUCK_ESCALATION_FINISHED: _PLAIN,
        EscalationEvent.WORK_ITEM_AUTO_ESCALATE_SKIPPED: _PLAIN,
        EscalationEvent.WORK_ITEM_AUTO_ESCALATE_CAPPED: _PLAIN,
        EscalationEvent.WORK_ITEM_SELF_RETRY_REQUESTED: _PLAIN,
        EscalationEvent.WORK_ITEM_SELF_RETRY_DROPPED: _PLAIN,
        EscalationEvent.OPEN_AGENT_CLOSED: _PLAIN,
        EscalationEvent.OPEN_AGENT_REOPENED: _PLAIN,
        EscalationEvent.AGENT_ASKING: _PLAIN,
        EscalationEvent.AGENT_REPLIED: _PLAIN,
    },
    name="ESCALATION_EVENT_TRAITS",
)
