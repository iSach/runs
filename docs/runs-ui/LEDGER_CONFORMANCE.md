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
