"""HTTP face of Backlot for Showrunner: the board, past runs and their reports, and starting a run.

Local tool: no authentication, so serve it on 127.0.0.1. One run at a time; a run executes after the
202 response, in the background, and its run.json appears when it ends."""

import threading
from collections.abc import Callable
from pathlib import Path

from fastapi import BackgroundTasks, FastAPI, HTTPException
from fastapi.responses import FileResponse, PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field

from backlot.board import Episode, episode_status, list_episodes
from backlot.choices import (
    Choices,
    Decision,
    NotesView,
    PlanView,
    TakesNotFound,
    TakeView,
    latest_notes,
    latest_plan,
    load_choices,
    read_takes,
    save_choices,
    take_file,
)
from backlot.history import RunNotFound, RunSummary, list_runs, read_report, read_run
from backlot.pipeline import Paths, Stage, pick_take, stages
from backlot.run import Runner, execute, new_run_dir, subprocess_runner, timestamp


class RunRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    voices: bool = False  # Take Two records takes locally: minutes
    gate: bool = True  # continuity errors stop the run
    judge: bool = False  # Red Pen's LLM judge sends the copione to a provider


class NoteDecision(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    decision: Decision | None


class PlanApproval(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    approved: bool


class TakePick(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    take: int = Field(ge=1)


class ActiveRun(BaseModel):
    model_config = ConfigDict(frozen=True)
    episode: int
    run_id: str


class RunSlot:
    """At most one run at a time: gears share the series folder and the machine."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._active: ActiveRun | None = None

    @property
    def active(self) -> ActiveRun | None:
        return self._active

    def claim(self, episode: int, run_id: str) -> bool:
        with self._lock:
            if self._active is not None:
                return False
            self._active = ActiveRun(episode=episode, run_id=run_id)
            return True

    def release(self) -> None:
        with self._lock:
            self._active = None


def create_app(paths: Paths, runs: Path, runner: Runner = subprocess_runner,
               clock: Callable[[], str] = timestamp) -> FastAPI:
    app = FastAPI(title="Backlot", summary="The ZANZŌ gears as one pipeline")
    slot = RunSlot()
    app.state.runs = slot

    def episode_or_404(n: int) -> Episode:
        try:
            return episode_status(paths, runs, n)
        except LookupError as error:
            raise HTTPException(404, str(error)) from error

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "service": "backlot"}

    @app.get("/episodes")
    def episodes() -> list[Episode]:
        return list_episodes(paths, runs)

    @app.get("/episodes/{n}")
    def episode(n: int) -> Episode:
        return episode_or_404(n)

    @app.get("/episodes/{n}/runs")
    def runs_of(n: int) -> list[RunSummary]:
        episode_or_404(n)
        return list_runs(runs, n)

    @app.get("/episodes/{n}/runs/{run_id}")
    def run_of(n: int, run_id: str) -> RunSummary:
        try:
            return read_run(runs, n, run_id)
        except RunNotFound as error:
            raise HTTPException(404, str(error)) from error

    @app.get("/episodes/{n}/runs/{run_id}/reports/{name}", response_class=PlainTextResponse)
    def report_of(n: int, run_id: str, name: str) -> str:
        try:
            return read_report(runs, n, run_id, name)
        except RunNotFound as error:
            raise HTTPException(404, str(error)) from error

    @app.get("/runs/active")
    def active() -> ActiveRun | None:
        return slot.active

    @app.post("/episodes/{n}/runs", status_code=202)
    def start(n: int, request: RunRequest, background: BackgroundTasks) -> ActiveRun:
        episode_or_404(n)
        run_id = clock()
        if not slot.claim(n, run_id):
            raise HTTPException(409, f"a run is already going: {slot.active}")
        run_dir = new_run_dir(runs, n, run_id).resolve()
        try:
            chain = stages(paths, n, run_dir, voices=request.voices, gate=request.gate, judge=request.judge)
        except FileNotFoundError as error:
            slot.release()
            raise HTTPException(404, str(error)) from error
        background.add_task(_run_then_release, chain, run_dir, runner, slot)
        return ActiveRun(episode=n, run_id=run_id)

    @app.get("/episodes/{n}/notes")
    def notes(n: int) -> NotesView:
        episode_or_404(n)
        return latest_notes(runs, n)

    @app.put("/episodes/{n}/notes/{key}")
    def triage(n: int, key: str, request: NoteDecision) -> NotesView:
        episode_or_404(n)
        if key not in {note.key for note in latest_notes(runs, n).notes}:
            raise HTTPException(404, f"no note {key!r} in the latest critique")
        choices = load_choices(runs, n)
        decisions = {k: v for k, v in choices.notes.items() if k != key}
        if request.decision is not None:
            decisions[key] = request.decision
        save_choices(runs, n, choices.model_copy(update={"notes": decisions}))
        return latest_notes(runs, n)

    @app.get("/episodes/{n}/plan")
    def plan(n: int) -> PlanView:
        episode_or_404(n)
        return latest_plan(runs, n)

    @app.put("/episodes/{n}/plan/approval")
    def approve(n: int, request: PlanApproval) -> PlanView:
        episode_or_404(n)
        current = latest_plan(runs, n)
        if current.run_id is None:
            raise HTTPException(409, "no shot plan to approve: run the chain first")
        choices = load_choices(runs, n)
        save_choices(runs, n, choices.model_copy(update={"plan": current.run_id if request.approved else None}))
        return latest_plan(runs, n)

    def episode_dir_or_404(n: int) -> Path:
        episode_or_404(n)
        try:
            return paths.episode_dir(n)
        except FileNotFoundError as error:
            raise HTTPException(404, str(error)) from error

    @app.get("/episodes/{n}/takes")
    def takes(n: int) -> list[TakeView]:
        return read_takes(episode_dir_or_404(n), load_choices(runs, n))

    @app.get("/episodes/{n}/takes/{name}")
    def take_audio(n: int, name: str) -> FileResponse:
        try:
            return FileResponse(take_file(episode_dir_or_404(n), name), media_type="audio/wav")
        except TakesNotFound as error:
            raise HTTPException(404, str(error)) from error

    @app.post("/episodes/{n}/takes/{line}/pick")
    def pick(n: int, line: str, request: TakePick) -> list[TakeView]:
        folder = episode_dir_or_404(n)
        if not any(t.line == line and t.n == request.take for t in read_takes(folder, Choices())):
            raise HTTPException(404, f"no take {request.take} for {line}")
        if not slot.claim(n, clock()):
            raise HTTPException(409, f"a run is already going: {slot.active}")
        try:
            code, output = runner(pick_take(paths, n, line, request.take))
        finally:
            slot.release()
        if code != 0:
            raise HTTPException(502, f"Take Two could not pick the take: {output[-2000:]}")
        choices = load_choices(runs, n)
        save_choices(runs, n, choices.model_copy(update={"takes": {**choices.takes, line: request.take}}))
        return read_takes(folder, load_choices(runs, n))

    return app


def _run_then_release(chain: list[Stage], run_dir: Path, runner: Runner, slot: RunSlot) -> None:
    try:
        execute(chain, run_dir, runner)
    finally:
        slot.release()
