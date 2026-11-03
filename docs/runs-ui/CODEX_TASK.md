# Codex task — build "Runs" as a custom Trackio frontend

Read `SPEC.md` (behaviour, the source of truth) and use `tokens.css` unchanged. The design canvas ("Runs — experiment monitor", Chart D) shows the target look; if the spec and the canvas disagree, follow the spec and note it in the PR.

## Constraints
- Plain HTML/CSS/ES modules in `runs-ui/`. No framework, no bundler, no chart library. Served by `trackio show --frontend ./runs-ui`.
- Only call Trackio's `POST /api/*` endpoints. Never read SQLite from the browser.
- Every color via a CSS variable. Every state shown with texture + written code (never color alone).
- Keep `js/derive.js` and `js/format.js` pure and unit-tested with `node --test`.
- Berkeley Mono files go in `runs-ui/fonts/` and are gitignored (commercial license).

## Milestones (one PR each; each must run in `?demo=1`)
1. **M0 — API probe.** Start Trackio with a tiny fake project; curl every endpoint in SPEC §2.2; write real shapes as JSDoc in `js/api.js`; add `fixtures/demo.json` generator (SPEC §11). Report any missing endpoint.
2. **M1 — Derivation.** `js/derive.js` + tests for every row in SPEC §5, cadence median, terminal stickiness, offline snapshot ages.
3. **M2 — Overview (phone).** Header, cluster line, fleet bar, search, status grid, project control, ledger rows with textures, chips, sparklines + state tails, grouping, select mode, tab bar, loading/empty/offline states, scroll restore.
4. **M3 — Chart component.** SVG renderer, nice ticks (lin/log), LTTB, readout panel, touch/pen/mouse interaction exactly as SPEC §7.3, keyboard stepping, markers, hatch beyond shortest run.
5. **M4 — Run detail + expanded sheet.** Signals table, tiles, metric tabs, controls, config, routes with `m`, `step`, `x`, `range`, `y`.
6. **M5 — Compare.** Style slots, run list, MIN tag, mixed-project note, config diff ordering, deep links.
7. **M6 — Desktop + dark mode.** Breakpoints, run table, hover/pin, theme follow + override, density setting.
8. **M7 — Agent.** `agent/runs_slurm_agent.py` and `agent/runs_init.py` per SPEC §3–4, with a `--dry-run` that prints the row it would log; README for cron/systemd setup.

## Definition of done
All acceptance criteria in SPEC §12 pass; screenshots of each canvas screen (light + dark, phone + desktop) attached to the final PR; a grayscale screenshot of the overview proving the six states remain distinct.
