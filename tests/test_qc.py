import json
import shutil
import subprocess
from pathlib import Path

import pytest

from backlot.qc import (
    Measures,
    Span,
    judge,
    latest_export,
    parse_blacks,
    parse_freezes,
    parse_loudness,
    parse_ssim,
    place,
    report,
    shot_starts,
)

HAS_FFMPEG = shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None
needs_ffmpeg = pytest.mark.skipif(not HAS_FFMPEG, reason="ffmpeg not installed")


def clean(**over) -> Measures:
    base = {"duration": 50.0, "freezes": (), "blacks": (), "integrated_lufs": -14.0, "true_peak_dbtp": -1.5,
            "loop_ssim": None}
    return Measures(**(base | over))


def by_name(checks):
    return {c.check: c for c in checks}


def test_parsers_read_ffmpeg_lines():
    vision = ("[freezedetect @ 0x1] lavfi.freezedetect.freeze_start: 1.0417\n"
              "[freezedetect @ 0x1] lavfi.freezedetect.freeze_end: 3.25\n"
              "[freezedetect @ 0x1] lavfi.freezedetect.freeze_start: 9.5\n"
              "[blackdetect @ 0x2] black_start:0 black_end:0.75 black_duration:0.75\n")
    assert parse_freezes(vision, 10.0) == (Span(1.042, 3.25), Span(9.5, 10.0))  # open freeze runs to the end
    assert parse_blacks(vision) == (Span(0.0, 0.75),)
    loud = "M: -20 S: -20 I: -30.0 LUFS\n  Summary:\n  Integrated loudness:\n    I:         -14.3 LUFS\n" \
           "  True peak:\n    Peak:       -0.4 dBFS\n"
    assert parse_loudness(loud) == (-14.3, -0.4)
    assert parse_loudness("no summary") == (None, None)
    assert parse_ssim("SSIM Y:0.9 U:0.9 V:0.9 All:0.912345 (10.5)") == pytest.approx(0.912345)
    assert parse_ssim("") is None


def test_findings_land_on_the_shot_they_fall_in():
    starts = shot_starts({"pezzi": [{"shot": "S01", "durata": 2}, {"shot": "S02", "durata": 3.5},
                                    {"bad": True}, {"shot": "S03", "durata": 1}]})
    assert starts == [(0.0, "S01"), (2.0, "S02"), (5.5, "S03")]
    assert place((Span(2.0, 4.0), Span(6.0, 7.0)), starts) == (Span(2.0, 4.0, "S02"), Span(6.0, 7.0, "S03"))
    assert shot_starts(None) == []


def test_a_clean_render_passes_and_unknowns_stay_unchecked():
    checks = by_name(judge(clean(), target=49.5, loop=None))
    assert checks["freeze"].ok and checks["black"].ok and checks["loudness"].ok and checks["duration"].ok
    assert checks["loop"].ok is None and "no direction file" in checks["loop"].detail
    assert checks["safe-zone"].ok is None


def test_each_defect_fails_its_own_check():
    checks = by_name(judge(clean(freezes=(Span(3, 5),), blacks=(Span(0, 1),), integrated_lufs=-20.0,
                                 duration=60.0, loop_ssim=0.4), target=49.5, loop=True))
    assert [n for n, c in checks.items() if c.ok is False] == ["freeze", "black", "loudness", "duration", "loop"]
    assert not by_name(judge(clean(true_peak_dbtp=0.2), target=None, loop=False))["loudness"].ok
    assert by_name(judge(clean(), target=None, loop=False))["duration"].ok is None
    assert by_name(judge(clean(), target=None, loop=False))["loop"].ok is None
    assert by_name(judge(clean(), target=None, loop=True))["loop"].ok is False  # promised but not measurable
    assert by_name(judge(clean(integrated_lufs=None), target=None, loop=False))["loudness"].ok is None


def test_latest_export_takes_the_highest_version(tmp_path):
    assert latest_export(tmp_path) is None
    (tmp_path / "export").mkdir()
    for name in ("EP-002_v009.mp4", "EP-002_v010.mp4", "EP-002_v011.json", "notes.mp4"):
        (tmp_path / "export" / name).write_text("")
    found = latest_export(tmp_path)
    assert found is not None and found.name == "EP-002_v010.mp4"


def test_no_export_means_nothing_to_check(tmp_path):
    result = report(tmp_path, tmp_path / "script.json")
    assert result["ok"] is None and result["checks"] == []


# --- real ffmpeg on generated clips -------------------------------------------------------------------

def make_clip(path: Path, graph: str, seconds: float) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", graph, "-f", "lavfi", "-i",
                    "sine=frequency=440:sample_rate=48000", "-t", str(seconds), "-shortest",
                    "-pix_fmt", "yuv420p", str(path)], check=True)
    return path


def episode(tmp_path: Path, graph: str, seconds: float, *, loop: bool) -> Path:
    ep = tmp_path / "EP-009_test"
    make_clip(ep / "export" / "EP-009_v001.mp4", graph, seconds)
    (ep / "export" / "EP-009_v001.json").write_text(json.dumps({"pezzi": [{"shot": "S01", "durata": 0.5},
                                                                           {"shot": "S02", "durata": 9.5}]}))
    (ep / "direzione.json").write_text(json.dumps({"loop": loop}))
    return ep


@needs_ffmpeg
def test_ffmpeg_finds_a_held_frame_and_a_broken_loop(tmp_path):
    moving_then_held = "testsrc2=size=108x192:rate=12:duration=1,tpad=stop_mode=clone:stop_duration=3"
    ep = episode(tmp_path, moving_then_held, 4, loop=True)
    (tmp_path / "script.json").write_text(json.dumps({"target_seconds": 4}))
    result = report(ep, tmp_path / "script.json")
    checks = {c["check"]: c for c in result["checks"]}
    assert result["ok"] is False and result["video"] == "EP-009_v001.mp4"
    assert checks["freeze"]["ok"] is False and checks["freeze"]["spans"][0]["shot"] == "S02"
    assert checks["loop"]["ok"] is False
    assert checks["duration"]["ok"] is True
    assert checks["loudness"]["ok"] is not None


@needs_ffmpeg
def test_ffmpeg_accepts_a_seamless_loop(tmp_path):
    ep = episode(tmp_path, "color=c=gray:size=108x192:rate=12", 1, loop=True)
    result = report(ep, tmp_path / "missing.json")
    checks = {c["check"]: c for c in result["checks"]}
    assert checks["loop"]["ok"] is True
    assert checks["duration"]["ok"] is None


# --- the stage and the command ------------------------------------------------------------------------

def test_qc_is_an_opt_in_stage_that_never_stops_the_run(tmp_path):
    from backlot.pipeline import Paths, stages
    (tmp_path / "puntata" / "episodi" / "EP-002_tuesday").mkdir(parents=True)
    assert "qc" not in [s.name for s in stages(Paths(tmp_path), 2, tmp_path / "run", voices=False, gate=True)]
    last = stages(Paths(tmp_path), 2, tmp_path / "run", voices=False, gate=True, qc=True)[-1]
    assert (last.name, last.report, last.gate) == ("qc", "qc.json", False)
    assert last.argv[3:6] == ("backlot", "qc", "2") and str(tmp_path) in last.argv


def test_qc_command_prints_json_and_exits_by_verdict(tmp_path, capsys, monkeypatch):
    from backlot import cli
    (tmp_path / "puntata" / "episodi" / "EP-002_tuesday").mkdir(parents=True)
    assert cli.main(["qc", "2", "--lab", str(tmp_path)]) == 0  # no export yet: nothing to fail
    assert json.loads(capsys.readouterr().out)["ok"] is None
    monkeypatch.setattr("backlot.qc.report", lambda *_: {"ok": False, "checks": []})
    assert cli.main(["qc", "2", "--lab", str(tmp_path)]) == 1
    capsys.readouterr()
    assert cli.main(["qc", "9", "--lab", str(tmp_path)]) == 2
    assert "EP-009" in capsys.readouterr().err
