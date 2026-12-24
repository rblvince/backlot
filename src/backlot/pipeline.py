"""The chain as data: each stage is a command, its report file and whether a failure stops the run."""

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Paths:
    """Where the gears and the series live. Defaults assume sibling folders under one lab root."""
    lab: Path
    series: str = "sent-from-friday"

    @property
    def puntata(self) -> Path:
        return self.lab / "puntata"

    def script(self, n: int) -> Path:
        return self.puntata / "serie" / self.series / "episodes" / f"ep{n:02d}" / "script.json"

    def episode_dir(self, n: int) -> Path:
        matches = sorted((self.puntata / "episodi").glob(f"EP-{n:03d}_*"))
        if not matches:
            raise FileNotFoundError(f"no Puntata folder for EP-{n:03d}")
        return matches[0]


@dataclass(frozen=True)
class Stage:
    name: str
    cwd: Path
    argv: tuple[str, ...]
    report: str
    gate: bool  # a failure stops the stages after it


def stages(paths: Paths, n: int, run_dir: Path, *, voices: bool, gate: bool) -> list[Stage]:
    ep = paths.episode_dir(n)
    plan = run_dir / "shotplan.json"
    chain = [
        Stage("continuity", paths.lab / "chekhov",
              ("node", "src/cli.ts", str(paths.puntata / "serie" / paths.series), "--json"), "continuity.json", gate),
        Stage("shot-plan", paths.lab / "shot-caller",
              ("uv", "run", "--frozen", "shotcaller", str(paths.script(n)), "--shots", str(ep / "shot"),
               "--renders", str(ep / "render"), "--out", str(plan)), "shot-plan.txt", False),
    ]
    if voices:
        chain.append(Stage("voice-takes", paths.lab / "take-two",
                           ("uv", "run", "--frozen", "taketwo", "record", str(ep), "--plan", str(plan),
                            "--config", str(paths.puntata / "engine" / "config.locale.json")),
                           "voice-takes.txt", True))
    return chain
