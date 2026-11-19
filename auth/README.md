# Authentication

## Browser sign-in: `runs_auth.py`

`runs.isach.be` is invite-only. `runs_auth.py` is a small loopback service (`127.0.0.1:19093`, unit `runs-auth-staging.service`) that Caddy uses in two ways: it serves the public `/auth/*` pages, and it answers `forward_auth` (`GET /auth/verify`) before every other request. Signed-out page loads are redirected to `/auth/login`; other requests get 401.

- **Where.** In the runs view, the account button in the run list header (your username) opens a menu: **Account** (`/auth/account`: add or remove passkeys, set or change your password), **Admin** for admins (`/auth/admin`: invitations and people), and **Sign out**. The menu stays hidden where `/auth/me` does not answer, such as the public demo.
- **Accounts.** There is no self-registration; the model follows `~/dev/corpus`. On Admin an admin enters an email address and a username (suggested from the address). **Send invitation** emails the one-time link from `Runs <runs@isach.be>`; **Create link only** shows it once instead, to copy or open in an email app. Without SMTP settings only links are offered. A link is stored only after its email was accepted by the mail server, so a failed send leaves an earlier link working. People can sign in with their username or their email. Links expire after 72 hours, and a new link for the same person replaces the old one. Opening a link does nothing by itself: the recipient must create a passkey or choose a password (entered twice). The token travels in the URL fragment (`/auth/invite#…`), so it never reaches a server log; the page removes it from the address bar, and the server stores only its SHA-256. People can be disabled (which signs them out everywhere and stops their passkeys) and enabled again. For someone locked out, **Email reset link** (or **Reset link** when there is no address or no SMTP) creates a link that replaces all their passkeys, their password and their sessions. Everyone can change their email on Account after confirming their password.
- **Email.** SMTP settings come from `data/staging/secrets/smtp.env` (0600), loaded by the service unit; `auth/smtp.env.example` lists them (`RUNS_SMTP_HOST`, `_PORT`, `_SECURITY`, `_USERNAME`, `_PASSWORD`, `_FROM`). The sender `runs@isach.be` must be authorized for isach.be by the mail provider (SPF and DKIM), or messages will land in spam or bounce. Restart the service after changing the file. Every signed-in person sees the same runs.
- **Passkeys.** WebAuthn with discoverable credentials and required user verification, so a passkey alone signs you in (no username). On Apple devices they are saved in iCloud Keychain and sync across devices; the account page labels them "synced". On another computer, the browser offers a QR code to use the iPhone. Safari and Chrome also offer saved passkeys in the username field's autofill. The relying party is `runs.isach.be`, so passkeys work only on that hostname.
- **Passwords.** scrypt-hashed. Ten failed attempts per username or address lock password sign-in for 15 minutes; passkeys still work. Passwords need at least 12 characters, and changing one requires the current password and signs out your other devices. The command line can set any password.
- **Sessions.** A random token in an HttpOnly, Secure, SameSite=Lax cookie on `runs.isach.be`, valid for 30 days of use. Only its SHA-256 is stored. POSTs must carry this site's `Origin`. Caddy strips cookies before Trackio.
- **Storage.** One SQLite file, `data/staging/auth/auth.sqlite3` (0600, in a 0700 directory). Keep it private. The nightly backup stops the service briefly and includes it.

Admin commands (run as `sach` from the repository root):

```bash
.venv/bin/python auth/runs_auth.py add-admin --db data/staging/auth/auth.sqlite3 sach
.venv/bin/python auth/runs_auth.py invite --db data/staging/auth/auth.sqlite3 --origin https://runs.isach.be alice
```

`add-admin` creates an admin, or resets an existing user's password and makes them admin. It prompts for the password; `--password-stdin` reads one line instead.

Tests: `tests/test_runs_auth.py` covers the server with a simulated iCloud-style passkey (synced, no attestation, sign count 0), including replay, a phishing origin, missing user verification, reset and disabled accounts, and the upgrade from the first database version. `tests/runs_live_browser.py` checks the account menu.

## Machine access: `machine_auth.py`

The separate machine hostname uses `machine_auth.py` to verify the exact Trackio write-token header on every request before proxying. This token currently represents full access to the Trackio service, including reads. The checker binds to loopback, reads the token from a local restricted file per request, and refuses missing, duplicate, incorrect, and empty credentials. A loopback test exercises SDK initialization, scalar and image logging, protected image retrieval, and checker failure. Never put a real token in this repository, URLs, scripts, or logs.

## Earlier design: Authelia

Before multi-user accounts, staging used Authelia (`compose.staging.yml`, `configuration.test.yml`, `prepare_staging_auth.py`) with a single account. It was replaced because it has no invitations or admin page, and registering a passkey needed a one-time code sent by email, which staging cannot deliver. An Apple passkey also registered as non-discoverable there and needed a manual database fix. Those files remain until the Authelia containers are retired. `Caddyfile.test` is an undeployed routing fixture.
