"""Durable, immutable raster previews using Trackio 0.44's native media API."""
import fcntl
import hashlib
import io
import json
import math
import os
from pathlib import Path
import time
import uuid
from urllib.parse import quote

MAX_IMAGE = 5*1024*1024
MAX_MEDIA = 100*1024*1024
FORMATS = {'.png': 'PNG', '.jpg': 'JPEG', '.jpeg': 'JPEG', '.webp': 'WEBP'}


def _limits(value):
    if value is None:
        return None
    if len(value) != 2 or not all(isinstance(v, (float, int)) and math.isfinite(v) for v in value) or value[0] >= value[1]:
        raise ValueError('scale limits must be two finite increasing values')
    return list(value)


def record_preview(writer, *, images, field, step, unit=None, limits=None, error_limits=None, context=None):
    """Snapshot pre-rendered PNG/JPEG/WebP files; limits describe those exact pixels.

    Use roles reference/prediction/error. A single prediction/composite is also
    supported and is labelled as rendered with unknown scale when omitted.
    """
    if not writer.enabled or writer.closed:
        return False
    if not isinstance(step, int) or isinstance(step, bool) or step < 0 or not isinstance(field, str) or not 1 <= len(field) <= 120:
        raise ValueError('preview requires a field name and non-negative integer step')
    if not images or not set(images) <= {'reference', 'prediction', 'error'}:
        raise ValueError('preview roles are reference, prediction and error')
    from PIL import Image
    assets = writer.directory/'preview-assets'
    assets.mkdir(mode=0o700, exist_ok=True)
    used = sum(path.stat().st_size for path in assets.iterdir() if path.is_file())
    saved = {}
    for role, raw_path in images.items():
        path = Path(raw_path)
        suffix = path.suffix.lower()
        if suffix not in FORMATS or not 0 < path.stat().st_size <= MAX_IMAGE:
            raise ValueError('preview must be a PNG/JPEG/WebP no larger than 5 MiB')
        with path.open('rb') as source:
            data = source.read(MAX_IMAGE+1)
        if not 0 < len(data) <= MAX_IMAGE:
            raise ValueError('preview exceeds the image budget')
        digest = hashlib.sha256(data).hexdigest()
        with Image.open(io.BytesIO(data)) as image:
            if image.format != FORMATS[suffix] or image.width*image.height > 16_000_000:
                raise ValueError('unsupported raster format or size')
            image.verify()
        name = digest + suffix
        target = assets/name
        if not target.exists():
            if used + len(data) > MAX_MEDIA:
                raise OSError('preview storage budget reached')
            temp = assets/('.pending-'+uuid.uuid4().hex)
            with temp.open('xb') as file:
                os.chmod(temp, 0o600)
                file.write(data); file.flush(); os.fsync(file.fileno())
            os.replace(temp, target)
            used += len(data)
        saved[role] = {'asset': name, 'sha256': digest}
    record = {'type': 'preview', 'id': uuid.uuid4().hex, 'step': step, 'field': field,
              'unit': unit, 'limits': _limits(limits), 'error_limits': _limits(error_limits),
              'context': context or {}, 'images': saved, 'produced_unix': time.time()}
    data = json.dumps(record, allow_nan=False, separators=(',', ':')).encode()+b'\n'
    if len(data) > 256*1024:
        raise ValueError('preview metadata too large')
    # The assets and directory must be durable before the referencing record.
    directory_fd = os.open(assets, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory_fd)
    finally:
        os.close(directory_fd)
    path = writer.directory/'previews.jsonl'
    if path.exists() and path.stat().st_size+len(data) > 4*1024*1024:
        raise OSError('preview manifest budget reached')
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        view = memoryview(data)
        while view:
            count = os.write(fd, view)
            if not count:
                raise OSError('short preview append')
            view = view[count:]
        os.fsync(fd)
    finally:
        os.close(fd)
    return True


def previews_pending(directory):
    directory = Path(directory)
    manifest = directory/'previews.jsonl'
    if not manifest.exists():
        return False
    try:
        return json.loads((directory/'preview-checkpoint.json').read_text())['offset'] < manifest.stat().st_size
    except (OSError, KeyError, ValueError):
        return True


def upload_previews(directory, url, token, *, after_send=None):
    # The producer's preview recorder must not require the uploader's network
    # dependencies in the training environment.
    import httpx
    from client.replay import api
    from client.upload_journal import _checkpoint, _record

    directory = Path(directory)
    manifest = directory/'previews.jsonl'
    if not manifest.exists():
        return 0
    with (directory/'.preview-upload.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with (directory/'events.jsonl').open() as header_file:
            header = json.loads(header_file.readline())
        if header['destination'] != url:
            raise RuntimeError('preview destination mismatch')
        attempt, project, name = header['attempt_id'], header['project'], header['name']
        checkpoint = directory/'preview-checkpoint.json'
        position = 0
        if checkpoint.exists():
            saved = json.loads(checkpoint.read_text())
            if saved['attempt_id'] != attempt or not 0 <= saved['offset'] <= manifest.stat().st_size:
                raise RuntimeError('invalid preview checkpoint')
            position = saved['offset']
        with manifest.open('rb') as file:
            file.seek(position)
            record = _record(file)
            if record is None:
                return 0
            end = file.tell()
        # Scalar delivery establishes and verifies this immutable config first.
        with httpx.Client(timeout=httpx.Timeout(10), trust_env=False) as client:
            config = api(client, url, token, 'get_run_configs', project).get(attempt)
            if config is None:
                return 0
            if config.get('trackio_monitor', {}).get('attempt_id') != attempt:
                raise RuntimeError('preview attempt identity conflict')
            root = api(client, url, token, 'get_settings')['media_dir'].rstrip('/')
            canonical_project = ''.join(c for c in project if c.isalnum() or c in '-_') or 'default'
            metrics = {}
            images = {}
            for role, entry in record['images'].items():
                asset = directory/'preview-assets'/entry['asset']
                data = asset.read_bytes()
                if hashlib.sha256(data).hexdigest() != entry['sha256']:
                    raise RuntimeError('local preview changed after recording')
                response = client.post(url+'/api/upload', headers={'X-Trackio-Write-Token': token}, files={'files': (asset.name, data)})
                response.raise_for_status()
                staged = response.json()['paths'][0]
                api(client, url, token, 'bulk_upload_media', uploads=[{'project': project, 'run': name,
                    'run_id': attempt, 'step': record['step'], 'relative_path': None,
                    'uploaded_file': {'path': staged, 'orig_name': asset.name}}], hf_token=None)
                relative = f'{canonical_project}/{name}/{record["step"]}/{asset.name}'
                response = client.get(url+'/file?path='+quote(root+'/'+relative, safe=''), headers={'X-Trackio-Write-Token': token})
                response.raise_for_status()
                if hashlib.sha256(response.content).hexdigest() != entry['sha256']:
                    raise RuntimeError('server did not confirm preview bytes')
                images[role] = {'_type': 'trackio.image', 'file_path': relative, 'caption': record['field']+' · '+role}
                metrics['preview/'+role] = images[role]
            metrics['_runs_preview'] = {key: record[key] for key in ('id','field','unit','limits','error_limits','context','produced_unix')}
            metrics['_runs_preview']['images'] = images
            api(client, url, token, 'bulk_log', logs=[{'project': project, 'run': name, 'run_id': attempt,
                'step': record['step'], 'log_id': record['id'], 'metrics': metrics, 'config': config}], hf_token=None)
            if after_send:
                after_send()
            query = "SELECT metrics FROM metrics WHERE log_id = '"+uuid.UUID(record['id']).hex+"'"
            deadline = time.monotonic()+10
            while True:
                rows = api(client, url, token, 'query_project', project, query)['rows']
                if len(rows) == 1 and json.loads(rows[0]['metrics']) == metrics:
                    break
                if time.monotonic() > deadline:
                    raise RuntimeError('preview event not confirmed')
                time.sleep(.2)
        _checkpoint(checkpoint, attempt, end)
        return 1


def render_fields(directory, reference, prediction):
    """Render two 2-D scalar fields with shared limits; signed error is pred-ref.

    Grayscale values are linear, with 128 as zero on the signed error image.
    Returns files and explicit ranges for TrainingRun.preview(). No resampling.
    """
    import numpy as np
    from PIL import Image
    if np.iscomplexobj(reference) or np.iscomplexobj(prediction):
        raise ValueError('choose a real scalar component for complex fields')
    # Unsigned/integer inputs must not wrap when computing signed residuals.
    reference, prediction = np.asarray(reference,dtype=np.float64), np.asarray(prediction,dtype=np.float64)
    if reference.ndim != 2 or reference.shape != prediction.shape or not all(np.isfinite(a).all() for a in (reference, prediction)):
        raise ValueError('fields must be finite 2-D arrays of the same shape')
    lo, hi = float(min(reference.min(), prediction.min())), float(max(reference.max(), prediction.max()))
    if lo == hi:
        hi = lo+max(abs(lo)*1e-6, 1e-6)
    with np.errstate(over='ignore',invalid='ignore'):
        error = prediction-reference
    if not math.isfinite(hi-lo) or not np.isfinite(error).all():
        raise ValueError('field range is too large for a finite linear scale')
    bound = float(np.abs(error).max()) or 1e-6
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    images = {}
    for role, values, limits in [('reference',reference,(lo,hi)),('prediction',prediction,(lo,hi)),('error',error,(-bound,bound))]:
        pixels = np.rint(np.clip((values-limits[0])/(limits[1]-limits[0]),0,1)*255).astype('uint8')
        path = directory/(role+'.png')
        Image.fromarray(pixels).save(path)
        images[role] = path
    return {'images': images, 'limits': [lo,hi], 'error_limits': [-bound,bound]}
