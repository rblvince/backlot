import json
from pathlib import Path

import pytest
from conftest import make_run

from backlot.choices import (
    Choices,
    TakesNotFound,
    latest_notes,
    latest_plan,
    load_choices,
    read_takes,
    save_choices,
    take_file,
)

CRITIQUE = {
    "scenes": 2,
    "findings": [{"rule": "cliche", "scene": 1, "line": 4, "quote": "heart of gold", "message": "a stock phrase"}],
    "reviews": [{"scene": 2, "prompt_version": "v1", "model": "m", "assessments": [
        {"criterion": "subtext", "verdict": "slop", "quote": "I am sad", "note": "says the feeling"},
        {"criterion": "hook", "verdict": "pass", "quote": None, "note": "fine"},
    ]}],
    "failures": [],
}
PLAN = {"episode": 2, "shots": [{"id": "S01", "route": "previz", "reasons": [], "planned_s": 2, "built_s": None}],
        "drift": [{"shot": "S01", "kind": "not-rendered", "message": "no render yet"}]}


def run_with(runs: Path, run_id: str, critique: dict | None = None, plan: dict | None = None) -> Path:
    run_dir = make_run(runs, 2, run_id, [("critique", 0 if critique else 1), ("shot-plan", 0 if plan else 1)])
    if critique:
        (run_dir / "critique.json").write_text(json.dumps(critique), encoding="utf-8")
    if plan:
        (run_dir / "shotplan.json").write_text(json.dumps(plan), encoding="utf-8")
    return run_dir


def test_choices_start_empty_and_round_trip(tmp_path):
    runs = tmp_path / "runs"
    assert load_choices(runs, 2) == Choices()
    saved = Choices(notes={"abc": "dismiss"}, plan="20261225-101500", takes={"S01-B01": 2})
    save_choices(runs, 2, saved)
    assert load_choices(runs, 2) == saved


def test_a_broken_choices_file_reads_as_empty(tmp_path):
    folder = tmp_path / "runs" / "ep02"
    folder.mkdir(parents=True)
    (folder / "choices.json").write_text("{not json", encoding="utf-8")
    assert load_choices(tmp_path / "runs", 2) == Choices()


def test_notes_come_from_the_latest_run_whose_critique_passed(tmp_path):
    runs = tmp_path / "runs"
    run_with(runs, "20261224-090000", critique=CRITIQUE)
    run_with(runs, "20261225-090000")  # critique failed: nothing to triage there
    view = latest_notes(runs, 2)
    assert view.run_id == "20261224-090000"
    assert [(n.source, n.scene, n.label, n.quote) for n in view.notes] == [
        ("rules", 1, "cliche", "heart of gold"),
        ("judge", 2, "subtext: slop", "I am sad"),
    ]
    assert all(n.decision is None for n in view.notes)


def test_note_keys_are_stable_and_carry_the_decision(tmp_path):
    runs = tmp_path / "runs"
    run_with(runs, "20261224-090000", critique=CRITIQUE)
    key = latest_notes(runs, 2).notes[0].key
    run_with(runs, "20261225-090000", critique=CRITIQUE)
    save_choices(runs, 2, Choices(notes={key: "keep"}))
    assert latest_notes(runs, 2).notes[0].key == key
    assert latest_notes(runs, 2).notes[0].decision == "keep"


def test_no_critique_yet_means_no_notes(tmp_path):
    view = latest_notes(tmp_path / "runs", 2)
    assert (view.run_id, view.notes) == (None, ())


def test_the_plan_is_the_latest_written_one_and_knows_its_approval(tmp_path):
    runs = tmp_path / "runs"
    run_with(runs, "20261224-090000", plan=PLAN)
    run_with(runs, "20261225-090000")
    view = latest_plan(runs, 2)
    assert (view.run_id, view.shots[0]["id"], view.drift[0]["kind"], view.approved) == (
        "20261224-090000", "S01", "not-rendered", False)
    save_choices(runs, 2, Choices(plan="20261224-090000"))
    assert latest_plan(runs, 2).approved is True


def test_no_plan_yet(tmp_path):
    view = latest_plan(tmp_path / "runs", 2)
    assert (view.run_id, view.shots, view.approved) == (None, (), False)


@pytest.fixture
def episode(tmp_path: Path) -> Path:
    folder = tmp_path / "EP-002_tuesday"
    takes = folder / "audio" / "takes"
    takes.mkdir(parents=True)
    entries = [{"line": "S01-B01", "n": n, "speed": 1.0, "seconds": 1.5, "wav": f"S01-B01_t{n}.wav", "fits": True}
               for n in (1, 2)]
    (takes / "takes.json").write_text(json.dumps(entries), encoding="utf-8")
    for entry in entries:
        (takes / entry["wav"]).write_bytes(b"RIFF")
    return folder


def test_takes_are_read_with_the_picked_one_marked(episode):
    takes = read_takes(episode, Choices(takes={"S01-B01": 2}))
    assert [(t.line, t.n, t.picked) for t in takes] == [("S01-B01", 1, False), ("S01-B01", 2, True)]


def test_no_takes_recorded_yet(tmp_path):
    assert read_takes(tmp_path / "EP-009_none", Choices()) == []


def test_only_a_listed_take_file_is_served(episode):
    assert take_file(episode, "S01-B01_t1.wav").name == "S01-B01_t1.wav"
    for name in ("../../secret.wav", "takes.json", "S09-B01_t1.wav"):
        with pytest.raises(TakesNotFound):
            take_file(episode, name)
