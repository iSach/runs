# Implementation and verification notes

The milestone branches build on each other, from `codex/runs-ui-m0` through `codex/runs-ui-m7`, followed by `codex/runs-ui-integration`. There is no Git remote configured in this checkout. The service currently serving `runs.isach.be` has not been changed.

## Trackio compatibility

Trackio 0.44.0 rejects user config keys beginning with `_`, so the actual helper stores metadata under `runs_slurm` and `runs_meta` rather than the names in SPEC §3.2. The UI accepts both spellings for synthetic or pre-existing data. An isolated end-to-end test exercised the helper, fake scheduler commands, the observer, Trackio HTTP endpoints, and the browser. Read-only dry runs also successfully queried Flatiron, Alan and Lucia using their existing SSH routes; no observer or credential was installed. Lucia's system `python3` is 3.6 and cannot run the observer; the existing Trackio Python 3.11 environment succeeded.

The agent includes `agent/observed_unix`; the frontend uses that timestamp rather than upload time to evaluate freshness and select the most recent scheduler record. The agent is not durable or idempotent across all process crashes, and SDK replay after process exit is a known gap. Losing an observation is shown as missing data; terminal history cannot be guaranteed after long outages. `agent/README.md` describes use and limitations.

The Trackio metric timestamps may represent receipt rather than actual training progress, so the UI labels them as the time metric data was received. Sampled logs do not reliably supply an exact latest-20 cadence at large scale. A live, old scheduler observation is not treated as current merely because a backlog was uploaded recently.

The dashboard currently reads up to 3,000 sampled log rows per run for the overview and fetches the full selected metric history for chart inspection. The installed API has no bounded recent-log page and performs some sampling only after reading all matching database rows. Consequently the proposed overview network-size and server-work budgets are not yet proven for large projects, and last-cadence estimates may be overly conservative. Avoid treating a headless rendering time as an end-to-end phone measurement.

## Run locally

With the existing project environment, run `.venv/bin/trackio show --frontend ./runs-ui` and open the loopback address printed by Trackio with `?demo=1`. The demo uses deterministic fictional clusters and a fixed snapshot time. Never expose this unauthenticated loopback service to the public network.

`node --test tests/runs-ui-*.test.mjs` exercises derivation, formatting, sampling and API behavior. `.venv/bin/python -m unittest discover -s tests -p 'test_runs_slurm_agent.py'` tests Slurm parsing and errors. `.venv/bin/python tests/runs_ui_probe.py` exercises a disposable Trackio server, a synthetic scheduler observer, offline snapshot, and headless phone-sized/desktop browser interaction, including tap, tap-again, horizontal drag, vertical scroll, and keyboard selection. This test needs loopback sockets, curl, Playwright and the installed Chromium shell. On this server's headless Chromium, one synthetic run measured 4 ms to construct and insert a 50-run overview, 86 ms to mount a chart with two 100,000-point series, and 19 ms for 20 simulated mouse moves. These are not iPhone or network measurements.

The design canvas itself has not been supplied; visual fidelity to it is unverified. Actual iOS Safari, a deployed observer, site query policy, credential delivery, a timed agent outage and `scancel`/timeout outcomes on disposable Slurm jobs, network budgets, contrast audit and Lighthouse remain to be checked. Do not use the experimental logger for valuable training jobs until the original recovery gates pass.

## Proposed private preview

`Caddy-preview.fragment` is a proposed authenticated static route, not an installed configuration. It serves the synthetic demo under `https://runs.isach.be/preview/?demo=1` after the existing owner sign-in, while the current dashboard remains at `/`. It intentionally does not expose a Trackio API at `/preview/api/`. A disposable local Caddy test confirmed unauthenticated requests are rejected and authenticated synthetic files load, and a temporary copy of the current full Caddy configuration with this fragment passed validation. The running proxy has not been changed.

Before installation, obtain the owner's approval for changes outside the allowed project paths. Back up the actual current Caddy configuration, insert the fragment inside the existing authenticated route, validate the full configuration, reload Caddy, and verify the public anonymous rejection, authenticated preview, existing dashboard, and `isach.be`; restore the saved configuration and reload on failure. The preview is an experiment with synthetic data, not approval for the research logger or cluster-agent deployment.

Synthetic screenshots are in `previews/`; the grayscale overview shows texture and written status codes, but does not replace an accessibility audit. Selected token color contrasts checked on the server were at least 4.5:1; Lighthouse and actual-device checks remain open.
