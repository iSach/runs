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
    destination="https://ingest.runs.isach.be",
    token_file="~/.local/share/trackio-staging/write-token", cluster="alan",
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

Disk write errors and size exhaustion warn once and populate `run.error`; they
do not change the trainer's exit code. Filesystem latency still belongs to the
producer and must be measured on the research filesystem. Finish waits at most
five seconds for the uploader (three by default), then retains pending records.
The recorded Python outcome never marks a run ended in the UI; Slurm owns that.

Recover pending data after a network outage or killed job, on a login node with
the same checkout and credential file:

```sh
python -m agent.runs_training_upload /persistent/runs/attempt-001 \
  --token-file ~/.local/share/trackio-staging/write-token --watch
```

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
