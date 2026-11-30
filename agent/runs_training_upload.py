"""Restartable uploader for a TrainingRun directory. Token stays in an owner-only file."""
import argparse
import json
import os
from pathlib import Path
import time
import httpx

from client.replay import verify_url
from client.upload_journal import upload_once
from agent.runs_previews import previews_pending, upload_previews
from agent.runs_media import media_pending, upload_media
from agent.runs_curves import curves_pending, upload_curves
from agent.runs_system import system_pending, upload_system


def pending(directory):
    path = Path(directory)
    try:
        return json.loads((path/'upload-checkpoint.json').read_text())['offset'] < (path/'events.jsonl').stat().st_size or previews_pending(directory) or media_pending(directory) or curves_pending(directory) or system_pending(directory)
    except (OSError, ValueError, KeyError):
        return True


def backlog(directory):
    sizes = {}
    for stream, checkpoint in (('events', 'upload'), ('previews', 'preview'), ('media', 'media'),
                               ('curves', 'curves'), ('system', 'system')):
        manifest = directory / (stream + '.jsonl')
        try:
            size = manifest.stat().st_size
        except FileNotFoundError:
            continue
        try:
            offset = json.loads((directory / (checkpoint + '-checkpoint.json')).read_text())['offset']
        except (OSError, ValueError, KeyError):
            offset = 0
        sizes[stream] = size - offset if type(offset) is int and 0 <= offset <= size else size
    return sizes


def attempts(root):
    for path, directories, files in os.walk(root):
        if 'events.jsonl' in files:
            directories.clear()
            yield Path(path)


def drain(directory, token_file, *, client=None):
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
        uploaded = upload_once(directory, url, token, client=client)
        count += uploaded
        if uploaded < 100:
            break
    errors = []
    for upload in (upload_system, upload_previews, upload_media, upload_curves):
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
    parser.add_argument('--token-file', type=Path)
    parser.add_argument('--watch', action='store_true')
    parser.add_argument('--drain', action='store_true', help='Producer has stopped: flush pending records and exit, including after a killed job')
    parser.add_argument('--status', action='store_true', help='Show pending bytes by journal without connecting')
    parser.add_argument('--spool', action='store_true', help='Once per attempt below this directory, upload pending journals')
    parser.add_argument('--parent-pid', type=int)
    parser.add_argument('--drain-seconds', type=int, default=600, help='Retry window after the producer stops; files remain local if exceeded')
    args = parser.parse_args()
    if args.drain_seconds <= 0:
        parser.error('--drain-seconds must be positive')
    if (args.spool or args.status) and (args.watch or args.drain):
        parser.error('--spool and --status are one-shot modes')
    if not args.directory.is_dir():
        parser.error('journal directory does not exist')
    if args.status:
        paths = attempts(args.directory) if args.spool else [args.directory]
        print(json.dumps({str(path): backlog(path) for path in paths}))
        return
    if not args.token_file:
        parser.error('--token-file is required to upload')
    args.watch = args.watch or args.drain
    with httpx.Client(timeout=httpx.Timeout(10), trust_env=False) as client:
        if args.spool:
            remaining = 0
            for path in attempts(args.directory):
                if not pending(path):
                    continue
                try:
                    drain(path, args.token_file, client=client)
                except Exception:
                    # Most often another worker owns this attempt or the
                    # destination is offline. Its journal remains recoverable.
                    pass
                remaining += pending(path)
            print(f'Pending attempt directories: {remaining}')
        else:
            watch(args, client)


def watch(args, client):
    failures = 0
    stopped_at = None
    while True:
        try:
            count = drain(args.directory, args.token_file, client=client)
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
