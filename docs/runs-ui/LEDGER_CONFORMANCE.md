# Ledger conformance audit

Audit baseline: commit `a94560c` (the file and line references below refer to that pre-fix revision). Rules are from `docs/ledger-style/STYLE.md`. The live preview serves the workspace, so frontend changes are visible there as files change.

| Rules | Baseline file:line | Violation and correction |
| --- | --- | --- |
| 1 | `runs-ui/styles/base.css:20`, `:27` | Filter and ledger labels used 8px; raised to 8.5px and added tracked, muted label styling. |
| 1 | `runs-ui/styles/base.css:21`, `:69` | Filter counts and metric values exceeded the 10–12px data scale; changed them to 12px. |
| 1 | `runs-ui/styles/base.css:23`, `:25`, `:28`, `:74` | Several control, group and configuration labels lacked the specified muted/tracked treatment; applied it. |
| 2 | `runs-ui/styles/base.css:3` | Native input, select and button radii were not explicitly square; set radius to zero. |
| 2 | `runs-ui/styles/base.css:19`, `:67`, `:72`, `:90` | Component-specific inset shadows were used for selection and a run chip; replaced them with outlines or borders. The Ledger kit's own zero-blur inset rings for textures and chips remain, as they are its specified flat outlines. |
| 3 | `runs-ui/styles/base.css:29`, `:93` | Desktop compact ledger rows inherited 26px instead of 27px; added a desktop height while preserving the existing comfy setting. |
| 3 | `runs-ui/styles/base.css:70`, `:96` | Panel spacing used 10–12px rather than the 8px Ledger gap; aligned the component margins and desktop gap. |
| 4 | `runs-ui/js/views/overview.js:26`, `runs-ui/styles/base.css:33` | Ellipsis applied to the run name and its state code together, so long names could hide the code; the name now truncates independently of the chip. |
| 4 | `runs-ui/js/views/overview.js:17` | Lost cluster freshness appeared as text alone; added the unknown texture and `NO DATA` code. |
| 4 | `runs-ui/styles/tokens.css:91` | Queued and done chips shared an indistinct outline instead of Ledger's dashed queue and solid done treatments; adopted the Ledger chip classes. |
| 7 | `runs-ui/js/views/run.js:18` | The scheduler signal reused the overall run texture, so a stale-progress run could make a healthy `RUNNING` scheduler appear stale; derive the scheduler texture from scheduler state independently. |
| 9 | `runs-ui/styles/base.css:83-87`, `runs-ui/js/views/compare.js:23`, `:26` | CSS comparison swatches duplicated line styles and rendered slots 1 and 3 with the same generic dash. Swatches now reuse the existing SVG series dash and marker definitions. |
| 10 | `runs-ui/styles/base.css:41`, `:53` | The readout used a divider border rather than a frame and chart gridlines used `--rule`, not dotted `--rule2`; corrected both. |
| 10 | `runs-ui/js/ui/chart.js:116` | `MIN` was plain text, not the Ledger inverted chip; adopted `.chip-inv`. The selected step now uses `.chip-sel`. |
| 11 | `runs-ui/styles/base.css:5`, `:24`, `:35`, `:43` | Several buttons, selects and selection controls were below 40px; enlarged controls, including 40px selection-mode rows, and use 44px for the primary selection actions. |
| 11 / SPEC §7.1 | `runs-ui/styles/base.css:29`, `runs-ui/js/views/overview.js:26` | The 26px compact ledger's row links cannot simultaneously have non-overlapping 44px targets without changing the explicitly requested 26px row design. Compact rows are retained; selection-mode controls are 40px. This conflict remains for ordinary compact-row navigation. |
| 11 / accessibility | `runs-ui/styles/base.css:16` | The search input suppressed its focus outline; restored the tokenized focus indicator. |

Rules 5, 6 and 8 had no separate violation in the audited frontend: normal status is grey, only scheduler state produces failure, and no system magnitude scale exists yet. The four-series selection cap and full-resolution touch chart were already present. Rule 12: no raw hex was found outside `runs-ui/styles/tokens.css`. All token *values* remain unchanged; that file contains the small Ledger component classes as well as variables, and `ledger.css` is not imported.

The licensed font files are absent from tracked files. Root `.gitignore` now ignores `fonts/`; `runs-ui/fonts/.gitignore` was already present. A repeatable synthetic capture script is `tests/runs_style_screenshots.py`; it produces the overview, run and comparison at 390px and 1440px in light and dark themes, plus a greyscale overview under `docs/runs-ui/conformance/`. Real iOS Safari and the original Claude canvas remain separate visual checks.

## UX pass

The follow-up audit and implementation brief are `RUNS_UI_AUDIT.md` and `CODEX_BRIEF_ux_pass.md`. The chart now precedes signals and the collapsible phone jobs/system panels; its readout keeps the plot stationary while selecting. Overview controls are condensed, row names have more room, select mode uses one target per row, and phone navigation includes MORE. HOT, IDLE and INPUT are outlined text chips; they do not reuse scheduler-state textures. The compact phone default remains 26px; COMFY remains available, and selection rows are 40px.

With the synthetic fixture, Chromium touch emulation and the fallback font, `tests/runs_ux_browser.py` measured:

| Viewport | First row top | Shortest visible name | Run plot top | Plot top after tap |
| --- | ---: | ---: | ---: | ---: |
| 390 × 844 | 225.69 px | 16 characters | 477.03 px | 477.03 px |
| 1440 × 900 | 348.69 px | 16 characters | 459.56 px | 459.56 px |

The greyscale phone overview uses diagonal state stripes for STALE, with non-state system verdicts untextured. The fleet summary retains the STALE stripe in its aggregate bar. The 12 theme/size screenshots and greyscale overview were regenerated. No raw hex values occur outside `runs-ui/styles/tokens.css`.

## Chart-first and desktop focus, 2026-11-06

The repeated run metric tiles and chart tabs are now one selector with latest/best summaries. Legacy metric URL aliases remain supported, and logged custom scalars can be selected by name. Best direction is explicit for configured primary metrics; loss uses a minimum, while arbitrary metrics have no guessed direction. Full-history summaries are distinguished from sampled/cached summaries. Chart Options retains scale, range, smoothing, superseded values, lineage, expansion, and series visibility. Previous/next sample buttons supplement touch selection. System, jobs, config and chart-option disclosure states persist through rerenders.

The desktop ledger is 400px wide with independent scrolling, a visible current-run outline and preserved scroll position during metric changes and refreshes. The plot measures 956px wide at the tested 1440px viewport. Phone rows remain 26px by default and comparison selection remains a single 40px row target. Tokens and state textures are unchanged. Refreshes defer chart replacement until a pointer gesture finishes, loading notices sit below the plot, and keyboard/control focus is restored during rerenders.

| Viewport | First row top | Shortest visible name | Run plot top | Plot movement on tap | Sidebar width |
| --- | ---: | ---: | ---: | ---: | ---: |
| 390 × 844 | 225.69 px | 16 characters | 328.78 px | 0 px | — |
| 1440 × 900 | 313 px | 16 characters | 390.78 px | 0 px | 400 px |

The phone measurement includes the demo's timeout warning. Both themes and all three requested screens were regenerated at 390px and 1440px, plus a greyscale overview. The automated tests cover sample stepping, preserved sidebar position, active-row semantics, four-run selection, lineage and expanded chart interaction, and API routing. These remain headless Chromium/fallback-font checks. No raw hex was found outside the token file, and licensed font files remain untracked.

## Research workflow, 2026-11-06

Project defaults and up to four pinned metrics are managed in VIEWS & METRICS
(MORE on phone). Recorded run units/goals take precedence. Saved views preserve
existing URL controls and baseline identity; storage is local to each browser,
with explicit copy links. The default compact rows, series slots/dashes/markers,
single tokens file and existing component classes remain in place. New controls
use 40px targets and save actions 44px; checkbox labels have a 40px target.
Checkboxes are square, use selection tokens and a written checkmark; text
inputs use 16px on coarse pointers to avoid triggering phone focus zoom.

Scientific previews are collapsed below the chart. They load only on opening,
with step/field selection, labelled reference/prediction/signed error, explicit
scales and units, and a larger image dialog. Images remain behind authentication;
external URLs, traversal paths, SVG and HTML are refused. The baseline ledger
compares raw values at one exact observed step, keeps smoothing independent,
and shows missing data, unit differences and unverified evaluation context in
text. Its table scrolls within its panel on phones, without page overflow.
Full-history indices are cached so a drag does not rebuild them for each sample.
The compare list labels its overview-derived best values as sampled.

Latest Chromium measurements with the fallback font:

| Viewport | First row top | Shortest visible name | Run plot top | Plot movement on tap | Plot width | Sidebar width |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 390 × 844 | 225.69 px | 16 characters | 306.78 px | 0 px | 314 px | — |
| 1440 × 900 | 313 px | 16 characters | 368.78 px | 0 px | 956 px | 400 px |

The plot is higher because the default now follows the project's recorded
primary metric. Overview, run detail and comparison were captured at 390/1440
in light/dark themes, plus greyscale overview. Four additional captures show
the settings dialog and expanded previews on phone/light and desktop/dark.
All remain in `docs/runs-ui/conformance/`. Raw hex search outside tokens and
the tracked licensed-font check returned no matches; `fonts/` is gitignored.

Validation: 39 JavaScript tests, 19 Python tests, browser UX/monitoring/research
flows, actual Trackio offline/scalar/media replay, and authenticated live
staging read/preview checks. Public anonymous and incorrect-credential checks
still deny access, and browser writes remain blocked. The UI displayed Alan
validation job 39194 as DONE at step 45 and loaded all three protected images.
NeuralMPM separately passed 132 CPU tests and syntax checks for 76 shell scripts.
See [RESEARCH_WORKFLOW.md](RESEARCH_WORKFLOW.md) for the integration and remaining
GPU/data preflight; these checks do not establish real-iPhone behavior.

## Named media, 2026-11-08

 the existing preview panel now reads both
`_runs_preview` and `_runs_media`, plus native Trackio image/video records.
Images and GIFs use the existing enlargement control; MP4/WebM use native
inline playback controls, with protected original-file downloads. No scientific
scale is invented for generic media. The cache refreshes with the run instead
of retaining the first fetched frames indefinitely. Rusty run discovery and
its actual EMA rollout images were verified through the authenticated live
preview; the disposable receiver run covers PNG/GIF/MP4. Rusty scheduler
monitoring remains separate, so its rows can legitimately show NO DATA while
the metric charts and media are available. RUN filters exclude those rows.

## Device

- Verify Safari's diagonal chart drags and pointer cancellation, long press, and page scroll versus horizontal selection.
- Verify selects do not trigger zoom, and expanded charts use safe areas in portrait and landscape.
- Perform the audit's 20 one-handed row taps while scrolling; if more than one opens the wrong run, reconsider the compact default with the owner.
- Check the bottom navigation and MORE sheet against the home indicator in browser and home-screen modes.
- Check small-label readability outdoors with the licensed Berkeley Mono installed. The recorded measurements use the fallback font and do not establish real-device results.
- Try the new metric picker, sample-step buttons and Chart Options with one thumb; check that selection remains visible while opening and closing options.
- Verify VIEWS & METRICS keyboard/scroll behavior, device-storage persistence,
  native copy permission, and restoring a copied view on another device.
- Check enlarged preview scrolling, pinch zoom and close/focus restoration in
  Safari, including portrait/landscape safe areas and a large real rollout PNG.
- Swipe the baseline table horizontally while the page still scrolls vertically;
  verify pinned chart values remain visible and the delta assessment is readable.
