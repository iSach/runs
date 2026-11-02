#!/usr/bin/env python3
"""Record the exact clean source revision and local staging dependencies."""
import hashlib
import importlib.metadata
import json
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path('/home/sach/track')
OUT = ROOT / 'data/staging/deployment-manifest.json'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def tree_sha(directory):
    digest = hashlib.sha256()
    for path in sorted(p for p in directory.rglob('*') if p.is_file()):
        digest.update(path.relative_to(directory).as_posix().encode() + b'\0')
        digest.update(bytes.fromhex(sha(path)))
    return digest.hexdigest()


def main():
    state = subprocess.check_output(['git', 'status', '--porcelain', '--untracked-files=all'], cwd=ROOT, text=True)
    if state:
        raise RuntimeError('source tree is not clean; record a revision before writing the manifest')
    revision = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
    packages = {dist.metadata['Name']: dist.version for dist in importlib.metadata.distributions() if dist.metadata.get('Name')}
    manifest = {
        'created_at_utc': datetime.now(timezone.utc).isoformat(),
        'stage': 'synthetic-only',
        'source_revision': revision,
        'frontend_index_sha256': sha(ROOT / 'frontend/trackio-0.44.0/dist/index.html'),
        'frontend_tree_sha256': tree_sha(ROOT / 'frontend/trackio-0.44.0/dist'),
        'frontend_lock_sha256': sha(ROOT / 'frontend/trackio-0.44.0/package-lock.json'),
        'python_requirements_sha256': sha(ROOT / 'requirements-evaluation.txt'),
        'python_packages': dict(sorted(packages.items())),
        'container_images': {
            'authelia': 'authelia/authelia@sha256:bd97cff4fcbf715b5ff1f9ae286afbe6033afce385302520b0368122d43a6f54',
            'redis': 'redis@sha256:489a769e0a54dc245896132a15c72d2bc7296719954da99398f43a3877e5f8eb',
        },
    }
    fd = os.open(OUT, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w') as file:
        json.dump(manifest, file, indent=2, sort_keys=True)
        file.write('\n')
    OUT.chmod(0o600)
    print('Recorded the clean source revision and dependency manifest for synthetic staging')


if __name__ == '__main__':
    main()
