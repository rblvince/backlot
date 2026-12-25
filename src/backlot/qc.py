"""QC of the rendered episode with local ffmpeg: held frames, black, loudness, loop seam and length.

Reads the newest export of a Puntata episode (export/EP-xxx_vNNN.mp4), the script's target_seconds and,
when present, the direction file (direzione.json) for the loop promise. Each finding is placed on the shot
it falls in, through the export's sidecar (EP-xxx_vNNN.json, the list of pieces). The parsers are pure;
only measure() runs ffmpeg."""

import json
import re
import subprocess
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path

FREEZE_NOISE = "-60dB"
FREEZE_MIN_S = 1.5  # shorter holds are animation on twos or a beat, not a stuck render
BLACK_MIN_S = 0.5
LOUDNESS_RANGE_LUFS = (-16.0, -12.0)  # short-form platforms normalise around -14 LUFS
TRUE_PEAK_MAX_DBTP = -1.0
LOOP_SSIM_MIN = 0.9
DURATION_TOLERANCE = 0.1  # share of target_seconds
FFMPEG_TIMEOUT_S = 600
PROBE_TIMEOUT_S = 60
LOOP_GRAPH = ("[0:v]trim=end_frame=1,setpts=PTS-STARTPTS[a];"
              "[1:v]reverse,trim=end_frame=1,setpts=PTS-STARTPTS[b];[a][b]ssim")  # first frame vs last
EXPORT = re.compile(r"EP-\d{3}_v(\d+)\.mp4")

Ffmpeg = Callable[[Sequence[str]], str]  # argv after the program name -> stderr text


@dataclass(frozen=True)
class Span:
    start: float
    end: float
    shot: str | None = None


@dataclass(frozen=True)
class Check:
    check: str
    ok: bool | None  # None = not checked
    detail: str
    spans: tuple[Span, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class Measures:
    duration: float
    freezes: tuple[Span, ...]
    blacks: tuple[Span, ...]
    integrated_lufs: float | None
    true_peak_dbtp: float | None
    loop_ssim: float | None


# --- finding the inputs -------------------------------------------------------------------------------

def latest_export(episode_dir: Path) -> Path | None:
    exports = [(int(m.group(1)), p) for p in (episode_dir / "export").glob("EP-*_v*.mp4")
               if (m := EXPORT.fullmatch(p.name))]
    return max(exports)[1] if exports else None


def read_json(path: Path) -> dict | None:
    """A missing or unreadable side file means 'not declared', never a crash of the QC."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def shot_starts(sidecar: dict | None) -> list[tuple[float, str]]:
    """(start second, shot id) for each piece of the edit, in order."""
    starts: list[tuple[float, str]] = []
    t = 0.0
    for piece in (sidecar or {}).get("pezzi", []):
        if isinstance(piece, dict) and isinstance(piece.get("durata"), int | float):
            starts.append((round(t, 6), str(piece.get("shot", "?"))))
            t += float(piece["durata"])
    return starts


def place(spans: Sequence[Span], starts: Sequence[tuple[float, str]]) -> tuple[Span, ...]:
    def shot_at(t: float) -> str | None:
        found = None
        for start, shot in starts:
            if start <= t + 1e-6:
                found = shot
        return found
    return tuple(Span(s.start, s.end, shot_at(s.start)) for s in spans)


# --- parsing ffmpeg's stderr --------------------------------------------------------------------------

def _numbers(pattern: str, text: str) -> list[float]:
    return [float(v) for v in re.findall(pattern, text)]


def parse_freezes(stderr: str, duration: float) -> tuple[Span, ...]:
    starts = _numbers(r"freeze_start: (-?[\d.]+)", stderr)
    ends = _numbers(r"freeze_end: (-?[\d.]+)", stderr)
    ends += [duration] * (len(starts) - len(ends))  # a freeze still running at the end has no end line
    return tuple(Span(round(s, 3), round(e, 3)) for s, e in zip(starts, ends, strict=True))


def parse_blacks(stderr: str) -> tuple[Span, ...]:
    pairs = re.findall(r"black_start:(-?[\d.]+) black_end:(-?[\d.]+)", stderr)
    return tuple(Span(round(float(s), 3), round(float(e), 3)) for s, e in pairs)


def parse_loudness(stderr: str) -> tuple[float | None, float | None]:
    if "Summary:" not in stderr:
        return None, None
    summary = stderr[stderr.rfind("Summary:"):]
    integrated = _numbers(r"I:\s+(-?[\d.]+) LUFS", summary)
    peak = _numbers(r"Peak:\s+(-?[\d.]+) dBFS", summary)
    return (integrated[0] if integrated else None), (peak[0] if peak else None)


def parse_ssim(stderr: str) -> float | None:
    values = _numbers(r"All:([\d.]+)", stderr)
    return values[-1] if values else None


# --- judging ------------------------------------------------------------------------------------------

def judge(m: Measures, *, target: float | None, loop: bool | None,
          starts: Sequence[tuple[float, str]] = ()) -> list[Check]:
    return [
        Check("freeze", not m.freezes,
              f"{len(m.freezes)} held frame(s) over {FREEZE_MIN_S}s" if m.freezes else "no held frames",
              place(m.freezes, starts)),
        Check("black", not m.blacks,
              f"{len(m.blacks)} black stretch(es) over {BLACK_MIN_S}s" if m.blacks else "no black stretches",
              place(m.blacks, starts)),
        _loudness(m),
        _duration(m.duration, target),
        _loop(m.loop_ssim, loop),
        Check("safe-zone", None, "not checked: Puntata's scheda.json has no text positions yet"),
    ]


def _loudness(m: Measures) -> Check:
    if m.integrated_lufs is None:
        return Check("loudness", None, "no audio measured")
    low, high = LOUDNESS_RANGE_LUFS
    ok = low <= m.integrated_lufs <= high and (m.true_peak_dbtp is None or m.true_peak_dbtp <= TRUE_PEAK_MAX_DBTP)
    peak = f", true peak {m.true_peak_dbtp} dBTP" if m.true_peak_dbtp is not None else ""
    return Check("loudness", ok, f"{m.integrated_lufs} LUFS integrated{peak} "
                                 f"(wanted {low}..{high} LUFS, peak <= {TRUE_PEAK_MAX_DBTP} dBTP)")


def _duration(duration: float, target: float | None) -> Check:
    if not target:
        return Check("duration", None, f"{duration:.2f}s, the script has no target_seconds")
    off = duration - target
    return Check("duration", abs(off) <= target * DURATION_TOLERANCE,
                 f"{duration:.2f}s against {target:.2f}s ({off:+.2f}s, tolerance {DURATION_TOLERANCE:.0%})")


def _loop(ssim: float | None, loop: bool | None) -> Check:
    if not loop:
        reason = "no direction file" if loop is None else "the direction does not promise a loop"
        return Check("loop", None, f"not checked: {reason}")
    if ssim is None:
        return Check("loop", False, "could not compare the first and last frame")
    return Check("loop", ssim >= LOOP_SSIM_MIN, f"SSIM first/last frame {ssim:.3f} (wanted >= {LOOP_SSIM_MIN})")


# --- running ffmpeg -----------------------------------------------------------------------------------

def run_ffmpeg(args: Sequence[str]) -> str:
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", *args], capture_output=True, text=True,
                       timeout=FFMPEG_TIMEOUT_S, check=False)
    if r.returncode != 0:
        raise RuntimeError(f"ffmpeg failed ({r.returncode}): {r.stderr.strip()[-400:]}")
    return r.stderr


def _probe(video: Path, *entries: str) -> str:
    r = subprocess.run(["ffprobe", "-v", "error", *entries, "-of", "csv=p=0", str(video)],
                       capture_output=True, text=True, timeout=PROBE_TIMEOUT_S, check=True)
    return r.stdout.strip()


def probe_duration(video: Path) -> float:
    return float(_probe(video, "-show_entries", "format=duration"))


def has_audio(video: Path) -> bool:
    return bool(_probe(video, "-select_streams", "a", "-show_entries", "stream=index"))


def measure(video: Path, *, loop: bool, ffmpeg: Ffmpeg = run_ffmpeg, duration: float | None = None,
            audio: bool | None = None) -> Measures:
    src = str(video)
    duration = probe_duration(video) if duration is None else duration
    audio = has_audio(video) if audio is None else audio
    vision = ffmpeg(["-i", src, "-an", "-vf",
                     f"freezedetect=n={FREEZE_NOISE}:d={FREEZE_MIN_S},blackdetect=d={BLACK_MIN_S}",
                     "-f", "null", "-"])
    lufs, peak = (parse_loudness(ffmpeg(["-i", src, "-vn", "-af", "ebur128=peak=true", "-f", "null", "-"]))
                  if audio else (None, None))
    ssim = parse_ssim(ffmpeg(["-i", src, "-sseof", "-0.5", "-i", src, "-filter_complex", LOOP_GRAPH,
                              "-f", "null", "-"])) if loop else None
    return Measures(duration, parse_freezes(vision, duration), parse_blacks(vision), lufs, peak, ssim)


def report(episode_dir: Path, script: Path, ffmpeg: Ffmpeg = run_ffmpeg) -> dict:
    """The qc.json of one run: ok is None when there is nothing to check yet."""
    video = latest_export(episode_dir)
    if video is None:
        return {"ok": None, "video": None, "detail": f"no export yet in {episode_dir / 'export'}", "checks": []}
    target = (read_json(script) or {}).get("target_seconds")
    direction = read_json(episode_dir / "direzione.json")
    loop = bool(direction.get("loop")) if direction is not None else None
    measures = measure(video, loop=bool(loop), ffmpeg=ffmpeg)
    checks = judge(measures, target=target if isinstance(target, int | float) else None, loop=loop,
                   starts=shot_starts(read_json(video.with_suffix(".json"))))
    decided = [c.ok for c in checks if c.ok is not None]
    return {"ok": all(decided), "video": video.name, "duration_s": round(measures.duration, 3),
            "checks": [asdict(c) for c in checks]}
