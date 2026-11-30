"""Experimental single-writer, local-first scalar journal for one attempt.

The writer performs no network requests. A separate process may upload complete
records. Use a persistent directory and test its filesystem before research use.
"""
import json
import math
import os
import time
import uuid
from pathlib import Path
from urllib.parse import urlsplit

MAX_RECORD_BYTES = 256 * 1024


class ScalarJournal:
    def __init__(self, directory, *, project, name, config, destination, logical_run_id=None,
                 rank=None, max_bytes=100 * 1024 * 1024, sync_every=1):
        if rank is None:
            rank = int(os.environ.get('RANK', os.environ.get('SLURM_PROCID', '0')))
        self.enabled = rank == 0
        self.error = None
        self.closed = False
        self.fd = None
        self.last_step = None
        self.directory = Path(directory)
        self.max_bytes = max_bytes
        if type(sync_every) is not int or sync_every < 1:
            raise ValueError('sync_every must be a positive integer')
        self.sync_every = sync_every
        self.unsynced = 0
        if not self.enabled:
            return
        if not isinstance(project, str) or not project or not isinstance(name, str) or not name:
            raise ValueError('project and name are required')
        parsed = urlsplit(destination)
        if parsed.scheme not in ('https', 'http') or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path not in ('', '/'):
            raise ValueError('destination must be a bare HTTP(S) origin without credentials')
        if parsed.scheme == 'http' and parsed.hostname not in ('127.0.0.1', 'localhost', '::1'):
            raise ValueError('non-loopback destinations must use HTTPS')
        if max_bytes < 1024:
            raise ValueError('journal budget must be at least 1024 bytes')
        self.logical_run_id = logical_run_id or uuid.uuid4().hex
        self.attempt_id = uuid.uuid4().hex
        self.directory.mkdir(parents=True, exist_ok=False, mode=0o700)
        self.fd = os.open(self.directory / 'events.jsonl', os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_APPEND, 0o600)
        header = {'type': 'attempt', 'version': 1, 'project': project, 'name': name, 'destination': destination.rstrip('/'), 'logical_run_id': self.logical_run_id, 'attempt_id': self.attempt_id, 'config': config, 'created_unix': time.time()}
        try:
            if not self._append(header, flush=True):
                raise OSError(self.error or 'could not write journal header')
            directory_fd = os.open(self.directory, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        except Exception:
            self.close()
            raise

    def _append(self, record, *, flush=False):
        if not self.enabled or self.closed or self.error:
            return False
        try:
            line = json.dumps(record, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode() + b'\n'
            if len(line) > MAX_RECORD_BYTES:
                raise ValueError('journal record is too large')
            if os.fstat(self.fd).st_size + len(line) > self.max_bytes:
                self.error = 'journal size budget reached'
                return False
            view = memoryview(line)
            while view:
                count = os.write(self.fd, view)
                if not count:
                    raise OSError('short journal write')
                view = view[count:]
            self.unsynced += 1
            if flush or self.unsynced >= self.sync_every:
                os.fsync(self.fd)
                self.unsynced = 0
            return True
        except OSError as exc:
            # A failed append may leave an incomplete tail. Stop writing rather
            # than appending a later record to that tail.
            self.error = f'journal write failed: {type(exc).__name__}'
            return False

    def log(self, metrics, *, step):
        if not self.enabled:
            return False
        if not isinstance(step, int) or isinstance(step, bool) or step < 0:
            raise ValueError('step must be a non-negative integer')
        if not isinstance(metrics, dict) or not metrics:
            raise ValueError('metrics must be a non-empty mapping')
        finite, nonfinite = {}, {}
        for key, value in metrics.items():
            if not isinstance(key, str) or not key or key.startswith('monitor/'):
                raise ValueError('metric names must be non-empty and cannot start with monitor/')
            if not isinstance(value, (int, float)) or isinstance(value, bool):
                raise ValueError('only numeric scalar metrics are supported')
            if math.isfinite(value):
                finite[key] = value
            else:
                nonfinite[key] = 'nan' if math.isnan(value) else ('inf' if value > 0 else '-inf')
        result = self._append({'type': 'metric', 'id': uuid.uuid4().hex, 'step': step, 'produced_unix': time.time(), 'metrics': finite, 'nonfinite': nonfinite})
        if result:
            self.last_step = step if self.last_step is None else max(self.last_step, step)
        return result

    def finish(self, outcome='completed'):
        if not self.enabled or self.closed:
            return False
        if outcome not in ('completed', 'failed', 'interrupted', 'unknown'):
            raise ValueError('unsupported outcome')
        record = {'type': 'outcome', 'outcome': outcome, 'produced_unix': time.time()}
        if self.last_step is not None:
            # The uploader logs the outcome at this step.
            record['step'] = self.last_step
        result = self._append(record, flush=True)
        self.close()
        return result

    def close(self):
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None
        self.closed = True
