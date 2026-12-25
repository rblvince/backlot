"""The board: every episode of the series and where it stands in the chain, read from files only."""

import json
import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from backlot.choices import load_choices
from backlot.direction import QcSummary, latest_qc, read_locks
from backlot.history import RunSummary, list_runs
from backlot.pipeline import Paths

State = Literal["done", "partial", "failed", "skipped", "todo"]
CHAIN = ("continuity", "critique", "shot-plan", "voice-takes")
EPISODE_FOLDER = re.compile(r"ep(\d{2})")
RENDER = re.compile(r"(S\d+)_v\d+\.mp4")


class StageStatus(BaseModel):
    model_config = ConfigDict(frozen=True)
    stage: str
    state: State
    detail: str = ""


class Episode(BaseModel):
    model_config = ConfigDict(frozen=True)
    number: int
    title: str
    stages: tuple[StageStatus, ...]
    latest_run: str | None
    next_step: str | None


def list_episodes(paths: Paths, runs: Path) -> list[Episode]:
    if not paths.episodes.is_dir():
        return []
    numbers = sorted(int(m.group(1)) for child in paths.episodes.iterdir()
                     if (m := EPISODE_FOLDER.fullmatch(child.name)) and (child / "script.json").is_file())
    return [episode_status(paths, runs, n) for n in numbers]


def episode_status(paths: Paths, runs: Path, n: int) -> Episode:
    script = _read_script(paths, n)
    past = list_runs(runs, n)
    latest = past[0] if past else None
    approved = load_choices(runs, n).plan
    locks = read_locks(paths, n)
    continuity, critique, plan, voices = _chain_stages(latest, approved, locks)
    stages = (_script_stage(paths, n), continuity, critique, _direction_stage(locks), plan, voices,
              _render_stage(paths, n, script), _qc_stage(latest_qc(runs, n)))
    return Episode(number=n, title=str(script.get("title", f"Episode {n}")), stages=stages,
                   latest_run=latest.run_id if latest else None,
                   next_step=next((s.stage for s in stages if s.state != "done"), None))


def _read_script(paths: Paths, n: int) -> dict[str, object]:
    try:
        data = json.loads(paths.script(n).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise LookupError(f"episode {n} has no readable script.json") from error
    return data if isinstance(data, dict) else {}


def _script_stage(paths: Paths, n: int) -> StageStatus:
    if paths.copione(n).is_file():
        return StageStatus(stage="script", state="done", detail="copione.md")
    return StageStatus(stage="script", state="partial", detail="script.json only, no copione.md")


def _chain_stages(latest: RunSummary | None, approved_plan: str | None,
                  locks: tuple[int, int] | None) -> list[StageStatus]:
    codes = {s.stage: s.code for s in latest.stages} if latest else {}
    stages = [StageStatus(stage=name, state=_state(name, codes)) for name in CHAIN]
    return [_plan_stage(s, latest, approved_plan, locks) if s.stage == "shot-plan" else s for s in stages]


def _plan_stage(stage: StageStatus, latest: RunSummary | None, approved_plan: str | None,
                locks: tuple[int, int] | None) -> StageStatus:
    """A plan is a proposal: done only once the author approves it and, with a direction, locks every shot."""
    if stage.state != "done" or latest is None:
        return stage
    if latest.run_id != approved_plan:
        return stage.model_copy(update={"state": "partial", "detail": "waiting for your approval"})
    if locks is not None and locks[0] < locks[1]:
        return stage.model_copy(update={"state": "partial", "detail": f"approved, {_locked(locks)}"})
    return stage


def _locked(locks: tuple[int, int]) -> str:
    return f"{locks[0]}/{locks[1]} shots locked"


def _direction_stage(locks: tuple[int, int] | None) -> StageStatus:
    if locks is None:
        return StageStatus(stage="direction", state="todo", detail="no direction in Regia yet")
    state: State = "done" if locks[1] and locks[0] == locks[1] else "partial"
    return StageStatus(stage="direction", state=state, detail=_locked(locks))


def _qc_stage(qc: QcSummary | None) -> StageStatus:
    if qc is None:
        return StageStatus(stage="qc", state="todo", detail="not run")
    if qc.ok is None:
        return StageStatus(stage="qc", state="todo", detail=qc.detail)
    if qc.ok:
        return StageStatus(stage="qc", state="done", detail=qc.video or "")
    return StageStatus(stage="qc", state="failed", detail=", ".join(qc.failed))


def _state(name: str, codes: dict[str, int | None]) -> State:
    if name not in codes:
        return "todo"
    code = codes[name]
    return "skipped" if code is None else ("done" if code == 0 else "failed")


def _render_stage(paths: Paths, n: int, script: dict[str, object]) -> StageStatus:
    shots = script.get("shots")
    wanted = {s["id"] for s in shots if isinstance(s, dict) and "id" in s} if isinstance(shots, list) else set()
    try:
        folder = paths.episode_dir(n) / "render"
    except FileNotFoundError:
        return StageStatus(stage="render", state="todo", detail="no Puntata folder")
    names = (p.name for p in folder.iterdir()) if folder.is_dir() else iter(())
    done = {m.group(1) for name in names if (m := RENDER.fullmatch(name))} & wanted
    state: State = "todo" if not done else ("done" if done == wanted else "partial")
    return StageStatus(stage="render", state=state, detail=f"{len(done)}/{len(wanted)} shots rendered")
