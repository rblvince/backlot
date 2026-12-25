"""HTTP face of Backlot for Showrunner: the board, past runs and their reports, and starting a run.

Local tool: no authentication, so serve it on 127.0.0.1. One run at a time; a run executes after the
202 response, in the background, and its run.json appears when it ends."""

import threading
from collections.abc import Callable
from pathlib import Path

from fastapi import BackgroundTasks, FastAPI, HTTPException
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, ConfigDict

from backlot.board import Episode, episode_status, list_episodes
from backlot.history import RunNotFound, RunSummary, list_runs, read_report, read_run
from backlot.pipeline import Paths, Stage, stages
from backlot.run import Runner, execute, new_run_dir, subprocess_runner, timestamp


class RunRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    voices: bool = False  # Take Two records takes locally: minutes
    gate: bool = True  # continuity errors stop the run
    judge: bool = False  # Red Pen's LLM judge sends the copione to a provider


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

    return app


def _run_then_release(chain: list[Stage], run_dir: Path, runner: Runner, slot: RunSlot) -> None:
    try:
        execute(chain, run_dir, runner)
    finally:
        slot.release()
