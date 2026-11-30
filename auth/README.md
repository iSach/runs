# Sign-in and upload access

Trackio lets all persons read all projects. Thus, Runs puts two checks in front of Trackio. [`deploy/Caddyfile`](../deploy/Caddyfile) sends each request through one check:

- A request with the `X-Trackio-Write-Token` header goes to `machine_auth.py`.
- All other requests go to `runs_auth.py`. After sign-in, a person can only read: GET, HEAD and the Trackio read API.

`deploy/runs.py` starts the two checks and Trackio. In Docker, the data is in `/data`.

## Browser sign-in: `runs_auth.py`

- **Accounts.** Only an admin can add a person. On the **Admin** page, the admin types an email address and a username. Then the admin sends an invitation, or copies the link and sends it.
- **Links.** A link works one time and stops after 72 hours. The token is in the URL fragment (`#…`), so server logs do not get it. The server keeps only its SHA-256 hash. A new link for a person replaces the old link.
- **Passkeys.** Runs uses WebAuthn with discoverable credentials and user verification. A passkey works only on the host name of your site. On Apple devices, iCloud Keychain syncs the passkey.
- **Passwords.** Runs keeps scrypt hashes. A password must have 12 characters or more. After 10 incorrect passwords, password sign-in stops for 15 minutes. Passkeys continue to work.
- **Sessions.** The session cookie is HttpOnly, Secure and SameSite=Lax. It stops after 30 days without use. A POST request must have the `Origin` of your site. Caddy removes cookies before it sends a request to Trackio.
- **Locked out.** An admin can make a reset link. The reset link replaces the passkeys, the password and the sessions of that person. An admin can also disable a person.
- **Email.** To send links by email, set `RUNS_SMTP_HOST`, `RUNS_SMTP_PORT`, `RUNS_SMTP_SECURITY`, `RUNS_SMTP_USERNAME`, `RUNS_SMTP_PASSWORD` and `RUNS_SMTP_FROM`. Refer to [`.env.example`](../.env.example). Without these values, the Admin page shows each link.
- **Storage.** All accounts are in one SQLite file, `/data/auth/auth.sqlite3`. Keep this file private.

Admin commands, on the server:

```bash
docker compose exec runs add-admin alice
```

`add-admin` makes an admin. If the user exists, it sets a new password and makes the user an admin.

## Upload access: `machine_auth.py`

`machine_auth.py` compares the `X-Trackio-Write-Token` header with the token in `/data/secrets/write-token`. It refuses a missing, empty, duplicate or incorrect token. It does not write tokens or URLs to the logs.

The token gives full access to Trackio, also read access. Keep it in a file that only you can read. Do not put it in a job script, a URL or a command line.

## Tests

`tests/test_runs_auth.py` tests the sign-in server with a simulated passkey. `tests/test_machine_auth.py` tests the token check. `tests/runs_deploy_proxy.py` tests `deploy/Caddyfile` with a local Caddy.
