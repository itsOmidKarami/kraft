"""The oracle: after every step of an item driven through the store's own writers, the last
frame of `GET /work-items/{wid}/timeline` equals `GET /work-items/{wid}` on exactly the
fields a frame holds (`support.timeline_oracle` lists them and what is left out).

Known, deliberate differences: a takeover in the past comes from its events, while the live
page reads the lock's process, so the takeover row takes the lock with this process's own pid;
`skipped` on a fanned-out (`each_repository`) task keys by repository live, which no event
carries; a slice parent's `display_status` is its own in a frame (`slices=None`) and the
slices' in the live detail; `queued` and `paused_by_parent` are shown only while their status
holds (the database keeps them until something clears them; `paused_by_parent` is not on the
detail at all). Chain revision, fork and slice-group rows are PR 3's."""

from __future__ import annotations

import pytest
from support.api import _poll_events, _post_default, _take_lock
from support.harness import make_item, v1_chain, v1_node, v1_task
from support.pidfile import this_pid
from support.timeline_oracle import project_detail, project_frame, settled

from kraft import events, store

NODES = [
    v1_node("build", tasks=[v1_task("work")]),
    v1_node("review", "gate"),
    v1_node("ship", tasks=[v1_task("go")]),
]
LATER = "2999-01-01T00:00:00+00:00"
WORK = "build.main.work"


def _claim(c, w, *from_statuses):
    assert store.claim_for_run(c, w, from_statuses=list(from_statuses))
    store.resume_work_item(c, w, None)


class Drive:
    """A harness item in the client's own database, and the writes that move it."""

    def __init__(self, client, repo):
        st = client.app.state
        self.client = client
        chain = v1_chain(NODES, repo=repo)
        self.it = client.portal.call(
            lambda: make_item(st.db, st.run_dirs, chain, "build", repo=repo, wid="w1")
        )
        self.id = self.it.id

    def write(self, fn):
        self.client.portal.call(self.client.app.state.db.write, lambda c: fn(c, self.id))

    def session(self, sid, path, status=None, **kw):
        self.client.portal.call(lambda: self.it.session(sid, path, status, **kw))


def _send_back(d):
    d.session("s1", WORK, "done")
    yield
    d.write(lambda c, w: store.complete_node(c, w, "build"))
    d.write(lambda c, w: store.enter_node(c, w, "review"))
    d.write(lambda c, w: store.request_gate(c, w, "review", "review"))
    yield
    d.write(lambda c, w: store.reject_gate(c, w, "review", "redo", reopen=True, node="build"))
    d.write(lambda c, w: store.enter_node(c, w, "build"))
    d.session("s2", WORK, "done")
    yield
    d.write(lambda c, w: store.complete_node(c, w, "build"))
    d.write(lambda c, w: store.enter_node(c, w, "review"))
    d.write(lambda c, w: store.request_gate(c, w, "review", "review"))
    d.write(lambda c, w: store.approve_gate(c, w, "review"))
    yield
    # a completed gate node is a gate passed (`summary.gates_passed`: its `gate_after` is its id)
    d.write(lambda c, w: store.complete_node(c, w, "review"))
    d.write(lambda c, w: store.enter_node(c, w, "ship"))
    yield


def _needs_you(d):
    d.write(lambda c, w: store.mark_needs_human(c, w, "build", "boom", kind="failed"))
    yield
    d.write(lambda c, w: _claim(c, w, "needs_human"))
    yield


def _ci_wait(d):
    d.session("s1", WORK, running=this_pid())
    yield
    d.write(lambda c, w: store.session_exited(c, "s1", "waiting", work_item_id=w))
    d.write(lambda c, w: store.mark_waiting(c, w, "build", LATER))
    yield
    d.write(lambda c, w: store.mark_reentered(c, w))
    d.write(lambda c, w: store.enter_node(c, w, "build"))
    yield


def _pause_and_resume(d):
    d.session("s1", WORK, running=this_pid())
    yield
    d.write(lambda c, w: store.pause_work_item(c, w, ["s1"]))
    yield
    d.write(lambda c, w: _claim(c, w, "paused"))
    yield


def _rate_limit(d):
    d.write(lambda c, w: store.mark_rate_limited(c, w, "build", LATER))
    yield
    d.write(lambda c, w: store.mark_reentered(c, w))
    d.write(lambda c, w: store.enter_node(c, w, "build"))
    yield


def _skip(d):
    d.session("s1", WORK, running=this_pid())
    yield
    d.write(
        lambda c, w: store.skip_node(
            c, w, "build", None, None, session_ids=["s1"], next_node_id="review"
        )
    )
    d.write(lambda c, w: store.enter_node(c, w, "review"))
    yield


def _escalation_without_a_session_row(d):
    """The message is recorded before the turn launches and its session row follows: a fresh
    message with no row reads as a turn starting, by the 60 s launch window on both sides."""
    d.write(lambda c, w: store.mark_needs_human(c, w, "build", "boom", kind="failed"))
    yield
    d.write(
        lambda c, w: events.append(c, w, "escalation_message", {"session_id": "e1", "thread": 1})
    )
    yield


def _escalation_with_a_running_session(d):
    d.write(lambda c, w: store.mark_needs_human(c, w, "build", "boom", kind="failed"))
    yield
    d.write(
        lambda c, w: events.append(c, w, "escalation_message", {"session_id": "e1", "thread": 1})
    )
    d.session("e1", "escalation", running=this_pid())
    yield
    d.write(lambda c, w: store.session_exited(c, "e1", "done", work_item_id=w))
    yield


def _waiting_with_a_reason_then_reentered(d):
    """The stop's own payload (`reason`) is read while `waiting`; `mark_reentered` ends it by
    the status alone, with no stop event."""
    d.session("s1", WORK, "done")
    d.write(
        lambda c, w: store.mark_waiting(c, w, "build", LATER, reason="waiting for gpu-box (full)")
    )
    yield
    d.write(lambda c, w: store.mark_reentered(c, w))
    yield


def _blocked_then_released(d):
    """`block_work_item` holds a start behind another item: the row's `queued_request` is set,
    but the detail answers `queued` only while the status is `queued`, so a blocked frame
    shows none either (the review's question: it must match the detail, not the row)."""
    d.write(lambda c, w: store.pause_work_item(c, w, []))
    yield
    d.write(
        lambda c, w: store.block_work_item(
            c, w, verb="resume", body={}, headers={}, from_statuses=["paused"]
        )
    )
    yield
    d.write(lambda c, w: store.release_blocked(c))
    yield
    d.write(lambda c, w: store.take_queued(c, w))
    yield


def _takeover(d):
    d.write(lambda c, w: store.mark_needs_human(c, w, "build", "boom", kind="failed"))
    yield
    d.write(
        lambda c, w: (
            _take_lock(c, w, this_pid()),
            events.append(
                c, w, "takeover_started", {"session_id": f"take-{w}", "resumed_from": None}
            ),
        )
    )
    yield
    d.write(
        lambda c, w: (
            store.clear_takeover_lock(c, w),
            events.append(
                c,
                w,
                "takeover_ended",
                {"recorded": False, "warnings": [], "in_place": False, "session_id": None},
            ),
        )
    )
    yield


SCENARIOS = {
    "send-back": _send_back,
    "needs-you-stop": _needs_you,
    "ci-wait": _ci_wait,
    "pause-and-resume": _pause_and_resume,
    "rate-limit": _rate_limit,
    "skip": _skip,
    "takeover": _takeover,
    "blocked-then-released": _blocked_then_released,
    "escalation-no-session-row": _escalation_without_a_session_row,
    "escalation-running-session": _escalation_with_a_running_session,
    "waiting-with-a-reason-then-reentered": _waiting_with_a_reason_then_reentered,
}


@pytest.mark.parametrize("scenario", SCENARIOS.values(), ids=SCENARIOS)
def test_the_last_frame_equals_the_item_detail_after_every_step(client, repo, scenario):
    drive = Drive(client, repo)

    def same():
        detail, frame = settled(client, drive.id)
        assert project_frame(frame) == project_detail(detail)

    same()  # as filed, before any step
    for _ in scenario(drive):
        same()


def _same(client, wid):
    detail, frame = settled(client, wid)
    assert project_frame(frame) == project_detail(detail)


def test_the_last_frame_equals_the_item_detail_at_every_gate_of_a_walked_item(client, repo):
    wid = _post_default(client, repo)
    _poll_events(client, wid, "gate_requested")
    _same(client, wid)  # at spec_approval
    r = client.post(f"/api/work-items/{wid}/gates/spec_approval/reject", json={"note": "again"})
    assert r.status_code == 200, r.text
    _poll_events(client, wid, "gate_requested", count=2)
    _same(client, wid)  # sent back, and at spec_approval again
    r = client.post(f"/api/work-items/{wid}/gates/spec_approval/approve")
    assert r.status_code == 200, r.text
    _poll_events(client, wid, "gate_requested", count=3)
    _same(client, wid)  # at plan_approval
