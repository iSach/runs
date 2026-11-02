#!/bin/sh
set -eu
exec "$HOME/.local/share/trackio-staging/venv/bin/python" "$HOME/.local/share/trackio-staging/sdk-smoke.py"
