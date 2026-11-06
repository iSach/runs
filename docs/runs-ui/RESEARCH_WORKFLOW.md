# Research workflow batch

## Training

The adapter and recovery commands are in [TRAINING.md](TRAINING.md). Alan job
39188 completed in 46 seconds (exit 0), recording 45 numerical training steps
and checkpoints every ten steps. Its final synthetic validation MSE was
0.0323597468898361. This is a disposable linear model, not NeuralMPM evidence.
The separate NeuralMPM integration uses the maintained trainer in
`~/NeuralMPM-dev`; it preserves W&B and checkpoint selection.

## Project metrics and saved views

Open MORE → VIEWS & METRICS on a phone, or VIEWS in desktop navigation.
Select a project, choose its default scalar metric, pin up to four metrics,
and set unit/optimization defaults. The run metric picker puts pins first;
the ledger's PROJECT DEFAULT follows each run's project default, and its VALUE
picker includes the selected project's pins. Existing metric aliases and URL
parameters continue to work.

Metric metadata is `runs_meta.metrics[key] = {unit, direction, label}`. A run's
recorded unit and direction override device/project defaults, including an
explicit unknown value. No values are converted. Unit `1` means dimensionless.
Existing `primary_metric`, `primary_unit` and `primary_direction` remain
supported. Unknown metric goals have no invented MIN/MAX summary.

Deployment defaults may be placed in the existing configuration's `projects`:

```json
{"my-project": {"defaultMetric": "val/rmse", "metrics": {
  "val/rmse": {"unit": "K", "direction": "min", "pinned": true}
}}}
```

User preferences and up to 50 named views are stored in this browser, with
separate demo/live namespaces. Saving a name again updates that view. A view
stores the existing route and all filter, chart and comparison parameters.
COPY LINK shares those parameters; metric defaults are not synced between
devices. Storage failures are reported instead of claiming a successful save.

Validation: 32 JavaScript tests; phone/desktop browser persistence, project
pins/defaults, route restoration. Python adapter tests cover global rank,
resume identity, disk exhaustion, exceptions and replay after response loss.
