"""The direction set in Regia, as the board sees it: how many shots are locked, and what the latest QC said."""

import json
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from backlot.history import RunNotFound, list_runs, read_report
from backlot.pipeline import Paths

DIRECTION_FILE = "direzione.json"
LOCKED = "bloccata"
QC_STAGE = "qc"


class QcSummary(BaseModel):
    model_config = ConfigDict(frozen=True)
    run_id: str
    ok: bool | None  # None: nothing to check yet
    video: str | None
    detail: str = ""
    failed: tuple[str, ...] = ()


class DirectionView(BaseModel):
    model_config = ConfigDict(frozen=True)
    found: bool
    locked: int
    total: int
    qc: QcSummary | None


def read_locks(paths: Paths, n: int) -> tuple[int, int] | None:
    """(locked, total) shots of the episode's direction; None when there is no readable direction."""
    try:
        data = json.loads((paths.episode_dir(n) / DIRECTION_FILE).read_text(encoding="utf-8"))
    except (FileNotFoundError, OSError, ValueError):
        return None
    shots = data.get("shot") if isinstance(data, dict) else None
    if not isinstance(shots, list):
        return None
    cards = [s for s in shots if isinstance(s, dict)]
    return sum(1 for s in cards if s.get("stato") == LOCKED), len(cards)


def latest_qc(runs: Path, n: int) -> QcSummary | None:
    """The newest run whose QC wrote a readable report."""
    for run in list_runs(runs, n):
        stage = next((s for s in run.stages if s.stage == QC_STAGE and s.code is not None), None)
        if stage is None:
            continue
        summary = _summary(runs, n, run.run_id, stage.report)
        if summary is not None:
            return summary
    return None


def _summary(runs: Path, n: int, run_id: str, name: str) -> QcSummary | None:
    try:
        report = json.loads(read_report(runs, n, run_id, name))
    except (RunNotFound, ValueError):
        return None
    if not isinstance(report, dict) or report.get("ok") not in (True, False, None):
        return None
    checks = report.get("checks")
    failed = tuple(str(c.get("check", "?")) for c in checks if isinstance(c, dict) and c.get("ok") is False) \
        if isinstance(checks, list) else ()
    video = report.get("video")
    return QcSummary(run_id=run_id, ok=report.get("ok"), video=video if isinstance(video, str) else None,
                     detail=str(report.get("detail", "")), failed=failed)


def direction_view(paths: Paths, runs: Path, n: int) -> DirectionView:
    locks = read_locks(paths, n)
    locked, total = locks if locks is not None else (0, 0)
    return DirectionView(found=locks is not None, locked=locked, total=total, qc=latest_qc(runs, n))
