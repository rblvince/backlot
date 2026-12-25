from pathlib import Path

import pytest
from conftest import make_run
from fastapi.testclient import TestClient

from backlot.api import create_app
from backlot.pipeline import Paths, Stage

NOW = "20261225-101500-000000"


def fixed_clock() -> str:
    return NOW


@pytest.fixture
def calls() -> list[Stage]:
    return []


@pytest.fixture
def client(lab: Path, tmp_path: Path, calls: list[Stage]) -> TestClient:
    def runner(stage: Stage) -> tuple[int, str]:
        calls.append(stage)
        return 0, f"{stage.name} ok"

    return TestClient(create_app(Paths(lab), tmp_path / "runs", runner=runner, clock=fixed_clock))


def test_health(client):
    assert client.get("/health").json() == {"status": "ok", "service": "backlot"}


def test_episodes_and_one_episode(client):
    episodes = client.get("/episodes").json()
    assert [(e["number"], e["title"], e["next_step"]) for e in episodes] == [(2, "Tuesday", "continuity")]
    one = client.get("/episodes/2").json()
    assert [s["stage"] for s in one["stages"]] == ["script", "continuity", "critique", "shot-plan",
                                                   "voice-takes", "render"]


def test_unknown_episode_is_404(client):
    assert client.get("/episodes/9").status_code == 404
    assert client.get("/episodes/9/runs").status_code == 404
    assert client.post("/episodes/9/runs", json={}).status_code == 404


def test_start_a_run_then_read_it(client, calls, tmp_path):
    response = client.post("/episodes/2/runs", json={"gate": True})
    assert response.status_code == 202
    assert response.json() == {"episode": 2, "run_id": NOW}
    assert [s.name for s in calls] == ["continuity", "critique", "shot-plan"]
    assert "--no-judge" in calls[1].argv
    runs = client.get("/episodes/2/runs").json()
    assert [r["run_id"] for r in runs] == [NOW]
    assert client.get(f"/episodes/2/runs/{NOW}").json()["ok"] is True
    report = client.get(f"/episodes/2/runs/{NOW}/reports/critique.json")
    assert (report.status_code, report.text) == (200, "critique ok")
    assert client.get("/episodes/2").json()["next_step"] == "voice-takes"
    assert client.get("/runs/active").json() is None


def test_voices_and_judge_are_opt_in(client, calls):
    client.post("/episodes/2/runs", json={"voices": True, "judge": True})
    assert [s.name for s in calls][-1] == "voice-takes"
    assert "--no-judge" not in calls[1].argv


def test_missing_runs_and_reports_are_404(client, tmp_path):
    make_run(tmp_path / "runs", 2, "20261224-050000", [("continuity", 0)])
    assert client.get("/episodes/2/runs/20261224-060000").status_code == 404
    assert client.get("/episodes/2/runs/20261224-050000/reports/run.json").status_code == 404
    assert client.get("/episodes/2/runs/..%2F..%2Fsecrets").status_code == 404


def test_only_one_run_at_a_time(lab, tmp_path):
    app = create_app(Paths(lab), tmp_path / "runs", runner=lambda s: (0, ""), clock=fixed_clock)
    app.state.runs.claim(2, "busy")
    client = TestClient(app)
    response = client.post("/episodes/2/runs", json={})
    assert response.status_code == 409
    assert client.get("/runs/active").json() == {"episode": 2, "run_id": "busy"}


def test_a_crashing_runner_frees_the_slot(lab, tmp_path):
    def boom(stage: Stage) -> tuple[int, str]:
        raise RuntimeError("gear exploded")

    client = TestClient(create_app(Paths(lab), tmp_path / "runs", runner=boom, clock=fixed_clock),
                        raise_server_exceptions=False)
    client.post("/episodes/2/runs", json={})
    assert client.get("/runs/active").json() is None


def test_bad_body_is_422(client):
    assert client.post("/episodes/2/runs", json={"voices": "maybe"}).status_code == 422


def test_a_series_without_episodes_is_an_empty_board(tmp_path):
    client = TestClient(create_app(Paths(tmp_path / "empty"), tmp_path / "runs"))
    assert client.get("/episodes").json() == []


def test_episode_without_puntata_folder_cannot_run(lab, tmp_path):
    folder = lab / "puntata" / "episodi" / "EP-002_tuesday"
    (folder / "render").rmdir()
    folder.rmdir()
    client = TestClient(create_app(Paths(lab), tmp_path / "runs", runner=lambda s: (0, ""), clock=fixed_clock))
    assert client.get("/episodes/2").json()["stages"][-1]["detail"] == "no Puntata folder"
    assert client.post("/episodes/2/runs", json={}).status_code == 404
    assert client.get("/runs/active").json() is None
