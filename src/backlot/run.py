"""Execute the stages, keep every report, and write one run summary."""

import json
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from backlot.pipeline import Stage

Runner = Callable[[Stage], tuple[int, str]]
STAGE_TIMEOUT_S = 1800


@dataclass(frozen=True)
class Outcome:
    stage: str
    code: int | None  # None = skipped after a gate failed
    report: str


def subprocess_runner(stage: Stage) -> tuple[int, str]:
    try:
        r = subprocess.run(list(stage.argv), cwd=stage.cwd, capture_output=True, text=True, timeout=STAGE_TIMEOUT_S, check=False)
    except (OSError, subprocess.SubprocessError) as error:
        return 127, f"{stage.name}: cannot run {stage.argv[0]}: {error}\n"
    return r.returncode, r.stdout + (f"\n--- stderr ---\n{r.stderr}" if r.stderr.strip() else "")


def execute(chain: list[Stage], run_dir: Path, runner: Runner = subprocess_runner) -> list[Outcome]:
    run_dir.mkdir(parents=True, exist_ok=True)
    outcomes: list[Outcome] = []
    stopped = False
    for stage in chain:
        if stopped:
            outcomes.append(Outcome(stage.name, None, stage.report))
            continue
        code, output = runner(stage)
        (run_dir / stage.report).write_text(output, encoding="utf-8")
        outcomes.append(Outcome(stage.name, code, stage.report))
        stopped = code != 0 and stage.gate
    summary = {"ok": all(o.code == 0 for o in outcomes),
               "stages": [{"stage": o.stage, "code": o.code, "report": o.report} for o in outcomes]}
    (run_dir / "run.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return outcomes
