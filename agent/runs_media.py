"""Durable, named file media for training jobs; producer uses the stdlib only.

Files are copied without transcoding. Native Trackio media references and the
versioned _runs_media envelope retain enough information for a later viewer.
"""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import stat
import time
import uuid

MIB = 1024*1024
MAX_FILE = 256*MIB
MAX_TOTAL = 1024*MIB
MAX_MANIFEST = 16*MIB
FORMATS = {
    '.png': ('image', 'image/png', 'trackio.image'),
    '.jpg': ('image', 'image/jpeg', 'trackio.image'),
    '.jpeg': ('image', 'image/jpeg', 'trackio.image'),
    '.webp': ('image', 'image/webp', 'trackio.image'),
    '.gif': ('animation', 'image/gif', 'trackio.video'),
    '.mp4': ('video', 'video/mp4', 'trackio.video'),
    '.webm': ('video', 'video/webm', 'trackio.video'),
}


def _name(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 200 or value.startswith(('_', 'monitor/')) or value in ('step', 'timestamp') or any(ord(c) < 32 for c in value):
        raise ValueError('media name must be 1–200 characters and cannot use reserved metric names')
    return value


def _signature(suffix, data):
    valid = {
        '.png': data.startswith(b'\x89PNG\r\n\x1a\n'),
        '.jpg': data.startswith(b'\xff\xd8\xff'),
        '.jpeg': data.startswith(b'\xff\xd8\xff'),
        '.webp': data.startswith(b'RIFF') and data[8:12] == b'WEBP',
        '.gif': data[:6] in (b'GIF87a', b'GIF89a'),
        '.mp4': len(data) >= 12 and data[4:8] == b'ftyp',
        '.webm': data.startswith(b'\x1a\x45\xdf\xa3'),
    }.get(suffix, False)
    if not valid:
        raise ValueError('media file header does not match its supported extension')


def record_media(writer, *, name, path, step, caption=None, metadata=None,
                 max_file_bytes=MAX_FILE, max_total_bytes=MAX_TOTAL):
    if not writer.enabled or writer.closed:
        return False
    _name(name)
    if not isinstance(step, int) or isinstance(step, bool) or step < 0:
        raise ValueError('media step must be a non-negative integer')
    if caption is not None and (not isinstance(caption, str) or len(caption) > 4096):
        raise ValueError('caption must be text up to 4096 characters')
    if metadata is not None and not isinstance(metadata, dict):
        raise ValueError('media metadata must be a JSON mapping')
    metadata = json.loads(json.dumps(metadata or {}, allow_nan=False))
    if len(json.dumps(metadata).encode()) > 128*1024:
        raise ValueError('media metadata exceeds 128 KiB')
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix not in FORMATS:
        raise ValueError('supported media: PNG, JPEG, WebP, GIF, MP4 and WebM')
    before = path.stat()
    if not stat.S_ISREG(before.st_mode) or not 0 < before.st_size <= max_file_bytes:
        raise ValueError('media must be a non-empty regular file within the configured size limit')
    assets = writer.directory/'media-assets'
    assets.mkdir(mode=0o700, exist_ok=True)
    temp = assets/('.pending-'+uuid.uuid4().hex)
    digest, size = hashlib.sha256(), 0
    try:
        fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'wb') as target, path.open('rb') as source:
            first = source.read(512)
            _signature(suffix, first)
            chunk = first
            while chunk:
                size += len(chunk)
                if size > max_file_bytes:
                    raise ValueError('media exceeds the configured file size limit')
                digest.update(chunk)
                target.write(chunk)
                chunk = source.read(MIB)
            target.flush(); os.fsync(target.fileno())
            after = os.fstat(source.fileno())
        if (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns) != (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns) or size != before.st_size:
            raise ValueError('media changed while recording; finish writing it before logging')
        asset_name = digest.hexdigest()+suffix
        asset = assets/asset_name
        if not asset.exists():
            used = sum(p.stat().st_size for p in assets.iterdir() if p.is_file() and not p.name.startswith('.'))
            if used+size > max_total_bytes:
                raise OSError('media storage budget reached; retain the original files')
            os.replace(temp, asset)
        directory_fd = os.open(assets, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
        kind, content_type, native_type = FORMATS[suffix]
        record = {'type': 'media', 'schema_version': 1, 'id': uuid.uuid4().hex,
            'name': name, 'step': step, 'caption': caption, 'metadata': metadata,
            'kind': kind, 'content_type': content_type, 'native_type': native_type,
            'filename': path.name, 'asset': asset_name, 'sha256': digest.hexdigest(),
            'size_bytes': size, 'produced_unix': time.time()}
        line = json.dumps(record, allow_nan=False, separators=(',', ':')).encode()+b'\n'
        if len(line) > 256*1024:
            raise ValueError('media record exceeds 256 KiB')
        manifest = writer.directory/'media.jsonl'
        if manifest.exists():
            if manifest.stat().st_size+len(line) > MAX_MANIFEST:
                raise OSError('media manifest budget reached')
            with manifest.open('rb') as existing:
                existing.seek(-1, 2)
                if existing.read(1) != b'\n':
                    raise OSError('incomplete media manifest tail; retain it for recovery')
        fd = os.open(manifest, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, 'ab') as file:
            file.write(line); file.flush(); os.fsync(file.fileno())
        directory_fd = os.open(writer.directory, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
        return True
    finally:
        temp.unlink(missing_ok=True)


def media_pending(directory):
    directory = Path(directory)
    manifest = directory/'media.jsonl'
    if not manifest.exists():
        return False
    try:
        return json.loads((directory/'media-checkpoint.json').read_text())['offset'] < manifest.stat().st_size
    except (OSError, ValueError, KeyError):
        return True


def _hash_file(path):
    digest = hashlib.sha256()
    with path.open('rb') as file:
        for chunk in iter(lambda: file.read(MIB), b''):
            digest.update(chunk)
    return digest.hexdigest()


def upload_media(directory, url, token, *, after_send=None):
    # Keep the producer independent of httpx/Trackio/ffmpeg/Pillow.
    import httpx
    from client.replay import api
    from client.upload_journal import _checkpoint, _record

    directory = Path(directory)
    manifest = directory/'media.jsonl'
    if not manifest.exists():
        return 0
    with (directory/'.media-upload.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with (directory/'events.jsonl').open() as file:
            header = json.loads(file.readline())
        if header['destination'] != url:
            raise RuntimeError('media destination mismatch')
        attempt = header['attempt_id']
        uuid.UUID(attempt)
        checkpoint = directory/'media-checkpoint.json'
        position = 0
        if checkpoint.exists():
            saved = json.loads(checkpoint.read_text())
            if saved['attempt_id'] != attempt or not isinstance(saved['offset'], int) or not 0 <= saved['offset'] <= manifest.stat().st_size:
                raise RuntimeError('invalid media checkpoint')
            position = saved['offset']
        with manifest.open('rb') as file:
            file.seek(position)
            record = _record(file)
            if record is None:
                return 0
            end = file.tell()
        if record.get('type') != 'media' or record.get('schema_version') != 1:
            raise RuntimeError('unsupported media manifest record')
        _name(record['name'])
        identifier = uuid.UUID(record['id']).hex
        suffix = Path(record['asset']).suffix
        if suffix not in FORMATS or record['asset'] != record['sha256']+suffix or len(record['sha256']) != 64 or any(c not in '0123456789abcdef' for c in record['sha256']):
            raise RuntimeError('invalid media asset identity')
        asset = directory/'media-assets'/record['asset']
        if asset.stat().st_size != record['size_bytes'] or _hash_file(asset) != record['sha256']:
            raise RuntimeError('local media changed after recording')
        expected_config = dict(header['config'])
        expected_config['trackio_monitor'] = {key: header[key] for key in ('logical_run_id', 'attempt_id', 'created_unix')}
        headers = {'X-Trackio-Write-Token': token}
        timeout = httpx.Timeout(connect=10, read=60, write=120, pool=10)
        with httpx.Client(timeout=timeout, trust_env=False) as client:
            version = client.get(url+'/version', headers=headers)
            version.raise_for_status()
            if version.json().get('version') != '0.44.0':
                raise RuntimeError('unsupported Trackio media server version')
            config = api(client, url, token, 'get_run_configs', header['project']).get(attempt)
            if config is None:
                return 0  # Scalar uploader establishes the run identity first.
            if config != expected_config:
                raise RuntimeError('media attempt configuration conflict')
            root = api(client, url, token, 'get_settings')['media_dir'].rstrip('/')
            canonical = ''.join(c for c in header['project'] if c.isalnum() or c in '-_') or 'default'
            relative = f'{canonical}/{header["name"]}/{record["step"]}/{record["asset"]}'

            hash_supported = True
            def confirmed_bytes():
                nonlocal hash_supported
                if hash_supported:
                    check = client.get(url+'/api/runs/v1/media-hash', params={'path': relative}, headers=headers)
                    if check.status_code in (404, 405) or (check.is_success and 'application/json' not in check.headers.get('content-type', '')):
                        hash_supported = False
                    else:
                        check.raise_for_status()
                        result = check.json()
                        return result.get('exists') and (result.get('size'), result.get('sha256')) == (record['size_bytes'], record['sha256'])
                with client.stream('GET', url+'/file', params={'path': root+'/'+relative}, headers=headers) as response:
                    if response.status_code == 404:
                        return False
                    response.raise_for_status()
                    digest, size = hashlib.sha256(), 0
                    for chunk in response.iter_bytes(MIB):
                        size += len(chunk)
                        if size > record['size_bytes']:
                            return False
                        digest.update(chunk)
                    return size == record['size_bytes'] and digest.hexdigest() == record['sha256']

            if not confirmed_bytes():
                with asset.open('rb') as file:
                    response = client.post(url+'/api/upload', headers=headers,
                        files={'files': (asset.name, file, record['content_type'])})
                response.raise_for_status()
                staged = response.json()['paths'][0]
                api(client, url, token, 'bulk_upload_media', uploads=[{'project': header['project'],
                    'run': header['name'], 'run_id': attempt, 'step': record['step'], 'relative_path': None,
                    'uploaded_file': {'path': staged, 'orig_name': asset.name}}], hf_token=None)
                if not confirmed_bytes():
                    raise RuntimeError('server did not confirm every media byte')
            descriptor = {'_type': FORMATS[suffix][2], 'file_path': relative, 'caption': record['caption']}
            envelope = {key: record[key] for key in ('schema_version','id','name','kind','content_type','filename','sha256','size_bytes','caption','metadata','produced_unix')}
            envelope['file'] = descriptor
            metrics = {record['name']: descriptor, '_runs_media': envelope}
            api(client, url, token, 'bulk_log', logs=[{'project': header['project'], 'run': header['name'],
                'run_id': attempt, 'step': record['step'], 'log_id': identifier,
                'metrics': metrics, 'config': config}], hf_token=None)
            if after_send:
                after_send()
            query = "SELECT run_id, step, metrics FROM metrics WHERE log_id = '"+identifier+"'"
            deadline = time.monotonic()+15
            while True:
                rows = api(client, url, token, 'query_project', header['project'], query)['rows']
                if len(rows) == 1 and rows[0]['run_id'] == attempt and rows[0]['step'] == record['step'] and json.loads(rows[0]['metrics']) == metrics:
                    break
                if time.monotonic() > deadline:
                    raise RuntimeError('server did not confirm the media event')
                time.sleep(.2)
        _checkpoint(checkpoint, attempt, end)
        return 1
