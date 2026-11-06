# Runs Slurm observer (experimental)

This directory contains the one-shot Slurm parser, a durable scheduled observer, and a metadata helper. The observer queries the current user's jobs in batches and writes `_runs_sched/<cluster>` Trackio records with a producer-side observation timestamp. A failed scheduler query emits `agent/error=1` with no partial job states; the frontend treats this observation as unknown. Training integration remains separate from scheduler collection.

## Automatic Alan monitoring

`install_alan_monitor.py` installs a managed one-minute entry in the owner's Alan crontab through the existing verified SSH route. It reuses the existing staging Python and owner-only token file on Alan, preserves unrelated cron entries, and saves a private crontab backup. Run it from the repository with `.venv/bin/python agent/install_alan_monitor.py` after validating the source. It does not change login-session persistence or require a running browser.

`runs_observer_service.py` writes every observation to its local SQLite queue before uploading, verifies accepted metric IDs and configuration, and only then removes queued observations. A retry uses the same IDs. The queue is bound to its server, cluster, and user; collection and upload failures back off to at most 15-minute intervals. Overlap is prevented by a process lock and each scheduled invocation has a 55-second wall-clock limit. Pending records are capped at 32 MiB; at capacity additional snapshots stop with an error while retained job facts remain local. Old queued records are not discarded to make room.

Terminal job facts are retained for 90 days after Slurm last returns them, beyond the seven-day accounting query, and included in subsequent healthy snapshots. A fresh running or pending observation replaces a prior terminal fact on requeue. Historical state timestamps remain distinct from the current cluster heartbeat. See `docs/runs-ui/ALAN_MONITORING.md` for deployment verification, storage paths, and rollback.

## Try without sending data

On an approved Slurm login node with the relevant commands available:

```sh
RUNS_CLUSTER=alan python /path/to/agent/runs_slurm_agent.py --dry-run
```

Substitute the cluster's verified name and check the local output for plausible job IDs and states. This queries `squeue` and seven days of `sacct`; consult the cluster's policy before scheduling recurring queries. Array ranges, unsupported job IDs, site-specific states, accounting delays, terminal-event retention, and command runtime need verification on each site. Query failures produce a nonzero exit.

For an eventual service, use a dedicated environment with pinned Trackio 0.44.0; provide `TRACKIO_SERVER_URL` and `TRACKIO_WRITE_TOKEN` through an owner-readable secret mechanism, never in a job script or command line. `RUNS_CLUSTER` must match the value logged in the training run's `runs_slurm.cluster`. Invoke the script at a site-approved interval (the proposed default is one minute) using the site's established scheduler/service mechanism. Prevent overlapping invocations using the site's existing process lock. Do not install a cron job or copy credentials to a cluster until its access route and secret handling have been approved and verified.

The `runs-agent.service.example` and `runs-agent.timer.example` files show a user-systemd arrangement for sites that permit it. Before use, copy them into the user's service directory under their final `.service` / `.timer` names, adjust paths and interval, provision an owner-only environment file with the three variables above, and check `systemctl --user` availability and site policy. The service manager prevents overlap of one service instance; other launch mechanisms need their own lock. These examples are not installed or enabled automatically.

The original native-SDK path in `runs_slurm_agent.py` has known offline recovery gaps. The scheduled service uses its own verified scalar queue instead. This improves retry behaviour but cannot recover events the scheduler never returned, or data lost with the host/filesystem. A missing fresh heartbeat remains `NO DATA`. Optional system metrics, training journals and research backup/recovery need their own validation.

## Training metadata helper

`runs_init.runs_init` adds `runs_slurm` and `runs_meta` metadata to an existing Trackio initialization. Trackio 0.44.0 rejects user configuration keys beginning with `_`, so the names in the original design cannot work. It uses the native SDK and inherits its known initialization, offline replay, and shutdown limitations. **Do not insert it into valuable training jobs until those reliability gates are met.**

The helper requests Trackio's automatic CPU and GPU sampling by default; pass `auto_log_cpu=False` or `auto_log_gpu=False` to opt out. The optional client-side dependencies and supported hardware must be installed and checked on each cluster. Missing or stale samples are shown as unknown, not zero.

## Optional allocation observations

If the site supplies trustworthy allocation figures, provide either `--allocation-file /path/to/allocation.json` (or `RUNS_ALLOCATION_FILE`) or `--allocation-command 'site-command arguments'` (or `RUNS_ALLOCATION_COMMAND`). The command runs without a shell and must return a JSON object such as `{"used_h": 120, "total_h": 1000, "reset_ts": 1800000000}`. Values are GPU-hours and the reset time is Unix seconds. Fields may be omitted when unavailable. The observer does not discover billing data or install this source; check its accuracy and site policy before using it.
