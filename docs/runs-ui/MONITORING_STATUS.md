# Monitoring addendum implementation notes

## M8: attempts and re-logging

`reconcileLogs` sorts the supplied records by server timestamp with stable input-order ties, splits on explicit attempt markers or a step rollback, retains the latest supplied value per metric and step, and keeps replaced values for the optional chart ghost. Event-only and system-only rows do not count as training progress. `runs_init` logs an attempt marker with the resume step and numeric Slurm job ID when available. The installed Trackio 0.44.0 was verified to accept these underscore-prefixed *metric* keys; user config keys beginning with `_` are rejected, so metadata continues to use `runs_slurm` and `runs_meta`.

The SDK/server can replace original event times with upload/receipt times and can give multiple records equal timestamps. Under delayed or out-of-order uploads, neither the actual producer order nor a unique newest write can be inferred reliably from the returned API data. The UI warns on equal-timestamp overwrites; it does not claim exact recovery of producer order. The jobs list is derived from the up-to-3,000 sampled rows returned by `get_logs`, so attempt events and exact spans may be missing. Times in that list are observed receipt spans, not authoritative Slurm wall time. Full reliable lineage requires a producer-side sequence/time and durable transport, neither of which is established for native Trackio logging.

Synthetic tests cover resumed writes, explicit and inferred attempts, reordering/ties, ghost display, touch selection, and the expanded view. No real training code has been modified and the helper inherits the known Trackio offline-replay limitations.

## M9: checkpoints and forks

`runs_checkpoint` records a numeric checkpoint event, and `runs_fork` records a parent in Trackio-compatible `runs_meta`. The demo includes a parent, a fork and checkpoint events. The frontend shows sampled checkpoint cadence and markers, a lineage-aware ledger/search and lineage comparison. An ambiguous parent name is deliberately not linked; provide the optional parent run ID to disambiguate duplicate Trackio names. Ancestors with different states remain in their own status groups, so they cannot always sit immediately next to children without breaking grouping.

Trackio's checkpoint event contains no filename. The UI will offer a copyable resume command only when both `resume_cmd` and an explicit `ckpt_path_template` are configured; it never invents a checkpoint path or executes the command. Checkpoint counts, ages, and cadence depend on the sampled log rows and server receipt timestamps and can be incomplete after long histories or outages. No real checkpoint, resume or fork has been performed.

## M10: system metrics

The installed Trackio 0.44.0 stores system metrics separately; a synthetic `Run.log_system` sample was verified through `get_system_logs`, and the frontend reads `get_system_logs_batch`. Source inspection confirmed names including `gpu/{i}/utilization`, `allocated_memory`, `total_memory` (GiB), `temp`, `power` (W), `power_limit`, `throttle_*`, `gpu/mean_utilization`, `gpu/total_power`, and `cpu/utilization`. No actual GPU was available in the local server test. The helper requests CPU/GPU logging by default, but compatible optional dependencies and hardware are needed on each cluster.

Overview utilization cells, GPU bars, the run system card and fleet view use five-minute mean buckets and retain missing samples as unknown. IDLE/INPUT require fresh, continuous evidence; HOT requires a recent throttle report. These verdicts are separate from scheduler-derived run state. Synthetic unit and browser checks cover IDLE, INPUT, HOT and missing/sparse data, including a 72-cell fleet history.

Trackio's system batch endpoint samples across the full history (here up to 720 rows per run); it does not expose a reliable raw recent-time page. Therefore long runs can have sparse samples, causing an honest `UNKNOWN` verdict and incomplete strips; the system card cannot promise raw 10-second resolution for arbitrarily long histories. Actual GPU readings, site-specific performance, and the 20-minute data-loader acceptance test remain unverified. Fleet GPU-hour totals are included in M12.

## M11: queue and time-limit projections

The observer reads requested GPU totals and start times from Slurm accounting where available, and makes optional batched `squeue --start` and `sshare` queries for start estimates, user-relative partition positions, and normalized fair-share. Unsupported or absent optional data is omitted, not replaced with zero. A one-off read-only dry run succeeded on Flatiron, Alan and Lucia; GPU request totals and fair-share were available on all three, and Lucia returned one start estimate at the time of the check. No collector was installed or scheduled.

The queue includes fresh scheduler jobs even when no experiment has registered, labelling them by job ID. Running jobs may show a `TIMEOUT RISK` warning when the projected shortfall exceeds 15 minutes; the scheduler state remains unchanged. The rate uses the latest sampled metric-receipt times for the current inferred attempt, and is not an authoritative runtime estimate. The Gantt leaves unavailable start times and requested GPU counts blank rather than guessing. Slurm requeues can retain the same job ID, and no reliable `requeue_of` source has yet been established; that field is not fabricated. Actual disposable-job timeout and cancellation acceptance tests remain open.

Alan follow-up, 2026-11-06: a durable observer is now installed on a one-minute user schedule. A disposable job was observed RUNNING and COMPLETED by automatic ticks. Local tests verify queue retention and replay after a lost acknowledgement; the old native-SDK path is not used by this scheduled publisher. See [deployment and limitations](ALAN_MONITORING.md).

## M12: costs and allocation

The observer reads allocated GPU counts and end times from Slurm accounting. Run, fleet and project totals use elapsed seconds multiplied by allocated GPUs; requested GPUs are an explicitly marked estimate when allocation is missing. Project and fleet totals deduplicate observed job IDs. Jobs crossing the seven-day boundary are excluded and marked partial rather than assigned a fabricated fraction. Shared jobs can appear in multiple projects, and requeues retaining the same ID cannot be split reliably.

Energy integrates reported total GPU power over sufficiently complete samples; an explicitly configured kWh per GPU-hour factor is labelled as a fallback estimate. Without either, energy is unknown. Wasted GPU time is an estimate from sustained low utilization and time after a checkpoint in a failed attempt, with overlapping intervals counted once; incomplete telemetry and checkpoint histories are marked partial. Cost to minimum uses observed loss timestamps, so sampled or delayed records make it approximate. Optional site-provided allocation observations support a linear burn projection; missing or stale data stays unknown. Thirty-day accounting is explicitly unavailable because the observer currently collects seven days. Synthetic examples are not actual allocations or charges.

Unit and synthetic-browser checks exercise units, overlap, missing data, allocation projections and the cost views. Actual GPU power, allocation sources, rates, and research-training acceptance tests remain unverified. The later Alan observer deployment is documented above; it does not establish real GPU costs or training integration.
