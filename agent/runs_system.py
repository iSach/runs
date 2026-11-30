"""CPU, RAM and GPU samples for a TrainingRun; the producer uses the stdlib only.

A background thread samples every `interval` seconds (default 10) and appends
one record to `system.jsonl` beside the scalar journal:

- CPU: utilisation of the cores this process may run on (the Slurm allocation),
  read from /proc/stat.
- RAM: the job's memory cgroup when it has a limit, else the whole node
  (/proc/meminfo).
- GPU: `nvidia-smi`, restricted to CUDA_VISIBLE_DEVICES when it is set.

Key names match Trackio's own monitors (`cpu/utilization`, `memory/percent`,
`gpu/{i}/utilization`, ...), so the viewer reads them unchanged. Anything that
cannot be read is left out, never reported as zero. The uploader sends records
with `bulk_log_system` under a stable log ID and advances its checkpoint only
after the server returns exactly those rows.
"""
import fcntl
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import threading
import time
import uuid

MAX_RECORD = 256*1024          # the uploader's record reader limit
MAX_MANIFEST = 64*1024*1024    # about two weeks at 10 s with 8 GPUs
BATCH = 200                    # records per upload request
GIB = 1024**3

GPU_FIELDS = ('index', 'uuid', 'utilization.gpu', 'utilization.memory', 'memory.used', 'memory.total',
              'temperature.gpu', 'power.draw', 'power.limit')
# Renamed from clocks_throttle_reasons to clocks_event_reasons in newer drivers.
THROTTLE = (('thermal', 'sw_thermal_slowdown'), ('power', 'sw_power_cap'), ('hw_slowdown', 'hw_slowdown'))


def _number(text):
    try:
        value = float(text)
    except (TypeError, ValueError):
        return None   # '[N/A]', '[Not Supported]', ...
    return value if math.isfinite(value) else None


# ---------- CPU ----------
def _cpu_times():
    """{cpu index: (busy, total)} jiffies for the cores this process may use."""
    try:
        allowed = os.sched_getaffinity(0)
    except (AttributeError, OSError):
        allowed = None
    times = {}
    with open('/proc/stat') as file:
        for line in file:
            name, *fields = line.split()
            if not name.startswith('cpu') or name == 'cpu':
                continue
            index = int(name[3:])
            if allowed is not None and index not in allowed:
                continue
            values = [int(v) for v in fields[:8]]
            idle = values[3] + (values[4] if len(values) > 4 else 0)   # idle + iowait
            times[index] = (sum(values) - idle, sum(values))
    return times


def cpu_utilization(before, after):
    busy = sum(after[i][0] - before[i][0] for i in after if i in before)
    total = sum(after[i][1] - before[i][1] for i in after if i in before)
    return None if total <= 0 else max(0.0, min(100.0, 100 * busy / total))


# ---------- RAM ----------
def _read(path):
    try:
        return Path(path).read_text().strip()
    except OSError:
        return None


def _cgroup_memory(root='/sys/fs/cgroup', proc_cgroup='/proc/self/cgroup'):
    """(used, limit) bytes of the nearest memory cgroup with a limit, or None."""
    text = _read(proc_cgroup)
    if not text:
        return None
    for line in text.splitlines():
        _, controllers, path = line.split(':', 2)
        if controllers == '':                                   # cgroup v2
            base, used_name, limit_name = Path(root), 'memory.current', 'memory.max'
        elif 'memory' in controllers.split(','):                # cgroup v1
            base, used_name, limit_name = Path(root)/'memory', 'memory.usage_in_bytes', 'memory.limit_in_bytes'
        else:
            continue
        directory = base/path.lstrip('/')
        while True:
            limit, used = _read(directory/limit_name), _read(directory/used_name)
            if limit and used and limit.isdigit() and used.isdigit() and 0 < int(limit) < 2**60:
                return int(used), int(limit)
            if directory == base or base not in directory.parents:
                break
            directory = directory.parent
    return None


def _node_memory(meminfo='/proc/meminfo'):
    values = {}
    for line in (_read(meminfo) or '').splitlines():
        name, _, rest = line.partition(':')
        if rest.split():
            values[name] = int(rest.split()[0]) * 1024
    if 'MemTotal' not in values or 'MemAvailable' not in values:
        return None
    return values['MemTotal'] - values['MemAvailable'], values['MemTotal']


def memory_metrics():
    found = _cgroup_memory() or _node_memory()
    if not found:
        return {}
    used, total = found
    return {'memory/used': used / GIB, 'memory/total': total / GIB, 'memory/percent': 100 * used / total}


# ---------- GPU ----------
def visible_gpus(rows, visible=None):
    """Keep the GPUs this job sees, numbered as CUDA numbers them (0, 1, ...)."""
    if visible is None:
        visible = os.environ.get('CUDA_VISIBLE_DEVICES')
    if visible is None:
        return rows
    tokens = [part.strip() for part in visible.split(',') if part.strip()]
    picked = []
    for token in tokens:
        match = next((row for row in rows if row['index'] == token
                      or (token.startswith(('GPU-', 'MIG-')) and row['uuid'].startswith(token))), None)
        if match is not None:
            picked.append(match)
    if len(picked) < len(tokens) and all(token.isdigit() for token in tokens) and len(rows) == len(tokens):
        # A Slurm device cgroup can make nvidia-smi list only (and renumber) this job's GPUs.
        return rows
    return picked


class GpuReader:
    def __init__(self, command=None):
        self.command = command or shutil.which('nvidia-smi')
        self.throttle_prefix = 'unknown'

    def _query(self, fields):
        result = subprocess.run([self.command, '--query-gpu=' + ','.join(fields), '--format=csv,noheader,nounits'],
                                capture_output=True, text=True, timeout=5, stdin=subprocess.DEVNULL)
        if result.returncode != 0:
            return None
        return [[cell.strip() for cell in line.split(',')] for line in result.stdout.splitlines() if line.strip()]

    def read(self):
        if not self.command:
            return {}
        try:
            lines = self._query(GPU_FIELDS)
        except (OSError, subprocess.SubprocessError):
            lines = None
        if not lines:
            return {}
        rows = [dict(zip(GPU_FIELDS, line)) for line in lines if len(line) == len(GPU_FIELDS)]
        throttles = self._throttles()
        metrics, utils, used = {}, [], []
        for logical, row in enumerate(visible_gpus(rows)):
            prefix = f'gpu/{logical}'
            util, mem_util = _number(row['utilization.gpu']), _number(row['utilization.memory'])
            mem_used, mem_total = _number(row['memory.used']), _number(row['memory.total'])
            for key, value in (('utilization', util), ('memory_utilization', mem_util),
                               ('allocated_memory', None if mem_used is None else mem_used / 1024),
                               ('total_memory', None if mem_total is None else mem_total / 1024),
                               ('temp', _number(row['temperature.gpu'])),
                               ('power', _number(row['power.draw'])), ('power_limit', _number(row['power.limit']))):
                if value is not None:
                    metrics[f'{prefix}/{key}'] = value
            if mem_used is not None and mem_total:
                metrics[f'{prefix}/memory_usage'] = mem_used / mem_total
            for name, active in throttles.get(row['uuid'], {}).items():
                metrics[f'{prefix}/throttle_{name}'] = active
            if util is not None:
                utils.append(util)
            if mem_used is not None:
                used.append(mem_used / 1024)
        if utils:
            metrics['gpu/mean_utilization'] = sum(utils) / len(utils)
        if used:
            metrics['gpu/total_allocated_memory'] = sum(used)
        return metrics

    def _throttles(self):
        """{uuid: {name: 0|1}}; skipped for good once the driver supports neither field name."""
        if self.throttle_prefix is None:
            return {}
        prefixes = ('clocks_event_reasons', 'clocks_throttle_reasons') if self.throttle_prefix == 'unknown' else (self.throttle_prefix,)
        for prefix in prefixes:
            try:
                lines = self._query(['uuid'] + [f'{prefix}.{field}' for _, field in THROTTLE])
            except (OSError, subprocess.SubprocessError):
                return {}
            if lines is not None:
                self.throttle_prefix = prefix
                return {line[0]: {name: int(value == 'Active') for (name, _), value in zip(THROTTLE, line[1:])
                                  if value in ('Active', 'Not Active')} for line in lines}
        self.throttle_prefix = None
        return {}


# ---------- sampler ----------
class SystemSampler:
    """Daemon thread appending samples to system.jsonl until stop()."""

    def __init__(self, directory, *, interval=10.0, on_error=None, gpu=None):
        if isinstance(interval, bool) or not isinstance(interval, (int, float)) or not .1 <= interval <= 3600:
            raise ValueError('system_interval must be between 0.1 and 3600 seconds, or None to disable')
        self.path = Path(directory)/'system.jsonl'
        self.interval = float(interval)
        self.on_error = on_error
        self.gpu = gpu or GpuReader()
        self.error = None
        self.count = 0
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, name='runs-system-sampler', daemon=True)

    def start(self):
        self._thread.start()
        return self

    def stop(self, timeout=2.0):
        self._stop.set()
        if self._thread.is_alive():
            self._thread.join(timeout)

    def sample(self, before):
        """One record's metrics; `before` holds the previous CPU counters."""
        metrics = {}
        try:
            after = _cpu_times()
            value = cpu_utilization(before, after) if before else None
            if value is not None:
                metrics['cpu/utilization'] = value
            metrics['cpu/count_allowed'] = len(after)
        except (OSError, ValueError):
            after = None
        try:
            metrics.update(memory_metrics())
        except (OSError, ValueError):
            pass
        metrics.update(self.gpu.read())
        return metrics, after

    def _loop(self):
        try:
            before = _cpu_times()
        except (OSError, ValueError):
            before = None
        while not self._stop.wait(self.interval):
            try:
                metrics, before = self.sample(before)
                if metrics and not self.append(metrics):
                    return
            except Exception as exc:   # sampling must never disturb training
                self._failed('system sampling stopped: ' + type(exc).__name__)
                return

    def append(self, metrics, produced=None):
        record = {'type': 'system', 'schema_version': 1, 'id': uuid.uuid4().hex,
                  'produced_unix': time.time() if produced is None else produced,
                  'metrics': {key: float(f'{value:.6g}') for key, value in metrics.items()}}
        line = json.dumps(record, allow_nan=False, separators=(',', ':')).encode()+b'\n'
        try:
            if len(line) > MAX_RECORD:
                raise ValueError('system record too large')
            if self.path.exists() and self.path.stat().st_size + len(line) > MAX_MANIFEST:
                self._failed('system sample budget reached; sampling stopped')
                return False
            fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            with os.fdopen(fd, 'ab') as file:
                file.write(line); file.flush(); os.fsync(file.fileno())
        except (OSError, ValueError) as exc:
            self._failed('system samples not recorded: ' + type(exc).__name__)
            return False
        self.count += 1
        return True

    def _failed(self, message):
        if self.error is None:
            self.error = message
            if self.on_error:
                self.on_error(message)


# ---------- upload ----------
def system_pending(directory):
    directory = Path(directory)
    manifest = directory/'system.jsonl'
    if not manifest.exists():
        return False
    try:
        return json.loads((directory/'system-checkpoint.json').read_text())['offset'] < _complete_size(manifest)
    except (OSError, ValueError, KeyError):
        return True


def _complete_size(manifest):
    """Bytes up to the last newline; a sample being written is not yet pending."""
    with manifest.open('rb') as file:
        size = file.seek(0, 2)
        if not size:
            return 0
        file.seek(max(0, size - MAX_RECORD))
        tail = file.read()
        return size - len(tail) + tail.rfind(b'\n') + 1


def timestamp(unix):
    from datetime import datetime, timezone
    return datetime.fromtimestamp(unix, timezone.utc).isoformat()


def upload_system(directory, url, token, *, after_send=None, batch=BATCH):
    # Keep the producer independent of httpx.
    import httpx
    from client.replay import api
    from client.upload_journal import _checkpoint, _record

    directory = Path(directory)
    manifest = directory/'system.jsonl'
    if not manifest.exists():
        return 0
    with (directory/'.system-upload.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with (directory/'events.jsonl').open() as file:
            header = json.loads(file.readline())
        if header['destination'] != url:
            raise RuntimeError('system sample destination mismatch')
        attempt = header['attempt_id']
        uuid.UUID(attempt)
        checkpoint = directory/'system-checkpoint.json'
        position = 0
        if checkpoint.exists():
            saved = json.loads(checkpoint.read_text())
            if saved['attempt_id'] != attempt or not isinstance(saved['offset'], int) or not 0 <= saved['offset'] <= manifest.stat().st_size:
                raise RuntimeError('invalid system sample checkpoint')
            position = saved['offset']
        records, end = [], position
        with manifest.open('rb') as file:
            file.seek(position)
            while len(records) < batch:
                record = _record(file)
                if record is None:
                    break
                if record.get('type') != 'system' or record.get('schema_version') != 1 or not isinstance(record.get('metrics'), dict):
                    raise RuntimeError('unsupported system sample record')
                uuid.UUID(record['id'])
                records.append(record)
                end = file.tell()
        if not records:
            return 0
        expected_config = dict(header['config'])
        expected_config['trackio_monitor'] = {key: header[key] for key in ('logical_run_id', 'attempt_id', 'created_unix')}
        logs = [{'project': header['project'], 'run': header['name'], 'run_id': attempt,
                 'log_id': uuid.UUID(record['id']).hex, 'timestamp': timestamp(record['produced_unix']),
                 'metrics': record['metrics']} for record in records]
        with httpx.Client(timeout=httpx.Timeout(connect=10, read=60, write=60, pool=10), trust_env=False) as client:
            config = api(client, url, token, 'get_run_configs', header['project']).get(attempt)
            if config is None:
                return 0  # The scalar uploader establishes the run identity first.
            if config != expected_config:
                raise RuntimeError('system sample attempt configuration conflict')
            api(client, url, token, 'bulk_log_system', logs=logs, hf_token=None)
            if after_send:
                after_send()
            ids = {log['log_id']: log for log in logs}
            query = 'SELECT log_id, run_id, metrics FROM system_metrics WHERE log_id IN (' + ','.join(f"'{key}'" for key in ids) + ')'
            deadline = time.monotonic()+15
            while True:
                rows = api(client, url, token, 'query_project', header['project'], query)['rows']
                found = {row['log_id']: row for row in rows}
                if len(rows) == len(ids) and all(key in found and found[key]['run_id'] == attempt
                                                 and json.loads(found[key]['metrics']) == log['metrics'] for key, log in ids.items()):
                    break
                if time.monotonic() > deadline:
                    raise RuntimeError('server did not confirm the system samples')
                time.sleep(.2)
        _checkpoint(checkpoint, attempt, end)
        return len(records)
