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

Trackio's system batch endpoint samples across the full history (here up to 720 rows per run); it does not expose a reliable raw recent-time page. Therefore long runs can have sparse samples, causing an honest `UNKNOWN` verdict and incomplete strips; the system card cannot promise raw 10-second resolution for arbitrarily long histories. Actual GPU readings, site-specific performance, and the 20-minute data-loader acceptance test remain unverified. Fleet GPU-hour totals are added in M12.
