# Implementation and verification notes

The milestone branches build on each other, from `codex/runs-ui-m0` through `codex/runs-ui-m7`. There is no Git remote configured in this checkout. The service currently serving `runs.isach.be` has not been changed.

## Trackio compatibility

Trackio 0.44.0 rejects user config keys beginning with `_`, so the actual helper stores metadata under `runs_slurm` and `runs_meta` rather than the names in SPEC §3.2. The UI accepts both spellings for synthetic or pre-existing data. An isolated end-to-end test exercised the helper, fake scheduler commands, the observer, Trackio HTTP endpoints, and the browser. Actual Slurm clusters have not been tested with this observer.

The agent includes `agent/observed_unix`; the frontend uses that timestamp rather than upload time to evaluate freshness and select the most recent scheduler record. The agent is not durable or idempotent across all process crashes, and SDK replay after process exit is a known gap. Losing an observation is shown as missing data; terminal history cannot be guaranteed after long outages. `agent/README.md` describes use and limitations.

The Trackio metric timestamps may represent receipt rather than actual training progress, so the UI labels them as the time metric data was received. Sampled logs do not reliably supply an exact latest-20 cadence at large scale. A live, old scheduler observation is not treated as current merely because a backlog was uploaded recently.

## Run locally

With the existing project environment, run `.venv/bin/trackio show --frontend ./runs-ui` and open the loopback address printed by Trackio with `?demo=1`. The demo uses deterministic fictional clusters and a fixed snapshot time. Never expose this unauthenticated loopback service to the public network.

`node --test tests/runs-ui-*.test.mjs` exercises derivation, formatting, sampling and API behavior. `.venv/bin/python -m unittest discover -s tests -p 'test_runs_slurm_agent.py'` tests Slurm parsing and errors. `.venv/bin/python tests/runs_ui_probe.py` exercises a disposable Trackio server, a synthetic scheduler observer and headless phone-sized/desktop browser interaction. This test needs loopback sockets, curl, Playwright and the installed Chromium shell.
