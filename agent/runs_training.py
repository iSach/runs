"""Local-first training integration. No Trackio init or network in the producer.

Import TrainingRun from a checkout containing agent/ and client/. See
docs/runs-ui/TRAINING.md for recovery and Slurm examples.
"""
import json
import numbers
import os
from pathlib import Path
import re
import subprocess
import sys
import warnings

from client.journal import ScalarJournal

PROJECT = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$')


class TrainingRun:
    def __init__(self, *, project, name, directory, config, destination,
                 token_file=None, cluster=None, metrics=None, primary_metric=None,
                 total_steps=None, logical_run_id=None, resume=None, code_revision=None,
                 rank=None, upload=True, max_bytes=100*1024*1024, uploader_python=None,
                 max_media_file_bytes=256*1024*1024, max_media_bytes=1024**3, system_interval=10,
                 sync_every=1):
        self.process = None
        self.error = None
        self.writer = None
        self.system = None
        self.last_step = 0
        self.enabled = (int(os.environ.get('RANK', os.environ.get('SLURM_PROCID', '0')))
                        if rank is None else rank) == 0
        self.directory = Path(directory).expanduser().resolve()
        self.destination = destination.rstrip('/')
        self.token_file = Path(token_file).expanduser().resolve() if token_file else None
        self.upload = upload and self.token_file is not None
        self.uploader_python = str(uploader_python or sys.executable)
        self.max_media_file_bytes = max_media_file_bytes
        self.max_media_bytes = max_media_bytes
        if any(not isinstance(v, int) or isinstance(v, bool) or v <= 0 for v in (max_media_file_bytes, max_media_bytes)):
            raise ValueError('media budgets must be positive integer byte counts')
        if not self.enabled:
            return
        if not PROJECT.fullmatch(project) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}', name):
            raise ValueError('project and name must use letters, numbers, dots, underscores or hyphens')
        selected = json.loads(json.dumps(config, allow_nan=False))
        if not isinstance(selected, dict) or 'trackio_monitor' in selected:
            raise ValueError('config must be a mapping without the reserved trackio_monitor key')
        meta = dict(selected.get('runs_meta', {}))
        meta.update({'metrics': metrics or meta.get('metrics', {}), 'adapter_version': 1})
        if primary_metric:
            meta['primary_metric'] = primary_metric
        if total_steps is not None:
            meta['total_steps'] = total_steps
        if code_revision:
            selected['code_revision'] = code_revision
        if resume:
            # A new attempt is immutable; link it explicitly to the previous
            # attempt instead of mutating that attempt's Slurm/config identity.
            if not all(key in resume for key in ('project', 'run', 'id', 'step', 'logical_run_id')):
                raise ValueError('resume requires project, run, id, step and logical_run_id')
            if not isinstance(resume['step'], int) or resume['step'] < 0:
                raise ValueError('resume step must be a non-negative integer')
            meta['parent'] = {key: resume[key] for key in ('project', 'run', 'id', 'step')}
            logical_run_id = resume['logical_run_id']
            self.last_step = resume['step']
        selected['runs_meta'] = meta
        job = os.environ.get('SLURM_JOB_ID')
        if job:
            if not cluster:
                raise ValueError('cluster is required inside a Slurm job')
            selected['runs_slurm'] = {'cluster': cluster, 'job_id': job,
                'partition': os.environ.get('SLURM_JOB_PARTITION'),
                'node': os.environ.get('SLURMD_NODENAME'),
                'array_job_id': os.environ.get('SLURM_ARRAY_JOB_ID'),
                'array_task_id': os.environ.get('SLURM_ARRAY_TASK_ID')}
        try:
            self.writer = ScalarJournal(self.directory, project=project, name=name,
                config=selected, destination=self.destination, logical_run_id=logical_run_id,
                rank=0, max_bytes=max_bytes, sync_every=sync_every)
            event = {'_event/attempt': 1, '_attempt/resume_step': self.last_step}
            if job and job.isdigit():
                event['_attempt/job_id'] = int(job)
            self.log(event, step=self.last_step)
            if system_interval is not None:
                # CPU/RAM/GPU samples for the viewer's SYSTEM panel. A sampling
                # problem only warns; it never marks the training record failed.
                from agent.runs_system import SystemSampler
                self.system = SystemSampler(self.directory, interval=system_interval,
                    on_error=lambda message: warnings.warn('Runs: ' + message + '; training continues.', RuntimeWarning)).start()
            self._start_worker()
        except OSError as exc:
            self._fail('local recording unavailable: ' + type(exc).__name__)

    @property
    def identity(self):
        if not self.writer:
            return None
        return {'logical_run_id': self.writer.logical_run_id, 'id': self.writer.attempt_id}

    def _fail(self, message):
        if self.error is None:
            self.error = message
            warnings.warn('Runs: ' + message + '; training continues. Retain the journal.', RuntimeWarning)

    def _start_worker(self):
        if not self.upload or not self.writer or self.writer.closed:
            return
        if self.process is None or self.process.poll() is not None:
            try:
                self.process = subprocess.Popen([self.uploader_python, '-m', 'agent.runs_training_upload',
                    str(self.directory), '--token-file', str(self.token_file),
                    '--parent-pid', str(os.getpid()), '--watch'],
                    cwd=Path(__file__).resolve().parents[1], stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except OSError as exc:
                self._fail('uploader unavailable: ' + type(exc).__name__)

    def log(self, metrics, *, step):
        if not self.enabled or not self.writer:
            return False
        # NumPy scalar types implement these stdlib interfaces. Tensor callers
        # explicitly use .item(), keeping GPU synchronization their decision.
        if isinstance(step, numbers.Integral) and not isinstance(step, bool):
            step = int(step)
        if not isinstance(metrics, dict):
            raise ValueError('metrics must be a non-empty mapping')
        metrics = {key: int(value) if isinstance(value, numbers.Integral) and not isinstance(value, bool)
                   else float(value) if isinstance(value, numbers.Real) and not isinstance(value, bool)
                   else value for key, value in metrics.items()}
        result = self.writer.log(metrics, step=step)
        if not result:
            self._fail(self.writer.error or 'local append failed')
        else:
            self.last_step = step
        self._start_worker()
        return result

    def checkpoint(self, path, *, step):
        """Call only after the trainer has atomically saved a checkpoint."""
        if not self.enabled:
            return False
        if not Path(path).is_file():
            raise ValueError('checkpoint file does not exist')
        return self.log({'_event/ckpt': 1}, step=step)

    def preview(self, *, images, field, step, unit=None, limits=None, error_limits=None, context=None):
        if not self.enabled or not self.writer:
            return False
        try:
            from agent.runs_previews import record_preview
            result = record_preview(self.writer, images=images, field=field, step=step,
                unit=unit, limits=limits, error_limits=error_limits, context=context)
            self._start_worker()
            return result
        except OSError as exc:
            self._fail('preview recording unavailable: ' + type(exc).__name__)
            return False

    def media(self, name, path, *, step, caption=None, metadata=None):
        """Snapshot a named image/GIF/video without encoding or networking.

        True means recorded locally, not yet acknowledged by the server.
        On recording failure, keep the original file and inspect run.error.
        """
        if not self.enabled or not self.writer:
            return False
        try:
            from agent.runs_media import record_media
            if isinstance(step, numbers.Integral) and not isinstance(step, bool):
                step = int(step)
            result = record_media(self.writer, name=name, path=path, step=step, caption=caption,
                metadata=metadata, max_file_bytes=self.max_media_file_bytes, max_total_bytes=self.max_media_bytes)
            self._start_worker()
            return result
        except (OSError, ValueError, TypeError) as exc:
            self._fail('media was not recorded: ' + (str(exc) if isinstance(exc, (ValueError, TypeError)) else type(exc).__name__))
            return False
    def curve(self, name, y, *, step, x=None, x_label=None, y_label=None, x_scale=None, y_scale=None, caption=None):
        """Record a 1-D curve (y over x) at this step, e.g. a spectrum or a profile.

        Log the same name at several steps to scrub through them in the viewer.
        y (and x, when given) are lists or 1-D arrays of up to 5000 numbers; x
        defaults to 0..n-1, non-finite y values become gaps. Scales are
        'linear', 'log' or None (chosen by the viewer). True means recorded
        locally, not yet acknowledged by the server.
        """
        if not self.enabled or not self.writer:
            return False
        try:
            from agent.runs_curves import record_curve
            if isinstance(step, numbers.Integral) and not isinstance(step, bool):
                step = int(step)
            result = record_curve(self.writer, name=name, y=y, x=x, step=step, x_label=x_label, y_label=y_label,
                x_scale=x_scale, y_scale=y_scale, caption=caption)
            self._start_worker()
            return result
        except (OSError, ValueError, TypeError) as exc:
            self._fail('curve was not recorded: ' + (str(exc) if isinstance(exc, (ValueError, TypeError)) else type(exc).__name__))
            return False

    def finish(self, outcome='completed', *, wait_seconds=3):
        if not self.enabled or not self.writer or self.writer.closed:
            return
        if self.system:
            self.system.stop()
        # Start before closing, in case a previous uploader exited unexpectedly.
        self._start_worker()
        if not self.writer.finish(outcome):
            self._fail(self.writer.error or 'outcome append failed')
        if self.process:
            try:
                self.process.wait(timeout=max(0, min(5, wait_seconds)))
            except subprocess.TimeoutExpired:
                self.process.terminate()
                try:
                    self.process.wait(timeout=.5)
                except subprocess.TimeoutExpired:
                    self.process.kill()
            # Upload failure is recoverable and never changes the trainer exit.

    def __enter__(self):
        return self

    def __exit__(self, kind, value, traceback):
        self.finish('interrupted' if kind and issubclass(kind, (KeyboardInterrupt, SystemExit))
                    else 'failed' if kind else 'completed')
        return False
