"""Execute the stages, keep every report, and write one run summary."""

import json
import os
import subprocess
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Protocol

from backlot.pipeline import Stage

Runner = Callable[[Stage], tuple[int, str]]
STAGE_TIMEOUT_S = 1800


class Progress(Protocol):
    """Told about each stage as the chain goes, so a page can follow the run live."""

    def started(self, stage: str) -> None: ...

    def finished(self, stage: str, code: int | None) -> None: ...


@dataclass(frozen=True)
class Outcome:
    stage: str
    code: int | None  # None = skipped after a gate failed
    report: str


def gear_env(environ: Mapping[str, str] = os.environ) -> dict[str, str]:
    """Each gear runs in its own uv project: Backlot's VIRTUAL_ENV would only make uv warn into the report."""
    return {key: value for key, value in environ.items() if key != "VIRTUAL_ENV"}


def subprocess_runner(stage: Stage) -> tuple[int, str]:
    try:
        r = subprocess.run(list(stage.argv), cwd=stage.cwd, capture_output=True, text=True, timeout=STAGE_TIMEOUT_S,
                           check=False, env=gear_env())
    except (OSError, subprocess.SubprocessError) as error:
        return 127, f"{stage.name}: cannot run {stage.argv[0]}: {error}\n"
    return r.returncode, r.stdout + (f"\n--- stderr ---\n{r.stderr}" if r.stderr.strip() else "")


def new_run_dir(runs: Path, n: int, run_id: str) -> Path:
    return runs / f"ep{n:02d}" / run_id


def timestamp() -> str:
    """Run ids sort by time: 20261225-101500-123456."""
    return datetime.now().strftime("%Y%m%d-%H%M%S-%f")


def execute(chain: list[Stage], run_dir: Path, runner: Runner = subprocess_runner,
            progress: Progress | None = None) -> list[Outcome]:
    run_dir.mkdir(parents=True, exist_ok=True)
    outcomes: list[Outcome] = []
    stopped = False
    for stage in chain:
        if stopped:
            outcomes.append(Outcome(stage.name, None, stage.report))
            if progress:
                progress.finished(stage.name, None)
            continue
        if progress:
            progress.started(stage.name)
        code, output = runner(stage)
        (run_dir / stage.report).write_text(output, encoding="utf-8")
        outcomes.append(Outcome(stage.name, code, stage.report))
        if progress:
            progress.finished(stage.name, code)
        stopped = code != 0 and stage.gate
    summary = {"ok": all(o.code == 0 for o in outcomes),
               "stages": [{"stage": o.stage, "code": o.code, "report": o.report} for o in outcomes]}
    (run_dir / "run.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return outcomes
