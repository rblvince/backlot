
import pytest
from conftest import make_run

from backlot.history import RunNotFound, list_runs, read_report, read_run


def test_runs_are_listed_newest_first(tmp_path):
    make_run(tmp_path, 2, "20261224-050000", [("continuity", 1), ("shot-plan", None)])
    make_run(tmp_path, 2, "20261225-090000-000001", [("continuity", 0)])
    runs = list_runs(tmp_path, 2)
    assert [r.run_id for r in runs] == ["20261225-090000-000001", "20261224-050000"]
    assert runs[0].ok and not runs[1].ok
    assert [(s.stage, s.code) for s in runs[1].stages] == [("continuity", 1), ("shot-plan", None)]


def test_no_runs_yet_is_an_empty_list(tmp_path):
    assert list_runs(tmp_path, 4) == []


def test_folders_that_are_not_runs_are_skipped(tmp_path):
    make_run(tmp_path, 2, "20261224-050000", [("continuity", 0)])
    (tmp_path / "ep02" / "notes").mkdir()
    (tmp_path / "ep02" / "20261224-060000").mkdir()  # started, never finished
    assert [r.run_id for r in list_runs(tmp_path, 2)] == ["20261224-050000"]


def test_reads_one_run_and_its_reports(tmp_path):
    run_dir = make_run(tmp_path, 2, "20261224-050000", [("continuity", 0)])
    (run_dir / "shotplan.json").write_text("{}", encoding="utf-8")
    assert read_run(tmp_path, 2, "20261224-050000").ok
    assert read_report(tmp_path, 2, "20261224-050000", "continuity.txt") == "continuity report"
    assert read_report(tmp_path, 2, "20261224-050000", "shotplan.json") == "{}"


@pytest.mark.parametrize("run_id", ["../ep01", "latest", "20261224-050000/../x", ""])
def test_run_ids_are_checked_before_any_path_is_built(tmp_path, run_id):
    with pytest.raises(RunNotFound):
        read_run(tmp_path, 2, run_id)


@pytest.mark.parametrize("name", ["../../etc/passwd", "run.json", "other.txt", "skipped.txt"])
def test_only_reports_the_run_names_can_be_read(tmp_path, name):
    make_run(tmp_path, 2, "20261224-050000", [("continuity", 0), ("skipped", None)])
    with pytest.raises(RunNotFound):
        read_report(tmp_path, 2, "20261224-050000", name)


def test_a_missing_run_is_not_found(tmp_path):
    with pytest.raises(RunNotFound):
        read_run(tmp_path, 2, "20261224-050000")
