"""The author's choices, kept beside the runs in runs/epNN/choices.json: which Red Pen notes to keep or
dismiss, which shot plan is approved, which voice take was picked for each line.

Gears write reports; only the author decides. Nothing here calls a gear: picking a take is run by the API."""

import hashlib
import json
import os
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from backlot.history import episode_runs_dir, list_runs

Decision = Literal["keep", "dismiss"]
CHOICES_FILE = "choices.json"
TAKES_DIR = Path("audio") / "takes"
MAX_JSON_BYTES = 5_000_000


class TakesNotFound(LookupError):
    """No takes recorded, or no such take."""


class Choices(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")
    notes: dict[str, Decision] = {}
    plan: str | None = None  # run id of the approved shot plan
    takes: dict[str, int] = {}  # line id -> picked take number


class Note(BaseModel):
    model_config = ConfigDict(frozen=True)
    key: str
    source: Literal["rules", "judge"]
    scene: int
    label: str
    quote: str
    message: str
    decision: Decision | None


class NotesView(BaseModel):
    model_config = ConfigDict(frozen=True)
    run_id: str | None
    notes: tuple[Note, ...]


class PlanView(BaseModel):
    model_config = ConfigDict(frozen=True)
    run_id: str | None
    shots: tuple[dict[str, object], ...]
    drift: tuple[dict[str, object], ...]
    approved: bool


class TakeView(BaseModel):
    model_config = ConfigDict(frozen=True)
    line: str
    n: int
    speed: float
    seconds: float
    wav: str
    fits: bool | None
    picked: bool


def load_choices(runs: Path, n: int) -> Choices:
    data = _read_json(episode_runs_dir(runs, n) / CHOICES_FILE)
    try:
        return Choices.model_validate(data) if isinstance(data, dict) else Choices()
    except ValidationError:
        return Choices()


def save_choices(runs: Path, n: int, choices: Choices) -> None:
    """Write to a temporary file, then rename: a crash never leaves half a choices.json."""
    folder = episode_runs_dir(runs, n)
    folder.mkdir(parents=True, exist_ok=True)
    temporary = folder / f".{CHOICES_FILE}.tmp"
    temporary.write_text(choices.model_dump_json(indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, folder / CHOICES_FILE)


def latest_notes(runs: Path, n: int) -> NotesView:
    decisions = load_choices(runs, n).notes
    for run in list_runs(runs, n):
        if any(s.stage == "critique" and s.code == 0 for s in run.stages):
            data = _read_json(episode_runs_dir(runs, n) / run.run_id / "critique.json")
            if isinstance(data, dict):
                notes = tuple(note.model_copy(update={"decision": decisions.get(note.key)})
                              for note in _notes_of(data))
                return NotesView(run_id=run.run_id, notes=notes)
    return NotesView(run_id=None, notes=())


def latest_plan(runs: Path, n: int) -> PlanView:
    approved = load_choices(runs, n).plan
    for run in list_runs(runs, n):
        if any(s.stage == "shot-plan" and s.code == 0 for s in run.stages):
            data = _read_json(episode_runs_dir(runs, n) / run.run_id / "shotplan.json")
            if isinstance(data, dict):
                return PlanView(run_id=run.run_id, shots=tuple(_dicts(data.get("shots"))),
                                drift=tuple(_dicts(data.get("drift"))), approved=approved == run.run_id)
    return PlanView(run_id=None, shots=(), drift=(), approved=False)


def read_takes(episode_dir: Path, choices: Choices) -> list[TakeView]:
    takes = []
    for entry in _dicts(_read_json(episode_dir / TAKES_DIR / "takes.json")):
        line, number = entry.get("line"), entry.get("n")
        try:
            takes.append(TakeView.model_validate({**entry, "picked": choices.takes.get(str(line)) == number}))
        except ValidationError:
            continue
    return takes


def take_file(episode_dir: Path, name: str) -> Path:
    """Only a wav named in takes.json, so a request can never reach outside the takes folder."""
    listed = {t.wav for t in read_takes(episode_dir, Choices())}
    path = episode_dir / TAKES_DIR / name
    if name not in listed or not path.is_file():
        raise TakesNotFound(f"no take file {name!r}")
    return path


def note_key(source: str, scene: int, label: str, quote: str) -> str:
    """Same note, same key across runs: a dismissed note stays dismissed when the chain runs again."""
    return hashlib.sha256(f"{source}|{scene}|{label}|{quote}".encode()).hexdigest()[:12]


def _notes_of(critique: dict[str, object]) -> list[Note]:
    notes = [_note("rules", f.get("scene"), f.get("rule"), f.get("quote"), f.get("message"))
             for f in _dicts(critique.get("findings"))]
    for review in _dicts(critique.get("reviews")):
        for a in _dicts(review.get("assessments")):
            if a.get("verdict") != "pass":
                label = f"{a.get('criterion')}: {a.get('verdict')}"
                notes.append(_note("judge", review.get("scene"), label, a.get("quote"), a.get("note")))
    return notes


def _note(source: Literal["rules", "judge"], scene: object, label: object, quote: object, message: object) -> Note:
    scene_n = scene if isinstance(scene, int) else 0
    label_s, quote_s = str(label or ""), str(quote or "")
    return Note(key=note_key(source, scene_n, label_s, quote_s), source=source, scene=scene_n, label=label_s,
                quote=quote_s, message=str(message or ""), decision=None)


def _dicts(value: object) -> list[dict[str, object]]:
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


def _read_json(path: Path) -> object:
    try:
        with path.open("rb") as handle:
            return json.loads(handle.read(MAX_JSON_BYTES))
    except (OSError, ValueError):
        return None
