# M0 — Trackio API and integration survey

Scope: synthetic data only, Trackio 0.44.0, local CLI service and HTTP API. The designed screens and Slurm agent are later milestones. Rerun with `.venv/bin/python tests/runs_ui_probe.py` (uses disposable local data, loopback, curl, and the locally installed Playwright Chromium); run demo/client tests with `node --test tests/runs-ui-m0.test.mjs`.

## Existing integration

- `scripts/slurm/flatiron_sdk_smoke.py` uses project `slurm-smoke`, per-job names, config fields `synthetic`, `cluster`, `slurm_job_id`, `compute_host`, metrics `loss` and `preview`, and an explicit step. Alan uses the same producer. The code is a disposable synthetic test, not an integration into a research training project. `scripts/dashboard_preview.py` uses synthetic `train/loss` and `val/loss`. `client/journal.py` is an experimental scalar-only local journal, not yet suitable for research jobs.
- None of these writes the spec's `_slurm` / `_runs` config, and no `_runs_sched` collector is implemented. Cluster and job metadata in the existing smoke run use different keys. Scheduler state, heartbeat, terminal outcomes, total steps, units, and primary metric need a verified producer/mapping; they must remain unknown if absent.
- `server/trackio-staging.service` sets `TRACKIO_FRONTEND_DIR` to the existing built Trackio UI, and `server/launch.py` starts the Trackio Starlette service on loopback. `trackio show --frontend ./runs-ui` works in the isolated test. M0 does not change the staging service, its authentication, or persistent Trackio config.
- The actual verified clusters are Flatiron, Alan, and Lucia (see `docs/INVENTORY.md`); della, perlmutter, and narval in the demo are fictional examples, not deployment configuration.

## API results and contract gaps

All endpoints listed in spec §2.2 exist and accepted `POST /api/<name>` with a JSON object in this test. Requests, response fields, the configuration endpoint, and caveats are documented in `runs-ui/js/api.js`. A nonempty alert returned `{timestamp, run, title, text, level, step}`. No local SQL proxy is necessary for these endpoints.

1. `get_runs_for_project` returns records with an **ID**, name, and creation timestamp, not just names. Two calls to `trackio.init` with the same project/name and default `resume='never'` created two IDs; requests by name alone resolved to the newer run in the test. Spec §3.1's `(project, run_name)` identity is insufficient. Preserve the ID in later state, routing, and requests; decide how readable deep links represent it.
2. `get_run_summary` returns `last_step`, metric names, log count, and config, but no last timestamp or latest metric values. It can return `config: null` when a run has no logs; `get_run_configs` returns configs keyed by run ID. `get_project_summary.last_activity` is a maximum **step**, not wall-clock activity.
3. `get_logs` returns scalar/media rows with `step` and `timestamp`, limited internally to 3000 sampled rows; it has no exposed pagination or caller-specified limit. It cannot guarantee the most recent 20 log timestamps for cadence on long histories. `get_metric_values` accepts `max_points`, `step`, and windows, but 0.44.0 reads matching rows and then uniformly subsamples, so the response bound is not a server-work bound and may hide extrema. With no `max_points` it returns the complete matching metric series; full-resolution lookup can be expensive.
4. A scheduler collector does not exist yet. Native `trackio.finish()` and inactivity do not establish a Slurm outcome. The agent's normal Trackio buffered-upload timestamp may differ from actual observation time, especially after outages; a numeric production/observation time and durable terminal-state history need explicit design and tests before trusting freshness or sticky terminal state.
5. Spec §5 places missing cluster data ahead of the local-run rule, so a local run without a cluster would hit `NO DATA` before reaching the specified `QUIET`/fresh-local behavior. Suspended jobs and other scheduler states also lack a complete derivation row. Resolve these edge cases when implementing M1; no unverified run is labelled failed in M0.
6. The requested design canvas was not supplied with the specification, so the deterministic fixture approximates the specified counts and scenarios rather than reproducing canvas values or the finished design. The demo uses fictional cluster names and a fixed labelled snapshot; it is not connected to live data.

## M0 verification

- Local Trackio CLI `show --frontend ./runs-ui` served the new entry point. All §2.2 endpoints and `get_run_configs` returned HTTP success with the disposable fixture.
- A 390 px browser loaded `?demo=1` (three projects, sixteen runs) and loaded the live probe project without browser page errors. Demo makes a local static fixture request; live application data calls use only POST `/api/*`.
- `node --test tests/runs-ui-m0.test.mjs` checks API request handling, fixture shape and key consistency. The generated fixture is deterministic and can be regenerated with `node runs-ui/scripts/generate-demo.mjs`.
- Trackio-native write/replay reliability, actual-device Safari, long histories, and the future agent are outside M0's verification.
