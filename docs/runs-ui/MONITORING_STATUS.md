# Monitoring addendum implementation notes

## M8: attempts and re-logging

`reconcileLogs` sorts the supplied records by server timestamp with stable input-order ties, splits on explicit attempt markers or a step rollback, retains the latest supplied value per metric and step, and keeps replaced values for the optional chart ghost. Event-only and system-only rows do not count as training progress. `runs_init` logs an attempt marker with the resume step and numeric Slurm job ID when available. The installed Trackio 0.44.0 was verified to accept these underscore-prefixed *metric* keys; user config keys beginning with `_` are rejected, so metadata continues to use `runs_slurm` and `runs_meta`.

The SDK/server can replace original event times with upload/receipt times and can give multiple records equal timestamps. Under delayed or out-of-order uploads, neither the actual producer order nor a unique newest write can be inferred reliably from the returned API data. The UI warns on equal-timestamp overwrites; it does not claim exact recovery of producer order. The jobs list is derived from the up-to-3,000 sampled rows returned by `get_logs`, so attempt events and exact spans may be missing. Times in that list are observed receipt spans, not authoritative Slurm wall time. Full reliable lineage requires a producer-side sequence/time and durable transport, neither of which is established for native Trackio logging.

Synthetic tests cover resumed writes, explicit and inferred attempts, reordering/ties, ghost display, touch selection, and the expanded view. No real training code has been modified and the helper inherits the known Trackio offline-replay limitations.
