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
    import uvicorn
    app, _ = build_starlette_app_only(mcp_server=False)
    uvicorn.run(app, host=os.environ.get('TRACKIO_HOST', '127.0.0.1'), port=int(os.environ.get('TRACKIO_PORT', '17860')), access_log=False, log_level='warning')


if __name__ == '__main__':
    main()
