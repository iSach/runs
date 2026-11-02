#!/usr/bin/env python3
"""Run a disposable loopback-only Trackio SDK and privacy smoke test."""
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx


def main():
    with tempfile.TemporaryDirectory(prefix="trackio-trial-") as tmp:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        url = f"http://127.0.0.1:{port}"
        env = os.environ.copy()
        for name in ("TRACKIO_SPACE_ID", "TRACKIO_SERVER_URL", "TRACKIO_DIR"):
            env.pop(name, None)
        env.update(TRACKIO_DIR=str(Path(tmp) / "server"), TRACKIO_WRITE_TOKEN="disposable-test-token")
        launcher = "import trackio; trackio.show(host='127.0.0.1', server_port=int(__import__('sys').argv[1]), open_browser=False, share=False, block_thread=True, mcp_server=False)"
        server = subprocess.Popen([sys.executable, "-c", launcher, str(port)], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(150):
                if server.poll() is not None:
                    raise RuntimeError("server exited before becoming ready")
                try:
                    if httpx.get(url + "/version", timeout=0.5).is_success:
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(0.1)
            else:
                raise RuntimeError("server did not become ready")
            env.update(TRACKIO_DIR=str(Path(tmp) / "client"), TRACKIO_SERVER_URL=url)
            producer = "import trackio; trackio.init(project='trial',name='smoke',config={'synthetic':True},auto_log_cpu=False,auto_log_gpu=False); [trackio.log({'loss':1/(n+1)},step=n) for n in range(3)]; trackio.finish()"
            result = subprocess.run([sys.executable, "-c", producer], env=env, capture_output=True, text=True, timeout=90)
            if result.returncode:
                raise RuntimeError(f"producer failed: {result.stderr[-2000:]}")
            response = httpx.post(url + "/api/get_all_projects", json={"args": [], "kwargs": {}}, timeout=10)
            response.raise_for_status()
            projects = response.json().get("data")
            assert "trial" in projects, f"synthetic project missing: {projects!r}"
            response = httpx.post(url + "/api/get_runs_for_project", json={"args": ["trial"], "kwargs": {}}, timeout=10)
            response.raise_for_status()
            runs = response.json().get("data")
            assert any(run.get("name") == "smoke" for run in runs), f"synthetic run missing: {runs!r}"
            for headers in ({}, {"X-Trackio-Write-Token": "incorrect"}):
                denied = httpx.post(url + "/api/upload", headers=headers, files={"files": ("sample.txt", b"synthetic")}, timeout=10)
                assert denied.status_code in (400, 401, 403) and "write_token" in denied.text, f"unexpected upload response: {denied.status_code} {denied.text[:300]}"
            print("PASS: SDK initialized, logged, finished, and server returned the synthetic run")
            print("PASS: anonymous and incorrect-token upload requests were rejected")
            print("OBSERVED: anonymous project and run reads succeed; a privacy proxy is required")
        finally:
            server.terminate()
            try:
                server.wait(timeout=10)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()


if __name__ == "__main__":
    main()
