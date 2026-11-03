# Runs — spec addendum: full job monitoring

Extends `SPEC.md`. Adds: system usage, checkpoints, re-logging semantics, forks, queue timeline, cost.
Design reference: canvas boards "System usage · fleet, row, run" and "Checkpoints · re-logging · forks · queue · cost".
Rules from SPEC.md still apply: every color is a token, every state has a texture + word, only Slurm can say a job ended.

---

## A. Concept: a run is a lineage of jobs

- **Run** = `(project, run_name)`, what the user cares about.
- **Attempt** = one Slurm job that wrote to the run (`_slurm.job_id`). Timeouts, preemption, requeues and manual resumes create new attempts on the same run.
- **Fork** = a different run whose config declares a parent run and step. A fork has its own attempts.

---

## B. Data contract additions

### B.1 Training-side logging (`agent/runs_init.py` helpers)

| What | How | Notes |
|---|---|---|
| Attempt boundary | at start: `trackio.log({"_event/attempt": 1, "_attempt/job_id": int(job_id), "_attempt/resume_step": resume_step}, step=resume_step)` | `resume_step` = checkpoint step resumed from (0 for a fresh start) |
| Checkpoint saved | `trackio.log({"_event/ckpt": 1, "_ckpt/bytes": n}, step=step)` | path goes in `_runs.ckpt_dir` config (string); one event per save |
| Fork parent | config `_runs.parent = {"project": p, "run": r, "step": s}` | set by `runs_fork(parent_project, parent_run, step, name, …)` helper |
| Data-loader wait (optional) | `trackio.log({"sys/data_wait_frac": x})` every N steps | fraction of step time blocked on the loader; makes INPUT verdict exact |
| GPU / CPU | `trackio.init(..., auto_log_gpu=True)` with `trackio[gpu]` | gives `gpu/{i}/utilization`, `gpu/{i}/allocated_memory`, `gpu/{i}/total_memory`, `gpu/{i}/temp`, `gpu/{i}/power`, `gpu/{i}/power_limit`, `gpu/{i}/throttle_*`, aggregates `gpu/mean_utilization`, `gpu/total_power` (verify names in M0) |

Underscore-prefixed keys are system keys: hide them from metric tabs and config tables.

### B.2 Scheduler agent additions (`_runs_sched/<cluster>`)

Per job, in addition to SPEC §4:

```
job/<id>/est_start_s   int   seconds from now (PENDING), from `squeue --start` / %S
job/<id>/queue_pos     int   position among the user's partition's pending jobs (best effort)
job/<id>/req_gpus      int
job/<id>/req_time_s    int   requested time limit
job/<id>/start_ts      int   unix seconds
job/<id>/array_parent  int   0 if none
job/<id>/requeue_of    int   previous job id when requeued (0 if none)
```

Per cluster, once per tick:

```
cluster/fairshare       float  from sshare (LevelFS or FairShare, normalised so 1.0 = full priority)
cluster/alloc_used_h    float  GPU-hours used this allocation period
cluster/alloc_total_h   float  allocation size (from runs.config.json if the site has no CLI)
cluster/alloc_reset_ts  int
```

Allocation sources differ per site; make them pluggable (`sshare`, a site command, or static config). Missing values = not shown, never zero.

### B.3 `runs.config.json` additions

```json
{
  "cost": { "kwhPerGpuHourFallback": 0.31, "currency": null, "ratePerGpuHour": {} },
  "system": { "idleUtilPct": 10, "idleMinutes": 10, "inputUtilPct": 60, "inputCpuPct": 85, "throttleMinutes": 10 },
  "clusters": { "della": { "allocation": { "gpuHours": 50000, "resets": "2027-01-01" } } }
}
```

---

## C. Re-logging: newest write wins

Trackio can store several rows for the same `(run, step)` (resume from an earlier checkpoint re-logs steps).

**Rule:** for every `(run, metric, step)`, the value shown is the one with the **latest timestamp**. Earlier values are **superseded**, never deleted.

Implementation (pure function in `js/derive.js`, unit-tested):
1. Sort raw rows by `timestamp` ascending.
2. Split into attempts: a new attempt starts at each `_event/attempt` row, or, as a fallback, whenever `step` decreases versus the previous row.
3. `current[metric][step] = value from the latest attempt that logged it`.
4. `superseded[metric]` = the earlier values that were overwritten, tagged with their attempt index.

UI:
- Charts draw `current` only. In run detail and the expanded chart, a `SHOW SUPERSEDED` toggle (default off on phone, on in desktop run detail) draws earlier attempts as a 1.2 px dashed `--mute` ghost, plus a hatched band over the re-logged step range labelled `RESUMED @30k`.
- Readout: if the selected step has superseded values, add a dim row `attempt 1 · superseded  0.02687`.
- Run detail gets a `JOBS` row in the signals table: one line per attempt with texture, job id, Slurm code, step range and wall time.
- Never mix attempts in sparklines or "last value"; always use `current`.

---

## D. Checkpoints

- Run detail `CKPT` row: `last @45k · 9m ago · 9 saved · every 5k` (cadence = median step gap between `_event/ckpt`).
- Chart x-axis: a 6 px ▼ tick at each checkpoint step; the checkpoint an attempt resumed from is drawn in `--sel`.
- Runs that ended FAILED/OOM/TIMEOUT/PREEMPTED: note `Last checkpoint at step 85,000 (3k steps lost)` and a `COPY RESUME CMD` button that copies a templated command from `_runs.resume_cmd` (config string with `{ckpt}` and `{step}` placeholders). If no checkpoint exists, say so plainly.
- Ledger: no extra column; a checkpoint older than 3 × its cadence on a RUN job adds a small `CKPT OLD` chip (outlined, `--mute`).

---

## E. Forks

- Ledger: forked runs sit directly under their parent (tree order within the group) with `├─` / `│ └─` connectors in `--mute` and an outlined `@40k` chip. STEP shows steps since the fork (`+8.1k`). Parents and children keep their own state textures.
- Search matches any node; matching children pull their ancestors in (dimmed) so the tree stays readable.
- Run detail: `LINEAGE` row (parent link, children count). Chart has a `LINEAGE` toggle: parent curve up to the fork, children branching from the fork step, each in its compare style slot (dash + marker), dashed vertical line `FORK @40k`.
- Compare opened from a forked run defaults to the lineage (parent + children, max 4) with x aligned on absolute step.
- Config diff for forks compares to the parent first.

---

## F. System usage

Utilization is encoded by **lightness** (`color-mix(in srgb, var(--ink) p%, var(--panel2))`, p = 12 + 0.88 × util), never hue.
Special cells: idle (< `idleUtilPct`) = thin 45° hatch in `--mute`; no samples = no-data stipple; throttled = 2 px top tick in `--stale`.

Three zoom levels:
1. **Overview cluster strip** (under the fleet bar): per cluster `name | one 6×12 cell per held GPU (current util) | mean util | mem % | power kW`. Lost cluster: name in `--unk` with `?`, cells stippled, values `—`.
2. **Ledger GPU column** (30 px, phone and desktop): one 5×14 bar per GPU of the job, filled bottom-up to current util; optional `UTIL 1H` strip (twelve 5-minute cells) replacing TREND when the user switches VALUE to `gpu util`. Derived flag chips next to the name: `IDLE` (hatched), `INPUT` (outlined), `HOT` (`--stale` fill).
3. **Run detail SYS card**: header `4× A100 80GB · node · 10 s ago`; verdict line; per-GPU rows `GPUi | util % + 12-cell 60-min strip | mem used/total + bar | °C | W/limit`; host tiles `CPU · RAM · DATA WAIT · NET IN`; totals `GPU·H SO FAR · ENERGY kWh · STEPS / GPU·H`.

Desktop **fleet panel** (new tab `FLEET` next to RUN / COMPARE): KPI row `GPUS HELD · MEAN UTIL · IDLE GPUS · POWER NOW · GPU·H 7D (useful %)`, then one row per active run with a 72-cell 6-hour heat strip, mean util, GPU·h, kWh, verdict chip. Sorted: needs-a-look first, then GPU·h.

Verdicts (pure, in `derive.js`, first match wins):

| Code | Condition |
|---|---|
| `IDLE` | all GPUs < `idleUtilPct` for ≥ `idleMinutes` while memory is still allocated → "likely hung" (pairs with STALE) |
| `INPUT` | mean GPU util < `inputUtilPct` and (CPU > `inputCpuPct` or `sys/data_wait_frac` > 0.3) for ≥ 15 min |
| `HOT` | any `throttle_*` flag set in the last `throttleMinutes` |
| `OK` | otherwise |

System samples arrive every 10 s: downsample on read to 5-minute means for strips; keep raw for the SYS card. Never let system metrics change the run state; they only add verdict chips and explanations.

---

## G. Queue

- Overview: queued rows show `QUEUE` + `est +2h36` instead of LAST, and the reason (`Priority`, `Resources`) in run detail with queue position and fair-share.
- Desktop **QUEUE** tab: Gantt over `−6h … +24h` with a `--sel` now-line. Bar segments per job: ran (solid `--run`), projected to finish (light fill with `--run` outline, from steps/s and remaining steps), beyond time limit (fail cross-hatch, labelled `TIMEOUT RISK · needs 31.6h of 24h`), waiting (thin vertical rules), estimated run after start (dashed outline). A 2 px `--ink` tick marks the time limit. Requeue chains show `requeue chain 2/5`.
- KPI row: `RUNNING jobs·GPUs`, `QUEUED jobs·GPUs · next start`, `AT RISK`, `FAIR-SHARE per cluster`.
- **Time-limit warning** (also on phone): if `elapsed + remaining_steps / steps_per_s > limit` with > 15 min margin, run detail shows a `TIMEOUT RISK` note with the shortfall. It's a warning only; the state stays RUN until Slurm says otherwise.

---

## H. Cost

- Per run: GPU·h (sum over attempts of elapsed × GPUs), energy kWh (`gpu/total_power` integrated; fallback `kwhPerGpuHourFallback × GPU·h`), optional currency if `ratePerGpuHour` is set.
- **Wasted GPU·h** = GPU·h of failed/OOM/TIMEOUT attempts after their last checkpoint + GPU·h spent with verdict IDLE. Shown per project and per run.
- Desktop `COST` panel: allocation burn bars per cluster (used solid, projected-to-reset hatched; projected > 100 % uses the stale stripes with `OVER BUDGET ≈ Dec 9`), today marker in `--sel`; table by project `GPU·H · kWh · WASTED (h · %)` for 7 days, toggle 30 days.
- Run detail totals tile row (SYS card) shows the run's GPU·h, kWh, steps / GPU·h. Compare adds a `COST TO MIN` column: GPU·h until the run reached its lowest val/loss.

---

## I. New milestones (after M7)

- **M8 — Re-logging + attempts.** derive.js attempt splitting and newest-wins with tests (resume, requeue, step decrease without event); JOBS row; superseded ghost + band.
- **M9 — Checkpoints + forks.** ckpt ticks, CKPT row, resume command copy; fork helper, tree ledger, lineage chart and compare default.
- **M10 — System.** downsampling, verdicts with tests, cluster strip, GPU column, SYS card, desktop FLEET tab.
- **M11 — Queue.** agent fields, Gantt, time-limit projection warning, queued-row ETA.
- **M12 — Cost.** GPU·h / kWh / wasted, allocation burn, COST panel, compare COST TO MIN.

Acceptance additions:
1. Resume a run from an earlier checkpoint: charts show one continuous curve, the old segment appears only as a ghost, `JOBS` lists both attempts.
2. Kill the data loader's workers (set to 0) on a test job: within 20 min the run shows `INPUT`.
3. A job whose projected end exceeds its limit shows `TIMEOUT RISK` before it times out.
4. Fork a run at step N: the child appears under its parent, and the lineage chart branches at N.
5. All new encodings remain distinguishable in a grayscale screenshot.
