# Track

## Running tests

Run the smallest check that covers the change, and don't rerun a slow test after every edit.

- `scripts/check` (~3 s): Python and JS unit tests. Run it after each change.
- `scripts/check ui` (~20 s): also runs the live view browser test, `tests/runs_live_browser.py`. Run it **once**, when a change to `runs-ui/` is finished. While still iterating on one detail, check that detail directly: a unit test, or a few lines of Playwright against `?demo=1`.
- `scripts/check all` (~1 min): also runs the local server probes (each starts a throwaway Trackio) and the classic UI browser tests. Run it when changing `agent/`, `client/`, `auth/` or the upload path, or before a commit that touches several areas.
- Only when changing Caddy/auth configuration or the public demo site: `tests/runs_demo_public.py`, `tests/runs_preview_public.py` and `tests/runs_live_staging_probe.py`. These make requests to the live sites.
- Only before relying on a UI change on an iPhone: `RUNS_BROWSER=webkit .venv/bin/python tests/runs_live_browser.py`.
- These are not tests. Run them only when asked to refresh screenshots, because they rewrite images in `docs/`: `tests/runs_research_browser.py`, `tests/runs_style_screenshots.py`, `tests/runs_monitoring_screenshots.py`.

## Adding tests

For a new feature, add one test at the cheapest level that would catch it breaking:

- Logic goes in a unit test: `tests/test_*.py` for Python, or `tests/runs-ui-*.test.mjs` (`node --test`) for UI modules that don't touch the DOM. Live view helpers (`runs-ui/js/live/model.js`) are tested in `tests/runs-ui-live-model.test.mjs`.
- Add a browser assertion only for behaviour that needs a real page, such as layout, interaction or navigation. Add it to the matching section of `tests/runs_live_browser.py`; don't create another browser script.
- Don't add a new `*_probe.py` per feature. If a real Trackio server is needed, extend the closest existing probe.
- Never wait on wall-clock time in a browser test. Advance the page clock with `page.clock.run_for(ms)` instead; the page installs a fake clock on open.
