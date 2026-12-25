"""backlot run <episode-number> [--lab DIR] [--series NAME] [--voices] [--judge] [--no-gate] [--runs DIR]
backlot serve [--host 127.0.0.1] [--port 8100] [--lab DIR] [--series NAME] [--runs DIR]

Continuity (Chekhov) gates the run, then the critique (Red Pen, rules only unless --judge), the shot plan
(Shot Caller) and, with --voices, the takes (Take Two). serve exposes the board and the runs over HTTP for
Showrunner. Rendering stays in Puntata (npm run render): Backlot prepares and checks what goes into it."""

import argparse
import sys
from pathlib import Path

from backlot.pipeline import Paths, stages
from backlot.run import execute, new_run_dir, timestamp

DEFAULT_LAB = Path(__file__).resolve().parents[3]


def main(argv: list[str] | None = None, runner=None, serve=None) -> int:
    p = argparse.ArgumentParser(prog="backlot", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    run = sub.add_parser("run")
    run.add_argument("episode", type=int)
    run.add_argument("--voices", action="store_true", help="also record Take Two takes (local Kokoro, minutes)")
    run.add_argument("--judge", action="store_true", help="Red Pen's LLM judge: sends the copione to a provider")
    run.add_argument("--no-gate", action="store_true", help="keep going when continuity has errors")
    http = sub.add_parser("serve")
    http.add_argument("--host", default="127.0.0.1", help="no authentication: keep it on localhost")
    http.add_argument("--port", type=int, default=8100)
    for command in (run, http):
        command.add_argument("--lab", type=Path, default=DEFAULT_LAB, help="folder that holds puntata/, chekhov/, ...")
        command.add_argument("--runs", type=Path, default=Path("runs"))
        command.add_argument("--series", default=Paths.series, help="folder under puntata/serie/")
    args = p.parse_args(argv)
    paths = Paths(args.lab, args.series)
    if args.cmd == "serve":
        return _serve(paths, args, serve)
    run_dir = new_run_dir(args.runs, args.episode, timestamp())
    try:
        chain = stages(paths, args.episode, run_dir.resolve(), voices=args.voices, gate=not args.no_gate,
                       judge=args.judge)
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


def _serve(paths: Paths, args: argparse.Namespace, serve=None) -> int:
    import uvicorn

    from backlot.api import create_app

    (serve or uvicorn.run)(create_app(paths, args.runs.resolve()), host=args.host, port=args.port)
    return 0


if __name__ == "__main__":
    sys.exit(main())
