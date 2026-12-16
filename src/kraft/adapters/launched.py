"""A session `_run_task` has launched: what is left to do with it.

`_run_task` starts the process, then watches it and finally tears it down and reads what it
left. This is the part after the start, an object of its own so the code that ends a session
is not a closure over `_run_task`'s locals.

It reaches the helpers it shares with `adapters.subprocess` as attributes of that module at
call time (`_sp._kill_group`), never by importing the names: tests patch them there
(`sp._flush_sleep`, `sp._kill_group`), and a name bound here would stop seeing the patch.
`adapters.subprocess` imports this module lazily, inside `_run_task`, for the same cycle.

`worker.reattach` has a parallel copy of the teardown; a later change that has a second
caller for this should consider sharing it.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path

from kraft import caps, events, item_paths, proc_identity, store
from kraft import usage as _usage
from kraft.adapters import subprocess as _sp
from kraft.vocab import LimitEvent, SessionStatus
from kraft.worker import backends as _backends


@dataclass(eq=False)
class Launched:
    db: object
    session_id: str
    work_item_id: str
    proc: object
    #: The leader's process group as the int a kill needs; `key.pgid` is the same number,
    #: optional, for what finds the session again.
    pgid: int
    #: What finds the session again: its qualified id, process group and start time.
    key: _backends.LaunchKey
    #: The remote run (`kraft.remote.runs`) when the step runs on another machine, else None.
    run: object
    backend: _backends.SandboxBackend | None
    network: object
    refs: object
    log_path: Path
    result_path: Path
    reader: str | None
    group_kill_grace: float
    flush_grace: float
    run_dirs: object
    node_id: str
    hook_point: str
    files: object
    cidfile: Path
    agent: object
    #: The remote runner's name, None for a local step.
    runner: str | None
    require_result_file: bool
    rate_limit_key: dict | None
    post_resolve: Callable[[str, Path, int], str] | None
    stop: threading.Event
    watcher: threading.Thread
    #: Set along the way, read by `teardown` and the status resolution.
    oom: _backends.OomKill | None = None
    started: bool = False
    capped: bool = False
    hit: caps.Hit | None = None
    #: The remote run's cap a turn has already taken (`finish_turn`).
    run_cap_taken: dict | None = None

    def stop_watcher(self) -> None:
        self.stop.set()
        self.watcher.join(timeout=2)

    async def teardown(
        self,
        *,
        cancelled: bool = False,
        turn_sid: str | None = None,
        turn_log: Path | None = None,
    ) -> None:
        """Every way out of the poll loop ends with this, past stopping the watcher.
        `cancelled`: the poll loop was cancelled (a pause, a skip, a stop). `turn_sid`: the
        row of the turn the session ended on, when it is not the launch's own (an open agent's
        later turn): the pause it reads and the usage it keeps are that turn's. `turn_log`:
        that turn's log, which the usage is read from; the launch's own log is only turn 1's."""
        db, session_id, work_item_id = self.db, self.session_id, self.work_item_id
        turn_sid = turn_sid or session_id
        turn_log = turn_log or self.log_path
        proc, backend, run = self.proc, self.backend, self.run
        # A paused row means a human interrupted this session and `_terminate`
        # SIGINT'd it rather than SIGTERM'ing it, so the agent CLI would flush
        # the result envelope that carries its cost (Kraft-s7c04.18). The wait
        # has to be here and not in the pause route: `_kill_group` below
        # SIGTERMs the whole group the moment this loop leaves, which on a
        # cancel is milliseconds after the SIGINT, and a sleep in the route
        # would run concurrently and protect nothing. The group leader is the
        # `/bin/sh` wrapper, not the agent, so `proc.poll()` reaping the
        # wrapper says nothing about whether the agent has finished writing.
        # `db.write` for a SELECT is deliberate, not a slip: the pause is
        # written by the API route concurrently with this coroutine, and
        # `db.write` queues onto the serialized writer so it observes that
        # write. `db.read` goes to the separate `_reader` connection, whose
        # snapshot may predate the pause -- which would skip the flush wait
        # and lose exactly the cost this fix exists to keep.
        paused = (
            await db.write(lambda c: store.session_status(c, turn_sid, work_item_id=work_item_id))
            == SessionStatus.PAUSED
        )
        # A clean stop leaves a running local session of a worktree item running, as a crash
        # does, for the next start to adopt through the local worker. Nothing of it is torn
        # down: not its group, its sandbox, its egress route, nor its refs.
        if (
            cancelled
            and run is None
            and await _sp.kept_through_stop(db, work_item_id, session_id, alive=proc.poll() is None)
        ):
            return
        # Only a session that started was ever sent the SIGINT this waits on.
        if paused and self.started and self.flush_grace:
            await _sp._flush_sleep(self.flush_grace)
        # Same cancellation as above: without this inside `finally`, a pause
        # or skip propagates CancelledError past the kill calls entirely, and
        # a sandboxed session's container -- parented by the docker daemon,
        # not `pgid`'s process group -- keeps running against the bind-mounted
        # worktree with nothing left to stop it (Kraft-rki). The container
        # kill gets its own nested `finally` so a `_kill_group` failure (a
        # dead pgid can still raise -- PermissionError, not just
        # ProcessLookupError, once its last member is gone) can't shadow it.
        try:
            await _sp._kill_group(self.pgid, self.group_kill_grace, reap=proc.poll)
        finally:
            if run is not None:
                from kraft.remote import runs as _remote_runs

                # The machine's commits, result and documents are home before this reads them.
                await _remote_runs.current().wait_delivered(run, 60)
                if run.oom is not None:  # the machine's sandbox was killed under its memory limit
                    self.oom = _backends.OomKill(run.oom["memory"], bool(run.oom["confirmed"]))
            # Nested so neither a collect nor a close that raises skips what
            # follows it: the session's commits are published whatever became
            # of its result file.
            try:
                if backend is not None:
                    # Everything below reads the result file: bring it home
                    # before the sandbox holding it goes -- and whether its
                    # memory limit killed the session, which goes with it.
                    try:
                        await backend.collect(
                            session_id, self.result_path, work_item_id=work_item_id
                        )
                        self.oom = await backend.oom_killed(session_id, work_item_id=work_item_id)
                    finally:
                        # The worker, then its route out (spec §4).
                        try:
                            await backend.close(session_id, work_item_id=work_item_id)
                        finally:
                            if self.network:
                                await _sp.close_egress(
                                    backend, session_id, work_item_id=work_item_id
                                )
            finally:
                if self.refs:
                    await _sp._sync_refs(db, backend, self.refs, work_item_id, session_id)
        if paused:
            # The cancelled path never reaches `session_exited`, so Task 6's
            # hook inside it never fires. Idempotent with that hook for the
            # pause that was not cancelled: both write the same numbers and
            # both are guarded on the row still being paused.
            await db.write(
                lambda c: store.record_pause_usage(
                    c,
                    turn_sid,
                    _usage.read(turn_log, self.result_path, self.reader),
                    self.reader,
                    work_item_id=work_item_id,
                )
            )

    async def alive(self) -> bool:
        """Whether the session still has a member: the backend's word for a sandboxed one,
        else whether its process group has one. A remote launch has no local group to ask.
        Nothing in production calls it yet (2c/2d do)."""
        if self.run is not None:
            raise RuntimeError("a remote launch has no local group to ask")
        if self.backend is not None:
            return await self.backend.alive(self.key)
        return proc_identity.group_alive(self.key.pgid, self.key.pid_start_time)

    async def turn_end_sync(self) -> None:
        """What a turn leaves, brought and published while the session goes on: the result
        file back from its sandbox, and the item branch out of it. Unlike `teardown` it
        closes nothing and forgets no mount record. Nothing in production calls it yet."""
        if self.backend is None:
            return
        await self.backend.collect(
            self.session_id, self.result_path, work_item_id=self.work_item_id
        )
        if self.refs:
            await _sp._sync_refs(
                self.db, self.backend, self.refs, self.work_item_id, self.session_id, final=False
            )

    async def finish_turn(self, turn_sid: str, log: Path, *, returncode: int) -> str:
        """The session's status once it has been torn down: a time cap's `capped_out`, or the
        result file and exit code read through every adjustment below, written to the row
        `turn_sid` names. `log` is the log this turn wrote; `returncode` how its process
        exited. Every read of a row (a pause, the abandoned jobs) is `turn_sid`'s; what names
        the launch (its sandbox, the mount record) stays `self.session_id`."""
        db, session_id, work_item_id = self.db, self.session_id, self.work_item_id
        run, backend, run_dirs = self.run, self.backend, self.run_dirs
        node_id, hook_point = self.node_id, self.hook_point
        result_path, reader, files = self.result_path, self.reader, self.files
        runner, agent = self.runner, self.agent
        require_result_file, post_resolve = self.require_result_file, self.post_resolve
        rate_limit_key, cidfile = self.rate_limit_key, self.cidfile
        if runner is not None:
            from kraft.remote import runs as _remote_runs
        if run is not None and run.capped and run.capped is not self.run_cap_taken:
            # the machine's own cap fired first. The run keeps its cap for good, so each cap is
            # taken once, by the turn it stopped: a later turn does not inherit it.
            self.run_cap_taken = run.capped
            if not self.capped:
                self.capped, self.hit = True, caps.Hit(**run.capped)
        # `capped` and `hit` are one turn's: the next turn of an open agent starts clear.
        capped, hit = self.capped, self.hit
        self.capped, self.hit = False, None
        if capped:
            assert hit is not None

            def _capped(c):
                store.session_exited(
                    c,
                    turn_sid,
                    "capped_out",
                    None,
                    _usage.read(log, result_path, reader),
                    reader=reader,
                    work_item_id=work_item_id,
                )
                events.append(
                    c,
                    work_item_id,
                    LimitEvent.TIME_CAP_REACHED,
                    hit.payload(node_id=node_id, task=hook_point, session_id=turn_sid),
                )

            with open(log, "a") as fh:
                fh.write(f"\nkraft: stopped: {hit.reason}\n")
            await _sp.note_cut_off_subagents(log, reader)
            await db.write(_capped)
            return caps.TIME_CAPPED
        status = _sp._resolve(result_path, returncode)
        # `docker run` itself failing to launch (daemon down, image pull failed)
        # is Kraft's own launcher not reaching the sandboxed command at all --
        # the same "config problem, not a task failure" class as the
        # FileNotFoundError branch above, one step later and inside the sandboxed
        # path only (Kraft-nc9gm). Checked before every other status adjustment
        # below so it can't be shadowed by require_result_file or post_resolve.
        if (
            backend is not None
            and status == "failed"
            # An ACP client that failed before it ran the sandbox command never started a sandbox
            # either: its early exit is its own failure.
            and (agent is None or agent.started_marker_exists())
            and backend.launch_failed(cidfile, returncode)
        ):
            status = "config_error"
        if runner is not None and returncode == 78 and status == "failed":
            status = "config_error"  # the machine could not start the command (remote/standin.py)
        if runner is not None and returncode == _remote_runs.REMOTE_GAVE_UP:
            status = "unknown"  # the machine is out of reach, as a process that vanished is
        # A session that exits clean with no result file at all never reached the
        # end of its own contract -- `_resolve`'s exit-code fallback cannot tell
        # "no contract" (a plain subprocess hook) from "broke the contract" (an
        # agent hook), so the caller who knows which one this is says so
        # explicitly (Kraft-avpe). Before the rate-limit check below: a rejected
        # launch also has no result file "by construction", and that branch's own
        # unconditional overwrite is what protects it, not an exclusion here.
        if (
            require_result_file
            and status == "done"
            and _sp._resolve_result_file(result_path) is None
        ):
            status = "failed"
        if require_result_file:
            status = await _sp.fail_abandoned_jobs(
                db, turn_sid, log, status, reader, work_item_id=work_item_id
            )
        rate_limit = _sp._rate_limit_rejection(log, reader=reader)
        if rate_limit is not None:
            # A rejected launch produced no artifact by construction, so this
            # skips `post_resolve` (agent.py's artifact-presence check) entirely
            # rather than let it downgrade an already-correct status to "failed".
            status = "rate_limited"
            await db.write(
                lambda c, rl=rate_limit: events.append(
                    c,
                    work_item_id,
                    LimitEvent.RATE_LIMIT_HIT,
                    {**asdict(rl), **(rate_limit_key or {}), "node_id": node_id},
                )
            )
        elif post_resolve is not None:
            status = post_resolve(status, log, returncode)
        # A human pausing the item SIGTERMs this child, so a non-zero rc here may mean
        # "stopped on purpose" rather than "failed". The row is the authority.
        if (
            await db.write(lambda c: store.session_status(c, turn_sid, work_item_id=work_item_id))
            == SessionStatus.PAUSED
        ):
            # `teardown` records a pause's usage too, from the same log, and does not run for a
            # turn the supervisor ends by its log (a Stop that cancels and leaves the agent open):
            # both writers are guarded on the row still being paused, so whichever comes second
            # writes the same numbers.
            await db.write(
                lambda c: store.record_pause_usage(
                    c,
                    turn_sid,
                    _usage.read(log, result_path, reader),
                    reader,
                    work_item_id=work_item_id,
                )
            )
            return "paused"
        if self.oom is not None:
            status = await _sp.record_oom_kill(db, work_item_id, turn_sid, log, self.oom, status)
        # Before the status is recorded, so a capture that fails fails the writer.
        status = await _sp.capture_outputs(
            db,
            run_dirs,
            work_item_id,
            session_id,
            files,
            status,
        )
        if rate_limit is None and status != "unknown":
            await _sp.note_cut_off_subagents(log, reader)
        fields = _sp.read_result_fields(
            result_path, summary=item_paths.recorded_summary(run_dirs, work_item_id, files)
        )
        seen = _usage.read(log, result_path, reader)
        await db.write(
            lambda c: store.session_exited(
                c,
                turn_sid,
                status,
                fields["summary_ref"],
                seen,
                concerns=fields["concerns"],
                question=fields["question"],
                reader=reader,
                work_item_id=work_item_id,
            )
        )
        return status
