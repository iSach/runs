# Rusty jobs: receive metrics and media

The client is installed in `~/.local/share/runs-training/current` on Rusty.
It reuses the existing owner-only credential and uploader Python. The training
environment needs no Trackio/httpx/Pillow/ffmpeg installation to record named
media files. The background uploader has its own existing environment.

Before the existing training command in the job script:

```bash
source "$HOME/.local/share/runs-training/env.sh"
export RUNS_JOURNAL="$OUTPUT_DIR/runs-${SLURM_JOB_ID}-${SLURM_RESTART_COUNT:-0}"
```

`OUTPUT_DIR` must be persistent shared storage, unique to this experiment. The
journal directory itself must not already exist; retain old journals on resume.
Keep the existing trainer and logger; add these calls alongside them:

```python
import os
from agent.runs_training import TrainingRun

runs = TrainingRun(
    project="my-project",
    name=f"rusty-{os.environ['SLURM_JOB_ID']}-r{os.environ.get('SLURM_RESTART_COUNT', '0')}",
    directory=os.environ["RUNS_JOURNAL"],
    config={"seed": seed},  # selected actual experiment config
    cluster=os.environ["RUNS_CLUSTER"],
    destination=os.environ["RUNS_SERVER_URL"],
    token_file=os.environ["RUNS_TOKEN_FILE"],
    uploader_python=os.environ["RUNS_UPLOAD_PY"],
)

# Inside the existing loop: arbitrary numeric metric names are supported.
runs.log({"custom/loss": float(loss), "eval/score": float(score)}, step=int(step))

# At the existing rendering cadence, after each file is fully written:
runs.media("figures/state", png_path, step=int(step), caption="State")
runs.media("rollout/animation", gif_path, step=int(step))
runs.media("rollout/video", mp4_path, step=int(step), metadata={"sample": "valid-0"})

# 1-D curves (spectra, profiles, error per horizon), scrubbed with a step bar:
runs.curve("spectra/energy", spectrum, x=wavenumbers, step=int(step), x_label="k", x_scale="log")

# At the end; this records the local outcome and waits briefly for uploads.
runs.finish()
```

Alternatively use `with TrainingRun(...) as runs:` around the existing loop.
Only global rank zero records (`RANK`, then `SLURM_PROCID`). Convert scalar
tensors explicitly with `.item()`/`float()`; NumPy scalar numbers are supported.
Do not put image objects or video objects in `runs.log`; pass their file paths
to `runs.media`. Use valid project/run names: letters, numbers, `-`, `_`, `.`.

Large final videos can outlast the brief finish wait. After the trainer stops,
flush the same journal (also usable from a login node after a killed job):

```bash
"$RUNS_UPLOAD_PY" -m agent.runs_training_upload "$RUNS_JOURNAL" \
  --token-file "$RUNS_TOKEN_FILE" --drain --drain-seconds 600
```

Preserve the trainer's original exit status when adding this step. A failed
flush leaves local records/assets for retry; retain them and the original
experiment outputs. A successful flush prints `Upload confirmed`. Never expose
the token contents in job arguments, logs, configuration or committed files.

PNG/JPEG/WebP/GIF/MP4/WebM are accepted as original bytes without conversion.
Defaults are 256 MiB per file and 1 GiB of unique media per attempt, configurable
with `max_media_file_bytes` / `max_media_bytes`. Recording performs local disk
copy/fsync at the chosen preview cadence; networking is in a separate process.
`media()` returning True means locally recorded, not yet remotely confirmed.
False plus a warning means recording failed: keep the original and inspect
`runs.error`. Scalar recording continues after media errors.

The receiver confirms file SHA-256, length, exact run/step/name/caption/metadata
and stable event ID before acknowledging. Replay avoids duplicate events.
Native media references and `_runs_media.schema_version=1` preserve named
images/animations/videos for the future UI. Custom scalar charts and named media browsing work in the preview frontend.
Open SCIENTIFIC PREVIEWS for the field/step selector, animated GIFs, image
enlargement, native MP4/WebM controls and original-file downloads. Native
Trackio media records and both Runs media envelopes are supported. The
existing `runs.preview(...)` API still serves scientific still-image previews.
Rusty's automatic scheduler observer is separate from receiving these data.

Keep original large media on Rusty. The receiver had about 17 GiB free at this
check, so it should not be used as the sole bulk experiment archive.
