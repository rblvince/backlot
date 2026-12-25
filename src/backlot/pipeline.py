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

    @property
    def episodes(self) -> Path:
        return self.puntata / "serie" / self.series / "episodes"

    def script(self, n: int) -> Path:
        return self.episodes / f"ep{n:02d}" / "script.json"

    def copione(self, n: int) -> Path:
        return self.episodes / f"ep{n:02d}" / "copione.md"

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


def critique(paths: Paths, n: int, *, judge: bool) -> Stage:
    """Red Pen on the copione. Rules only unless judge: the LLM judge sends the script to a provider."""
    argv = ("uv", "run", "--frozen", "redpen", "review", str(paths.copione(n)), "--format", "copione", "--json")
    return Stage("critique", paths.lab / "red-pen", argv if judge else (*argv, "--no-judge"), "critique.json", False)


def stages(paths: Paths, n: int, run_dir: Path, *, voices: bool, gate: bool, judge: bool = False,
           qc: bool = False) -> list[Stage]:
    ep = paths.episode_dir(n)
    plan = run_dir / "shotplan.json"
    direction = ep / "direzione.json"
    checks = ("--direction", str(direction)) if direction.is_file() else ()
    chain = [
        Stage("continuity", paths.lab / "chekhov",
              ("node", "src/cli.ts", str(paths.puntata / "serie" / paths.series), "--json"), "continuity.json", gate),
        critique(paths, n, judge=judge),
        Stage("shot-plan", paths.lab / "shot-caller",
              ("uv", "run", "--frozen", "shotcaller", str(paths.script(n)), "--shots", str(ep / "shot"),
               "--renders", str(ep / "render"), *checks, "--out", str(plan)), "shot-plan.txt", False),
    ]
    if voices:
        chain.append(Stage("voice-takes", paths.lab / "take-two",
                           ("uv", "run", "--frozen", "taketwo", "record", str(ep), "--plan", str(plan),
                            "--config", str(paths.puntata / "engine" / "config.locale.json")),
                           "voice-takes.txt", True))
    if qc:
        chain.append(quality(paths, n))
    return chain


def quality(paths: Paths, n: int) -> Stage:
    """Local ffmpeg on the newest export: held frames, black, loudness, loop seam, length. Never stops the run."""
    return Stage("qc", paths.lab / "backlot",
                 ("uv", "run", "--frozen", "backlot", "qc", str(n), "--lab", str(paths.lab),
                  "--series", paths.series),
                 "qc.json", False)


def pick_take(paths: Paths, n: int, line: str, take: int) -> Stage:
    """Take Two copies the chosen take into Puntata's audio folder and redoes the mouth cues."""
    return Stage("pick-take", paths.lab / "take-two",
                 ("uv", "run", "--frozen", "taketwo", "pick", str(paths.episode_dir(n)), line, str(take),
                  "--config", str(paths.puntata / "engine" / "config.locale.json")), "pick-take.txt", True)
