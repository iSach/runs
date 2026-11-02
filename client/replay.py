#!/usr/bin/env python3
"""Experimental, explicit recovery of scalar-only Trackio 0.44.0 buffers.

Run only after the producer has stopped and after preserving its complete
client directory. Unsupported records are refused, not discarded. The stock
Trackio server replaces timestamps on ingestion; this tool does not restore
original wall-clock times. It is not yet approved for valuable runs.
"""
import argparse
import fcntl
import json
import math
import os
import re
import sqlite3
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

import httpx

HEX_ID = re.compile(r'^[0-9a-f]{32}$')
BATCH_SIZE = 100


def verify_url(url, allow_loopback=False):
    parsed = urlsplit(url)
    if parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path not in ('', '/'):
        raise ValueError('server URL must be a bare origin with no credentials or query')
    if parsed.scheme != 'https' and not (allow_loopback and parsed.scheme == 'http' and parsed.hostname in ('127.0.0.1', 'localhost', '::1')):
        raise ValueError('HTTPS is required except for explicit loopback tests')
    return url.rstrip('/')


def api(client, base, token, endpoint, *args, **kwargs):
    response = client.post(base + '/api/' + endpoint, headers={'X-Trackio-Write-Token': token}, json={'args': list(args), 'kwargs': kwargs})
    response.raise_for_status()
    payload = response.json()
    if payload.get('error') is not None:
        raise RuntimeError(f'Trackio {endpoint} rejected the request')
    return payload.get('data')


def replay(directory, project, url, token, execute=False, after_send=None):
    os.environ['TRACKIO_DIR'] = str(directory)
    os.environ.pop('TRACKIO_SPACE_ID', None)
    import trackio
    from trackio.sqlite_storage import SQLiteStorage
    if trackio.__version__ != '0.44.0':
        raise RuntimeError('this prototype supports only Trackio 0.44.0')
    SQLiteStorage.validate_project_name(project)
    db = SQLiteStorage.get_project_db_path(project)
    if not db.is_file():
        raise RuntimeError('client project database not found')
    lock_path = Path(directory) / (SQLiteStorage.get_project_db_filename(project) + '.replay.lock')
    with lock_path.open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with sqlite3.connect(db, timeout=5) as conn:
            conn.row_factory = sqlite3.Row
            for table in ('system_metrics', 'traces', 'pending_uploads'):
                if conn.execute(f'SELECT 1 FROM {table} WHERE space_id IS NOT NULL LIMIT 1').fetchone():
                    raise RuntimeError(f'pending {table} requires a different recovery procedure')
            destinations = {row[0] for row in conn.execute('SELECT DISTINCT space_id FROM metrics WHERE space_id IS NOT NULL')}
            # Exact matching avoids accidentally moving data between servers.
            if destinations and destinations != {url}:
                raise RuntimeError('pending records contain a different destination')
            pending = conn.execute('SELECT COUNT(*) FROM metrics WHERE space_id IS NOT NULL').fetchone()[0]
            if not execute or not pending:
                return pending
            with httpx.Client(timeout=httpx.Timeout(10), trust_env=False) as client:
                while True:
                    rows = conn.execute('SELECT id, run_id, run_name, step, metrics, log_id, timestamp, space_id FROM metrics WHERE space_id = ? ORDER BY id LIMIT ?', (url, BATCH_SIZE)).fetchall()
                    if not rows:
                        break
                    logs, expected = [], {}
                    for row in rows:
                        if not isinstance(row['log_id'], str) or not HEX_ID.fullmatch(row['log_id']):
                            raise RuntimeError('a pending record lacks a safe deduplication ID')
                        config_row = conn.execute('SELECT config FROM configs WHERE run_id = ?', (row['run_id'],)).fetchone()
                        if config_row is None:
                            raise RuntimeError('a pending run has no saved configuration')
                        metrics = json.loads(row['metrics'])
                        if not isinstance(metrics, dict) or any(not isinstance(v, (int, float, bool)) or not math.isfinite(v) for v in metrics.values()):
                            raise RuntimeError('non-scalar or non-finite metrics require a different recovery procedure')
                        config = json.loads(config_row['config'])
                        expected[row['log_id']] = (row['run_id'], row['step'], metrics)
                        logs.append({'project': project, 'run': row['run_name'], 'run_id': row['run_id'], 'step': row['step'], 'timestamp': row['timestamp'], 'metrics': metrics, 'log_id': row['log_id'], 'config': config})
                    # Never intentionally replace a later, different config for
                    # the same logical run. Operators must also stop concurrent
                    # writers: Trackio has no atomic conditional-config API.
                    remote_configs = api(client, url, token, 'get_run_configs', project)
                    for entry in logs:
                        existing = remote_configs.get(entry['run_id'])
                        if existing is not None and existing != entry['config']:
                            raise RuntimeError('server has a different run configuration; local buffer retained')
                    api(client, url, token, 'bulk_log', logs=logs, hf_token=None)
                    if after_send is not None:
                        after_send()
                    quoted = ','.join("'" + value + "'" for value in expected)
                    query = 'SELECT log_id, run_id, step, metrics FROM metrics WHERE log_id IN (' + quoted + ')'
                    deadline = time.monotonic() + 10
                    while True:
                        data = api(client, url, token, 'query_project', project, query)
                        found = {r['log_id']: (r['run_id'], r['step'], json.loads(r['metrics'])) for r in data['rows']}
                        if found == expected:
                            break
                        if time.monotonic() >= deadline:
                            raise RuntimeError('server did not confirm every record; local buffer retained')
                        time.sleep(.2)
                    configs = api(client, url, token, 'get_run_configs', project)
                    for entry in logs:
                        if configs.get(entry['run_id']) != entry['config']:
                            raise RuntimeError('server did not confirm run configuration; local buffer retained')
                    # Only clear records confirmed above and still matching the original destination.
                    with conn:
                        conn.executemany('UPDATE metrics SET space_id = NULL WHERE id = ? AND log_id = ? AND space_id = ?', [(r['id'], r['log_id'], url) for r in rows])
            return pending


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory', type=Path, required=True)
    parser.add_argument('--project', required=True)
    parser.add_argument('--url', required=True)
    parser.add_argument('--token-file', type=Path, required=True)
    parser.add_argument('--execute', action='store_true', help='perform recovery after stopping the producer and copying its directory')
    parser.add_argument('--allow-http-loopback', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args()
    url = verify_url(args.url, args.allow_http_loopback)
    token = args.token_file.read_text().strip()
    if not token:
        raise SystemExit('empty token file')
    count = replay(args.directory.resolve(), args.project, url, token, execute=args.execute)
    print(f'{"Recovered" if args.execute else "Pending"} scalar records: {count}')


if __name__ == '__main__':
    main()
