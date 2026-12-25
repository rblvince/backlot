import json
from pathlib import Path

import pytest
from conftest import make_episode, make_run, write_direction, write_qc

from backlot.direction import direction_view, latest_qc, read_locks
from backlot.pipeline import Paths

EP_DIR = ("puntata", "episodi", "EP-001_monday")


@pytest.fixture
def paths(tmp_path: Path) -> Paths:
    lab = tmp_path / "lab"
    make_episode(lab, 1, "Monday", shots=3)
    return Paths(lab)


def test_counts_locked_shots(paths):
    write_direction(paths.lab, "EP-001_monday", ["bloccata", "bozza", "bloccata"])
    assert read_locks(paths, 1) == (2, 3)


def test_no_direction_file_means_no_locks(paths):
    assert read_locks(paths, 1) is None


def test_no_puntata_folder_means_no_locks(tmp_path):
    lab = tmp_path / "lab"
    make_episode(lab, 1, "Monday", shots=1)
    (lab.joinpath(*EP_DIR) / "render").rmdir()
    lab.joinpath(*EP_DIR).rmdir()
    assert read_locks(Paths(lab), 1) is None


@pytest.mark.parametrize("body", ["not json", "[]", json.dumps({"shot": "S01"}),
                                  json.dumps({"shot": ["S01", {"stato": "bloccata"}]})])
def test_a_malformed_direction_never_crashes(paths, body):
    paths.lab.joinpath(*EP_DIR, "direzione.json").write_text(body, encoding="utf-8")
    assert read_locks(paths, 1) in (None, (1, 1))


def test_latest_qc_reads_the_newest_run_that_checked(paths, tmp_path):
    runs = tmp_path / "runs"
    write_qc(runs, 1, "20261224-090000", {"ok": True, "video": "EP-001_v001.mp4", "checks": []})
    write_qc(runs, 1, "20261225-090000", {"ok": False, "video": "EP-001_v002.mp4", "checks": [
        {"check": "held frames", "ok": False, "detail": "2 holds"},
        {"check": "loudness", "ok": True, "detail": ""},
        {"check": "loop seam", "ok": None, "detail": "not declared"}]})
    make_run(runs, 1, "20261226-090000", [("continuity", 0)])  # newer, but no QC
    qc = latest_qc(runs, 1)
    assert qc is not None
    assert (qc.run_id, qc.ok, qc.video, qc.failed) == ("20261225-090000", False, "EP-001_v002.mp4",
                                                       ("held frames",))


def test_latest_qc_without_an_export(paths, tmp_path):
    runs = tmp_path / "runs"
    write_qc(runs, 1, "20261225-090000", {"ok": None, "video": None, "detail": "no export yet", "checks": []})
    qc = latest_qc(runs, 1)
    assert qc is not None and qc.ok is None and qc.detail == "no export yet"


def test_an_unreadable_qc_report_is_skipped(paths, tmp_path):
    runs = tmp_path / "runs"
    write_qc(runs, 1, "20261224-090000", {"ok": True, "video": "EP-001_v001.mp4", "checks": []})
    write_qc(runs, 1, "20261225-090000", "garbage")
    qc = latest_qc(runs, 1)
    assert qc is not None and qc.run_id == "20261224-090000"


def test_no_qc_yet(paths, tmp_path):
    assert latest_qc(tmp_path / "runs", 1) is None


def test_the_view_puts_locks_and_qc_together(paths, tmp_path):
    runs = tmp_path / "runs"
    write_direction(paths.lab, "EP-001_monday", ["bloccata", "bozza"])
    write_qc(runs, 1, "20261225-090000", {"ok": True, "video": "EP-001_v001.mp4", "checks": []})
    view = direction_view(paths, runs, 1)
    assert (view.found, view.locked, view.total) == (True, 1, 2)
    assert view.qc is not None and view.qc.ok is True


def test_the_view_without_a_direction(paths, tmp_path):
    view = direction_view(paths, tmp_path / "runs", 1)
    assert (view.found, view.locked, view.total, view.qc) == (False, 0, 0, None)
