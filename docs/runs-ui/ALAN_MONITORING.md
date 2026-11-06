# Automatic Alan monitoring

The managed Alan observer runs as the owner once per minute, independently of browser activity. It uses one batched current-user `squeue`, seven days of `sacct`, and optional `squeue --start` / `sshare` queries per successful tick. Failures back off rather than creating overlapping queries. The owner requested this schedule; no administrator-level cron or login-session setting is changed.

## Deployment

Install or update from a tested checkout:

```sh
.venv/bin/python agent/install_alan_monitor.py
```

The installer uses `scripts/slurm/alan-ssh.conf` and keeps code under `~/.local/share/runs-agent/releases/` on Alan. The `current` link selects the release. It reuses `~/.local/share/trackio-staging/venv/bin/python` and the existing owner-only `write-token` file on Alan; it does not copy or print a credential. A private backup of the prior crontab and an installation record are stored under `~/.local/share/runs-agent/`.

Only the line marked `# runs-agent:alan` is managed. The launcher runs with a 55-second timeout; the SQLite state lock prevents overlap. A one-shot tick can be requested with `~/.local/share/runs-agent/run` on Alan. The local database is `~/.local/share/runs-agent/state/observer.sqlite3` on the verified XFS filesystem. Keep it private and include it in any future cluster-side recovery plan.

## State and recovery

Each observation is committed to the local queue before any network request. The publisher confirms the same log IDs, metric contents, step and run configuration through Trackio before deleting local pending rows. It sends up to 50 observations per tick, prioritising the newest pending batch so recovery is visible while older history drains. Terminal facts are retained 90 days after their last appearance in accounting and repeated in healthy snapshots; a job's old observation time is preserved. They are not fabricated from silence or a producer's exit code.

After connection failure, observations remain queued and the browser eventually shows `NO DATA`. Collection and upload independently back off to at most 15 minutes. The queue has a 32 MiB pending payload limit: hitting it prevents new snapshot records and leaves the existing queue intact; it does not guarantee continuous history during an unlimited outage. A failed scheduler query publishes an error with no active-job claims. A new authoritative pending/running state clears an older terminal result on requeue.

The frontend chooses duplicate cluster records by producer observation time, so an old manually published `alan` record cannot win a network race with the automatic collector. The new deterministic observer record can coexist with the older manual record.

## Verification

Local tests cover offline retention, a lost acknowledgement, idempotent replay against Trackio 0.44.0, configuration/destination isolation, retained terminal history and requeue overrides.

On 2026-11-06 the installer deployed release `a50ee25341700f3b` to Alan and added exactly one managed cron line; there were no unrelated scheduled entries. The initial tick succeeded. Without further manual publication, scheduled ticks observed disposable CPU job `39174` as RUNNING and then COMPLETED, 60.60 seconds apart. Slurm reported exit `0:0` after 90 seconds. The local queue was empty after delivery, and the real staging backend displayed the job and chart with `DONE · step 44` in the isolated authenticated browser probe. Older first-run job `38144` also appeared DONE in a fresh browser context.

The deployed release was then updated to `814a0370ed15ee8a`, adding explicit recovery at the pending-storage limit: a full queue still uploads existing observations rather than preventing its own recovery. Its regression test and real Trackio replay probe passed. Reinstallation retained exactly one managed schedule and reused the existing state database; the initial tick exited successfully.

This verifies scheduled collection on the current login host and the existing HTTPS route. It does not establish scheduler availability during a login-host outage, capture of every brief state between ticks, or survival of host/storage loss. No recurring monitor was installed on another cluster, and the public passkey session remains an owner-side check.

## Rollback

Disable only the managed `# runs-agent:alan` crontab line. The private `crontab.before-*` backup can restore the original crontab if no unrelated changes have been made since installation. Code updates can be reversed by switching `current` to the prior retained release after inspecting its configuration. Keep the SQLite queue when stopping monitoring; removing it would discard undelivered observations and retained terminal facts.
