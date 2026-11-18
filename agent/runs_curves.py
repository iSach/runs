"""Durable 1-D curves logged at a training step; the producer uses the stdlib only.

A curve is y over x at one step: an energy spectrum, a radial profile, a loss
per rollout horizon. Logging the same name at several steps lets the viewer
scrub through them with a step slider, and each one is an interactive chart.

Records go to `curves.jsonl` beside the scalar journal (fsync, append-only). The
uploader logs each as a `runs.curve` value with a stable event ID and only
advances its checkpoint after the server returns exactly that value.
"""
import fcntl
import json
import math
import numbers
import os
from pathlib import Path
import time
import uuid

MAX_POINTS = 5000
MAX_RECORD = 256*1024          # the uploader's record reader limit
MAX_MANIFEST = 64*1024*1024
BATCH = 20                     # records per upload request
SCALES = (None, 'linear', 'log')


def _name(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 200 or value.startswith(('_', 'monitor/')) or value in ('step', 'timestamp') or any(ord(c) < 32 for c in value):
        raise ValueError('curve name must be 1–200 characters and cannot use reserved metric names')
    return value


def _numbers(values, label, *, finite):
    """A flat list of floats from a list, tuple or array (anything with .tolist())."""
    if hasattr(values, 'tolist') and not isinstance(values, (list, tuple)):
        values = values.tolist()
    if not isinstance(values, (list, tuple)):
        raise ValueError(f'{label} must be a 1-D sequence of numbers')
    out = []
    for value in values:
        if isinstance(value, bool) or not isinstance(value, numbers.Real):
            raise ValueError(f'{label} must be a 1-D sequence of numbers')
        value = float(value)
        if not math.isfinite(value):
            if finite:
                raise ValueError(f'{label} values must be finite')
            out.append(None)  # a gap in the line
            continue
        # Seven significant digits (float32 precision) keeps records small.
        out.append(float(f'{value:.7g}'))
    return out


def _text(value, label, limit=200):
    if value is not None and (not isinstance(value, str) or len(value) > limit):
        raise ValueError(f'{label} must be text up to {limit} characters')
    return value


def record_curve(writer, *, name, y, step, x=None, x_label=None, y_label=None,
                 x_scale=None, y_scale=None, caption=None, max_points=MAX_POINTS):
    if not writer.enabled or writer.closed:
        return False
    _name(name)
    if not isinstance(step, int) or isinstance(step, bool) or step < 0:
        raise ValueError('curve step must be a non-negative integer')
    ys = _numbers(y, 'y', finite=False)
    xs = None if x is None else _numbers(x, 'x', finite=True)
    if not 1 <= len(ys) <= max_points:
        raise ValueError(f'a curve needs 1 to {max_points} points')
    if xs is not None and len(xs) != len(ys):
        raise ValueError('x and y must have the same length')
    if x_scale not in SCALES or y_scale not in SCALES:
        raise ValueError("scales must be 'linear', 'log' or None (automatic)")
    record = {'type': 'curve', 'schema_version': 1, 'id': uuid.uuid4().hex, 'name': name, 'step': step,
              'x': xs, 'y': ys, 'x_label': _text(x_label, 'x_label'), 'y_label': _text(y_label, 'y_label'),
              'x_scale': x_scale, 'y_scale': y_scale, 'caption': _text(caption, 'caption', 4096),
              'produced_unix': time.time()}
    line = json.dumps(record, allow_nan=False, separators=(',', ':')).encode()+b'\n'
    if len(line) > MAX_RECORD:
        raise ValueError('curve record exceeds 256 KiB; log fewer points')
    manifest = writer.directory/'curves.jsonl'
    if manifest.exists():
        if manifest.stat().st_size+len(line) > MAX_MANIFEST:
            raise OSError('curve manifest budget reached')
        with manifest.open('rb') as existing:
            existing.seek(-1, 2)
            if existing.read(1) != b'\n':
                raise OSError('incomplete curve manifest tail; retain it for recovery')
    fd = os.open(manifest, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(fd, 'ab') as file:
        file.write(line); file.flush(); os.fsync(file.fileno())
    directory_fd = os.open(writer.directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory_fd)
    finally:
        os.close(directory_fd)
    return True


def curves_pending(directory):
    directory = Path(directory)
    manifest = directory/'curves.jsonl'
    if not manifest.exists():
        return False
    try:
        return json.loads((directory/'curves-checkpoint.json').read_text())['offset'] < manifest.stat().st_size
    except (OSError, ValueError, KeyError):
        return True


def value_of(record):
    """The metric value the viewer reads (`_type: runs.curve`)."""
    value = {'_type': 'runs.curve', 'v': 1, 'y': record['y']}
    for key in ('x', 'x_label', 'y_label', 'x_scale', 'y_scale', 'caption'):
        if record.get(key) is not None:
            value[key] = record[key]
    return value


def upload_curves(directory, url, token, *, after_send=None, batch=BATCH):
    # Keep the producer independent of httpx.
    import httpx
    from client.replay import api
    from client.upload_journal import _checkpoint, _record

    directory = Path(directory)
    manifest = directory/'curves.jsonl'
    if not manifest.exists():
        return 0
    with (directory/'.curves-upload.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with (directory/'events.jsonl').open() as file:
            header = json.loads(file.readline())
        if header['destination'] != url:
            raise RuntimeError('curve destination mismatch')
        attempt = header['attempt_id']
        uuid.UUID(attempt)
        checkpoint = directory/'curves-checkpoint.json'
        position = 0
        if checkpoint.exists():
            saved = json.loads(checkpoint.read_text())
            if saved['attempt_id'] != attempt or not isinstance(saved['offset'], int) or not 0 <= saved['offset'] <= manifest.stat().st_size:
                raise RuntimeError('invalid curve checkpoint')
            position = saved['offset']
        records, end = [], position
        with manifest.open('rb') as file:
            file.seek(position)
            while len(records) < batch:
                record = _record(file)
                if record is None:
                    break
                if record.get('type') != 'curve' or record.get('schema_version') != 1:
                    raise RuntimeError('unsupported curve manifest record')
                _name(record['name'])
                uuid.UUID(record['id'])
                records.append(record)
                end = file.tell()
        if not records:
            return 0
        expected_config = dict(header['config'])
        expected_config['trackio_monitor'] = {key: header[key] for key in ('logical_run_id', 'attempt_id', 'created_unix')}
        logs = [{'project': header['project'], 'run': header['name'], 'run_id': attempt, 'step': record['step'],
                 'log_id': uuid.UUID(record['id']).hex, 'metrics': {record['name']: value_of(record)}} for record in records]
        timeout = httpx.Timeout(connect=10, read=60, write=120, pool=10)
        with httpx.Client(timeout=timeout, trust_env=False) as client:
            config = api(client, url, token, 'get_run_configs', header['project']).get(attempt)
            if config is None:
                return 0  # The scalar uploader establishes the run identity first.
            if config != expected_config:
                raise RuntimeError('curve attempt configuration conflict')
            for log in logs:
                log['config'] = config
            api(client, url, token, 'bulk_log', logs=logs, hf_token=None)
            if after_send:
                after_send()
            ids = {log['log_id']: log for log in logs}
            query = 'SELECT log_id, run_id, step, metrics FROM metrics WHERE log_id IN (' + ','.join(f"'{key}'" for key in ids) + ')'
            deadline = time.monotonic()+15
            while True:
                rows = api(client, url, token, 'query_project', header['project'], query)['rows']
                found = {row['log_id']: row for row in rows}
                if len(rows) == len(ids) and all(key in found and found[key]['run_id'] == attempt and found[key]['step'] == log['step']
                                                 and json.loads(found[key]['metrics']) == log['metrics'] for key, log in ids.items()):
                    break
                if time.monotonic() > deadline:
                    raise RuntimeError('server did not confirm the curve events')
                time.sleep(.2)
        _checkpoint(checkpoint, attempt, end)
        return len(records)
