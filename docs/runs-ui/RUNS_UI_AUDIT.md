# Runs UI audit — design, Ledger and spec conformance

Baseline: `iSach/runs` @ `24b9e25` ("Add estimated GPU cost and allocation views"). Read after `docs/runs-ui/LEDGER_CONFORMANCE.md`; nothing below repeats an item that file already fixed.

**How this was checked.** The hosted preview sits behind the auth portal, so I rendered the same build (`runs-ui/` + `fixtures/demo.json`, `?demo=1`) in headless Chromium:

- phone: 390×844 @2x, touch emulation, real touch events (tap, horizontal drag, vertical swipe);
- desktop: 1440×900;
- both themes, plus a full-page `grayscale(1)` pass.

Berkeley Mono wasn't loaded, so the fallback font was used and widths are slightly off. Evidence screenshots are next to this file.

**Labels.**

- **Verified**: seen in a screenshot or measured in the DOM, or the code makes it unambiguous.
- **Code-read**: inferred from source, not exercised.
- **Device**: needs a real iPhone (Safari behaviour, fingers, glare).
- **Decision** means the fix changes the design, so Sacha should choose before Codex starts.

Priorities:

- **P1**: hurts the core phone loop: find a run, read its chart, select a value, compare.
- **P2**: clear defect or friction, with a workaround.
- **P3**: polish.

---

## P1

### 1. Run detail: the chart is below the fold (phone and desktop) · Verified

- **Screen:** Run detail. `runs-ui/js/views/run.js:42–51`.
- **What's wrong:** Measured plot top: **928px** on an 844px phone, **802px** on a 900px desktop. The page order is title → 5 signal rows → jobs → system card (≈380px, mostly "—" in the stale example) → metric tiles → chart. The design put the tiles and chart directly under the state line, because "how is the loss doing?" is the reason for opening a run.
- **Fix:**
  - New order: title + state line → metric tiles → chart card → signals (SCHED/PROG/SYNC/CKPT/STEP) → queue/timeout/checkpoint notices → jobs → system → config.
  - Keep every section. On phones, collapse JOBS and SYSTEM to their one-line header (`SYSTEM · UNKNOWN · no fresh samples ›`) and expand on tap.
  - The `TIMEOUT RISK` and `fail` checkpoint/resume sections stay above the chart, because they are actionable.
- **Decision:** No (restores the design).

### 2. The chart moves under the finger on the first tap · Verified

- **Screen:** Run detail and Compare chart. `js/ui/chart.js:128`, `styles/base.css:45–47`.
- **What's wrong:**
  - With no selection, the readout is 69px tall. After the first tap it becomes 97px: the 40px `CLEAR ×` button appears and the head row grows. The plot slides **28px down** while the finger is on it, so the next drag starts on a different step.
  - The superseded rows (`chart.js:125`) and the `RESUMED @…` line add more height during a drag.
- **Fix:**
  - Give the readout a fixed height: one head row of 40px + one row per series (+1 reserved row when superseded is on).
  - Always render the CLEAR button, disabled or `visibility:hidden` while nothing is selected.
  - Show superseded values inline on the series row (`0.1584 · was 0.1702`) instead of adding rows.
- **Decision:** No.

### 3. State textures are reused for non-state meanings · Verified

- **Screen:** Overview rows, Run detail. `js/ui/system.js:33`, `:72`; `js/views/run.js:36`.
- **What's wrong:**
  - `HOT` uses `tx-stale` (the yellow/black warning tape), `INPUT` uses `tx-queue` (dashed), and `IDLE` uses a diagonal hatch.
  - In greyscale (`01-overview-light-greyscale.png`), `HOT`, `IDLE` and `STALE` all show diagonal stripes, and a running row reads as "stale + queued" at a glance. This breaks STYLE rule 4: one texture means one state.
  - On a stale run, the **PROG** signal uses `tx-unk` (NO DATA dots). We do know progress stopped, so it should read as stale, not unknown.
- **Fix:**
  - System verdicts are not run states, so they get no state texture. Render them as outlined text chips (`.chip-done` style: frame outline, ink text): `HOT`, `IDLE`, `INPUT`.
  - If you want a glyph, use one that isn't a state texture: a small magnitude cell (`.mag` with `--p`) for HOT/IDLE and an arrow `→` for INPUT.
  - PROG: `progressFresh ? 'run' : schedulerFresh ? 'stale' : 'unk'`.
- **Decision:** Small: confirm "verdicts are text-only chips".

### 4. Select mode: tapping a row opens it, and the bar hides the last row · Verified

- **Screen:** Overview in SELECT mode. `js/views/overview.js:44`, `styles/base.css:2`, `:41`.
- **What's wrong:**
  - In select mode each row still contains the `.run-link`, so only the 40×40 checkbox selects. Tapping the name (most of the row) navigates away and the selection flow is lost.
  - The fixed selection bar (44px) sits above the fixed nav (46px), but body padding only reserves 46px. Measured: last row bottom 798px, bar top 754px, so the **last row can't be reached** while selecting.
  - The picked state is only `■/□` glyphs. Picked rows get no slot style (line + marker) or `--sel` ring, so you can't see which compare slot a run will take.
- **Fix:**
  - In select mode, render the row as a single `<button aria-pressed>` covering the whole row (no link).
  - Replace `■/□` with the slot's `seriesSwatch` when picked (empty frame when not), plus the `sel` ring on the row.
  - Add `body.selecting { padding-bottom: calc(90px + env(safe-area-inset-bottom)) }`.
  - At 4 picked, disable the rest with the reason shown in the bar (`4/4 · REMOVE ONE`).
- **Decision:** No.

### 5. Overview: the ledger starts 44% down the phone screen · Verified

- **Screen:** Overview. `js/views/overview.js:46–48`, `styles/base.css:9–26`.
- **What's wrong:** The first row starts at **370px of 844**, so 9 rows are visible before the nav. Above it: title + 3 buttons, cluster line, fleet bar, 3 cluster system lines, 40px search, 50px filter grid, 40px project/value selects, and the "16 RUNS" line. The design showed ~20 rows on first screen.
- **Fix (keeps every control):**
  - **Fold the cluster system lines into the cluster line:** `della 1m ▮▮▮▮ 61%` and so on, one line. The full cluster detail moves to Fleet.
  - **Put PROJECT and VALUE on one 40px row with the result count** (`16 · PROJECT ALL ▾ · VALUE VAL ▾`).
  - **Fix the header to the right size:** make the `◐` button 40×40 (it is currently 21px wide, see #12).
  - **Optional:** make search + filters sticky as one band (≈100px) once the header scrolls away.
  - Target: first row at ≤ 230px.
- **Decision:** Small: confirm cluster-system detail can live in one line + Fleet.

### 6. Names are unreadable on phone · Verified

- **Screen:** Overview rows. `js/views/overview.js:44`, `styles/base.css:27`.
- **What's wrong:** The name column is 141px. Every running row also carries a `RUN` chip (the design had none: normal is grey and needs no code). The GPU column (30px) shows "—" on 12 of 16 rows. Secondary chips stack up. Result: `training-see…`, and the fork row shows only **`tr…`**. The name is the identity, so this blocks navigation by name.
- **Fix:**
  - **No chip for `run`:** the texture bar already says it, and the screen-reader label keeps the code.
  - **Phone:** at most one secondary chip, in priority order: `CKPT OLD` > `HOT/IDLE/INPUT` > `@fork`. Show the rest in the detail view.
  - **GPU column** hidden below 600px unless VALUE = GPU UTIL (then it *is* the value column).
  - **Give `.run-name` `min-width: 15ch`** so values/trend shrink first.
- **Decision:** No (restores the design).

---

## P2

### 7. X-axis labels are mispositioned · Verified

- **Where:** `js/ui/chart.js:110`, `styles/base.css:69`.
- **What's wrong:** The labels come from one text string padded with spaces (`white-space: pre`). The max-step label "40k" lands at ~65% of the plot width, not at the right edge (see `02-run-detail-chart.png`).
- **Fix:** Render min / mid / max labels as absolutely positioned spans at `x(step)/10 %`, the same way the y-axis does, with `translateX(-100%)` on the last one.

### 8. Auto log-scale isn't shown · Verified

- **Where:** `js/ui/chart.js:74`, `js/views/run.js:51`, `views/compare.js:29`.
- **What's wrong:** Loss charts switch to log automatically (ticks 1, 0.5, 0.2, 0.1), but the `LOG Y` toggle shows `□`. Tapping it then switches to *log* explicitly, so nothing seems to happen.
- **Fix:**
  - Make it a 3-state control labelled with the effective scale: `Y: AUTO·LOG` / `Y: LOG` / `Y: LIN`, cycling auto → lin → log.
  - Add a small `LOG` tag to the y-axis when log is active.

### 9. iOS zooms the page when a select is tapped · Code-read + Device

- **Where:** `styles/base.css:3`, `:25`; settings selects in `js/main.js:125`, `:147`.
- **What's wrong:** Project, value, range and y-axis selects inherit 12px. iOS Safari zooms any focused form control under 16px and doesn't zoom back. Search is already 16px.
- **Fix:** `select { font-size: 16px }` on `(pointer: coarse)`, or keep 12px visually by putting a transparent 16px native `<select>` over a styled label.

### 10. Expanded chart doesn't use the screen · Verified

- **Where:** `styles/base.css:91`, `js/main.js:123–125`, `:145–147`.
- **What's wrong:**
  - The plot is a fixed 340px. On 844px, about 300px are left empty below the settings (`run-expanded-tap.png`).
  - The `EXPAND ⤢` button is still shown inside the expanded view.
  - The RANGE / Y AXIS selects render ≈36px tall, below the 40px control size.
- **Fix:**
  - Plot height `calc(100dvh − head − tabs − readout − controls − safe-area)`.
  - Hide `EXPAND` when expanded (CLOSE already exists).
  - Selects at 40px min-height.
  - Landscape needs a device check (below).

### 11. Fail and no-data row bars look the same in greyscale · Verified

- **Where:** `styles/tokens.css:74` (`.tx-bar { width: 4px }`).
- **What's wrong:** At 4px wide, the fail cross-hatch and the unk dots both read as a dotted column (rows 1–2 vs row 4 in the greyscale shot). Chips still separate them, so it isn't critical.
- **Fix:** Make `.tx-bar` 6px on rows (still within the gutter). Optionally draw the fail bar as `--fail` solid + a 1px `--hollow` notch every 4px, so it reads as "solid with breaks" against dots.

### 12. Small or unmarked controls · Verified

- **Where:** `js/views/overview.js:46`, `styles/base.css:5`, `:39–40`; `index.html:12`.
- **What's wrong:**
  - The `◐` theme button is **21×40**, below even WCAG 2.5.8's 24px minimum.
  - The bottom nav has no current-page indicator (no `aria-current`, no style).
- **Fix:**
  - Give header buttons `min-width: 40px`.
  - Set `aria-current="page"` on the active nav link and style it with the same 3px `--ink` bottom/top bar the tabs use.

### 13. The tap that clears a selection is invisible · Code-read

- **Where:** `js/ui/chart.js:143`.
- **What's wrong:** A tap within 3% of the pinned step *clears* it, so trying to nudge the crosshair by a few steps can clear it instead. The design also asked for "tap outside to dismiss", which isn't implemented.
- **Fix:**
  - A tap always moves the pin.
  - Clear with CLEAR ×, Escape, or a tap outside the chart card.
  - On the expanded sheet, swipe-down / CLOSE.

### 14. Phone can't reach Fleet / Queue / Cost · Verified · Decision

- **Where:** `index.html:12`, `styles/base.css:148`, `:154`.
- **What's wrong:** These links are `desktop-only`, so M9–M12 views don't exist on the phone, apart from what's folded into rows and run detail.
- **Fix options:**
  - **(a)** A third phone nav item `MORE` → a sheet with FLEET / QUEUE / COST.
  - **(b)** Keep them desktop-only on purpose and say so in SPEC.
  - I'd pick (a): queue position and "why is my job pending" are exactly the phone questions.

### 15. Desktop layout issues · Verified

- **Where:** `styles/base.css:104–117`, `:35`.
- **What's wrong:**
  - **No run open:** the ledger stretches to 1440px, so the chips sit ~1000px from their names.
  - **Nav position:** the nav is static at the *bottom* of the page, so with many runs it scrolls off.
  - **Chart position:** the chart is below the fold (#1).
  - **What works:** with a run open, the split view is good, and hovering the chart shows the readout and crosshair as designed.
- **Fix:**
  - Cap the ledger at 760px always. When no run is open, show the first NEEDS-A-LOOK run, or an empty hatched detail panel saying "Select a run".
  - Move the nav into the top header band on ≥1024px.
  - Put chips right after the name: drop `flex: 1` from `.run-title` on desktop.

---

## P3

16. **STALE chip without age on the detail view.** The design used `STALE 47m`. The overview has the age in LAST, but the detail chip doesn't. Fix: add the age to the code (`derive.js:41`) or in `run.js:42`.
17. **Queue LAST cell wraps** to `est / +2h35m` in a 26px row (`overview.js:43`). Fix: show `~2h35m` (the QUEUE chip already says it's an estimate).
18. **Compare: units and MIN.** `main.js:~61` attaches each project's `primary_unit` (%, meV/Å, K) to *every* series, including `val/loss`. Mixed-project loss compares therefore suppress MIN and look like a unit mismatch. Fix: units only for the primary metric. *Code-read*: check a same-project compare still shows MIN.
19. **Compare: overlapping markers.** When curves overlap (seed-09/10/13 in the demo), the diamond hides the circle at the crosshair. The readout covers it, so no change is needed now. A later "Δ vs slot 0" mode would help, but that's new design (Decision).
20. **Readout chatter.** `aria-live="polite"` on the readout announces every drag move to VoiceOver. Fix: announce only on pin (pointerup / keyboard), not on drag.
21. **No tap feedback** on ledger rows: there is no `:active` style. Fix: `.ledger-row:active { background: var(--group) }` on coarse pointers.

---

## The compact-row vs touch-target conflict

The conformance file left this open. My view:

- **The standard is met.** 26px full-width rows (386×25 measured) pass **WCAG 2.2 SC 2.5.8 (AA, 24×24 minimum)**. The 44pt figure is Apple's HIG recommendation (and WCAG 2.5.5 AAA), not a hard floor.
- **The real risk is stacked neighbours.** A finger lands between two 26px rows, or a scroll is read as a tap.
- **A mis-tap costs little.** The only row action is "open", back-swipe returns, and scroll position is restored (`main.js` saves `runs.overviewScroll`).
- **Recommendation: keep 26px compact on phones**, under these conditions:
  1. Each row is **one target**, with nothing tappable inside it (true today outside select mode; keep it that way).
  2. Add `:active` feedback (#21), so a wrong tap is visible before navigation.
  3. Rows don't fire on `touchend` after movement > 10px (native link behaviour already does this; verify on device).
  4. Select mode stays at 40px with the whole row as the target (#4).
  5. COMFY (34px) stays one tap away. Optionally default to COMFY on `(pointer: coarse)` the first time the app opens; that is a **Decision**.
- **Test on device:** 20 deliberate taps on rows 5–15 while scrolling, one-handed, thumb only. If more than 1 in 20 opens the wrong run, make COMFY the coarse-pointer default.

---

## What worked (verified)

- Horizontal drag selects steps (20k → 32k in the test), and a vertical swipe on the chart scrolls the page (`touch-action: pan-y` + 6px intent threshold).
- The readout is above the plot and never under the finger.
- The selected step uses `.chip-sel`, crosshair `--sel` 2px, markers per slot.
- The four compare slots are distinct in both themes by dash and marker. Tol light and Night dark both read well.
- The state model (scheduler / progress / sync separate) is represented, and "NO DATA" never escalates to failure.
- Scroll position is restored when going back to the overview.

## Needs a real iPhone

- Pointer events with `touch-action: pan-y` on iOS Safari: does a slightly diagonal drag get cancelled (`pointercancel`) and lose the pin?
- Long-press on the chart: iOS text selection / callout. Probably needs `-webkit-user-select: none; -webkit-touch-callout: none` on `.chart-plot`.
- Select-zoom (#9), and that the page returns to scale.
- Expanded chart in landscape, with safe-areas and the home indicator.
- Row mis-tap rate (test above).
- Readability of 8.5px chips in sunlight with Berkeley Mono loaded.
- Home-screen PWA mode: bottom nav vs home indicator.
