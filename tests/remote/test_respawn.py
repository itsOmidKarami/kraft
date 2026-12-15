from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from kraft.remote import respawn


async def test_standin_returns_none_without_remote_runs(monkeypatch, tmp_path):
    monkeypatch.setattr(respawn.runs_mod, "current", lambda: None)
    popen = Mock(side_effect=AssertionError("must not start a process"))
    monkeypatch.setattr(respawn.subprocess, "Popen", popen)
    row = {"work_item_id": "work-1", "id": "step-1", "log_path": str(tmp_path / "step.log")}
    run_dirs = SimpleNamespace(base=tmp_path)

    assert await respawn.standin_for(None, run_dirs, row) is None
    popen.assert_not_called()


async def test_standin_returns_none_when_step_cannot_be_recovered(monkeypatch, tmp_path):
    recover = AsyncMock(return_value=None)
    monkeypatch.setattr(respawn.runs_mod, "current", lambda: SimpleNamespace(recover=recover))
    popen = Mock(side_effect=AssertionError("must not start a process"))
    monkeypatch.setattr(respawn.subprocess, "Popen", popen)
    row = {"work_item_id": "work-1", "id": "step-1", "log_path": str(tmp_path / "step.log")}
    run_dirs = SimpleNamespace(base=tmp_path)

    assert await respawn.standin_for(None, run_dirs, row) is None
    recover.assert_awaited_once_with("work-1", "step-1")
    popen.assert_not_called()
