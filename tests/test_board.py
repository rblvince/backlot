from pathlib import Path

import pytest
from conftest import make_episode, make_run, write_direction, write_qc

from backlot.board import episode_status, list_episodes
from backlot.choices import Choices, save_choices
from backlot.pipeline import Paths


@pytest.fixture
def series(tmp_path: Path) -> Paths:
    lab = tmp_path / "lab"
    make_episode(lab, 1, "Monday", shots=2, rendered=("S01_v001.mp4", "S02_v002.mp4", "notes.txt"))
    make_episode(lab, 2, "Tuesday", shots=3, rendered=("S01_v001.mp4", "S01_v002.mp4"), copione=False)
    return Paths(lab)


def states(episode) -> dict[str, str]:
    return {s.stage: s.state for s in episode.stages}


def test_lists_every_episode_of_the_series_in_order(series, tmp_path):
    episodes = list_episodes(series, tmp_path / "runs")
    assert [(e.number, e.title) for e in episodes] == [(1, "Monday"), (2, "Tuesday")]


def test_an_episode_never_run_waits_on_continuity(series, tmp_path):
    episode = episode_status(series, tmp_path / "runs", 1)
    assert states(episode) == {"script": "done", "continuity": "todo", "critique": "todo", "direction": "todo",
                               "shot-plan": "todo", "voice-takes": "todo", "render": "done", "qc": "todo"}
    assert [s.stage for s in episode.stages] == ["script", "continuity", "critique", "direction", "shot-plan",
                                                 "voice-takes", "render", "qc"]
    assert episode.next_step == "continuity"
    assert episode.latest_run is None


def test_render_counts_shots_with_at_least_one_take(series, tmp_path):
    episode = episode_status(series, tmp_path / "runs", 2)
    render = next(s for s in episode.stages if s.stage == "render")
    assert (render.state, render.detail) == ("partial", "1/3 shots rendered")


def test_script_without_copione_is_partial(series, tmp_path):
    episode = episode_status(series, tmp_path / "runs", 2)
    assert states(episode)["script"] == "partial"
    assert episode.next_step == "script"


def test_chain_stages_come_from_the_latest_run(series, tmp_path):
    runs = tmp_path / "runs"
    make_run(runs, 1, "20261224-050000", [("continuity", 0)])
    make_run(runs, 1, "20261225-090000-000001",
             [("continuity", 0), ("critique", 0), ("shot-plan", 2), ("voice-takes", None)])
    episode = episode_status(series, runs, 1)
    assert episode.latest_run == "20261225-090000-000001"
    assert states(episode) == {"script": "done", "continuity": "done", "critique": "done", "direction": "todo",
                               "shot-plan": "failed", "voice-takes": "skipped", "render": "done", "qc": "todo"}
    assert episode.next_step == "direction"


CHAIN_DONE = (("continuity", 0), ("critique", 0), ("shot-plan", 0), ("voice-takes", 0))
GOOD_QC = {"ok": True, "video": "EP-001_v001.mp4", "checks": []}


def stage(episode, name: str) -> tuple[str, str]:
    found = next(s for s in episode.stages if s.stage == name)
    return found.state, found.detail


def test_a_finished_episode_has_no_next_step(series, tmp_path):
    runs = tmp_path / "runs"
    write_qc(runs, 1, "20261225-090000", GOOD_QC, before=CHAIN_DONE)
    save_choices(runs, 1, Choices(plan="20261225-090000"))
    write_direction(series.lab, "EP-001_monday", ["bloccata", "bloccata"])
    assert episode_status(series, runs, 1).next_step is None


def test_direction_counts_the_locked_shots(series, tmp_path):
    runs = tmp_path / "runs"
    assert stage(episode_status(series, runs, 1), "direction") == ("todo", "no direction in Regia yet")
    write_direction(series.lab, "EP-001_monday", ["bozza", "bozza"])
    assert stage(episode_status(series, runs, 1), "direction") == ("partial", "0/2 shots locked")
    write_direction(series.lab, "EP-001_monday", ["bloccata", "bozza"])
    assert stage(episode_status(series, runs, 1), "direction") == ("partial", "1/2 shots locked")
    write_direction(series.lab, "EP-001_monday", ["bloccata", "bloccata"])
    assert stage(episode_status(series, runs, 1), "direction") == ("done", "2/2 shots locked")


def test_an_approved_plan_stays_partial_until_every_shot_is_locked(series, tmp_path):
    runs = tmp_path / "runs"
    make_run(runs, 1, "20261225-090000", list(CHAIN_DONE))
    save_choices(runs, 1, Choices(plan="20261225-090000"))
    assert stage(episode_status(series, runs, 1), "shot-plan") == ("done", "")  # no direction: nothing to wait on
    write_direction(series.lab, "EP-001_monday", ["bloccata", "bozza"])
    assert stage(episode_status(series, runs, 1), "shot-plan") == ("partial", "approved, 1/2 shots locked")
    write_direction(series.lab, "EP-001_monday", ["bloccata", "bloccata"])
    assert stage(episode_status(series, runs, 1), "shot-plan") == ("done", "")


def test_qc_comes_from_the_latest_report(series, tmp_path):
    runs = tmp_path / "runs"
    write_qc(runs, 1, "20261224-090000", {"ok": None, "video": None, "detail": "no export yet", "checks": []})
    assert stage(episode_status(series, runs, 1), "qc") == ("todo", "no export yet")
    write_qc(runs, 1, "20261225-090000", {"ok": False, "video": "EP-001_v002.mp4", "checks": [
        {"check": "held frames", "ok": False, "detail": ""}, {"check": "loudness", "ok": False, "detail": ""}]})
    assert stage(episode_status(series, runs, 1), "qc") == ("failed", "held frames, loudness")
    write_qc(runs, 1, "20261226-090000", GOOD_QC)
    assert stage(episode_status(series, runs, 1), "qc") == ("done", "EP-001_v001.mp4")


def test_unknown_episode_raises(series, tmp_path):
    with pytest.raises(LookupError):
        episode_status(series, tmp_path / "runs", 9)


def test_missing_puntata_folder_means_nothing_rendered(tmp_path):
    lab = tmp_path / "lab"
    make_episode(lab, 3, "Wednesday", shots=2)
    for item in (lab / "puntata" / "episodi" / "EP-003_wednesday" / "render").iterdir():
        item.unlink()
    (lab / "puntata" / "episodi" / "EP-003_wednesday" / "render").rmdir()
    (lab / "puntata" / "episodi" / "EP-003_wednesday").rmdir()
    render = next(s for s in episode_status(Paths(lab), tmp_path / "runs", 3).stages if s.stage == "render")
    assert (render.state, render.detail) == ("todo", "no Puntata folder")


def test_a_broken_run_file_is_ignored(series, tmp_path):
    runs = tmp_path / "runs"
    make_run(runs, 1, "20261224-050000", [("continuity", 0)])
    broken = runs / "ep01" / "20261225-050000"
    broken.mkdir()
    (broken / "run.json").write_text("{not json", encoding="utf-8")
    assert episode_status(series, runs, 1).latest_run == "20261224-050000"
