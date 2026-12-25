"""Past runs, read back from runs/epNN/<run id>/run.json. Ids and report names are checked before any path is built."""

import json
import re
from pathlib import Path

from pydantic import BaseModel, ConfigDict

RUN_ID = re.compile(r"\d{8}-\d{6}(-\d{6})?")
ARTIFACTS = frozenset({"shotplan.json"})
MAX_REPORT_BYTES = 2_000_000


class RunNotFound(LookupError):
    """No such run, or no such report in it."""


class StageResult(BaseModel):
    model_config = ConfigDict(frozen=True)
    stage: str
    code: int | None  # None = skipped after a gate failed
    report: str


class RunSummary(BaseModel):
    model_config = ConfigDict(frozen=True)
    run_id: str
    ok: bool
    stages: tuple[StageResult, ...]


def episode_runs_dir(runs: Path, n: int) -> Path:
    return runs / f"ep{n:02d}"


def list_runs(runs: Path, n: int) -> list[RunSummary]:
    folder = episode_runs_dir(runs, n)
    if not folder.is_dir():
        return []
    found = [_load(child) for child in folder.iterdir() if RUN_ID.fullmatch(child.name)]
    return sorted((run for run in found if run is not None), key=lambda run: run.run_id, reverse=True)


def read_run(runs: Path, n: int, run_id: str) -> RunSummary:
    if not RUN_ID.fullmatch(run_id):
        raise RunNotFound(f"no run {run_id!r}")
    run = _load(episode_runs_dir(runs, n) / run_id)
    if run is None:
        raise RunNotFound(f"no run {run_id!r} for episode {n}")
    return run


def read_report(runs: Path, n: int, run_id: str, name: str) -> str:
    run = read_run(runs, n, run_id)
    written = {s.report for s in run.stages if s.code is not None} | ARTIFACTS
    path = episode_runs_dir(runs, n) / run_id / name
    if name not in written or not path.is_file():
        raise RunNotFound(f"no report {name!r} in run {run_id}")
    with path.open("rb") as handle:
        return handle.read(MAX_REPORT_BYTES).decode("utf-8", errors="replace")


def _load(run_dir: Path) -> RunSummary | None:
    try:
        data = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
        return RunSummary(run_id=run_dir.name, ok=data["ok"], stages=data["stages"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
