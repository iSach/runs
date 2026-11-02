#!/usr/bin/env python3
"""Check that experimental recovery refuses unsafe synthetic buffers."""
import os
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    with tempfile.TemporaryDirectory(prefix='trackio-replay-safety-') as tmp:
        root = Path(tmp)
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            url = f'http://127.0.0.1:{sock.getsockname()[1]}'
            token_file = root / 'token'
            token_file.write_text('disposable-token')
            cases = ('unavailable', 'different_destination', 'media', 'missing_config', 'missing_id', 'system_metrics')
            for case in cases:
                directory = root / case
                env = os.environ.copy()
                env['TRACKIO_DIR'] = str(directory)
                env['FIXTURE_URL'] = url
                env['FIXTURE_CASE'] = case
                fixture = '''import os,sqlite3
from trackio.sqlite_storage import SQLiteStorage as S
case=os.environ['FIXTURE_CASE']; url=os.environ['FIXTURE_URL']; project='safety'
metric={'image':{'_type':'trackio.image','file_path':'x.png'}} if case=='media' else {'loss':0.5}
destination=url+'/other' if case=='different_destination' else url
S.bulk_log(project,'smoke',[metric],steps=[0],run_id='run-id',config={'x':1},log_ids=[None if case=='missing_id' else '0123456789abcdef0123456789abcdef'],space_id=destination)
with sqlite3.connect(S.get_project_db_path(project)) as db:
 if case=='missing_config': db.execute('DELETE FROM configs')
 if case=='system_metrics': db.execute("INSERT INTO system_metrics(run_id,run_name,timestamp,metrics,log_id,space_id) VALUES('run-id','smoke','2026-01-01','{}','1234567890abcdef1234567890abcdef',?)",(url,))
'''
                subprocess.run([sys.executable, '-c', fixture], env=env, cwd=ROOT, check=True, capture_output=True, timeout=20)
                result = subprocess.run([sys.executable, 'client/replay.py', '--directory', str(directory), '--project', 'safety', '--url', url, '--token-file', str(token_file), '--execute', '--allow-http-loopback'], env=env, cwd=ROOT, capture_output=True, text=True, timeout=25)
                if result.returncode == 0:
                    raise RuntimeError(f'{case}: unsafe buffer was accepted')
                import sqlite3
                with sqlite3.connect(directory / 'safety.db') as db:
                    count = db.execute('SELECT COUNT(*) FROM metrics WHERE space_id IS NOT NULL').fetchone()[0]
                if count != 1:
                    raise RuntimeError(f'{case}: local pending data changed')
                print(f'PASS: {case} refused; local pending data retained')


if __name__ == '__main__':
    main()
