import json
from pathlib import Path

import pytest

from backlot.cli import main
from backlot.pipeline import Paths, Stage, stages
from backlot.run import execute, subprocess_runner


@pytest.fixture
def lab(tmp_path: Path) -> Path:
    (tmp_path / "puntata" / "episodi" / "EP-002_tuesday").mkdir(parents=True)
    return tmp_path


def test_stages_wire_the_shot_plan_into_take_two(lab, tmp_path):
    chain = stages(Paths(lab), 2, tmp_path / "run", voices=True, gate=True)
    assert [s.name for s in chain] == ["continuity", "critique", "shot-plan", "voice-takes"]
    plan = str(tmp_path / "run" / "shotplan.json")
    assert plan in chain[2].argv and plan in chain[3].argv
    assert chain[2].argv[4].endswith("episodes/ep02/script.json")
    assert chain[0].gate and not chain[1].gate and not chain[2].gate


def test_the_shot_plan_checks_the_direction_when_there_is_one(lab, tmp_path):
    plan = stages(Paths(lab), 2, tmp_path, voices=False, gate=True)[2]
    assert "--direction" not in plan.argv
    direction = lab / "puntata" / "episodi" / "EP-002_tuesday" / "direzione.json"
    direction.write_text("{}", encoding="utf-8")
    plan = stages(Paths(lab), 2, tmp_path, voices=False, gate=True)[2]
    assert plan.argv[plan.argv.index("--direction") + 1] == str(direction)


def test_critique_reads_the_copione_with_rules_only_by_default(lab, tmp_path):
    critique = stages(Paths(lab), 2, tmp_path, voices=False, gate=True)[1]
    assert critique.cwd == lab / "red-pen" and critique.report == "critique.json"
    assert critique.argv[5].endswith("episodes/ep02/copione.md")
    assert ("--format", "copione") == critique.argv[6:8] and "--no-judge" in critique.argv
    judged = stages(Paths(lab), 2, tmp_path, voices=False, gate=True, judge=True)[1]
    assert "--no-judge" not in judged.argv


def test_voices_are_opt_in_and_gate_can_be_lifted(lab, tmp_path):
    chain = stages(Paths(lab), 2, tmp_path, voices=False, gate=False)
    assert [s.name for s in chain] == ["continuity", "critique", "shot-plan"]
    assert not chain[0].gate


def test_unknown_episode_is_an_error(lab, tmp_path):
    with pytest.raises(FileNotFoundError):
        stages(Paths(lab), 9, tmp_path, voices=False, gate=True)


def stage(name: str, gate: bool) -> Stage:
    return Stage(name, Path("."), ("true",), f"{name}.txt", gate)


def test_a_failed_gate_skips_the_rest(tmp_path):
    codes = {"continuity": 1, "shot-plan": 0}
    outcomes = execute([stage("continuity", True), stage("shot-plan", False)], tmp_path,
                       runner=lambda s: (codes[s.name], f"{s.name} output"))
    assert [(o.stage, o.code) for o in outcomes] == [("continuity", 1), ("shot-plan", None)]
    assert (tmp_path / "continuity.txt").read_text() == "continuity output"
    assert json.loads((tmp_path / "run.json").read_text())["ok"] is False


def test_a_soft_failure_keeps_going(tmp_path):
    outcomes = execute([stage("shot-plan", False), stage("voice-takes", True)], tmp_path,
                       runner=lambda s: (1 if s.name == "shot-plan" else 0, ""))
    assert [o.code for o in outcomes] == [1, 0]


def test_subprocess_runner_reports_missing_programs(tmp_path):
    code, out = subprocess_runner(Stage("x", tmp_path, ("no-such-program-xyz",), "x.txt", True))
    assert code == 127 and "cannot run" in out
    code, out = subprocess_runner(Stage("y", tmp_path, ("sh", "-c", "echo hi; echo oops >&2"), "y.txt", True))
    assert code == 0 and "hi" in out and "oops" in out


def test_cli_runs_and_reports(lab, tmp_path, capsys):
    rc = main(["run", "2", "--lab", str(lab), "--runs", str(tmp_path / "runs")], runner=lambda s: (0, "ok"))
    assert rc == 0
    assert "run ok" in capsys.readouterr().out
    assert main(["run", "7", "--lab", str(lab)], runner=lambda s: (0, "")) == 2
    assert main(["run", "2", "--lab", str(lab), "--runs", str(tmp_path / "r2")], runner=lambda s: (1, "")) == 1


def test_cli_targets_another_series(lab, tmp_path):
    seen = []
    rc = main(["run", "2", "--lab", str(lab), "--series", "low-signal", "--runs", str(tmp_path / "r")],
              runner=lambda s: seen.append(s.argv) or (0, ""))
    assert rc == 0
    assert seen[0][2].endswith("serie/low-signal")
    assert "serie/low-signal/episodes/ep02/script.json" in seen[2][4]


def test_cli_passes_judge_to_red_pen(lab, tmp_path):
    seen = []
    main(["run", "2", "--lab", str(lab), "--judge", "--runs", str(tmp_path / "r")],
         runner=lambda s: seen.append(s.argv) or (0, ""))
    assert "--no-judge" not in seen[1]


def test_cli_serves_the_api_on_localhost(lab, tmp_path):
    served = {}
    rc = main(["serve", "--lab", str(lab), "--runs", str(tmp_path / "r")],
              serve=lambda app, host, port: served.update(app=app, host=host, port=port))
    assert rc == 0
    assert (served["host"], served["port"]) == ("127.0.0.1", 8100)
    assert served["app"].title == "Backlot"


def test_run_ids_sort_by_time():
    from backlot.run import timestamp

    first, second = timestamp(), timestamp()
    assert len(first) == len("20261225-101500-123456") and first <= second


def test_gears_do_not_inherit_backlots_virtualenv(tmp_path, monkeypatch):
    from backlot.run import gear_env

    assert gear_env({"VIRTUAL_ENV": "/x/.venv", "PATH": "/bin"}) == {"PATH": "/bin"}
    monkeypatch.setenv("VIRTUAL_ENV", "/somewhere/.venv")
    code, out = subprocess_runner(Stage("env", tmp_path, ("sh", "-c", 'echo "[${VIRTUAL_ENV:-unset}]"'), "e.txt", True))
    assert (code, out.strip()) == (0, "[unset]")
