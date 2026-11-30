# Training integration

`agent.runs_training.TrainingRun` records scalars locally with fsync and uses a
separate process for delivery. It does not initialize the networked Trackio SDK
inside the training loop. Supply selected configuration explicitly; it does not
capture environment variables, launch commands or credentials. Only global rank
zero records (`RANK`, falling back to `SLURM_PROCID`).

```python
from agent.runs_training import TrainingRun

with TrainingRun(
    project="my-project", name="model-seed7", directory="/persistent/runs/attempt-001",
    destination="https://runs.example.org",
    token_file="~/.config/runs/write-token", cluster="mycluster",
    config={"seed": 7, "dataset": "dataset-v1", "resolution": "128x128"},
    code_revision="<commit used for training>", primary_metric="val/rmse",
    metrics={"val/rmse": {"unit": "K", "direction": "min"}}, total_steps=100000,
) as run:
    for step in range(100000):
        # trainer performs its normal work, returning Python scalar values
        run.log({"train/loss": loss, "val/rmse": rmse}, step=step)
        # After atomically saving a checkpoint:
        # run.checkpoint(checkpoint_path, step=step)
```

The checkout containing `agent/` and `client/` must be on Python's module path;
the uploader environment needs the existing pinned requirements (`httpx`).
Project and run names use letters/numbers/dots/underscores/hyphens. Use a new
persistent directory for every attempt. Record the actual code revision, seed,
dataset version, resolution and forecast horizon where relevant. Unit `1` means
dimensionless; an omitted unit means unknown. Directions are `min` or `max`;
arbitrary metrics have no inferred optimization goal.

Disk write errors and size exhaustion warn once and populate `run.error`. Training
continues. By default, every scalar log syncs to disk before returning. For
high-frequency logging, set `sync_every=100` to sync every 100 scalar records and
on a normal finish. A crash can lose up to 99 records that have yet to sync or
reach the server. Measure the overhead on your training filesystem.
Finish waits up to five seconds for the uploader (three by default) and keeps
pending records on disk. The dashboard displays an attempt's reported outcome
and also shows the Slurm state when available.

Recover pending data after a network outage or killed job, on a login node with
the same checkout and credential file:

```sh
python -m agent.runs_training_upload /persistent/runs/attempt-001 \
  --token-file ~/.config/runs/write-token --drain
```

Check pending bytes without a credential using the same command with `--status`
in place of `--token-file … --drain`. To recover multiple attempts, schedule a
periodic pass on a login node using the journal root and `--spool` with the
token file. Each pass makes bounded progress per attempt. Add `--status` to
`--spool` for the pending bytes across all attempts.

Acknowledgements require exact remote event IDs, steps, metrics and config.
Re-running recovery is safe after a lost response. The credential is read only
by the uploader from an owner-only file; never put it in config, arguments or a
notebook. Journals contain your selected experiment metadata and stay private.

For resume, pass `resume={"project": previous_project, "run": previous_name,
"id": previous_identity["id"], "logical_run_id": previous_identity["logical_run_id"],
"step": checkpoint_step}`. Each job remains an immutable attempt with its own
remote ID; the previous attempt appears as its parent in the existing lineage
view. This deliberately does not merge records from separate jobs into one ID.

`python -m agent.runs_train_example` is a disposable numerical linear regression
with actual gradients, validation MSE and atomic checkpoints. It demonstrates
this API; it is not a substitute for integrating the user's research trainer.

## Scientific previews

Use `run.preview(images={"reference": path1, "prediction": path2, "error": path3},
field="temperature", step=step, unit="K", limits=[lo, hi],
error_limits=[-bound, bound], context={"dataset": "v1", "sample": "12", "frame": 40})`.
Images must already use the supplied shared reference/prediction range and
signed `prediction − reference` error range. PNG/JPEG/WebP only, at most 5 MiB
and 16 million pixels per image. A single rendered prediction/composite is
supported, with omitted scales labelled unknown. Never describe a composite
rollout PNG as a field error map.

For 2-D finite scalar arrays, `agent.runs_previews.render_fields(directory,
reference, prediction)` produces a grayscale triptych and the explicit linear
limits to pass to `run.preview()`. Signed error zero is middle gray. This helper
does not resize arrays, simulate a trajectory or infer physical units. The
rendering work is explicit and should be called only at the trainer's existing
preview cadence.

The producer snapshots immutable image bytes locally and fsyncs a separate
manifest. Media are limited to 100 MiB and manifest metadata to 4 MiB per
attempt; failed optional preview recording does not corrupt the scalar journal.
The uploader stages bytes with POST `/api/upload`, publishes them with
`/api/bulk_upload_media`, verifies their SHA-256 over the protected file route,
then logs native `trackio.image` references plus `_runs_preview` metadata with
a stable event ID. The media checkpoint advances only after the exact remote
event is verified. Lost responses can be replayed safely. Recovery uses the
same training uploader command above. Media and scalar acknowledgements are
independent; all local records remain available after a killed uploader.

## Named images, animations and videos

`run.media(name, path, step=step, caption=None, metadata={})` snapshots named
PNG/JPEG/WebP/GIF/MP4/WebM files without conversion. The versioned `_runs_media`
record includes the original filename, MIME type, kind, caption, caller metadata,
SHA-256 and byte length, alongside a native Trackio image/video reference.
The uploader verifies file bytes and the exact event before acknowledging;
media failure does not block scalar delivery. Limits default to 256 MiB/file
and 1 GiB unique media/attempt, configurable on `TrainingRun`. The producer uses
only the standard library for this path. Viewer playback can be added later
without re-uploading the data.

## 1-D curves over steps

`run.curve(name, y, step=step, x=None, x_label=None, y_label=None, x_scale=None,
y_scale=None, caption=None)` records one curve (y over x) at a step, for
example an energy spectrum, a radial profile or an error per rollout horizon.
Log the same name at several steps: the viewer shows it as an interactive
chart (hover, enlarge, compare runs) with a step bar underneath, like media.

```python
run.curve("spectra/energy", spectrum, x=wavenumbers, step=step,
          x_label="k", y_label="E(k)", x_scale="log", y_scale="log")
run.curve("rollout/error_by_horizon", errors, step=step, x_label="horizon")
```

`y` and `x` are lists or 1-D arrays (anything with `.tolist()`) of at most
5000 numbers, and `x` defaults to `0..n-1`. Non-finite `y` values become gaps;
`x` must be finite. Values keep seven significant digits. A scale of `None`
lets the viewer choose (Y follows the toolbar); `'log'` or `'linear'` fixes it.
Like media, curves go to their own fsync'd manifest (`curves.jsonl`) and never
block scalars. The uploader logs each as a `runs.curve` value with a stable
event ID and advances its checkpoint only after the server returns exactly that
value; a lost response is replayed without duplicates
(`tests/runs_curves_probe.py`). Every logged curve is part of the run's history,
so prefer a few hundred points at your evaluation cadence over 5000 points at
every step.


## CPU, RAM and GPU samples

`TrainingRun` samples the machine every 10 seconds in a background thread and
the viewer shows the result in the run's SYSTEM panel. Pass
`system_interval=30` to sample less often, or `system_interval=None` to turn it
off. Nothing needs installing: CPU is read from `/proc/stat` for the cores the
job may use, RAM from the job's memory cgroup when it has a limit (otherwise the
whole node), and GPUs from `nvidia-smi`, restricted to `CUDA_VISIBLE_DEVICES`.
Key names match Trackio's own monitors. A reading that is unavailable is left
out, never reported as zero. Only rank 0 samples, so a multi-node job shows the
first node only.

Samples go to their own fsync'd manifest (`system.jsonl`, at most 64 MiB) and
never block scalars. A sampling problem only warns; it does not set
`run.error`. The uploader sends them with `bulk_log_system` under a stable log
ID and advances its checkpoint only after the server returns exactly those rows;
a lost response is replayed without duplicates (`tests/runs_system_probe.py`).
Real GPU readings are not yet checked on each cluster; run one short GPU job
and confirm the panel before relying on it.
