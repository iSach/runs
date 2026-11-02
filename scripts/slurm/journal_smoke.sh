#!/bin/sh
set -eu
cd "$HOME/.local/share/trackio-staging"
exec "$HOME/.local/share/trackio-staging/venv/bin/python" journal-smoke.py
