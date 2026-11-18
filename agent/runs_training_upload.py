"""Restartable uploader for a TrainingRun directory. Token stays in an owner-only file."""
import argparse
import json
import os
from pathlib import Path
import time

from client.replay import verify_url
from client.upload_journal import upload_once
from agent.runs_previews import previews_pending, upload_previews
from agent.runs_media import media_pending, upload_media
from agent.runs_curves import curves_pending, upload_curves


def pending(directory):
    path = Path(directory)
    try:
        return json.loads((path/'upload-checkpoint.json').read_text())['offset'] < (path/'events.jsonl').stat().st_size or previews_pending(directory) or media_pending(directory) or curves_pending(directory)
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
    count = 0
    # A failed large upload must not hold a scalar backlog behind its retries.
    for _ in range(5):
        uploaded = upload_once(directory, url, token)
        count += uploaded
        if uploaded < 100:
            break
    errors = []
    for upload in (upload_previews, upload_media, upload_curves):
        try:
            count += upload(directory, url, token)
        except Exception as exc:
            errors.append(exc)
    if errors and not count:
        raise errors[0]
    return count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('--token-file', type=Path, required=True)
    parser.add_argument('--watch', action='store_true')
    parser.add_argument('--drain', action='store_true', help='Producer has stopped: flush pending records and exit, including after a killed job')
    parser.add_argument('--parent-pid', type=int)
    parser.add_argument('--drain-seconds', type=int, default=600, help='Retry window after the producer stops; files remain local if exceeded')
    args = parser.parse_args()
    if args.drain_seconds <= 0:
        parser.error('--drain-seconds must be positive')
    args.watch = args.watch or args.drain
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
        closed = args.drain
        with (args.directory/'events.jsonl').open('rb') as file:
            # Outcomes are tiny and the only terminal journal record.
            file.seek(max(0, file.seek(0, 2)-1024))
            closed = closed or b'"type":"outcome"' in file.read()
        if args.parent_pid:
            try:
                os.kill(args.parent_pid, 0)
            except ProcessLookupError:
                closed = True
        if closed:
            stopped_at = stopped_at or time.monotonic()
        if not args.watch or (closed and not pending(args.directory)):
            if pending(args.directory):
                raise SystemExit('More records remain; use --drain after the producer stops. Local files retained.')
            print('Upload confirmed')
            return
        if stopped_at and time.monotonic()-stopped_at > args.drain_seconds:
            raise SystemExit('Upload pending; journal retained')
        if not count:
            time.sleep(min(30, 2**min(failures, 5)) if failures else 1)


if __name__ == '__main__':
    main()
