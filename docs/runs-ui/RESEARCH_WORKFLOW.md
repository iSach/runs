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

Validation: phone/desktop browser persistence, project
pins/defaults, route restoration. Python adapter tests cover global rank,
resume identity, disk exhaustion, exceptions and replay after response loss.

## Scientific previews and baseline comparison

Run detail has a collapsed SCIENTIFIC PREVIEWS section. Opening it loads at
most 200 recent preview events using the existing read-only query endpoint,
then displays only the selected field/frame's protected raster images. Tap to
enlarge; select another step/field or refresh explicitly. The URL preserves
the open panel, field and frame. Shared reference/prediction limits and signed
error limits/units remain visible. Unknown scales are labelled. The demo has
two synthetic scalar-field triptychs on each of its first two FNO runs.

Comparison keeps the four legacy tabs and all chart controls, adds the actual
metric picker, and lets any selected run be the baseline. The baseline identity
is in the URL and saved view. Configuration differences use that reference.
The delta table defaults to the newest exact shared observed step among runs
with data. A chart pin selects that exact step; missing samples do not
interpolate. Clearing returns to the shared step. Deltas always use raw values,
including when the plot is smoothed. Percentages divide by the absolute
baseline; a zero baseline has no defined percentage.

Quantitative deltas require equal metric keys, known equal units, and matching
`dataset`, `dataset_version`, `resolution` (or `grid_size`), `horizon` (or
`eval_max_frames`), and `evaluation_protocol`. These may also be recorded under
`runs_meta`. Missing context is unverified and mismatches suppress the delta;
raw plotted values remain inspectable with unit warnings. BETTER/WORSE requires
matching recorded/default MIN/MAX goals. No unit conversion occurs. The plot's
numeric MIN/MAX chip identifies the lowest/highest displayed value; per-series
step labels identify different endpoints. The baseline table is the scientific
comparison at a shared step.

When recorded, evaluation subset, split, timestep and normalization must match
as well. Pinned steps remain selected when changing the baseline or opening
the views dialog, so saving a view captures the inspected step.

Delayed media and upload bookkeeping do not count as progress or manufacture
new attempts. Read-only metadata is loaded separately from scalar histories.

## NeuralMPM deployment and evidence

The optional mirror is committed as `683ac99` in `iSach/NeuralMPM-dev`, branch
`runs-monitoring`. The clean Alan checkout at `~/NeuralMPM-dev` was advanced to
that commit. The separate `~/NeuralMPM-runs` worktree holds the CPU test
environment. Its owner-only config is `~/.config/runs/neuralmpm.json`, pointing
to an immutable adapter release and the existing owner credential file. No
training dependency or W&B configuration was replaced. Set `RUNS_ENABLED=0`
to disable the mirror.

The real maintained trainer forwards W&B calls unchanged, filters numeric
values for Runs at actual optimizer steps, records completed checkpoint saves,
and snapshots its existing EMA rollout PNG without another rollout. Immutable
attempts link to a known resume parent through `runs-identity.json`. Selected
configuration includes code revision/dirty status, seed, dataset and evaluation
settings; physical units and dataset versions are not invented.

Validation: frozen CPU environment, lock check, compileall, repository lint,
shell syntax, and 132 CPU tests passed. Alan job 39194 exercised the actual
mirror module with a small CPU PyTorch model and disabled W&B: 45 gradient
updates, four checkpoint records and one three-image preview confirmed in the
staging API. Slurm reported COMPLETED, exit 0, six seconds. Final synthetic MSE
was 0.008802239783108234. An initial disposable check found a producer/network
dependency coupling; moving network imports into the uploader fixed it and a
regression test now covers it. This is integration evidence; the full NeuralMPM
GPU/data pipeline still needs its normal bounded memory/throughput preflight
before research training. No full research job was submitted.

Final validation includes 39 JavaScript and 19 Python tests, phone/desktop
workflow and monitoring checks, 13 core conformance screenshots plus four
settings/preview captures. Both themes, both widths and greyscale were checked.
The authenticated live proxy showed the Alan run as DONE at step 45 and loaded
all three protected images. Public access and browser-write rejection checks
passed. The updated `LEDGER_CONFORMANCE.md` records geometry and the remaining
real-iPhone checks. The field renderer also covers unsigned-array residuals so
negative prediction-minus-reference errors cannot wrap to positive values.
