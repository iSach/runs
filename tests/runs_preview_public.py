#!/usr/bin/env python3
"""Read-only public privacy checks for the Runs demo preview."""
import httpx

BASE = 'https://runs.isach.be'
with httpx.Client(timeout=15, follow_redirects=False, trust_env=False) as client:
    for path in ('/preview/', '/preview/?demo=1', '/preview/fixtures/demo.json', '/preview/js/main.js', '/', '/js/live/main.js', '/classic.html', '/runs.config.json'):
        response = client.get(BASE + path)
        if response.status_code not in (301, 302, 303, 401, 403):
            raise RuntimeError(f'Anonymous access was not rejected for {path}: {response.status_code}')
    response = client.post(BASE + '/api/get_all_projects', json={})
    if response.status_code not in (301, 302, 303, 401, 403):
        raise RuntimeError(f'Anonymous API access was not rejected: {response.status_code}')
    if client.get('https://ingest.runs.isach.be/version', headers={'X-Trackio-Write-Token': 'wrong'}).status_code != 403:
        raise RuntimeError('Incorrect machine credential was not rejected')
    if client.get('https://isach.be/').status_code >= 500:
        raise RuntimeError('Existing website is not healthy')
print('PASS: anonymous preview and dashboard, and incorrect machine credential are denied; existing website responds')
