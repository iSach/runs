"""Restartable uploader for a TrainingRun directory. Token stays in an owner-only file."""
import argparse
import json
import os
from pathlib import Path
import time

from client.replay import verify_url
from client.upload_journal import upload_once
from agent.runs_previews import previews_pending, upload_previews


def pending(directory):
    path = Path(directory)
    try:
        return json.loads((path/'upload-checkpoint.json').read_text())['offset'] < (path/'events.jsonl').stat().st_size or previews_pending(directory)
    except (OSError, ValueError, KeyError):
        return True


def drain(directory, token_file):
    token_file = Path(token_file)
    stat = token_file.stat()
    if stat.st_uid != os.getuid() or stat.st_mode & 0o077:
        raise RuntimeError('credential file must be owned by this user and owner-only')
    token = token_file.read_text().strip()
    if not token:
        raise RuntimeError('empty credential file')
    with (Path(directory)/'events.jsonl').open() as file:
        header = json.loads(file.readline())
    url = verify_url(header['destination'], allow_loopback=True)
    count = upload_once(directory, url, token)
    # Scalar acknowledgements are independent of optional media delivery.
    count += upload_previews(directory, url, token)
    return count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('--token-file', type=Path, required=True)
    parser.add_argument('--watch', action='store_true')
    parser.add_argument('--parent-pid', type=int)
    args = parser.parse_args()
    failures = 0
    stopped_at = None
    while True:
        try:
            count = drain(args.directory, args.token_file)
            failures = 0
        except Exception:
            # Do not emit exception strings which may contain request headers.
            failures += 1
            if not args.watch:
                raise SystemExit('Upload unconfirmed; journal retained. Check destination and credential file.')
            count = 0
        closed = False
        with (args.directory/'events.jsonl').open('rb') as file:
            # Outcomes are tiny and the only terminal journal record.
            file.seek(max(0, file.seek(0, 2)-1024))
            closed = b'"type":"outcome"' in file.read()
        if args.parent_pid:
            try:
                os.kill(args.parent_pid, 0)
            except ProcessLookupError:
                closed = True
        if closed:
            stopped_at = stopped_at or time.monotonic()
        if not args.watch or (closed and not pending(args.directory)):
            print('Upload confirmed' if not pending(args.directory) else 'More records remain; run again')
            return
        if stopped_at and time.monotonic()-stopped_at > 30:
            raise SystemExit('Upload pending; journal retained')
        if not count:
            time.sleep(min(30, 2**min(failures, 5)) if failures else 1)


if __name__ == '__main__':
    main()
