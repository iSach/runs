#!/bin/sh
# Synthetic CPU allocation: verify TLS and anonymous rejection from a compute node.
set -eu
python3 - <<'PY'
import urllib.error
import urllib.request

url = 'https://ingest.runs.isach.be/version'
try:
    with urllib.request.urlopen(url, timeout=15) as response:
        print('unexpected HTTP status:', response.status)
        raise SystemExit(1)
except urllib.error.HTTPError as exc:
    if exc.code != 403:
        raise
    print('PASS: compute-node HTTPS succeeded and anonymous access was rejected (403)')
PY
