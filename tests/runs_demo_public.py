#!/usr/bin/env python3
"""Public checks for https://demo.runs.isach.be: the showcase works for anyone,
exposes only static demo files, and the private dashboard stays private."""
import os
import time

import httpx

# RUNS_DEMO_URL lets the same checks run against a local copy of the site block.
DEMO, PRIVATE = os.environ.get('RUNS_DEMO_URL', 'https://demo.runs.isach.be'), 'https://runs.isach.be'


def main():
    with httpx.Client(timeout=15, follow_redirects=False, trust_env=False) as client:
        for attempt in range(20):  # the certificate may take a few seconds on first install
            try:
                response = client.get(DEMO + '/')
                break
            except httpx.HTTPError:
                if attempt == 19:
                    raise
                time.sleep(3)
        assert response.status_code == 302 and response.headers['location'].endswith('/?demo=1'), (response.status_code, response.headers.get('location'))
        page = client.get(DEMO + '/?demo=1')
        assert page.status_code == 200 and '<title>Runs</title>' in page.text
        assert page.headers.get('cache-control') == 'no-cache' and 'frame-ancestors' in page.headers.get('content-security-policy', '')
        for path in ('/js/live/main.js', '/js/live/showcase.js', '/styles/live.css', '/runs.config.json', '/fixtures/showcase/fluid/vorticity-0.png'):
            assert client.get(DEMO + path).status_code == 200, path
        # Nothing beyond the static showcase: no API, files, fonts, other fixtures or old pages.
        for path in ('/api/get_all_projects', '/file?path=/etc/hostname', '/fonts/BerkeleyMono-Regular.woff2', '/fixtures/demo.json', '/classic.html', '/scripts/generate_showcase_media.py', '/fonts/.gitignore', '/js/'):
            assert client.get(DEMO + path).status_code == 404, path
        assert client.post(DEMO + '/api/get_all_projects', json={}).status_code == 404
        assert client.post(DEMO + '/', json={}).status_code == 404
        # The private dashboard and its API still require a sign-in.
        for path in ('/', '/js/live/main.js', '/classic.html'):
            assert client.get(PRIVATE + path).status_code in (301, 302, 303, 401, 403), path
        assert client.post(PRIVATE + '/api/get_all_projects', json={}).status_code in (301, 302, 303, 401, 403)
    print('PASS: public demo serves only static showcase files; private dashboard still requires sign-in')


if __name__ == '__main__':
    main()
