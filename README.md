# Backlot

> Where the gears are bolted together.

Runs the ZANZŌ chain for one episode and keeps every report in `runs/epNN/<time>/`:

1. **continuity**: Chekhov over the whole series. A gate: errors stop the run unless `--no-gate`.
2. **shot-plan**: Shot Caller, writing `shotplan.json`.
3. **voice-takes** (`--voices`): Take Two, using that plan for the fit check.

Rendering stays in Puntata (`npm run render`).

```bash
uv run backlot run 2                # local
(cd .. && docker build -f backlot/Dockerfile -t backlot:0.1.0 .)   # context = lab root
kubectl apply -f k8s/               # Job + volumes; the series is mounted read-only
uv run pytest
```

CI runs the tests and validates the manifests with kubeconform. Status: v0.1. Planned: Helm chart, and an
optional AWS target with a spending cap, only on request.
