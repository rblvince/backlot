import json
from pathlib import Path

import pytest

SERIES = "sent-from-friday"


def make_episode(lab: Path, n: int, title: str, shots: int, rendered: tuple[str, ...] = (),
                 copione: bool = True) -> Path:
    """A Puntata episode as the gears see it: script.json, copione.md and a render folder."""
    folder = lab / "puntata" / "serie" / SERIES / "episodes" / f"ep{n:02d}"
    folder.mkdir(parents=True)
    script = {"series": SERIES, "episode": n, "title": title,
              "shots": [{"id": f"S{i:02d}"} for i in range(1, shots + 1)]}
    (folder / "script.json").write_text(json.dumps(script), encoding="utf-8")
    if copione:
        (folder / "copione.md").write_text(f"# Ep. {n}\n", encoding="utf-8")
    render = lab / "puntata" / "episodi" / f"EP-{n:03d}_{title.lower()}" / "render"
    render.mkdir(parents=True)
    for name in rendered:
        (render / name).write_text("", encoding="utf-8")
    return folder


def make_run(runs: Path, n: int, run_id: str, stages: list[tuple[str, int | None]]) -> Path:
    run_dir = runs / f"ep{n:02d}" / run_id
    run_dir.mkdir(parents=True)
    entries = [{"stage": name, "code": code, "report": f"{name}.txt"} for name, code in stages]
    for name, code in stages:
        if code is not None:
            (run_dir / f"{name}.txt").write_text(f"{name} report", encoding="utf-8")
    ok = all(code == 0 for _, code in stages)
    (run_dir / "run.json").write_text(json.dumps({"ok": ok, "stages": entries}), encoding="utf-8")
    return run_dir


def write_direction(lab: Path, folder: str, states: list[str]) -> Path:
    """A Regia direzione.json with one card per state ('bozza' or 'bloccata')."""
    shots = [{"shot": f"S{i:02d}", "intento": "x", "stato": s, "versione": 1} for i, s in enumerate(states, 1)]
    path = lab / "puntata" / "episodi" / folder / "direzione.json"
    path.write_text(json.dumps({"episodio": folder[:6], "shot": shots, "storico": []}), encoding="utf-8")
    return path


def write_qc(runs: Path, n: int, run_id: str, report: dict | str,
             before: tuple[tuple[str, int | None], ...] = (("continuity", 0),)) -> Path:
    """A run whose last stage is the QC, with its qc.json."""
    run_dir = make_run(runs, n, run_id, [*before, ("qc", 0)])
    (run_dir / "qc.txt").unlink()
    (run_dir / "qc.json").write_text(report if isinstance(report, str) else json.dumps(report), encoding="utf-8")
    meta = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    meta["stages"][-1]["report"] = "qc.json"
    (run_dir / "run.json").write_text(json.dumps(meta), encoding="utf-8")
    return run_dir


@pytest.fixture
def lab(tmp_path: Path) -> Path:
    root = tmp_path / "lab"
    make_episode(root, 2, "Tuesday", shots=3)
    return root
