#!/usr/bin/env python3
"""Check public staging routes for accidental anonymous data disclosure."""
import socket
from pathlib import Path

import httpx

ROOT = Path('/home/sach/track')
BROWSER = 'https://runs.isach.be'
INGEST = 'https://ingest.runs.isach.be'
TOKEN = (ROOT / 'data/staging/secrets/write-token').read_text().strip()

with httpx.Client(timeout=10, follow_redirects=False, trust_env=False) as client:
    authorized = {'X-Trackio-Write-Token': TOKEN}
    metric = client.post(INGEST + '/api/get_metric_values', headers=authorized, json={'args': ['slurm-smoke', 'flatiron-7392281', 'preview'], 'kwargs': {}})
    metric.raise_for_status()
    media = ROOT / 'data/staging/server/media' / metric.json()['data'][0]['value']['file_path']
    private_paths = [('/', None), ('/api/get_all_projects', {'args': [], 'kwargs': {}}), ('/file', None)]
    for path, payload in private_paths:
        kwargs = {'params': {'path': str(media)}} if path == '/file' else {}
        response = client.post(BROWSER + path, json=payload, **kwargs) if payload is not None else client.get(BROWSER + path, **kwargs)
        if response.status_code not in (301, 302, 303, 401, 403) or response.content.startswith(b'\x89PNG'):
            raise RuntimeError(f'anonymous browser request to {path} returned HTTP {response.status_code} or media bytes')
    spoofed = {'Remote-User': 'sach', 'X-Forwarded-User': 'sach', 'X-Forwarded-For': '127.0.0.1', 'Cookie': 'authelia_session=not-valid'}
    response = client.get(BROWSER + '/', headers=spoofed)
    if response.status_code not in (301, 302, 303, 401, 403):
        raise RuntimeError('spoofed browser headers were accepted')
    for headers in ({}, {'X-Trackio-Write-Token': ''}, {'X-Trackio-Write-Token': 'wrong'}):
        response = client.get(INGEST + '/file', headers=headers, params={'path': str(media)})
        if response.status_code != 403:
            raise RuntimeError('invalid machine credential was accepted')
    response = client.get(INGEST + '/file', headers=authorized, params={'path': str(media)})
    if response.status_code != 200 or not response.content.startswith(b'\x89PNG\r\n\x1a\n'):
        raise RuntimeError('authorized machine could not read test media')
    print('PASS: anonymous dashboard, API, media, spoofed identity and invalid machine credentials were rejected; authorized media worked')

with socket.socket() as sock:
    sock.settimeout(3)
    address = socket.getaddrinfo('runs.isach.be', 17860, socket.AF_INET, socket.SOCK_STREAM)[0][4]
    if sock.connect_ex(address) == 0:
        raise RuntimeError('internal Trackio port was externally reachable')
print('PASS: internal Trackio port was not reachable through the server public address from this host')
