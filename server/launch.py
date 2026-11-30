#!/usr/bin/env python3
"""Run Trackio with the Runs interface without logging its write-token URL.

It listens on TRACKIO_HOST (default 127.0.0.1). Never expose it directly:
Trackio lets anyone read every project. deploy/Caddyfile puts sign-in in front.
"""
import os
import stat
from pathlib import Path


def main():
    path = Path(os.environ['TRACKIO_TOKEN_FILE'])
    if stat.S_IMODE(path.stat().st_mode) & 0o077:
        raise RuntimeError('Trackio token file must not be accessible by group or other users')
    token = path.read_text().strip()
    if not token:
        raise RuntimeError('Trackio token file is empty')
    os.environ['TRACKIO_WRITE_TOKEN'] = token
    os.environ.pop('TRACKIO_SPACE_ID', None)
    os.environ.pop('TRACKIO_SERVER_URL', None)
    from trackio.server import build_starlette_app_only
    from trackio.frontend_server import FrontendMiddleware
    from starlette.staticfiles import StaticFiles
    import uvicorn
    from runs_ingest import routes as ingest_routes
    from runs_read import routes
    app, _ = build_starlette_app_only(mcp_server=False)
    app.router.routes[:0] = [*routes, *ingest_routes]
    frontend = Path(os.environ.get('TRACKIO_FRONTEND_DIR', ''))
    if os.environ.get('TRACKIO_FRONTEND_DIR') and (frontend / 'index.html').is_file():
        # Trackio's development frontend injects a one-second reload poll that
        # walks the entire static tree. Use ordinary conditional file serving.
        app.user_middleware[:] = [item for item in app.user_middleware if item.cls is not FrontendMiddleware]
        app.mount('/', StaticFiles(directory=frontend, html=True))
    uvicorn.run(app, host=os.environ.get('TRACKIO_HOST', '127.0.0.1'), port=int(os.environ.get('TRACKIO_PORT', '17860')), access_log=False, log_level='warning')


if __name__ == '__main__':
    main()
