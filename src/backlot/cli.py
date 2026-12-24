"""backlot run <episode-number> [--lab DIR] [--series NAME] [--voices] [--no-gate] [--runs DIR]

Continuity (Chekhov) gates the run, then the shot plan (Shot Caller), then, with --voices, the takes (Take Two).
Rendering stays in Puntata (npm run render): Backlot prepares and checks what goes into it."""

import argparse
import sys
from datetime import datetime
from pathlib import Path

from backlot.pipeline import Paths, stages
from backlot.run import execute

DEFAULT_LAB = Path(__file__).resolve().parents[3]


def main(argv: list[str] | None = None, runner=None) -> int:
    p = argparse.ArgumentParser(prog="backlot", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    run = sub.add_parser("run")
    run.add_argument("episode", type=int)
    run.add_argument("--lab", type=Path, default=DEFAULT_LAB, help="folder that holds puntata/, chekhov/, ...")
    run.add_argument("--runs", type=Path, default=Path("runs"))
    run.add_argument("--voices", action="store_true", help="also record Take Two takes (local Kokoro, minutes)")
    run.add_argument("--series", default=Paths.series, help="folder under puntata/serie/")
    run.add_argument("--no-gate", action="store_true", help="keep going when continuity has errors")
    args = p.parse_args(argv)
    run_dir = args.runs / f"ep{args.episode:02d}" / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    try:
        chain = stages(Paths(args.lab, args.series), args.episode, run_dir.resolve(), voices=args.voices, gate=not args.no_gate)
    except FileNotFoundError as error:
        print(f"backlot: {error}", file=sys.stderr)
        return 2
    outcomes = execute(chain, run_dir, **({"runner": runner} if runner else {}))
    for o in outcomes:
        state = "skipped" if o.code is None else ("ok" if o.code == 0 else f"exit {o.code}")
        print(f"{o.stage:<12} {state:<8} {run_dir / o.report}")
    ok = all(o.code == 0 for o in outcomes)
    print(f"run {'ok' if ok else 'stopped or failed'}: {run_dir}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
