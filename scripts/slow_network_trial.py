#!/usr/bin/env python3
"""Measure native SDK behavior against a server that accepts but never replies."""
import os
import socketserver
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path


class SlowHandler(socketserver.BaseRequestHandler):
    def handle(self):
        self.request.settimeout(2)
        try:
            self.request.recv(4096)
            time.sleep(50)
        except OSError:
            pass


class SlowServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


def main():
    with tempfile.TemporaryDirectory(prefix='trackio-slow-') as tmp:
        server = SlowServer(('127.0.0.1', 0), SlowHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        env = os.environ.copy()
        env.pop('TRACKIO_SPACE_ID', None)
        env.update(TRACKIO_DIR=str(Path(tmp) / 'client'), TRACKIO_SERVER_URL=f'http://127.0.0.1:{server.server_address[1]}', TRACKIO_WRITE_TOKEN='disposable-slow-test-token')
        code = '''import time,trackio
t=time.monotonic(); trackio.init(project='slow',name='smoke',auto_log_cpu=False,auto_log_gpu=False); print('init_seconds',round(time.monotonic()-t,3),flush=True)
trackio.log({'loss':0.5},step=0); print('logged',flush=True)
t=time.monotonic(); trackio.finish(); print('finish_seconds',round(time.monotonic()-t,3),flush=True)
'''
        producer = subprocess.Popen([sys.executable, '-c', code], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            try:
                stdout, stderr = producer.communicate(timeout=35)
                print('Producer exit code:', producer.returncode)
            except subprocess.TimeoutExpired:
                producer.kill()
                stdout, stderr = producer.communicate()
                print('OBSERVED: native producer exceeded the 35-second wait budget and was stopped')
            for line in stdout.splitlines():
                if line.startswith(('init_seconds', 'logged', 'finish_seconds')):
                    print(line)
            database = Path(tmp) / 'client/slow.db'
            if database.exists():
                with sqlite3.connect(database) as connection:
                    count = connection.execute('SELECT COUNT(*) FROM metrics WHERE space_id IS NOT NULL').fetchone()[0]
                print('Pending scalar records after process exit:', count)
            else:
                print('No client SQLite database was created before exit')
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)


if __name__ == '__main__':
    main()
