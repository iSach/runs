# Codex brief — mobile UX pass

Read `docs/runs-ui/RUNS_UI_AUDIT.md` (items are numbered). This pass fixes issues; it does not add features. Keep the Ledger style (STYLE.md), every existing control, URL params and tests. One commit per group below; update `LEDGER_CONFORMANCE.md` and re-run `tests/runs_style_screenshots.py` at the end.

**Hold until Sacha decides:** #3's verdict chip style (default: text-only outlined chips), #5's cluster line, #14 (phone access to Fleet/Queue/Cost), and the coarse-pointer COMFY default in the compact-row section. Implement everything else.

## Group A — run detail and chart (P1)

1. Reorder the run detail as audit #1. On `(max-width: 1023px)`, JOBS and SYSTEM become collapsible one-line headers (`<details>`, styled as panels).
2. Make the readout a fixed height and always render CLEAR (#2). Superseded values go inline on the series row. Test: tapping the plot must not change `.chart-plot`'s `getBoundingClientRect().top`.
3. X-axis labels positioned like the y-axis (#7).
4. Effective-scale Y control `AUTO·LOG / LOG / LIN` (#8).
5. Pin behaviour: a tap always moves the pin; clear with CLEAR / Escape / a tap outside the chart card (#13). Announce on pin only (#20).
6. Expanded view fills `100dvh`, hides EXPAND, 40px selects (#10). Add `-webkit-user-select:none; -webkit-touch-callout:none` to `.chart-plot`.

## Group B — overview density and names (P1)

7. No chip for `state === 'run'`. At most one secondary chip on phones, priority `CKPT OLD > verdict > @fork`. Hide the GPU column below 600px unless VALUE=GPU. `.run-name { min-width: 15ch }` (#6).
8. Compact header: one row for PROJECT + VALUE + count, the `◐` button 40×40, cluster system strip folded into the cluster line (#5, #12). Target: first ledger row ≤ 230px from the top at 390×844.
9. `.tx-bar` 6px wide (#11). Row `:active` feedback on coarse pointers (#21). Queue LAST shows `~2h35m` (#17).

## Group C — selection and compare (P1)

10. Select mode: the whole row is one `<button aria-pressed>`, picked rows show their slot swatch + `sel` ring, the 5th pick is disabled with the reason in the bar, and body bottom padding covers bar + nav (#4).
11. Units only for the primary metric series (#18). Add a test: a same-project compare shows `MIN`.

## Group D — semantics (P1)

12. Verdicts (`HOT`, `IDLE`, `INPUT`) must not use any `.tx-*` state texture (#3). PROG signal: `progressFresh ? run : schedulerFresh ? stale : unk`. STALE chip on the detail view includes its age (#16).

## Group E — chrome (P2)

13. `aria-current` + 3px ink bar on the active nav item. On ≥1024px the nav sits in the top header band, the ledger is capped at 760px, and an empty detail panel shows "Select a run" (#12, #15).
14. Selects 16px on coarse pointers (#9).

## Done when

- At 390×844: plot top < 844 on run detail; first ledger row ≤ 230px; no run name truncates below 15 characters in the demo; tapping the chart doesn't move it.
- At 1440×900: plot top < 900 on run detail.
- The greyscale overview shows no diagonal stripes outside STALE rows and chips.
- Screenshots regenerated (both themes, 390 + 1440, greyscale), all existing tests pass, `grep` for raw hex outside tokens.css is empty.
- List anything that needs an iPhone check under "Device" in `LEDGER_CONFORMANCE.md`.
