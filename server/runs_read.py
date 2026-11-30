"""Incremental dashboard index for the pinned Trackio SQLite schema."""
from contextlib import closing
import math
import sqlite3
from tempfile import SpooledTemporaryFile
import uuid

import orjson
from anyio import CapacityLimiter, to_thread
from starlette.responses import JSONResponse, StreamingResponse
from starlette.routing import Route
from trackio.sqlite_storage import SQLiteStorage

PAGE = 500
INDEX_BATCH = 20_000
HISTORY_BUCKETS = 192
HISTORY_TAIL = 128
HISTORY_PAGE = 1000
HISTORY_BYTES = 2 * 1024 * 1024
READ_WORKERS = CapacityLimiter(4)


class CompatibilityRequired(Exception):
    pass


SCHEMA = """
CREATE TABLE IF NOT EXISTS _runs_read_state (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    generation TEXT NOT NULL, revision INTEGER NOT NULL, high INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS _runs_read_summary (
    run_id TEXT PRIMARY KEY, changed INTEGER NOT NULL,
    config BLOB, summary BLOB
);
CREATE INDEX IF NOT EXISTS _runs_read_by_change ON _runs_read_summary(changed, run_id);
CREATE TABLE IF NOT EXISTS _runs_read_dirty(run_id TEXT PRIMARY KEY);
CREATE INDEX IF NOT EXISTS _runs_metrics_run_id ON metrics(run_id);
CREATE INDEX IF NOT EXISTS _runs_system_run_id ON system_metrics(run_id);
CREATE TRIGGER IF NOT EXISTS _runs_metrics_update
AFTER UPDATE OF id, run_id, run_name, timestamp, step, metrics ON metrics
BEGIN
    INSERT OR IGNORE INTO _runs_read_dirty VALUES (old.run_id), (new.run_id);
END;
CREATE TRIGGER IF NOT EXISTS _runs_metrics_delete AFTER DELETE ON metrics
BEGIN
    INSERT OR IGNORE INTO _runs_read_dirty VALUES (old.run_id);
END;
CREATE TRIGGER IF NOT EXISTS _runs_configs_replace AFTER INSERT ON configs
WHEN EXISTS (
    SELECT 1 FROM _runs_read_summary
    WHERE run_id = new.run_id AND config IS NOT new.config
)
BEGIN
    INSERT OR IGNORE INTO _runs_read_dirty VALUES (new.run_id);
END;
CREATE TRIGGER IF NOT EXISTS _runs_configs_update AFTER UPDATE OF config, run_id ON configs
BEGIN
    INSERT OR IGNORE INTO _runs_read_dirty VALUES (old.run_id), (new.run_id);
END;
CREATE TRIGGER IF NOT EXISTS _runs_configs_delete AFTER DELETE ON configs
BEGIN
    INSERT OR IGNORE INTO _runs_read_dirty VALUES (old.run_id);
END;
"""


def connect(path):
    conn = sqlite3.connect(path.as_uri() + '?mode=rw', uri=True, timeout=5)
    conn.row_factory = sqlite3.Row
    return conn


def index_state(conn):
    try:
        row = conn.execute('SELECT generation, revision, high FROM _runs_read_state').fetchone()
        if row:
            return tuple(row)
    except sqlite3.OperationalError as error:
        if 'no such table' not in str(error):
            raise
    # SQLite's schema can also be opened by Trackio SDKs which know nothing
    # about the dashboard. Leave the upstream tables and metadata intact.
    conn.executescript(SCHEMA)
    with conn:
        conn.execute('INSERT OR IGNORE INTO _runs_read_state VALUES (1, ?, 0, 0)', (uuid.uuid4().hex,))
    return tuple(conn.execute('SELECT generation, revision, high FROM _runs_read_state').fetchone())


def json_object(raw):
    if raw is None:
        return {}
    try:
        value = orjson.loads(raw)
    except orjson.JSONDecodeError:
        # Some older SQLite files contain Python's NaN/Infinity tokens.
        import json
        try:
            value = json.loads(raw, parse_constant=lambda _: None)
        except (ValueError, UnicodeError):
            return {}
    return value if isinstance(value, dict) else {}


def finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def fold(summary, row, primary):
    stamp = row['timestamp']
    step = row['step']
    summary['rows'] += 1
    summary['lastId'] = row['id']
    summary['name'] = row['run_name']
    summary['firstAt'] = min(summary['firstAt'], stamp)
    summary['lastAt'] = max(summary['lastAt'], stamp)
    summary['lastStep'] = max(summary.get('lastStep', step), step)
    # The live UI only needs to distinguish 0, 1, 2 and 3+ distinct steps.
    seen = summary['_steps']
    if len(seen) < 3 and step not in seen:
        seen.append(step)
    metrics = json_object(row['metrics'])
    produced = metrics.get('monitor/produced_unix')
    if finite(produced) and 0 < produced < 32_503_680_000:
        at = int(produced * 1000)
        summary['firstProducedAt'] = min(summary.get('firstProducedAt', at), at)
        summary['lastProducedAt'] = max(summary.get('lastProducedAt', at), at)
    if metrics.get('_event/outcome') in (1, 2, 3, 4):
        summary['outcome'] = metrics['_event/outcome']
    value = metrics.get(primary)
    if finite(value):
        summary['primary'] = {'key': primary, 'step': step, 'value': value}


def update_run(conn, run_id, high, old_high, revision, rebuild):
    config_row = conn.execute('SELECT config FROM configs WHERE run_id = ?', (run_id,)).fetchone()
    config = config_row['config'] if config_row else None
    old = conn.execute('SELECT summary, config FROM _runs_read_summary WHERE run_id = ?', (run_id,)).fetchone()
    saved = json_object(old['summary']) if old else {}
    rebuild = rebuild or (old is not None and config != old['config'])
    summary = {} if rebuild else saved
    start = 0 if rebuild else old_high
    meta = json_object(config)
    meta = meta.get('runs_meta') or meta.get('_runs') or {}
    primary = meta.get('primary_metric') if isinstance(meta, dict) else None
    primary = primary if isinstance(primary, str) else None
    for row in conn.execute(
        'SELECT id, run_name, step, timestamp, metrics FROM metrics '
        'WHERE run_id = ? AND id > ? AND id <= ? ORDER BY id', (run_id, start, high)
    ):
        if not summary:
            stamp = row['timestamp']
            summary = {'id': run_id, 'created_at': stamp, 'firstAt': stamp, 'lastAt': stamp,
                       'rows': 0, '_steps': [], 'historyRevision': revision if rebuild else 0}
        fold(summary, row, primary)
    if summary:
        summary['created_at'] = summary['firstAt']
        summary['steps'] = len(summary['_steps'])
    conn.execute(
        'INSERT OR REPLACE INTO _runs_read_summary VALUES (?, ?, ?, ?)',
        (run_id, revision, config, orjson.dumps(summary) if summary else None),
    )


def synchronize(conn):
    """Update the index in bounded transactions. Idle checks take a read lock only."""
    index_state(conn)
    while True:
        with conn:
            generation, revision, high = conn.execute(
                'SELECT generation, revision, high FROM _runs_read_state'
            ).fetchone()
            highest = conn.execute('SELECT COALESCE(MAX(id), 0) FROM metrics').fetchone()[0]
            has_dirty = conn.execute('SELECT 1 FROM _runs_read_dirty LIMIT 1').fetchone()
            if highest <= high and not has_dirty:
                return
            conn.execute('BEGIN IMMEDIATE')
            revision, high = conn.execute('SELECT revision, high FROM _runs_read_state').fetchone()
            incoming = conn.execute(
                'SELECT id, run_id FROM metrics WHERE id > ? ORDER BY id LIMIT ?', (high, INDEX_BATCH)
            ).fetchall()
            dirty = {row[0] for row in conn.execute('SELECT run_id FROM _runs_read_dirty LIMIT ?', (PAGE,))}
            if not incoming and not dirty:
                return
            upper = incoming[-1]['id'] if incoming else high
            revision += 1
            for run_id in dirty.union(row['run_id'] for row in incoming):
                update_run(conn, run_id, upper, high, revision, run_id in dirty)
            conn.executemany('DELETE FROM _runs_read_dirty WHERE run_id = ?', ((rid,) for rid in dirty))
            conn.execute('UPDATE _runs_read_state SET revision = ?, high = ?', (revision, upper))


def project_path(project):
    if not project or len(project) > 256:
        raise ValueError('invalid project')
    SQLiteStorage.validate_project_name(project)
    return SQLiteStorage.get_project_db_path(project)


def read_project(path, generation='', since=0, upto=None, after_revision=None, after_run=''):
    identity = path.stat()
    with closing(connect(path)) as conn:
        # Trackio includes runs represented only by artifact links in its list.
        # Let that endpoint handle its own linking and deduplication rules.
        artifact_tables = conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' "
            "AND name IN ('run_artifact_links', 'external_run_artifact_links')"
        )
        if any(conn.execute(f'SELECT 1 FROM {row[0]} LIMIT 1').fetchone() for row in artifact_tables):
            raise CompatibilityRequired
        synchronize(conn)
        with conn:
            conn.execute('BEGIN')
            token, revision, high = conn.execute(
                'SELECT generation, revision, high FROM _runs_read_state'
            ).fetchone()
            token = f'{identity.st_dev:x}-{identity.st_ino:x}-{token}'
            reset = generation != token or since > revision or (upto is not None and upto > revision)
            if reset:
                since, upto, after_revision, after_run = 0, None, None, ''
            upto = revision if upto is None else upto
            after_revision = since if after_revision is None else after_revision
            records = conn.execute(
                'SELECT * FROM _runs_read_summary WHERE (changed, run_id) > (?, ?) '
                'AND changed > ? AND changed <= ? ORDER BY changed, run_id LIMIT ?',
                (after_revision, after_run, since, upto, PAGE + 1),
            ).fetchall()
    runs, removed = [], []
    for row in records[:PAGE]:
        if row['summary'] is None:
            if not reset:
                removed.append(row['run_id'])
            continue
        summary = json_object(row['summary'])
        summary.pop('_steps', None)
        config = json_object(row['config'])
        config.pop('_Command', None)
        summary['config'] = config
        runs.append(summary)
    last = records[PAGE - 1] if len(records) > PAGE else None
    return {'generation': token, 'revision': upto, 'high': high, 'reset': reset,
            'runs': runs, 'removed': removed, 'next': [last['changed'], last['run_id']] if last else None}


def scalar_items(metrics):
    return ((key, value) for key, value in metrics.items()
            if not key.startswith(('_', 'monitor/')) and finite(value))


def sparse_items(metrics):
    return {key: value for key, value in metrics.items()
            if key in ('_runs_preview', '_runs_media')
            or isinstance(value, dict) and value.get('_type') in ('runs.curve', 'trackio.image', 'trackio.video')}


def wire_row(row, metrics):
    return {'id': row['id'], 'step': row['step'], 'timestamp': row['timestamp'],
            'log_id': row['log_id'], 'metrics': metrics}


def summarize_history(rows, lo, hi, tail):
    """Preserve first, last and extrema of each metric per step bucket."""
    buckets = {}
    out = {}
    step = None
    latest = {}

    def finish_step(points):
        if not points:
            return
        bucket = (step - lo) * HISTORY_BUCKETS // max(1, hi - lo + 1)
        for key, point in points.items():
            cell = buckets.setdefault((key, bucket), [point, point, point, point])
            cell[3] = point
            if point[3] < cell[1][3]:
                cell[1] = point
            if point[3] > cell[2][3]:
                cell[2] = point

    for row in rows:
        metrics = json_object(row['metrics'])
        sparse = sparse_items(metrics)
        if row['id'] >= tail:
            out[row['id']] = wire_row(row, metrics)
        elif sparse:
            out[row['id']] = wire_row(row, sparse)
        if step != row['step']:
            finish_step(latest)
            step = row['step']
            latest.clear()
        for key, value in scalar_items(metrics):
            latest[key] = (row['id'], step, row['timestamp'], value)
    finish_step(latest)
    for (key, _), points in buckets.items():
        for row_id, step, stamp, value in points:
            item = out.setdefault(row_id, {'id': row_id, 'step': step, 'timestamp': stamp, 'metrics': {}})
            item['metrics'][key] = value
    return [out[key] for key in sorted(out)]


def read_history(path, run_id, after=None, metric=None, lower=None, upper=None):
    with closing(connect(path)) as conn, conn:
        conn.execute('BEGIN')
        base = 'SELECT id, step, timestamp, log_id, metrics FROM metrics WHERE run_id = ?'
        if after is not None:
            page, size, more = [], 0, False
            for row in conn.execute(base + ' AND id > ? ORDER BY id LIMIT ?', (run_id, after, HISTORY_PAGE + 1)):
                size += len(row['metrics'])
                if page and (size > HISTORY_BYTES or len(page) == HISTORY_PAGE):
                    more = True
                    break
                page.append(wire_row(row, json_object(row['metrics'])))
            return {'rows': page, 'cursor': page[-1]['id'] if page else after, 'more': more, 'sampled': False}
        if metric is not None:
            points = []
            for step, value, stamp in exact_points(conn, run_id, metric, lower, upper):
                points.append({'step': step, 'value': value, 't': stamp})
                if len(points) > 4000:
                    return {'points': [], 'overflow': True}
            return {'points': points, 'overflow': False}
        lo, hi, high = conn.execute(
            'SELECT MIN(step), MAX(step), MAX(id) FROM metrics WHERE run_id = ?', (run_id,)
        ).fetchone()
        if high is None:
            return {'rows': [], 'cursor': 0, 'sampled': False}
        tail = conn.execute(
            'SELECT id FROM metrics WHERE run_id = ? ORDER BY id DESC LIMIT 1 OFFSET ?', (run_id, HISTORY_TAIL - 1)
        ).fetchone()
        if not tail:
            rows = [wire_row(row, json_object(row['metrics'])) for row in conn.execute(base + ' ORDER BY id', (run_id,))]
            return {'rows': rows, 'cursor': high, 'sampled': False}
        rows = conn.execute(base + ' ORDER BY step, id', (run_id,))
        return {'rows': summarize_history(rows, lo, hi, tail[0]), 'cursor': high, 'sampled': True}


def exact_points(conn, run_id, metric, lower, upper):
    rows = conn.execute(
        'SELECT step, metrics, timestamp FROM metrics '
        'WHERE run_id = ? AND step BETWEEN ? AND ? ORDER BY step, id', (run_id, lower, upper)
    )
    previous = None
    for row in rows:
        value = json_object(row['metrics']).get(metric)
        if not finite(value):
            continue
        if previous is not None and row['step'] != previous[0]:
            yield previous
        previous = (row['step'], value, row['timestamp'])
    if previous is not None:
        yield previous


def num(params, name, default=None, minimum=0):
    value = params.get(name)
    if value is None:
        return default
    value = int(value)
    if not minimum <= value <= 2**63 - 1:
        raise ValueError('invalid cursor or step')
    return value


def endpoint(read):
    async def handle(request):
        try:
            def response():
                result = read(request.query_params)
                if isinstance(result, StreamingResponse):
                    return result
                return JSONResponse(result, headers={'Cache-Control': 'private, no-store'})
            return await to_thread.run_sync(response, limiter=READ_WORKERS)
        except FileNotFoundError:
            return JSONResponse({'error': 'Project does not exist'}, status_code=404)
        except ValueError:
            return JSONResponse({'error': 'Invalid Runs request'}, status_code=400)
        except CompatibilityRequired:
            return JSONResponse({'error': 'Project requires the Trackio compatibility endpoint'}, status_code=409)
        except sqlite3.OperationalError as error:
            if any(reason in str(error) for reason in ('no such column', 'no such table', 'readonly')):
                return JSONResponse({'error': 'Project uses an older Trackio schema'}, status_code=409)
            if 'locked' in str(error):
                return JSONResponse({'error': 'Project is temporarily busy'}, status_code=503)
            raise
    return handle


@endpoint
def projects(_):
    result = []
    for name in SQLiteStorage.get_projects():
        if name.startswith(('_', 'registry-')):
            continue
        path = project_path(name)
        try:
            at = int(path.stat().st_mtime * 1000)
        except FileNotFoundError:
            continue
        wal = path.with_suffix(path.suffix + '-wal')
        try:
            at = max(at, int(wal.stat().st_mtime * 1000))
        except FileNotFoundError:
            pass
        # Last activity comes from the source table. Index writes themselves
        # can change the file mtime without a trainer logging any new data.
        try:
            with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=.1)) as conn:
                row = conn.execute('SELECT timestamp FROM metrics ORDER BY id DESC LIMIT 1').fetchone()
                at = row[0] if row else None
        except sqlite3.OperationalError:
            pass
        result.append({'name': name, 'lastAt': at, 'runs': None})
    return {'projects': result, 'hasScheduler': SQLiteStorage.get_project_db_path('_runs_sched').is_file()}


@endpoint
def project(params):
    return read_project(project_path(params.get('project')), params.get('generation', ''),
                        num(params, 'since', 0), num(params, 'upto'),
                        num(params, 'after_revision'), params.get('after_run', ''))


@endpoint
def history(params):
    path, run_id = history_target(params)
    return read_history(path, run_id, num(params, 'after'), params.get('metric'), *step_range(params))


def history_target(params):
    path, run_id = project_path(params.get('project')), params.get('run')
    if not run_id or len(run_id) > 1024:
        raise ValueError('invalid run')
    path.stat()
    return path, run_id


def step_range(params):
    return (num(params, 'lower', -2**63, minimum=-2**63),
            num(params, 'upper', 2**63 - 1, minimum=-2**63))


@endpoint
def export(params):
    path, run_id = history_target(params)
    metric = params.get('metric')
    if not metric:
        raise ValueError('metric required')
    lower, upper = step_range(params)
    file = SpooledTemporaryFile(max_size=128 * 1024)
    try:
        with closing(connect(path)) as conn:
            file.write(b'step,value\r\n')
            for step, value, _ in exact_points(conn, run_id, metric, lower, upper):
                file.write(f'{step},{value}\r\n'.encode())
    except BaseException:
        file.close()
        raise
    file.seek(0)

    def chunks():
        with file:
            while chunk := file.read(64 * 1024):
                yield chunk

    return StreamingResponse(chunks(), media_type='text/csv',
                             headers={'Content-Disposition': 'attachment; filename="metric.csv"',
                                      'Cache-Control': 'private, no-store'})


routes = [
    Route('/api/runs/v1/projects', projects),
    Route('/api/runs/v1/project', project),
    Route('/api/runs/v1/history', history),
    Route('/api/runs/v1/export', export),
]
