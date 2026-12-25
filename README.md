# Backlot

> Where the gears are bolted together.

Runs the ZANZŌ chain for one episode and keeps every report in `runs/epNN/<time>/`:

1. **continuity**: Chekhov over the whole series. A gate: errors stop the run unless `--no-gate`.
2. **critique**: Red Pen on the episode's `copione.md`, rules only; `--judge` adds its LLM judge, which
   sends the script to a provider.
3. **shot-plan**: Shot Caller, writing `shotplan.json`.
4. **voice-takes** (`--voices`): Take Two, using that plan for the fit check.

Rendering stays in Puntata (`npm run render`). [Showrunner](https://github.com/rblvince/showrunner) is the web board on top of the API.

```bash
uv run backlot run 2                # local
uv run backlot serve                # HTTP API on 127.0.0.1:8100, for Showrunner
(cd .. && docker build -f backlot/Dockerfile -t backlot:0.2.0 .)   # context = lab root
kubectl apply -f k8s/               # Job + volumes; the series is mounted read-only
uv run pytest
```

## API

`backlot serve` reads the same folders and adds no database: the board is computed from the series,
`runs/` and Puntata's renders.

| Method | Path | What |
|---|---|---|
| GET | `/episodes` | every episode, each stage `done`, `partial`, `failed`, `skipped` or `todo`, and the next step |
| GET | `/episodes/{n}` | one episode |
| GET | `/episodes/{n}/runs` | past runs, newest first |
| GET | `/episodes/{n}/runs/{id}` · `/reports/{name}` | one run, and a report it wrote |
| POST | `/episodes/{n}/runs` | start a run: `{"voices": false, "gate": true, "judge": false}`; `409` if one is going |
| GET | `/runs/active` | the run in progress, or `null`: its `stages`, the `current` one and those `finished` with their exit code (`null` when a gate skipped it) |
| GET | `/runs/active/events` | server-sent events: a `run` event each time the run moves on, then one `end` |
| GET · PUT | `/episodes/{n}/notes` · `/notes/{key}` | Red Pen's latest notes; keep or dismiss one: `{"decision": "keep" \| "dismiss" \| null}` |
| GET · PUT | `/episodes/{n}/plan` · `/plan/approval` | the latest shot plan with its drift; approve it: `{"approved": true}` |
| GET | `/episodes/{n}/takes` · `/takes/{wav}` | Take Two's takes per line, and each recording |
| POST | `/episodes/{n}/takes/{line}/pick` | put a take in the cut: `{"take": 2}`; `409` if a run is going, `502` if Take Two fails |

Choices are stored in `runs/epNN/choices.json`. A note keeps its decision across runs, since its key comes
from its text; an approval belongs to the run that made the plan, so a new plan needs a new one. A done shot
plan without approval shows as `partial` on the board.

It has no authentication: keep it on localhost. Run ids and report names are checked before any path
is built.

CI runs the tests and validates the manifests with kubeconform. Status: v0.2. Planned: Helm chart, and an
optional AWS target with a spending cap, only on request.
