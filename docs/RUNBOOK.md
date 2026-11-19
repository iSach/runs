# Synthetic staging runbook

This is an operational **staging** service. Do not point valuable research runs at it until offline recovery, persistent client storage, and real-run overhead are validated. The smoke jobs use disposable node-local data.

## Access

- Browser: `https://runs.isach.be`. Accounts are invite-only (`auth/runs_auth.py`, see `auth/README.md`). The admin is `sach`. The account menu in the run list header leads to Account (`/auth/account`: passkeys, password, email) and Admin (`/auth/admin`: email invitations, reset links, disabling people). Links are emailed from `runs@isach.be` through the same Resend SMTP account as corpus; the settings are in the owner-only `data/staging/secrets/smtp.env`. Passkeys (including iCloud Keychain ones) and passwords both sign in. The admin password was set to a temporary value on 2026-11-19; replace it after adding a passkey. Passkey sign-in was tested with a virtual authenticator; a real iPhone passkey is pending.
- The browser address opens the Runs live view (`runs-ui/`, served by Trackio through `TRACKIO_FRONTEND_DIR`); the earlier monitor is at `/classic.html`. See `docs/runs-ui/IMPLEMENTATION.md`.
- SDK: `https://ingest.runs.isach.be`. The owner-only staging token is in `data/staging/secrets/write-token`. The machine credential grants read and write access. Browser requests need a signed-in session and only selected read APIs and safe methods reach Trackio. Neither internal service port is public.
- Browser sign-in runs as `runs-auth-staging.service`; users, passkeys, sessions and pending invitations are in the owner-only `data/staging/auth/auth.sqlite3`. Sessions last 30 days of use and survive a restart. To reset the admin password: `.venv/bin/python auth/runs_auth.py add-admin --db data/staging/auth/auth.sqlite3 sach`.
- Authelia 4.39.28 and Redis 8.2.11 (`auth/compose.staging.yml`) were the previous single-user sign-in. Caddy no longer routes to them since 2026-11-19, but the containers still run until they are retired.


## Status and restart

Run as `sach` on `ebisu`:

```sh
systemctl --user status trackio-staging.service runs-auth-staging.service machine-auth-staging.service
sudo docker compose -f /home/sach/track/auth/compose.staging.yml ps
systemctl --user restart trackio-staging.service
```

Trackio listens on `127.0.0.1:17860`, browser sign-in on `127.0.0.1:19093`, and the machine checker on `127.0.0.1:19092`. Access logs are disabled for Trackio; never include the token in a URL, job script, output, or diagnostics. The Caddy staging block is marked in `/etc/caddy/Caddyfile`; the file before the switch to invite-only accounts was saved as `/etc/caddy/Caddyfile.before-runs-accounts-20261119T020210Z`. Validate a changed Caddy file before a reload and check existing websites afterward.

`data/staging/deployment-manifest.json` records the clean local Git revision, frontend hashes, Python packages and pinned container digests for this staging deployment. After an intentional update and local commit, regenerate it with `.venv/bin/python scripts/write_deployment_manifest.py` and create a new backup.

## Backups and restore

The timer `trackio-staging-backup.timer` runs around 03:17 America/New_York, with up to ten minutes' randomized delay. It briefly stops synthetic staging and authentication to make a consistent local archive; the most recent seven archives and four older weekly copies are retained. Archives under `data/staging-backups/` contain credentials and must remain private. A copy on the same server is **not an off-host backup**.

To create a backup manually, run `systemctl --user start trackio-staging-backup.service`. To validate an archive without touching the live service, run `.venv/bin/python scripts/restore_backup_trial.py /absolute/path/to/archive`. A complete archive was restored into isolated services and verified through the browser, including the Flatiron run, configuration, five scalar points, and image. Recovery on a replacement host still needs a documented, exercised procedure and a secure off-host destination.

## Client recovery

Native Trackio 0.44.0 did not replay a buffered scalar automatically after the producer exited. `client/replay.py` is an **experimental scalar-only** diagnostic, not a production recovery promise. It requires the producer and all concurrent writers for the run to be stopped and a full copy of the client directory retained. It refuses mixed destinations, pending media/system records, missing IDs or config, and changed server config. A retry after an injected interruption avoided duplicates in a disposable test. Wall-clock timestamps are not faithfully restored by the current server path; media, JSONL, disk pressure, and more failure cases remain unvalidated. Do not use it for research data without further testing.

`client/journal.py` and `client/upload_journal.py` are a separate **experimental** local-first approach. The writer performs no network requests and flushes each scalar record to the specified directory; the uploader is invoked separately and confirms each batch before checkpointing. To upload a synthetic staging journal, use `.venv/bin/python -m client.upload_journal JOURNAL_DIRECTORY --url https://ingest.runs.isach.be --token-file data/staging/secrets/write-token`. One invocation processes at most 100 records; repeat until it reports zero. Keep the journal and credential private. The outcome written by `finish()` is uploaded as the hidden metric `_event/outcome` and shown in the run list as DONE, FAILED or STOPPED. There is no automatic uploader, media handling, filesystem latency bound, or proof of host-failure durability. The original production time is a metric, while the dashboard's normal timestamp reflects upload time. Do not use it for valuable research jobs yet.

## Synthetic verification

`scripts/public_staging_check.py` tests HTTPS browser and SDK paths with synthetic data. `scripts/frontend_performance_trial.py` compares original and adjusted frontends using an online copy of the synthetic fixture. `scripts/staging_restore_trial.py` and `scripts/restore_backup_trial.py` test isolated restores. See `docs/VALIDATION.md` for results and remaining gaps.
