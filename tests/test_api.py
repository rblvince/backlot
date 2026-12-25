import asyncio
import json
from pathlib import Path

import pytest
from conftest import make_run, write_direction, write_qc
from fastapi.testclient import TestClient

from backlot.api import create_app, run_events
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
    assert [s["stage"] for s in one["stages"]] == ["script", "continuity", "critique", "direction",
                                                   "shot-plan", "voice-takes", "render", "qc"]


def test_unknown_episode_is_404(client):
    assert client.get("/episodes/9").status_code == 404
    assert client.get("/episodes/9/runs").status_code == 404
    assert client.post("/episodes/9/runs", json={}).status_code == 404


def test_start_a_run_then_read_it(client, calls, tmp_path):
    response = client.post("/episodes/2/runs", json={"gate": True})
    assert response.status_code == 202
    assert response.json()["run_id"] == NOW
    assert response.json()["stages"] == ["continuity", "critique", "shot-plan"]
    assert [s.name for s in calls] == ["continuity", "critique", "shot-plan"]
    assert "--no-judge" in calls[1].argv
    runs = client.get("/episodes/2/runs").json()
    assert [r["run_id"] for r in runs] == [NOW]
    assert client.get(f"/episodes/2/runs/{NOW}").json()["ok"] is True
    report = client.get(f"/episodes/2/runs/{NOW}/reports/critique.json")
    assert (report.status_code, report.text) == (200, "critique ok")
    assert client.get("/episodes/2").json()["next_step"] == "direction"  # nothing directed in Regia yet
    assert client.get("/runs/active").json() is None


def test_the_direction_reports_locks_and_the_latest_qc(client, lab, tmp_path):
    assert client.get("/episodes/2/direction").json() == {"found": False, "locked": 0, "total": 0, "qc": None}
    write_direction(lab, "EP-002_tuesday", ["bloccata", "bozza", "bozza"])
    write_qc(tmp_path / "runs", 2, "20261225-090000", {"ok": True, "video": "EP-002_v001.mp4", "checks": []})
    view = client.get("/episodes/2/direction").json()
    assert (view["found"], view["locked"], view["total"]) == (True, 1, 3)
    assert view["qc"] == {"run_id": "20261225-090000", "ok": True, "video": "EP-002_v001.mp4", "detail": "",
                          "failed": []}
    assert client.get("/episodes/9/direction").status_code == 404


def test_qc_is_opt_in(client, calls):
    client.post("/episodes/2/runs", json={})
    assert "qc" not in [s.name for s in calls]
    client.post("/episodes/2/runs", json={"qc": True})
    assert [s.name for s in calls][-1] == "qc"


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
    assert client.get("/runs/active").json()["run_id"] == "busy"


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
    stages = {s["stage"]: s["detail"] for s in client.get("/episodes/2").json()["stages"]}
    assert stages["render"] == "no Puntata folder"
    assert stages["direction"] == "no direction in Regia yet"
    assert client.post("/episodes/2/runs", json={}).status_code == 404
    assert client.get("/runs/active").json() is None


# --- human choices: notes, plan, takes ---

def critique_run(tmp_path: Path, run_id: str = "20261224-090000") -> None:
    from test_choices import CRITIQUE, PLAN, run_with
    run_with(tmp_path / "runs", run_id, critique=CRITIQUE, plan=PLAN)


def test_notes_are_listed_and_triaged(client, tmp_path):
    critique_run(tmp_path)
    notes = client.get("/episodes/2/notes").json()
    assert notes["run_id"] == "20261224-090000" and len(notes["notes"]) == 2
    key = notes["notes"][0]["key"]
    after = client.put(f"/episodes/2/notes/{key}", json={"decision": "dismiss"}).json()
    assert after["notes"][0]["decision"] == "dismiss"
    cleared = client.put(f"/episodes/2/notes/{key}", json={"decision": None}).json()
    assert cleared["notes"][0]["decision"] is None


def test_triaging_an_unknown_note_or_with_a_bad_decision_fails(client, tmp_path):
    critique_run(tmp_path)
    assert client.put("/episodes/2/notes/nope", json={"decision": "keep"}).status_code == 404
    key = client.get("/episodes/2/notes").json()["notes"][0]["key"]
    assert client.put(f"/episodes/2/notes/{key}", json={"decision": "maybe"}).status_code == 422


def test_the_plan_is_approved_and_the_board_moves_on(client, tmp_path):
    critique_run(tmp_path)
    assert client.get("/episodes/2/plan").json()["approved"] is False
    shot_plan = next(s for s in client.get("/episodes/2").json()["stages"] if s["stage"] == "shot-plan")
    assert (shot_plan["state"], shot_plan["detail"]) == ("partial", "waiting for your approval")
    assert client.put("/episodes/2/plan/approval", json={"approved": True}).json()["approved"] is True
    shot_plan = next(s for s in client.get("/episodes/2").json()["stages"] if s["stage"] == "shot-plan")
    assert shot_plan["state"] == "done"
    assert client.put("/episodes/2/plan/approval", json={"approved": False}).json()["approved"] is False


def test_approving_with_no_plan_is_a_conflict(client):
    assert client.put("/episodes/2/plan/approval", json={"approved": True}).status_code == 409


def make_takes(lab: Path) -> Path:
    takes = lab / "puntata" / "episodi" / "EP-002_tuesday" / "audio" / "takes"
    takes.mkdir(parents=True)
    entries = [{"line": "S01-B01", "n": n, "speed": 1.0, "seconds": 1.5, "wav": f"S01-B01_t{n}.wav", "fits": True}
               for n in (1, 2)]
    (takes / "takes.json").write_text(json.dumps(entries), encoding="utf-8")
    for entry in entries:
        (takes / entry["wav"]).write_bytes(b"RIFF....WAVE")
    return takes


def test_takes_are_listed_played_and_picked(client, lab, calls):
    make_takes(lab)
    assert [t["n"] for t in client.get("/episodes/2/takes").json()] == [1, 2]
    audio = client.get("/episodes/2/takes/S01-B01_t2.wav")
    assert audio.status_code == 200 and audio.headers["content-type"] == "audio/wav"
    assert client.get("/episodes/2/takes/takes.json").status_code == 404
    picked = client.post("/episodes/2/takes/S01-B01/pick", json={"take": 2}).json()
    assert [t["picked"] for t in picked] == [False, True]
    assert calls[-1].argv[4:7] == ("pick", str(lab / "puntata" / "episodi" / "EP-002_tuesday"), "S01-B01")
    assert calls[-1].argv[7] == "2"


def test_picking_a_take_that_does_not_exist_is_404(client, lab, calls):
    make_takes(lab)
    assert client.post("/episodes/2/takes/S01-B01/pick", json={"take": 9}).status_code == 404
    assert calls == []


def test_a_failed_pick_is_reported_and_not_recorded(lab, tmp_path):
    make_takes(lab)
    failing = TestClient(create_app(Paths(lab), tmp_path / "runs", runner=lambda stage: (1, "lipsync broke"),
                                    clock=fixed_clock))
    response = failing.post("/episodes/2/takes/S01-B01/pick", json={"take": 1})
    assert response.status_code == 502 and "lipsync broke" in response.json()["detail"]
    assert all(not t["picked"] for t in failing.get("/episodes/2/takes").json())


def test_the_active_run_reports_each_stage_as_it_goes(lab, tmp_path):
    seen: list[dict[str, object]] = []
    app = create_app(Paths(lab), tmp_path / "runs", runner=lambda s: (seen.append(
        app.state.runs.active.model_dump(mode="json")) or 0, "ok"), clock=fixed_clock)
    TestClient(app).post("/episodes/2/runs", json={})
    assert [s["current"] for s in seen] == ["continuity", "critique", "shot-plan"]
    assert seen[0]["stages"] == ["continuity", "critique", "shot-plan"]
    assert seen[0]["finished"] == []
    assert seen[2]["finished"] == [{"stage": "continuity", "code": 0}, {"stage": "critique", "code": 0}]
    assert app.state.runs.active is None


def test_events_end_at_once_when_nothing_runs(client):
    response = client.get("/runs/active/events")
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.text == "event: end\ndata: null\n\n"


def test_events_follow_a_run_until_it_ends(lab, tmp_path):
    app = create_app(Paths(lab), tmp_path / "runs", runner=lambda s: (0, ""), clock=fixed_clock)
    slot = app.state.runs
    slot.claim(2, "r1", ("continuity", "critique"))
    steps = iter([lambda: slot.started("continuity"), lambda: None,
                  lambda: slot.finished("continuity", 0), slot.release])

    async def pause() -> None:
        next(steps)()

    async def collect() -> list[str]:
        return [event async for event in run_events(lambda: slot.active, pause)]

    events = asyncio.run(collect())
    assert [e.split("\n")[0] for e in events] == ["event: run"] * 3 + ["event: end"]
    last = json.loads(events[2].split("data: ")[1])
    assert last["current"] is None
    assert last["finished"] == [{"stage": "continuity", "code": 0}]
