# Runs — implementation spec

A dense, calm experiment monitor for Slurm training runs, built as a **custom Trackio frontend**.
Design reference: the "Runs — experiment monitor" canvas (Chart D, applied). This file is the source of truth for behaviour; the canvas is the source of truth for look.

Audience: Codex (implementer). Owner: Sacha. Status: ready to build.

---

## 0. Decisions already made

| Topic | Decision |
|---|---|
| Host | `trackio show --frontend ./runs-ui` (Trackio serves `index.html`; we call `POST /api/*`). Persist with `trackio config set frontend ./runs-ui`. |
| Build | No build step. Plain HTML + CSS + ES modules, like Trackio's starter frontend. No framework, no chart library. |
| Charts | Hand-rolled SVG (`viewBox 0 0 1000 1000`, `preserveAspectRatio="none"`, `vector-effect: non-scaling-stroke`), HTML overlays for labels, markers, crosshair. |
| Type | Berkeley Mono everywhere (400, 700), `font-variant-ligatures: none`, tabular figures. |
| Color | Light = Paul Tol high-contrast. Dark = "Night ledger". Tokens in `tokens.css`. |
| Color-blind safety | **State is never color-only.** Every state has a texture + a written code; compare series differ by dash pattern + marker shape before hue. |
| Scheduler data | A small per-cluster agent logs Slurm state into a dedicated Trackio project `_runs_sched` (section 4). |
| Routing | Hash routes so links, Back, and context survive reloads (section 6). |

---

## 1. Goals and non-goals

**Goals**
1. A one-handed phone check in under 5 seconds: "is anything wrong, and what's moving?"
2. Inspect a curve on a phone: drag or tap to read the nearest value at a step; the readout never sits under the finger.
3. Never imply a failure because updates stopped. Scheduler state, training progress, and sync freshness are separate signals.
4. Desktop is the same product with more room (table + detail side by side, hover to inspect).

**Non-goals (v1)**: editing runs, artifacts, media/traces, alerts management, auth beyond what Trackio provides, report building.

---

## 2. Architecture

```
 Slurm clusters (della, perlmutter, narval, …)
   ├─ training jobs ── trackio.init(server_url=…, config={…slurm, runs…}) ──► Trackio server
   └─ runs_slurm_agent.py (cron/systemd, every 60 s) ── trackio.log to project "_runs_sched" ─┘
                                                                                             │
 Trackio server  (trackio show --frontend ./runs-ui  [--host 0.0.0.0])                       │
   ├─ SQLite per project, POST /api/* read endpoints  ◄──────────────────────────────────────┘
   └─ serves runs-ui/ static files
                                    ▲
 Browser (iPhone Safari / desktop) ─┘  polls /api/*, derives state client-side
```

### 2.1 Frontend layout

```
runs-ui/
  index.html
  runs.config.json        # projects, metric aliases, thresholds, clusters (section 3.3)
  styles/tokens.css       # provided
  styles/base.css         # layout, components
  js/api.js               # thin client for /api/* (+ demo fixture mode)
  js/store.js             # polling, caching, offline snapshot
  js/derive.js            # state derivation (pure, unit-tested)
  js/format.js            # numbers, steps, ages
  js/router.js            # hash routing
  js/views/overview.js  js/views/run.js  js/views/compare.js  js/views/expanded.js
  js/ui/ledger.js  js/ui/chart.js  js/ui/sparkline.js  js/ui/texture.js  js/ui/swatch.js
  fixtures/demo.json      # synthetic data matching the canvas (section 11)
  fonts/                  # Berkeley Mono woff2 — gitignored, see 9.3
agent/
  runs_slurm_agent.py
  runs_init.py            # helper for training scripts (section 3.2)
tests/                    # derive.js + format.js unit tests (node --test)
```

### 2.2 Trackio endpoints used (verify against the installed version)

All `POST /api/<name>` with a JSON body; responses wrap results in `{"data": …}`.

| Endpoint | Use |
|---|---|
| `get_all_projects` | project list (exclude names starting with `_`) |
| `get_runs_for_project` `{project}` | run names |
| `get_run_summary` `{project, run}` | last step / last values if available (verify fields) |
| `get_metrics_for_run` `{project, run}` | metric names present |
| `get_metric_values` `{project, run, metric_name}` | series `[{step, value, timestamp}]` (verify shape) |
| `get_logs` `{project, run}` | raw rows incl. timestamps; used for cadence + `_runs_sched` |
| `get_alerts` `{project}` | optional, shown as notes in run detail |

**First task for Codex:** run `trackio show --frontend ./runs-ui`, then call each endpoint with curl and record the real request/response shapes in `js/api.js` JSDoc. If `get_run_summary` doesn't carry last step + last timestamp, derive them from `get_logs` with the smallest page Trackio allows. If an endpoint is missing in the installed version, fall back to `trackio query project --sql …` via a tiny local proxy only as last resort (and say so in the PR).

Config (hyperparameters) lives in the `configs` table (`configs.config` JSON). Find the endpoint that returns it (check `get_run_summary`, then `view_api()`); do not read SQLite directly from the browser.

---

## 3. Data contract

### 3.1 Run identity
`(project, run_name)`. Display name = `run_name`. Project tag = short alias from `runs.config.json` (e.g. `fno-ns`).

### 3.2 What training scripts must log
Use `agent/runs_init.py`:

```python
import os, trackio

def runs_init(project, name, config, *, total_steps, primary_metric, primary_unit="", **kw):
    slurm = {
        "cluster": os.environ.get("RUNS_CLUSTER") or os.environ.get("SLURM_CLUSTER_NAME"),
        "job_id": os.environ.get("SLURM_JOB_ID"),
        "node": os.environ.get("SLURMD_NODENAME"),
        "partition": os.environ.get("SLURM_JOB_PARTITION"),
        "gpus": os.environ.get("SLURM_GPUS_ON_NODE"),
    }
    runs = {"total_steps": total_steps, "primary_metric": primary_metric, "primary_unit": primary_unit}
    return trackio.init(project=project, name=name, config={**config, "_slurm": slurm, "_runs": runs},
                        server_url=os.environ.get("TRACKIO_SERVER_URL"), resume="allow", **kw)
```

Metric names (aliases configurable per project): `train/loss`, `val/loss`, `lr`, `grad_norm`, and the project's primary validation metric (e.g. `val/rel_l2`, `val/force_mae`, `val/crps`).

### 3.3 `runs.config.json`

```json
{
  "pollSeconds": { "overview": 30, "run": 15, "sched": 60 },
  "thresholds": { "syncLostMin": 15, "staleMinFloorMin": 15, "staleCadenceFactor": 3 },
  "clusters": ["della", "perlmutter", "narval"],
  "projects": {
    "fno-navier-stokes": { "tag": "fno-ns",   "primary": "val/rel_l2",    "unit": "%" },
    "mace-qm9":          { "tag": "mace-qm9", "primary": "val/force_mae", "unit": "meV/Å" },
    "era5-downscale":    { "tag": "era5-ds",  "primary": "val/crps",      "unit": "K" }
  },
  "metricAliases": { "train/loss": ["train/loss", "loss"], "val/loss": ["val/loss", "eval/loss"] }
}
```

---

## 4. Scheduler agent (`agent/runs_slurm_agent.py`)

Runs on each cluster's login node every 60 s (cron or `systemd --user` timer). Only uses documented Trackio logging, so it works locally and on Spaces.

- `trackio.init(project="_runs_sched", name=<cluster>, resume="allow", server_url=$TRACKIO_SERVER_URL)`
- Collect the user's jobs from the last 7 days:
  - `squeue -u $USER -h -o "%i|%T|%r|%M|%l|%V"`
  - `sacct -u $USER -S now-7days -n -P -X -o JobIDRaw,State,ExitCode,Elapsed,Timelimit,Reason,Submit,Start,End`
- Log one row per tick (all values numeric, so they fit `trackio.log`):

```
agent/heartbeat = 1
agent/version   = 1
job/<id>/state      = int  (enum below)
job/<id>/reason     = int  (enum below; 0 = none)
job/<id>/elapsed_s  = int
job/<id>/limit_s    = int
job/<id>/exit       = int
job/<id>/queued_s   = int  (PENDING only)
```

State enum: `1 PENDING, 2 RUNNING, 3 COMPLETED, 4 FAILED, 5 TIMEOUT, 6 OUT_OF_MEMORY, 7 CANCELLED, 8 NODE_FAIL, 9 PREEMPTED, 10 SUSPENDED, 11 CONFIGURING, 12 COMPLETING`.
Reason enum (PENDING): `1 Priority, 2 Resources, 3 Dependency, 4 QOSMaxJobsPerUserLimit, 5 ReqNodeNotAvail, 99 Other`.

The frontend reads the latest `_runs_sched/<cluster>` row: its **timestamp is the cluster's sync time**; its `job/*` keys are the scheduler state. Keep the agent idempotent and cheap (<1 s per tick); log errors to stderr and still log the heartbeat with `agent/error = 1`.

---

## 5. State derivation (`js/derive.js`, pure)

Three signals per run, always shown separately in run detail:

| Signal | Source | Fresh when |
|---|---|---|
| **SCHED** | latest `_runs_sched/<cluster>` row, key `job/<job_id>/state` | that row is < `syncLostMin` old |
| **PROG** | last metrics row of the run: `last_step`, `last_log_ts`; `cadence` = median Δt of the last 20 log timestamps (min 5 s) | `now − last_log_ts ≤ max(staleCadenceFactor × cadence, staleMinFloorMin)` |
| **SYNC** | the cluster's agent row timestamp (cluster-level), plus the run's `last_log_ts` | cluster row < `syncLostMin` old |

Derived state, first match wins:

| # | Condition | State | Code shown |
|---|---|---|---|
| 1 | last known SCHED is terminal: COMPLETED | `done` | `DONE` |
| 2 | last known SCHED terminal: FAILED, TIMEOUT, OUT_OF_MEMORY, CANCELLED, NODE_FAIL, PREEMPTED | `fail` | `TIMEOUT`, `OOM`, `FAILED`… (Slurm's word) |
| 3 | cluster row missing or older than `syncLostMin` | `unk` | `NO DATA` |
| 4a | SCHED = PENDING / CONFIGURING and fresh PROG arrived after that observation | `run` | — |
| 4b | SCHED = PENDING / CONFIGURING otherwise | `queue` | `QUEUE` |
| 5 | SCHED = RUNNING / COMPLETING and PROG not fresh | `stale` | `STALE` |
| 6 | SCHED = RUNNING / COMPLETING | `run` | — |
| 7 | job id unknown to the agent (fresh row, no key) | `unk` | `NO JOB` |
| 8 | run has no `_slurm.job_id` (local run): PROG fresh → `run`; else → `unk` `QUIET` | | |

Rules that must hold (unit-test them):
- Only the scheduler can produce `fail`. Silence never produces `fail`.
- `stale` requires fresh sync. Lost sync always produces `unk`, never `stale`.
- Terminal states are sticky: once COMPLETED/FAILED is seen, losing sync later doesn't hide it.
- Every age shown is relative to `now` at render time, and in offline mode relative to the snapshot time (labelled).

Grouping in lists: **Needs a look** (`fail` → `stale` → `unk`), **Running** (by `last_log_ts` newest first), **Queued · Done** (queued first, then done by end time).

---

## 6. Routes and persistence

```
#/                                   overview
#/?status=stale&project=mace-qm9&q=L2&value=val
#/run/<project>/<run>?m=loss&step=31400&x=1&range=0.5&y=log
#/compare?runs=<p>:<r>,<p>:<r>&m=val&step=20000&x=1
```

- `m` metric tab, `step` selected step, `x=1` expanded chart open, `range` ∈ {1, 0.5, 0.2}, `y` ∈ {auto, lin, log}.
- Selection, range and scale **persist across metric tabs** and when jumping from compare → run (carry `step`).
- Compare picks + their style slots (0–7) persist in `localStorage` (`runs.compare`), wrapped in try/catch.
- Returning to the overview restores its scroll position.
- Theme: follows `prefers-color-scheme`; manual override stored in `localStorage` (`runs.theme`) and applied as `data-theme` on `<html>`.

---

## 7. Screens

Exact visuals: see the canvas. Measurements below are the contract.

### 7.1 Overview (phone, 390 wide)

Top panel (`--panel`, 1 px `--frame` bottom border):
1. `RUNS` (18 px, 700, tracking .06em) + `UPD 14:05 EST` (9.5 px, `--mute`) + `SELECT` button (32 px tall).
2. Cluster line: `della 1m · perlmutter 1m · narval lost 3h12m` — a lost cluster is a chip: `--unk` text, 1 px inset `--unk` ring.
3. **Fleet bar**: 12 px tall, 1 px frame; one segment per state, `flex` = count, filled with that state's texture.

Controls (10 px side padding, 8 px gaps):
4. Search, 40 px, `/` prefix, 16 px input text (prevents iOS zoom).
5. **Status filter**: 6-cell grid (RUN, STALE, NO DATA, ENDED, QUEUE, DONE). Each cell: texture chip 10×10 + count (13 px 700) over label (8 px). Tapping an active cell clears it. Active = `--panel` background + 3 px bottom bar `--ink` + 1 px ring.
6. Project segmented control: 4 cells, 34 px.
7. Result label `16 RUNS` + `VALUE` select (val/loss · train/loss · primary).

**Ledger** (full bleed):
- Column header row 22 px: `RUN · STEP · LAST · VAL · TREND`.
- Group header 18 px: `NEEDS A LOOK  04` (8.5 px, 700, `--group` background).
- **Row: 26 px**, grid `7px | 1fr | 36px | 42px | 50px | 50px`, gap 6:
  1. texture strip (full row height) — state texture
  2. name (11.5 px, ellipsis) + code chip for non-running states (8.5 px, 700)
  3. step `48.2k` (10 px, `--mute`)
  4. last step age `2m` (10 px; **bold `--ink` for fail/stale/unk**, `--mute` otherwise)
  5. value (11 px, 700, chosen metric)
  6. sparkline 50×14: last 70 % of the chosen metric, 1.1 px `--spark`, plus a **state tail** (7.4)
- Row background: `--rowAbn` (needs a look), `--rowRun`, `--rowDim` (queued/done, text `--mute`).
- Tap row → run detail. In select mode the texture strip becomes a 14 px checkbox filled with the run's compare color; bottom bar shows `03 SELECTED · PICK 2–4` + `COMPARE →`.

> Touch target note: 26 px rows are intentionally dense (Sacha's call). Add a `density` setting (`compact` 26 / `comfy` 34) in the overflow menu; default compact.

Bottom tab bar: `RUNS` | `COMPARE 03`, 46 px + safe-area inset, active tab = 3 px top bar `--ink`.

### 7.2 Run detail (phone)
- Header bar 44 px: `‹ RUNS` | `JOB 5318842` | `□ COMPARE` / `■ IN CMP` toggle.
- Title block: `PROJECT / CLUSTER` (9.5 px) · name (15 px 700, break-all) · glyph + code chip + headline (`No new steps for 47m — job still running`).
- Signals table (ink frame): rows `SCHED`, `PROG`, `SYNC`, each with a 9 px state texture square + text; then `STEP` row with `48,210 / 100,000`, `48.2%`, and a 10-tick progress bar (fill = ink, or the state texture for stale/unk/fail).
- Optional `NOTE` line (alerts or derived explanation, e.g. stale/unknown wording from 5).
- 2×2 metric tiles (1 px gaps on `--rule`): VAL/LOSS, primary, TRAIN/LOSS·EMA, LR. Tap a tile → switches the chart metric; active tile has a 3 px top bar.
- Chart card: 4-tab metric grid (LOSS · primary · LR · GRAD), chart (7.3), controls row `■ SMOOTH` · `■ LOG Y` · `EXPAND ⤢` (40 px).
- Config table: key/value 10.5 px, first 10 keys, `SHOW ALL n KEYS`. Hide `_slurm`/`_runs` keys (they're shown in signals).

### 7.3 Chart (shared component)
Structure, top to bottom:
1. **Readout panel** (always above the plot, fixed position — never under the finger):
   - Header: `LATEST · STEP 48,210` or, when a step is selected, `STEP 31,400` on a `--sel` tag + `CLEAR ×` (36 px).
   - One row per visible series: swatch (22×10 SVG: line with the series' dash + marker), label, `@31k` if that series' nearest sample is not at the selected step, value (12 px 700). Compare adds a `MIN` tag on the lowest value (not for LR, not for mixed units).
   - When a compared run hasn't reached the step: value `—`, note `ends 22.4k`.
2. **Plot**: 38 px left gutter for y labels (9 px), 1 px ink axes, dotted `--rule` gridlines, 4 px ticks. Y auto log for loss/grad, linear otherwise; nice ticks (1-2-5 per decade on log).
3. Series: SVG paths, `stroke-width` 1.5–2, dash per style slot, end-of-line marker (8 px) in the series' marker shape.
4. Selection: 2 px `--sel` vertical line, 10 px markers at each series' nearest point (shape per series), x-axis tag with the step (`31.4k`) on `--sel`.
5. Region past the shortest compared run's last step: faint 45° hatch (`--rule2`).
6. Empty: hatched plot + `NO STEPS YET · JOB PENDING IN QUEUE`.

**Interaction (phone)** — the most important behaviour:
- Overlay has `touch-action: pan-y`. Vertical swipes scroll the page and never create a selection.
- Horizontal drag (>6 px, more horizontal than vertical) → capture pointer, scrub; selection snaps to the densest visible series' nearest step.
- Tap (<10 px movement) → select nearest step; tap within 3 % of the current selection → clear.
- `CLEAR ×` in the readout clears. Changing metric keeps the step.
- Downsample each series to ≤ 400 points (LTTB) for drawing; nearest-value lookups use full-resolution data (binary search).

**Interaction (desktop)**: hover = transient selection (head shows step); click pins (`· PINNED`); mouse leave restores pinned or latest; Esc clears pin (keydown only while chart has focus — make the chart focusable, `tabindex=0`, ←/→ step through samples, Esc clears).

### 7.4 Expanded chart (phone)
Full-screen sheet over the app: title bar (run or `COMPARE · 3 RUNS`, close ■ 52 px), metric tabs, chart at ~340 px, then a settings table: `RANGE` ALL / LAST 50 % / LAST 20 %, `Y AXIS` AUTO / LINEAR / LOG, `SHOW` per-series toggles (□/■ + swatch) and `smooth train (EMA 0.85)`. Selection is shared with the source chart.

### 7.5 Compare (phone)
- Header `COMPARE  03 RUNS · FNO-NS` + `EDIT` (→ overview in select mode).
- Run list: texture strip · style swatch (30×10) · name + `RUN · 48.2k/100k · min val 0.02354` · ✕ remove (40 px).
- `MIXED` note when projects differ.
- Metric tabs VAL · TRAIN · primary · LR, shared chart, controls row.
- Config diff: only differing keys, ordered model → optim → sched/diff/loss/ema → data → precision → seed → git; each value row starts with the run's swatch; values that differ from the first run in bold. `SHOW n IDENTICAL` toggle.

Compare style slots (fixed per run while picked; freed on removal):

| Slot | Dash | Marker | Light | Dark |
|---|---|---|---|---|
| 0 | solid | square | `#111111` | `#E4E4DE` |
| 1 | `7 3` | circle | `#004488` | `#7FB2FF` |
| 2 | `1.5 3` round caps | diamond | `#BB5566` | `#FF8A80` |
| 3 | `9 3 2 3` | hollow square | `#997700` | `#FFD54F` |
| 4 | `5 2 5 8` | triangle | `#009988` | `#5CCFB8` |
| 5 | `12 3 2 3 2 3` | hollow circle | `#AA3377` | `#E59AE5` |
| 6 | `18 5` | hollow diamond | `#CC5500` | `#FFA05C` |
| 7 | `1.5 2.5 1.5 7` round caps | plus | `#332288` | `#A99CFF` |

### 7.6 Desktop (≥ 1024 px)
- Header bar: `RUNS EXPERIMENT MONITOR` · search · fleet bar (stretches) · cluster sync · `upd hh:mm:ss`.
- Filter strip: 6 status buttons (texture 12 px + count 15 px + label) · project segmented · value select.
- Body: `flex-wrap` row — run table (`flex: 1 1 640px; max-width: 760px`) + main panel (`flex: 999 1 560px`). Below ~1220 px they stack.
- Run table row 27 px: `CMP ☐ (32) | texture 7 | RUN | STATE chip | CLUSTER | STEP x/y | LAST | VALUE | TREND 58×14`. Current run: 2 px inset `--sel` ring.
- Main panel tabs `RUN` / `COMPARE · 03`; run view = title + 4-up signals grid + 4 tiles + chart (300 px, toolbar with metric · range · scale · smooth) + config in auto-fill 280 px columns. Compare = run table with style swatch, min val@step; chart 320 px; config diff as a real `<table>` (column per run, header swatches).

### 7.7 States and edge cases (must exist)
- **Loading**: skeleton ledger (12 rows, texture strip shows a horizontal-line placeholder pattern), header `SYNCING DELLA · PERLMUTTER · NARVAL …`.
- **Empty search/filter**: `0 RESULTS` card, explanation of what was searched, `CLEAR SEARCH + FILTERS` (44 px).
- **Offline / server unreachable**: hatched banner `OFFLINE  snapshot 13:41 · ages are as of then` + `RETRY`; render the last good snapshot from `localStorage` (`runs.snapshot`); all ages computed against the snapshot time.
- **Queued run**: chart empty state, tiles `—`.
- **Cluster lost**: every run on it shows `NO DATA`, signals say `Unknown · narval unreachable since 10:53`, progress bar shows the stipple texture, values labelled `as of 10:53`.

---

## 8. Formatting
- Values: ≥1000 → grouped integer; ≥100 → 1 dp; ≥10 → 2 dp; ≥1 → 3 dp; ≥0.001 → 4 significant; else `1.61e-4`.
- Steps: `48210 → 48.2k`, `131000 → 131k`, `1.2M`; full `48,210` in headers.
- Ages: `2m`, `47m`, `3h12m`, `1d`; never "ago" in the ledger (column says LAST); full sentences in detail (`Last step 2m ago`).
- Units after primary values (`2.727 %`, `12.6 meV/Å`).

---

## 9. Visual system

### 9.1 Tokens
Use `styles/tokens.css` as-is. Every color in CSS must be a `var(--…)`; JS reads computed values only for SVG strokes of compare series (`--series-0..7`).

### 9.2 Textures (state)
| State | Texture | Code chip |
|---|---|---|
| run | solid `--run` | none |
| stale | stripes −45°, 3 px `--stale` / 2 px `--stripe2` | filled `--stale`, text `--staleOn` |
| unk | dots 1.1 px on 4 px grid, `--unk` on `--hollow`, 1 px inset ring | outlined `--unk` |
| fail | cross-hatch ±45° 1.5 px `--fail` on `--hollow`, ring | filled `--fail`, text `--failOn` |
| queue | `--hollow` + 1.5 px dashed outline `--mute` | outlined `--mute` |
| done | `--hollow` + 1.5 px solid inset ring `--frame` | outlined `--mute` |

### 9.3 Sparkline state tails
After the last point: `stale` → 9 px flat dashed tail (`2 1.5`, `--ink`); `unk` → 9 px dotted tail (round caps, `--unk`); `fail` → a 5 px ✕ in `--fail`; `done` → hollow 3 px square; `run` → filled 3 px square. Queued → one dashed placeholder line.

### 9.4 Type
Berkeley Mono 400/700. Sizes used: 8.5, 9, 9.5, 10, 10.5, 11, 11.5, 12, 13, 15–18 (titles), 20 (desktop tiles). Uppercase labels with .06–.1em tracking. `font-variant-numeric: tabular-nums`.

**Licensing**: Berkeley Mono is a commercial font. Serve woff2 files from `runs-ui/fonts/` (gitignored) only on private deployments; `@font-face` lists `local("Berkeley Mono")` first. Fallback stack: `"Berkeley Mono", "JetBrains Mono", ui-monospace, Menlo, monospace`. Do not push the font to a public Space.

---

## 10. Accessibility
- All interactive elements are real `<button>`, `<a>`, `<input>`, `<select>`; visible focus ring 2 px `--sel`.
- Row buttons get an `aria-label` that reads the state in words ("mace-L2-r5.0-c128, stale, no progress 47 minutes, step 74,500 of 200,000").
- Fleet bar has an `aria-label` with counts. Textures are decorative (`aria-hidden`); the code text carries meaning.
- Chart readout is `aria-live="polite"`; chart overlay is focusable with arrow-key stepping.
- Contrast: all text ≥ 4.5:1 on its background in both themes (verify `--mute` on `--rowDim`).
- Respect `prefers-reduced-motion` (there is no animation in v1 anyway).

---

## 11. Demo mode and tests
- `?demo=1` loads `fixtures/demo.json` instead of the API. Generate it with a small script that reproduces the canvas data: 16 runs over 3 projects (sweeps, one stale, one on a lost cluster, two queued, one TIMEOUT, one OOM, two done) with deterministic seeded curves. This is how designers and Codex verify screens without clusters.
- Unit tests (`node --test`): every row of the derivation table, terminal stickiness, stale-requires-fresh-sync, cadence median, formatters, LTTB, nearest-sample lookup, nice ticks (lin + log).
- Manual checklist: iPhone 15 Safari portrait — vertical swipe over chart scrolls without selecting; horizontal drag scrubs; tap/tap-again clears; readout never hidden; dark mode via system setting.

---

## 12. Acceptance criteria
1. `trackio show --frontend ./runs-ui` serves Runs; demo mode matches the canvas screens within normal browser rendering differences.
2. With the agent running on one cluster and two live runs, states update within one poll; killing the agent for 15 min turns that cluster's runs `NO DATA` (not stale, not failed).
3. Pausing a run's logging (sleep) for > 3× cadence with the agent alive shows `STALE` with "job still running".
4. `scancel` a job → `FAILED`/`CANCELLED` cross-hatch with Slurm's word; a wall-time hit → `TIMEOUT`.
5. All six states distinguishable in grayscale (screenshot → desaturate → verify).
6. Overview with 50 runs renders in < 300 ms after data arrives on an iPhone 12-class device; polling pauses when the tab is hidden.
7. No console errors; Lighthouse accessibility ≥ 95 on overview and run detail.

---

## 13. Open questions (Codex: flag, don't block)
- Exact `get_run_summary` / `get_logs` shapes and pagination in the installed Trackio version.
- Whether the Trackio server sits on a workstation (Tailscale) or a private HF Space — affects font serving and `server_url`.
- Per-project override for stale floor (some evals legitimately take 30+ min).
