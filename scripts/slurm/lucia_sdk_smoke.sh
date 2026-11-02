#!/bin/sh
set -eu
export TRACKIO_STAGING_CLUSTER=lucia
exec "$HOME/.local/share/trackio-staging/venv/bin/python" "$HOME/.local/share/trackio-staging/sdk-smoke.py"
