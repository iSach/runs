#!/usr/bin/env python3
"""Measure Trackio behavior with a deliberately unreachable loopback server."""
import os
import json
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx

with tempfile.TemporaryDirectory(prefix="trackio-offline-") as tmp:
    # Retain the socket without listening, so the port cannot be reused during the test.
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        env = os.environ.copy()
        for name in ("TRACKIO_SPACE_ID", "TRACKIO_SERVER_URL", "TRACKIO_DIR"):
            env.pop(name, None)
        env.update(TRACKIO_DIR=str(Path(tmp) / "client"), TRACKIO_WRITE_TOKEN="disposable-test-token", TRACKIO_SERVER_URL=f"http://127.0.0.1:{sock.getsockname()[1]}")
        producer = """
import time, trackio
from trackio.sqlite_storage import SQLiteStorage
t = time.monotonic()
trackio.init(project='offline', name='smoke', config={'experiment_tag': 'offline-fixture'}, auto_log_cpu=False, auto_log_gpu=False)
print('init_seconds', round(time.monotonic()-t, 3), flush=True)
trackio.log({'loss': 0.5}, step=0)
t = time.monotonic()
trackio.finish()
print('finish_seconds', round(time.monotonic()-t, 3), flush=True)
print('pending', SQLiteStorage.has_pending_data('offline'), flush=True)
configs = SQLiteStorage.get_all_run_configs('offline')
print('original_config_saved_locally', any(c.get('experiment_tag') == 'offline-fixture' for c in configs.values()), flush=True)
"""
        try:
            result = subprocess.run([sys.executable, "-c", producer], env=env, capture_output=True, text=True, timeout=45)
        except subprocess.TimeoutExpired as exc:
            print("FAIL: initialization or shutdown exceeded 45 seconds")
            raise SystemExit(1) from exc
        print(result.stdout)
        if result.returncode or "pending True" not in result.stdout:
            print(result.stderr, file=sys.stderr)
            raise SystemExit("offline test did not establish pending local data")
    server_env = env.copy()
    server_env["TRACKIO_DIR"] = str(Path(tmp) / "server")
    server_env.pop("TRACKIO_SERVER_URL", None)
    port = env["TRACKIO_SERVER_URL"].rsplit(":", 1)[1]
    launcher = "import trackio,sys; trackio.show(host='127.0.0.1',server_port=int(sys.argv[1]),open_browser=False,share=False,block_thread=True,mcp_server=False)"
    server = subprocess.Popen([sys.executable, "-c", launcher, port], env=server_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(150):
            try:
                if httpx.get(env["TRACKIO_SERVER_URL"] + "/version", timeout=0.5).is_success:
                    break
            except httpx.HTTPError:
                pass
            if server.poll() is not None:
                raise RuntimeError("server exited before becoming ready")
            time.sleep(0.1)
        else:
            raise RuntimeError("server did not become ready")
        explicit_probe = "--probe-explicit-replay" in sys.argv[1:]
        if explicit_probe:
            # Simulate an interruption after the server accepted a batch but
            # before the client clears it, then retry the exact same records.
            token_file = Path(tmp) / 'token'
            token_file.write_text('disposable-test-token')
            with sqlite3.connect(Path(env['TRACKIO_DIR']) / 'offline.db') as db:
                run_id, run_name = db.execute('SELECT run_id, run_name FROM metrics WHERE space_id IS NOT NULL LIMIT 1').fetchone()
                original_config = json.loads(db.execute('SELECT config FROM configs WHERE run_id=?', (run_id,)).fetchone()[0])
            headers = {'X-Trackio-Write-Token': 'disposable-test-token'}
            def put_config(config, log_id):
                entry = {'project': 'offline', 'run': run_name, 'run_id': run_id, 'step': 0, 'metrics': {'test_marker': 1}, 'log_id': log_id, 'config': config}
                response = httpx.post(env['TRACKIO_SERVER_URL'] + '/api/bulk_log', headers=headers, json={'args': [], 'kwargs': {'logs': [entry], 'hf_token': None}}, timeout=10)
                response.raise_for_status()
                if response.json().get('error'):
                    raise RuntimeError('could not prepare conflicting synthetic configuration')
            put_config({'experiment_tag': 'newer-config'}, 'a' * 32)
            arguments = [sys.executable, 'client/replay.py', '--directory', env['TRACKIO_DIR'], '--project', 'offline', '--url', env['TRACKIO_SERVER_URL'], '--token-file', str(token_file), '--execute', '--allow-http-loopback']
            conflict = subprocess.run(arguments, env=env, capture_output=True, text=True, timeout=30)
            if conflict.returncode == 0 or 'different run configuration' not in conflict.stderr:
                raise RuntimeError('replay did not reject a conflicting remote configuration')
            with sqlite3.connect(Path(env['TRACKIO_DIR']) / 'offline.db') as db:
                if db.execute('SELECT COUNT(*) FROM metrics WHERE space_id IS NOT NULL').fetchone()[0] != 1:
                    raise RuntimeError('configuration conflict changed the local buffer')
            print('PASS: conflicting server configuration was preserved and local data retained')
            put_config(original_config, 'b' * 32)
            worker = "from client.replay import replay; import os; from pathlib import Path; replay(Path(os.environ['TRACKIO_DIR']),'offline',os.environ['TRACKIO_SERVER_URL'],os.environ['TRACKIO_WRITE_TOKEN'],True,lambda: (_ for _ in ()).throw(RuntimeError('simulated interruption')))"
            first = subprocess.run([sys.executable, '-c', worker], env=env, capture_output=True, text=True, timeout=30)
            if first.returncode == 0 or 'simulated interruption' not in first.stderr:
                raise RuntimeError('could not simulate interruption after server acceptance: ' + first.stderr[-1000:])
            recovered = subprocess.run(arguments, env=env, capture_output=True, text=True, timeout=30)
            if recovered.returncode:
                raise RuntimeError('explicit replay failed: ' + recovered.stderr[-1500:])
            print(recovered.stdout.strip())
        # This opt-in probe uses an unsupported internal flag to investigate the
        # suspected cause. It is not a recovery tool or a production workaround.
        internal_probe = "--probe-internal-replay" in sys.argv[1:]
        if not explicit_probe:
            retry = "import trackio; r=trackio.init(project='offline',name='recovery-trigger',auto_log_cpu=False,auto_log_gpu=False); "
            if internal_probe:
                retry += "r._has_local_buffer=True; "
            retry += "trackio.log({'probe':1},step=0); trackio.finish()"
            subprocess.run([sys.executable, "-c", retry], env=env, capture_output=True, text=True, timeout=90, check=True)
        response = httpx.post(env["TRACKIO_SERVER_URL"] + "/api/get_metric_values", json={"args": ["offline", "smoke", "loss"], "kwargs": {}}, timeout=10)
        response.raise_for_status()
        values = response.json().get("data")
        if not values or not any(point.get("value") == 0.5 for point in values):
            check = "from trackio.sqlite_storage import SQLiteStorage; print(SQLiteStorage.has_pending_data('offline'))"
            pending = subprocess.run([sys.executable, "-c", check], env=env, capture_output=True, text=True, timeout=10, check=True).stdout.strip()
            raise RuntimeError(f"offline metric was not recovered: {values!r}; local pending data remains: {pending}")
        if explicit_probe:
            if len(values) != 1:
                raise RuntimeError(f'retry produced {len(values)} points instead of one')
            configs = httpx.post(env['TRACKIO_SERVER_URL'] + '/api/get_run_configs', json={'args': ['offline'], 'kwargs': {}}, timeout=10).json().get('data')
            if not any(c.get('experiment_tag') == 'offline-fixture' for c in configs.values()):
                raise RuntimeError('explicit replay did not restore configuration')
            check = "from trackio.sqlite_storage import SQLiteStorage; print(SQLiteStorage.has_pending_data('offline'))"
            pending = subprocess.run([sys.executable, '-c', check], env=env, capture_output=True, text=True, timeout=10, check=True).stdout.strip()
            if pending != 'False':
                raise RuntimeError('confirmed records were not cleared from the pending queue')
            print('PASS: scalar and configuration recovered once after a simulated interruption')
        elif internal_probe:
            print("OBSERVED: experimental internal-flag probe replayed this one metric; this is not a supported fix")
            config_response = httpx.post(env["TRACKIO_SERVER_URL"] + "/api/get_run_configs", json={"args": ["offline"], "kwargs": {}}, timeout=10)
            config_response.raise_for_status()
            configs = config_response.json().get("data")
            found = any(isinstance(config, dict) and config.get('experiment_tag') == 'offline-fixture' for config in (configs or {}).values())
            print('Original offline run configuration recovered:', found)
            if not found:
                raise RuntimeError('replayed metric did not restore the original run configuration')
        else:
            print("PASS: a later initialization replayed the offline metric")
    finally:
        server.terminate()
        try:
            server.wait(timeout=10)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait()
