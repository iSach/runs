# Runs Slurm observer (experimental)

This directory contains a one-shot per-cluster Slurm observer and a metadata helper. Neither is deployed by this repository. The observer queries the current user's jobs in batches and writes one `_runs_sched/<cluster>` Trackio record with a producer-side observation timestamp. A failed scheduler query emits `agent/error=1` with no partial job states; the frontend treats this observation as unknown.

## Try without sending data

On an approved Slurm login node with the relevant commands available:

```sh
RUNS_CLUSTER=alan python /path/to/agent/runs_slurm_agent.py --dry-run
```

Substitute the cluster's verified name and check the local output for plausible job IDs and states. This queries `squeue` and seven days of `sacct`; consult the cluster's policy before scheduling recurring queries. Array ranges, unsupported job IDs, site-specific states, accounting delays, terminal-event retention, and command runtime need verification on each site. Query failures produce a nonzero exit.

For an eventual service, use a dedicated environment with pinned Trackio 0.44.0; provide `TRACKIO_SERVER_URL` and `TRACKIO_WRITE_TOKEN` through an owner-readable secret mechanism, never in a job script or command line. `RUNS_CLUSTER` must match the value logged in the training run's `runs_slurm.cluster`. Invoke the script at a site-approved interval (the proposed default is one minute) using the site's established scheduler/service mechanism. Prevent overlapping invocations using the site's existing process lock. Do not install a cron job or copy credentials to a cluster until its access route and secret handling have been approved and verified.

The `runs-agent.service.example` and `runs-agent.timer.example` files show a user-systemd arrangement for sites that permit it. Before use, copy them into the user's service directory under their final `.service` / `.timer` names, adjust paths and interval, provision an owner-only environment file with the three variables above, and check `systemctl --user` availability and site policy. The service manager prevents overlap of one service instance; other launch mechanisms need their own lock. These examples are not installed or enabled automatically.

The native Trackio client has known offline recovery gaps. This observer does not provide durable replay, exactly-once delivery, or guaranteed shutdown latency. If an upload is lost, the dashboard can show `NO DATA`; it must not invent failure or completion. The agent's observation time lets the frontend reject a delayed old heartbeat, but it does not by itself preserve every terminal event. Test real cluster behavior and clock synchronization before relying on these statuses.

## Training metadata helper

`runs_init.runs_init` adds `runs_slurm` and `runs_meta` metadata to an existing Trackio initialization. Trackio 0.44.0 rejects user configuration keys beginning with `_`, so the names in the original design cannot work. It uses the native SDK and inherits its known initialization, offline replay, and shutdown limitations. **Do not insert it into valuable training jobs until those reliability gates are met.**

The helper requests Trackio's automatic CPU and GPU sampling by default; pass `auto_log_cpu=False` or `auto_log_gpu=False` to opt out. The optional client-side dependencies and supported hardware must be installed and checked on each cluster. Missing or stale samples are shown as unknown, not zero.

## Optional allocation observations

If the site supplies trustworthy allocation figures, provide either `--allocation-file /path/to/allocation.json` (or `RUNS_ALLOCATION_FILE`) or `--allocation-command 'site-command arguments'` (or `RUNS_ALLOCATION_COMMAND`). The command runs without a shell and must return a JSON object such as `{"used_h": 120, "total_h": 1000, "reset_ts": 1800000000}`. Values are GPU-hours and the reset time is Unix seconds. Fields may be omitted when unavailable. The observer does not discover billing data or install this source; check its accuracy and site policy before using it.
