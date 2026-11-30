"""Transactional journal ingestion using the existing Trackio SQLite files."""
from datetime import datetime, timezone
import hashlib
import hmac
import os
from pathlib import PurePosixPath
import re
import sqlite3

import orjson
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse
from starlette.routing import Route
from trackio.sqlite_storage import SQLiteStorage
from trackio.utils import MEDIA_DIR, writes_paused

from runs_read import finite, json_object

NAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}')
HEX = re.compile(r'[0-9a-f]{32}')
MAX_BODY = 32 * 1024 * 1024
MAX_EVENTS = 100


class Conflict(Exception):
    pass


def valid(value, pattern):
    return isinstance(value, str) and pattern.fullmatch(value)


def validate(body):
    if not isinstance(body, dict):
        raise ValueError('invalid batch')
    project, name, run_id = (body.get(key) for key in ('project', 'run', 'run_id'))
    config, events = body.get('config'), body.get('events')
    if not valid(project, NAME) or not valid(name, NAME) or not valid(run_id, HEX):
        raise ValueError('invalid run identity')
    identity = config.get('trackio_monitor') if isinstance(config, dict) else None
    if not isinstance(identity, dict) or identity.get('attempt_id') != run_id:
        raise ValueError('invalid attempt config')
    if not isinstance(events, list) or not 1 <= len(events) <= MAX_EVENTS:
        raise ValueError('invalid batch size')
    seen = set()
    for event in events:
        if not isinstance(event, dict):
            raise ValueError('invalid event')
        log_id, step, metrics = (event.get(key) for key in ('log_id', 'step', 'metrics'))
        if not valid(log_id, HEX) or log_id in seen or type(step) is not int or not 0 <= step <= 2**63 - 1:
            raise ValueError('invalid log identity')
        if not isinstance(metrics, dict) or not metrics or any(not key or not finite(value) for key, value in metrics.items()):
            raise ValueError('invalid scalar metrics')
        seen.add(log_id)
    return project, name, run_id, config, events


def commit(body):
    project, name, run_id, config, events = validate(body)
    SQLiteStorage.validate_project_name(project)
    path = SQLiteStorage.get_project_db_path(project)
    if not path.is_file():
        path = SQLiteStorage.init_db(project)
    with SQLiteStorage._get_process_lock(project):
        with SQLiteStorage._get_connection(path, timeout=5) as conn:
            if not SQLiteStorage._supports_run_ids(conn) or not SQLiteStorage._supports_run_ids(conn, 'configs'):
                raise Conflict('Legacy project schema requires Trackio ingestion')
            conn.execute('PRAGMA synchronous = FULL')
            conn.execute('BEGIN IMMEDIATE')
            existing = conn.execute('SELECT run_name, config FROM configs WHERE run_id = ?', (run_id,)).fetchone()
            if existing and (existing['run_name'] != name or json_object(existing['config']) != config):
                raise Conflict('Conflicting attempt configuration')
            ids = [event['log_id'] for event in events]
            placeholders = ','.join('?' for _ in ids)
            previous = {row['log_id']: row for row in conn.execute(
                f'SELECT log_id, run_id, run_name, step, metrics FROM metrics WHERE log_id IN ({placeholders})', ids
            )}
            stamp = datetime.now(timezone.utc).isoformat()
            inserts = []
            for event in events:
                log_id, step, metrics = (event[key] for key in ('log_id', 'step', 'metrics'))
                old = previous.get(log_id)
                if old is not None:
                    if (old['run_id'], old['run_name'], old['step'], json_object(old['metrics'])) != (run_id, name, step, metrics):
                        raise Conflict('Conflicting event identity')
                else:
                    inserts.append((run_id, name, step, stamp, orjson.dumps(metrics), log_id))
            if existing is None:
                conn.execute('INSERT INTO configs (run_id, run_name, config, created_at) VALUES (?, ?, ?, ?)',
                             (run_id, name, orjson.dumps(config), stamp))
            conn.executemany('INSERT INTO metrics (run_id, run_name, step, timestamp, metrics, log_id) VALUES (?, ?, ?, ?, ?, ?)', inserts)
            conn.commit()
    return ids


def authorized(request):
    expected = os.environ.get('TRACKIO_WRITE_TOKEN', '').encode()
    supplied = request.headers.getlist('x-trackio-write-token')
    return bool(expected) and len(supplied) == 1 and hmac.compare_digest(supplied[0].encode(), expected)


async def scalars(request):
    if not authorized(request):
        return JSONResponse({'error': 'Upload token required'}, status_code=403)
    if writes_paused():
        return JSONResponse({'error': 'Writes are paused'}, status_code=503)
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_BODY:
            return JSONResponse({'error': 'Batch is too large'}, status_code=413)
        data.extend(chunk)
    try:
        confirmed = await run_in_threadpool(lambda: commit(orjson.loads(data)))
    except Conflict as error:
        return JSONResponse({'error': str(error)}, status_code=409)
    except ValueError:
        return JSONResponse({'error': 'Invalid scalar batch'}, status_code=400)
    except sqlite3.OperationalError as error:
        if 'no such column' in str(error) or 'no such table' in str(error):
            return JSONResponse({'error': 'Unsupported Trackio schema'}, status_code=405)
        if 'locked' in str(error):
            return JSONResponse({'error': 'Project is temporarily busy'}, status_code=503)
        raise
    return JSONResponse({'confirmed': confirmed})


def media_hash(request):
    if not authorized(request):
        return JSONResponse({'error': 'Upload token required'}, status_code=403)
    relative = PurePosixPath(request.query_params.get('path', ''))
    root = MEDIA_DIR.resolve()
    path = (root / relative).resolve()
    if not relative.parts or relative.is_absolute() or '..' in relative.parts or not path.is_relative_to(root):
        return JSONResponse({'error': 'Invalid media path'}, status_code=400)
    try:
        if not path.is_file():
            return JSONResponse({'exists': False})
        with path.open('rb') as asset:
            digest = hashlib.sha256()
            size = 0
            while chunk := asset.read(1024 * 1024):
                digest.update(chunk)
                size += len(chunk)
    except FileNotFoundError:
        return JSONResponse({'exists': False})
    return JSONResponse({'exists': True, 'size': size, 'sha256': digest.hexdigest()},
                        headers={'Cache-Control': 'private, no-store'})


routes = [
    Route('/api/runs/v1/scalars', scalars, methods=['POST']),
    Route('/api/runs/v1/media-hash', media_hash),
]
