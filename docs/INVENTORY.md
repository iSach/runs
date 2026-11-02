# Verified inventory

Last checked 2026-11-02. Do not put credentials or private keys here.

| Component | Observed facts |
| --- | --- |
| Current host | `ebisu`, user `sach`, Ubuntu 22.04.5, ARM64, Python 3.10.14. The public egress address matches the IPv4 address of `isach.be`. The active Caddy configuration serves `isach.be`. |
| Server access | This workspace is already on the intended host. Direct SSH from the host to `sach@isach.be` reached it but rejected the available public key; this does not prevent local administration. |
| Server operations | Caddy and Docker are running. User systemd is running and linger is enabled; passwordless sudo is available. Caddy serves existing sites; preserve them. |
| Storage | The workspace filesystem reported approximately 37 GiB free of 190 GiB at inspection time. No production data path has been chosen. |
| Browser address | `https://runs.isach.be` is a live, authenticated **synthetic staging** dashboard. `https://auth.runs.isach.be` is its login service. TLS and a password-based browser login were tested. Passkey enrollment on Sacha's device is pending. |
| Upload address | `https://ingest.runs.isach.be` is the authenticated staging SDK endpoint. A valid staging machine token grants full read/write access. Do not use it for valuable runs yet. |
| Flatiron | Existing alias `rusty` connects as `slewin`. Slurm 26.05.4; account `other`, CPU partition `genx`; Python 3.10.20. Synthetic jobs 7392249 (egress) and 7392281 (SDK) completed successfully. |
| Alan | Existing user SSH key and VPN route connect as `sach` to `master.alan.priv`; see `scripts/slurm/alan-ssh.conf`. Slurm 25.11.8, account `users`, CPU partition `cpu`; the isolated staging client uses Python 3.11.17. Synthetic jobs 34333 and 34334 passed egress and SDK checks. |
| Lucia | Existing user CECI key and VPN route connect as `sachlwn`; see `scripts/slurm/lucia-ssh.conf`. Slurm 25.11.6, account `sail`, partition and QoS `shared`; Python 3.11.13 is available. Synthetic egress job 16487580 completed successfully, reached HTTPS, and saw the expected anonymous rejection. The SDK test is awaiting explicit approval to place the staging credential on Lucia, after an automatic approval rejection. |

Still to establish: Lucia's authenticated SDK route, persistent client paths for valuable runs, working outage recovery and timestamp handling, off-host backups, scheduler status, and representative training overhead. The Slurm smoke clients use disposable node-local storage and are not safe templates for valuable runs.
