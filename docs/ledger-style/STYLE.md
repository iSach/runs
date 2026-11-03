# Ledger style

Dense, calm monitoring. Texture before color. The visual system from **Runs**, for any tool, dashboard, page or figure.

Files in this kit:

| File | Use |
|---|---|
| `ledger.css` | Tokens (light = Tol high-contrast, dark = Night ledger) + component classes. Link it and use `var(--…)` only. |
| `snippets.html` | Copy-paste HTML for every component. Open it in a browser; toggle light/dark top-right. |
| `ledger.mplstyle` | Matplotlib figures in the same style: `plt.style.use("ledger.mplstyle")`. |
| `STYLE.md` | This file. Point Codex/Claude at it: "Follow docs/ledger-style/STYLE.md". |

Fonts: `ledger.css` loads Berkeley Mono from `local()` first, then `fonts/BerkeleyMono-*.woff2`. **The font is licensed; keep font files out of public repos.** Without it, the fallback stack (JetBrains Mono, ui-monospace) takes over.

## Rules (for humans and agents)

1. **One family, monospace, tabular figures.** Labels 8.5–9px uppercase tracked `--mute`; data 10–12px; titles 15–20px bold. Bold for values and titles only.
2. **Square and flat.** Radius 0, no shadows, 1px lines: `--frame` around things, `--rule` between them, `--rule2` inside.
3. **Dense.** Rows 26px (phone) / 27px (desktop). Panels packed with 8px gaps. Prefer a ledger of rows to a grid of cards.
4. **Never color alone.** Each state = texture class + written code + hue.
5. **Normal is grey.** Hue only for what needs a look (`stale`, `unk`, `fail`) and for the user's selection (`sel`).
6. **Silence ≠ failure.** Unknown → `NO DATA` (dots). Only the authority (scheduler, CI, API) may set `FAILED`.
7. **Separate axes.** Show authority state, progress and data freshness as three fields, never merged.
8. **Magnitude by lightness**: `.mag` with `--p: 0–100`. Unknown magnitude → `.tx-unk`, never pale.
9. **Compare ≤ 4 series**, each with hue + dash + marker (`.s0`–`.s3`). More → small multiples.
10. **Charts:** readout band above the plot (not under the finger), `--sel` 2px crosshair, hatched region past the last data point, dotted `--rule2` grid, `MIN` tag in `.chip-inv`.
11. **Touch:** controls 40px, primary actions 44px on phones.
12. **Every color through a token.** No raw hex in components. Check in greyscale and in both themes.

## State vocabulary

| State | Texture class | Chip | Meaning |
|---|---|---|---|
| Running / OK | `.tx-run` | — | authority says active, data fresh |
| Stale | `.tx-stale` | `.chip-stale` `STALE 47m` | active, but no progress past threshold |
| No data | `.tx-unk` | `.chip-unk` `NO DATA` | we can't see it right now |
| Ended | `.tx-fail` | `.chip-fail` `FAILED` `OOM` `TIMEOUT` | authority says it ended badly |
| Queued | `.tx-queue` | `.chip-queue` `PD 2h` | waiting |
| Done | `.tx-done` | `.chip-done` `DONE` | finished normally |

Use `.tx` (12px square) in legends, `.tx-bar` (4px strip) at row starts.

## Components (see snippets.html)

`StateTexture` · `CodeChip` · `LedgerRow` (`.ledger`, `.lgroup`, `.lrow.run|abn|dim|cur`) · `Panel` (`.panel`, `.panel-h`) · `SegmentedControl` (`.seg`, `aria-pressed`) · `FleetBar` (`.mag`) · `SeriesStyles` (`.s0–.s3`) · `ChartReadout`.

## Tokens

Surfaces `--ground --panel --panel2 --group` · rows `--rowRun --rowAbn --rowDim` · lines `--frame --rule --rule2` · text `--ink --mute` · inverted `--inv --invOn` · states `--run --stale --stripe2 --unk --fail` (+ `*On`) · selection `--sel --selOn` · data `--val --train --trainRaw --spark --series-0..3` · font `--font` / `--font-mono`.

Theme follows the OS; force with `<html data-theme="light|dark">`.

## Voice

Uppercase codes with the number that matters (`STALE 47m`, `PD 2h`). Sentences state what is known and what isn't: "Job still RUNNING, no new step for 47m."

## Also

- Design system (visual reference): the **Ledger** design system artifact on claude.ai.
- Claude skill: `ledger-monitor-style`. Say "use my Ledger style" in any chat.
