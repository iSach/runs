#!/usr/bin/env python3
"""Experimental one-shot uploader for a scalar journal; not production ready."""
import argparse
from contextlib import nullcontext
import fcntl
import hashlib
import json
import os
import re
import time
from pathlib import Path

import httpx

from client.journal import MAX_RECORD_BYTES
from client.replay import api, verify_url

HEX = re.compile(r'^[0-9a-f]{32}$')
PROJECT = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$')
# How the attempt ended, by its own account. Uploaded as the hidden metric
# `_event/outcome`; the live view (runs-ui/js/live/model.js) shows it as DONE / FAILED / STOPPED.
OUTCOMES = {'completed': 1, 'failed': 2, 'interrupted': 3, 'unknown': 4}


def _record(file):
    line = file.readline(MAX_RECORD_BYTES + 1)
    if not line:
        return None
    if len(line) > MAX_RECORD_BYTES:
        raise RuntimeError('journal record exceeds the supported size')
    if not line.endswith(b'\n'):
        # A writer may still be appending this record. Leave it unacknowledged.
        return None
    return json.loads(line)


def _checkpoint(path, attempt_id, offset):
    temp = path.with_name('.checkpoint-' + os.urandom(8).hex())
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, 'w') as file:
            json.dump({'attempt_id': attempt_id, 'offset': offset}, file)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temp, path)
        directory = os.open(path.parent, os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0))
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        temp.unlink(missing_ok=True)


def upload_once(directory, url, token, *, after_send=None, client=None):
    directory = Path(directory)
    journal = directory / 'events.jsonl'
    checkpoint = directory / 'upload-checkpoint.json'
    with (directory / '.uploader.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with journal.open('rb') as file:
            header = _record(file)
            if not isinstance(header, dict) or header.get('type') != 'attempt' or header.get('version') != 1:
                raise RuntimeError('invalid or unsupported journal header')
            if header.get('destination') != url:
                raise RuntimeError('journal destination does not match the requested server')
            attempt = header.get('attempt_id')
            if not isinstance(attempt, str) or not HEX.fullmatch(attempt) or not PROJECT.fullmatch(header.get('project', '')):
                raise RuntimeError('invalid project or attempt identifier')
            if not isinstance(header.get('config'), dict) or 'trackio_monitor' in header['config']:
                raise RuntimeError('unsupported run configuration')
            config = dict(header['config'])
            config['trackio_monitor'] = {'logical_run_id': header['logical_run_id'], 'attempt_id': attempt, 'created_unix': header['created_unix']}
            position = file.tell()
            if checkpoint.exists():
                saved = json.loads(checkpoint.read_text())
                if saved.get('attempt_id') != attempt or not isinstance(saved.get('offset'), int) or not position <= saved['offset'] <= journal.stat().st_size:
                    raise RuntimeError('invalid upload checkpoint')
                position = saved['offset']
            file.seek(position)
            entries = []
            end = position
            last_step = 0
            while len(entries) < 100:
                record = _record(file)
                if record is None:
                    break
                if record.get('type') == 'outcome':
                    # The last record of a journal. Its row id is derived from the
                    # attempt, so a replay after a lost response cannot duplicate it.
                    # Journals written before outcomes carried a step use the last one seen.
                    code, step = OUTCOMES.get(record.get('outcome')), record.get('step', last_step)
                    if code is None or not isinstance(step, int) or isinstance(step, bool) or step < 0:
                        raise RuntimeError('unsupported journal outcome')
                    entries.append({'project': header['project'], 'run': header['name'], 'run_id': attempt, 'step': step,
                                    'metrics': {'_event/outcome': code, 'monitor/produced_unix': record['produced_unix']},
                                    'log_id': hashlib.sha256(f'{attempt}:outcome'.encode()).hexdigest()[:32], 'config': config})
                    end = file.tell()
                    break
                if record.get('type') != 'metric' or not HEX.fullmatch(record.get('id', '')):
                    raise RuntimeError('unsupported journal record')
                last_step = max(last_step, record['step'])
                metrics = dict(record['metrics'])
                metrics['monitor/produced_unix'] = record['produced_unix']
                for key in record['nonfinite']:
                    metrics['monitor/nonfinite/' + key] = 1
                entries.append({'project': header['project'], 'run': header['name'], 'run_id': attempt, 'step': record['step'], 'metrics': metrics, 'log_id': record['id'], 'config': config})
                end = file.tell()
            if not entries:
                if end != position:
                    _checkpoint(checkpoint, attempt, end)
                return 0
            with (nullcontext(client) if client is not None else httpx.Client(timeout=httpx.Timeout(10), trust_env=False)) as session:
                # The Runs server verifies the immutable config and event IDs
                # and acknowledges the same transaction that stores them.
                body = {'project': header['project'], 'run': header['name'], 'run_id': attempt,
                        'config': config, 'events': [
                            {key: entry[key] for key in ('log_id', 'step', 'metrics')} for entry in entries
                        ]}
                response = session.post(url + '/api/runs/v1/scalars',
                                        headers={'X-Trackio-Write-Token': token}, json=body)
                if response.status_code not in (404, 405):
                    response.raise_for_status()
                    if response.json().get('confirmed') != [entry['log_id'] for entry in entries]:
                        raise RuntimeError('server did not commit the journal batch')
                    if after_send:
                        after_send()
                    _checkpoint(checkpoint, attempt, end)
                    return len(entries)
                # Stock Trackio deployments continue to use individual checks.
                client = session
                version = client.get(url + '/version', headers={'X-Trackio-Write-Token': token})
                version.raise_for_status()
                if version.json().get('version') != '0.44.0':
                    raise RuntimeError('unsupported server version')
                existing = api(client, url, token, 'get_run_configs', header['project']).get(attempt)
                if existing is not None and existing != config:
                    raise RuntimeError('server has a conflicting attempt configuration')
                api(client, url, token, 'bulk_log', logs=entries, hf_token=None)
                if after_send:
                    after_send()
                expected = {entry['log_id']: (entry['run_id'], entry['step'], entry['metrics']) for entry in entries}
                ids = ','.join("'" + key + "'" for key in expected)
                query = 'SELECT log_id, run_id, step, metrics FROM metrics WHERE log_id IN (' + ids + ')'
                deadline = time.monotonic() + 10
                while True:
                    result = api(client, url, token, 'query_project', header['project'], query)
                    found = {row['log_id']: (row['run_id'], row['step'], json.loads(row['metrics'])) for row in result['rows']}
                    if found == expected:
                        break
                    if time.monotonic() >= deadline:
                        raise RuntimeError('server did not confirm every journal record')
                    time.sleep(.2)
                if api(client, url, token, 'get_run_configs', header['project']).get(attempt) != config:
                    raise RuntimeError('server did not confirm the attempt configuration')
            _checkpoint(checkpoint, attempt, end)
            return len(entries)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('--url', required=True)
    parser.add_argument('--token-file', type=Path, required=True)
    parser.add_argument('--allow-http-loopback', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args()
    url = verify_url(args.url, args.allow_http_loopback)
    if args.token_file.stat().st_mode & 0o077:
        raise SystemExit('token file permissions are too broad')
    token = args.token_file.read_text().strip()
    if not token:
        raise SystemExit('token is empty')
    print(f'Confirmed journal metrics uploaded: {upload_once(args.directory, url, token)}')


if __name__ == '__main__':
    main()
