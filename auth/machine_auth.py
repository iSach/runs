#!/usr/bin/env python3
"""Loopback-only authorization check for a Trackio SDK credential.

This is an isolated prototype. A reverse proxy must enforce its result for
every request to the machine hostname. It does not proxy requests itself.
"""
import argparse
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit


class AuthServer(ThreadingHTTPServer):
    def __init__(self, address, token_file):
        self.token_file = Path(token_file)
        super().__init__(address, Handler)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        allowed = False
        # Caddy's rewrite preserves the original request query string.
        if urlsplit(self.path).path == '/verify':
            supplied = self.headers.get_all('X-Trackio-Write-Token', [])
            if len(supplied) == 1:
                try:
                    candidate = supplied[0].encode('ascii')
                    expected = self.server.token_file.read_bytes().strip()
                    allowed = bool(expected) and bool(candidate) and hmac.compare_digest(candidate, expected)
                except (OSError, UnicodeEncodeError):
                    pass
        self.send_response(204 if allowed else 403)
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', '0')
        self.end_headers()

    def log_message(self, format, *args):
        # Never emit credentials or request URLs to service logs.
        pass


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--token-file', required=True)
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=19092)
    args = parser.parse_args()
    AuthServer((args.host, args.port), args.token_file).serve_forever()


if __name__ == '__main__':
    main()
