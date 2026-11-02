# Slurm experiment monitoring implementation plan

Prepared for Sacha Lewin on 2 November 2026.

Build a private experiment monitor that makes it quick to check training jobs from a phone or laptop across several Slurm clusters. Start with a pinned Trackio installation on `sach@isach.be`, verify its behavior with real cluster connectivity, and customize its interface only where the standard dashboard fails the desired workflow. Keep the research code integration small and keep scientific records recoverable.

This is an implementation handoff. It contains the context, proposed design, work sequence, acceptance tests, and operational requirements needed for a local coding agent to perform the setup. No server or cluster deployment has been performed.

# 1 Executive decision

Use Trackio as the first backend and dashboard candidate. Give it a focused evaluation against four requirements: private remote access, reliable logging during outages, correct run identity across restarts, and fast browsing of realistic histories. Retain it when those checks pass. Build a small custom frontend and, if necessary, a read adapter for compact summaries and bounded chart responses.

A fully custom ingestion system is a fallback. The reason to defer it is concrete: crash recovery, retries, resumed runs, and storage maintenance are substantial work. Conversely, a large upstream fork is not automatically cheaper than a small purpose-built backend. Reconsider the backend if the required fixes spread across several of those areas.

The first useful milestone is a synthetic CPU job on one Slurm cluster whose metrics are visible from an authenticated phone browser. The first production milestone is one real training run from each cluster with documented outage behavior and a restored backup.

The initial product serves one owner. Keep experiment monitoring, small scientific previews, and concise comparisons central. Add advanced artifact management, a model registry, sweep orchestration, remote job controls, and collaboration only when a demonstrated need justifies them.

# 2 Context and confirmed facts

| Item | Established information |
| --- | --- |
| User | Sacha Lewin, a PhD researcher working on deep learning for physical sciences |
| Problem | W&B feels slow and complicated for quick checks from a phone or laptop |
| Workload | Training and evaluation jobs on several Slurm clusters |
| Intended host | `sach@isach.be` |
| Access arrangement | The user says the SSH connections are configured on their local machine and in local connections |
| Operator | The coding agent is expected to carry out setup and integration, rather than hand installation work back to the user |
| Initial technology | Trackio, followed by selective customization if useful |
| Researched baseline | Trackio 0.44.0 and Python 3.10 or newer, checked on 2 November 2026 |
| Deployment status | No successful authenticated server or cluster connection has been established in this conversation; nothing has been deployed |
| Access failure here | The conversation used an isolated Linux executor with no local SSH agent or user SSH configuration; SSH to `isach.be` failed at DNS resolution before authentication |
| Meaning of that failure | It does not establish that the user's server or local SSH setup is broken |

The exact cluster list, accounts, queue settings, proxy, DNS provider, service manager, storage paths, available resources, and existing authentication system are unknown. Discover them from the local environment and the actual machines.

Older context mentioned Alan and Flatiron, including the names `alan`, `master.alan.priv`, `rusty`, and `rustyamd2`. These are historical discovery hints, not a verified inventory or permission to guess hostnames. Resolve the current aliases and user accounts from the user's actual SSH configuration and saved projects.

Trackio 0.44.0 is the researched baseline, not a permanent requirement to stay on an old release. Before implementation, check the current release and security notes, select an exact supported version deliberately, and record the version actually tested. Trackio is described as beta and may change database schemas. [S1] [S8] [S9]

# 3 Working instructions for the implementing agent

Start in a session that genuinely has access to the user's local shell and SSH configuration. A local project session in the desktop app is one supported route; a properly connected remote project is another. Merely changing the chat's presentation does not demonstrate access. Confirm the machine, working directory, and SSH route before proceeding. [S17]

The user has asked the agent to perform this setup. Continue through ordinary discovery, implementation, reversible deployment changes, and small validation jobs without repeatedly asking for permission already given. Ask only when a material choice cannot be established from inspection, when credentials or MFA need the user, when new expenditure is required, or when the action would disrupt unrelated services or research work.

Read project and machine instructions that apply to the directories being changed. Preserve existing services, datasets, research runs, and configuration. Make changes in an isolated project and dedicated service/data directories.

Use existing authenticated connections. Do not request private keys or passwords in chat, copy cluster private keys onto the public tracking server, disable SSH host-key checks, or repeatedly retry a login that needs MFA.

Record findings and decisions as work proceeds. A later agent should be able to resume from the repository and runbook without relying on the original conversation. Keep secrets and private command output out of the handoff.

# 4 Discovery and access inventory

## Local access

Inspect SSH aliases and included configuration files using targeted reads. Extract hostnames, usernames, ports, jump hosts, and authentication mechanisms without printing key material or credentials.

Resolve the intended server configuration with `ssh -G sach@isach.be`, keeping output restricted to relevant non-secret fields. Test a short authenticated read such as `id -un`. When an existing known-host record is unavailable, verify the host identity through the established connection process rather than bypassing verification.

Discover cluster aliases from the same source. Reuse a known working submission script for each cluster to learn its valid account, partition, QoS, environment activation, launcher, and filesystem conventions. Do not invent those values from examples.

## Server inventory

Before installing anything, establish:

- Operating system, architecture, Python versions, and container runtime if present.
- User privileges and the established service management method.
- Existing reverse proxy and authentication services.
- Current virtual hosts, listening ports, and DNS/TLS arrangements.
- Persistent local storage, ownership, free space, and backup tooling.
- An appropriate place for the application, its configuration, and its data.
- Existing websites or services that need a quick before-and-after availability check.

Inspect configuration selectively. Unfiltered environment dumps, container inspections, proxy files, and process command lines can contain credentials.

Prefer the server's current operational pattern. If it already uses Docker Compose, use an isolated Compose service. If it uses systemd and virtual environments, follow that pattern. Avoid introducing a second public reverse proxy merely to host this application.

## Cluster inventory

For each cluster, record the SSH alias, actual user, valid CPU test-job settings, Python environment, Slurm version, accounting availability, launcher pattern, persistent log directory, scratch lifecycle, and permitted place for a collector or relay.

Test outbound HTTPS from an actual short CPU allocation. A successful connection from a login node does not prove that a compute node has the same network access.

Choose the route independently for each cluster:

| Observed condition | Selected transport |
| --- | --- |
| Compute nodes can reach the authenticated server | Direct SDK uploads over HTTPS |
| Compute nodes cannot reach it, but an approved relay can read persistent logs | Per-run local records plus a cluster-side uploader |
| Neither route is currently available | Continue local logging and identify the specific access change needed |

The steady-state dashboard must not depend on the user's laptop staying open or a manually maintained SSH tunnel.

**Discovery output:** an inventory table covering all confirmed hosts, paths, transport routes, and unresolved access dependencies. A proposed address such as `runs.isach.be` is only a candidate until existing DNS and routing have been inspected.

# 5 Repository and deliverables

Create a small private project using the user's existing repository conventions. The repository holds code and configuration templates. Deployment data and secrets remain outside it.

| Suggested path | Purpose |
| --- | --- |
| `README.md` | Purpose, normal operation, and entry points |
| `docs/PLAN.md` | This implementation plan, updated with decisions |
| `docs/INVENTORY.md` | Verified server and cluster facts, excluding secrets |
| `docs/DECISIONS.md` | Version, hosting, authentication, and transport choices |
| `docs/RUNBOOK.md` | Start, stop, inspect, recover, back up, restore, and upgrade |
| `docs/VALIDATION.md` | Acceptance results with versions and measured outcomes |
| `server/` | Service launcher and the chosen systemd or Compose configuration |
| `proxy/` | Only the relevant isolated proxy/auth configuration |
| `client/` | Thin training adapter and metadata helpers |
| `collector/` | Scheduler collector when added |
| `frontend/` | Custom dashboard only when justified |
| `scripts/` | CPU smoke producer, fixture generator, and recovery helpers |
| `tests/` | Tests for real correctness and deployment risks |
| `.env.example` | Variable names and non-secret examples |
| `.gitignore` | Exclude secrets, data, spools, virtual environments, and local output |

Pin the application version and resolved dependencies or container digest. Keep a manifest identifying the exact deployed source revision and dependency set. Avoid an unpinned install from an upstream main branch.

The final delivery must include the working URL, the selected configuration, per-cluster integration instructions, validation results, and recovery commands. Do not treat a running process alone as completion.

# 6 Target architecture

```mermaid
flowchart TD
    J["Slurm training jobs"] --> L["Local records and upload buffer"]
    L -->|"HTTPS batches"| P["Authenticated reverse proxy"]
    C["Per-cluster scheduler collector"] -->|"Job observations"| P
    P --> T["Trackio and optional read adapter"]
    T --> D["Persistent server storage"]
    U["Phone and laptop"] -->|"Authenticated requests"| P
```

Start with one Trackio instance. Keep the server database on persistent local storage. Cluster clients communicate through the service or produce separate log records for a relay.

A custom read adapter is optional. Its purpose would be compact run summaries, pagination, and bounded chart responses when the pinned Trackio API cannot provide those efficiently. Its caches are derived data and should be rebuildable from the canonical records.

Use the documented HTTP API where possible. If a read adapter must inspect local storage, isolate the dependency on the vendor schema behind a small compatibility layer, validate it against the pinned version, and keep vendor tables read-only.

SQLite WAL is appropriate only when the participating database processes are on the same host; SQLite explicitly documents that WAL does not work over network filesystems. Do not let all compute nodes open one shared SQLite database. [S11]

# 7 Validate the Trackio contract first

The published documentation establishes self-hosted HTTP/HTTPS logging, a write token, a configurable data directory, and a replaceable static frontend. It does not establish every latency, durability, pagination, or resumption property required here. [S2] [S3]

Inspect the installed version and public function signatures before implementing the service. Record the supported arguments to `init`, `log`, `finish`, and `show`. Inspect the actual request sequence for a synthetic initialize, log, image upload, finish, and resume operation.

Use a dedicated staging data directory. Never point a trial upgrade at production databases.

## Service launcher

The current documentation supports the following shape; confirm it against the installed version:

```python
import trackio

trackio.show(
    host="127.0.0.1",
    server_port=7860,
    open_browser=False,
    share=False,
    block_thread=True,
    mcp_server=False,
)
```

Port 7860 is an example internal port. Select a free port during discovery. For a host service, bind to loopback. In a container, use an internal listener suitable for the proxy arrangement and avoid publishing it on every host interface. Set a persistent `TRACKIO_DIR` and fixed secret `TRACKIO_WRITE_TOKEN` through the service's secret/configuration mechanism. [S2] [S4] [S5]

## Environment contract

| Variable | Intended use |
| --- | --- |
| `TRACKIO_DIR` | Explicit persistent server data path or chosen client-side record path |
| `TRACKIO_SERVER_URL` | Bare HTTPS URL used by cluster clients |
| `TRACKIO_WRITE_TOKEN` | Server write secret supplied securely to the relevant process |
| `TRACKIO_SPACE_ID` | Must be absent in this self-hosted setup unless intentionally using Spaces |
| `GRADIO_SERVER_PORT` | Documented CLI port setting; the Python launcher can use `server_port` |
| `TRACKIO_STORAGE_MODE` | Test the chosen local persistence mode on the actual filesystem |
| `TRACKIO_FRONTEND_DIR` | Custom frontend path if that extension is adopted |

A configured Space takes precedence over the self-hosted URL. Clear unintended inherited settings explicitly. The environment guide describes SQLite and JSONL modes, including automatic detection of some network filesystems on Linux. Verify the chosen mode in the installed release and with the intended remote server; do not infer that every local JSONL workflow automatically supplies self-hosted replay. [S5]

## API checks

The endpoint names below are documented starting points, not promises about output complexity. [S3] [S6]

| UI need | Inspect | Required finding |
| --- | --- | --- |
| Project list | `get_all_projects` | Small enough to load promptly |
| Run list | `get_runs_for_project` | Output size and pagination behavior |
| Metadata | `get_project_summary` and `get_run_summary` | Exact fields and query cost |
| Metric histories | `get_metric_values` and batch log endpoints | Bounds, filtering, output size, and sampling behavior |
| Values near a moment | `get_snapshot` | Step/time semantics |
| Media and files | Returned file references and `/file` | Authentication and lazy loading |
| Initialization and resume | Actual SDK request trace | Needed read calls and credential propagation |

Do not assume a metadata summary includes the latest and best value of every metric. Do not assume `get_snapshot` means a cheap dashboard-wide latest-value summary. Verify pagination and downsampling instead of implementing an overview that downloads entire histories.

**Gate:** a short compatibility note records actual calls, schemas, authentication, query sizes, and behavior under a deliberately slow or unavailable server.

# 8 Authentication and private access

Trackio's native write token protects ingestion and supported mutations. Its documented read tools do not require a token. The dashboard, read APIs, and file routes therefore need an additional privacy boundary when reachable over the internet. [S6] [S9]

Use the existing reverse proxy and authentication service if they can support both browser and machine access.

## Required policy

| Request | Required outcome |
| --- | --- |
| Browser with a valid owner login | Dashboard, permitted APIs, and media work |
| SDK with the correct machine credential | Initialization and required logging operations work |
| Missing, empty, or incorrect credential | No experiment data are returned |
| Direct connection to the internal Trackio port | Not publicly reachable |

The SDK sends `X-Trackio-Write-Token` in the documented self-hosted mode. Verify its presence on all relevant requests in the selected version, including initialization/resume reads. A proxy exemption based merely on the presence of that header is unsafe: the credential must be validated. [S2] [S4]

For the initial single-owner deployment, a correctly verified machine token can be treated as a full service credential, with that authority explicitly documented. Trackio still validates its native token for writes. A tighter machine endpoint with a verified method/path allowlist is a later refinement or an alternative when the existing proxy makes it simple.

Derive any allowlist from the installed SDK's actual traffic. Sensitive reads also use POST under `/api/*`, so allowing all POSTs or all API routes is not an appropriate shortcut. Protect stored file and media routes too. Browser-only OAuth in front of every request is also insufficient unless there is a supported headless path for the SDK. [S3] [S6]

Keep tokens out of frontend bundles, normal URLs, committed configuration, job scripts, and diagnostics. Load secrets from appropriately restricted files or the existing secret manager. Redact authorization headers and query strings in logs. Trackio can print a write-access URL at startup, so account for that in service-log access and sanitization. [S2] [S9]

Keep the service private for Sacha initially. Browser convenience should come from a normal authenticated session, not from embedding the write token in a bookmark.

**Gate:** verify the actual HTTPS URL with anonymous requests, wrong tokens, a valid browser session, the real SDK, and a known synthetic media URL.

# 9 Deployment on the existing server

Use a dedicated unprivileged service identity and a separate data directory, following the host's existing conventions. A new application directory, service name, and virtual host should be identifiable and independently removable.

Apply only the required proxy configuration. Check its syntax before reload, preserve the previous file, and confirm existing sites still work afterward. Reuse established DNS and TLS management.

Configure automatic restart, bounded service logs, and a simple health check derived from the actual application behavior. Separate process liveness from the ability to write and read experiment data. Avoid inventing a `/health` endpoint without checking the pinned release.

Start with the standard dashboard and synthetic data. Verify service restart, data persistence, authenticated media, and a successful restored backup before adopting the service for valuable runs.

Do not assume a public-facing host is suitable merely because SSH works. Available disk, data ownership, uptime, authentication, and existing workloads determine the final deployment shape.

# 10 Training integration and scientific metadata

Add a thin adapter to one representative training project. Keep its responsibilities narrow: initialize a run, attach selected metadata, log existing CPU summaries and small previews, and report a normal application outcome where supported.

The trainer should remain readable. Reuse its current logging cadence and configuration system. A migration period can retain existing local logs and, if already enabled, the old tracker for one or two comparisons. Avoid a permanent double-logging dependency.

## Identity

Separate the logical experiment from a particular process execution.

| Identifier | Meaning |
| --- | --- |
| `logical_run_id` | One scientific experiment, stable across genuine continuation |
| `attempt_id` | One actual process execution, new after a restart or requeue |
| Native Trackio ID | Identifier returned or exposed by the pinned SDK |
| Event identity | Stable identifier for a transport record if a custom spool/adapter is required |
| Slurm identifiers | Cluster/job/array/restart metadata |

Initially use one native Trackio run per attempt and store `logical_run_id` and `attempt_id` in its configuration. This avoids assuming that name-based resume provides the desired disconnected or cross-node semantics. Store the returned native identity using the property verified in the installed package.

Persist the logical identity with the experiment configuration or checkpoint metadata before a continuation. A changed scientific configuration branched from a checkpoint usually deserves a new logical run with a parent reference.

Training steps can move backward when resuming an earlier checkpoint. Do not deduplicate transport records using training step alone, and do not let delayed records from an old attempt replace the current attempt's summary. If custom transport is introduced, use a stable per-attempt sequence or event UUID.

## Metadata

Record a selected configuration snapshot, code commit and dirty-state flag, seed, experiment label, dataset/version, model configuration, and checkpoint parent. Include useful cluster identifiers and hostname.

For physics work, make room for physics family, physical parameter regime, resolution, timestep, observation pattern or fraction, prediction horizon, and evaluation split. These should be fields that support filtering and comparison, not information buried in a long run name.

Read a small allowlist of environment variables: `SLURM_JOB_ID`, `SLURM_CLUSTER_NAME`, array identifiers, restart count, job partition/account, and distributed rank/world size where present. Treat them as optional. Do not upload the complete environment or credentials embedded in configuration.

Define whether each pinned metric is minimized or maximized, its units, and what dataset/split/horizon it measures. A displayed best value is meaningful only under that definition.

## Distributed training

Use global rank zero for a single experiment metric stream. After distributed initialization, use the framework's global-rank API; for torchrun, distinguish `RANK` from `LOCAL_RANK`. Local rank zero exists on every node. [S16]

All required processes must participate in collective reductions. Reduce metrics before entering a rank-zero-only logging branch, and use the appropriate weighting for uneven sample counts.

Avoid adding GPU-to-CPU scalar extraction at every step merely because network delivery is asynchronous. Measure real training overhead at the chosen logging cadence.

## Signals and completion

Preserve the training process's actual exit status in Slurm wrappers. Do not let a successful trailing command or an unchecked pipeline convert a failed training process into a successful batch exit.

Use `finish()` only according to its verified contract. Do not invent an `exit_code` argument or assume that calling it distinguishes success, cancellation, and failure. Keep application outcome and scheduler outcome separate.

Inspect existing trainer/Lightning/requeue signal handling before enabling SDK signal handlers. A graceful final flush is useful but cannot be the only persistence mechanism.

# 11 Reliability and offline behavior

The required outcome is that the monitoring service does not become a dependency for an expensive training job to make progress.

Trackio documents local buffering during normal logging/delivery failures, and a recent release fixed slow requests blocking logging. Those facts do not prove that initialization is bounded, every record is durably persisted before return, or every pending record survives a hard kill. [S7] [S8]

Test these properties on the selected release before adding another persistence layer.

## Waiting limits and fallback

Choose, implement, and record upper wait budgets before the first real training run. Initial proposals are at most five seconds waiting for remote initialization and at most five seconds draining uploads at normal shutdown. These are configurable requirements to validate, not claims about Trackio defaults.

The training-side logging call must not wait for a network request or an unbounded queue. When remote initialization times out or authentication fails, continue through a demonstrated local-recording path and expose a clear degraded-logging warning. When the shutdown budget expires, leave recoverable pending records and preserve the training process's actual exit status. Document what happens when local recording itself reaches its disk or memory limit; do not silently promise lossless operation with finite storage.

Verify that the chosen SDK settings actually enforce those limits. If they do not, use a narrowly scoped supervised logging worker or another tested fallback. A timeout around a call that leaves a blocked worker holding a shared lock is not sufficient. If there is no working bounded fallback, resolve that gap or choose a different backend before integrating valuable runs.

## Required observations

Measure initialization latency and logging latency with a healthy endpoint, a refused connection, a slow response, an invalid token, and a server that disappears mid-run.

Inspect pending-record growth, memory use, local disk use, and replay after reconnection. Confirm what survives a normal finish while disconnected, a fresh process on the same durable directory, and a hard-killed process.

Use the actual chosen shared-filesystem mode for at least one test. Keeping a spool only in temporary node storage cannot provide recovery after that storage is removed.

Keep source event time and server receipt time distinct. Uploading an old backlog now is evidence of synchronization, not evidence that the training process is currently alive.

## If native behavior is adequate

Document exactly how to locate pending records and recover them after process exit. Pin that tested behavior. Preserve original experiment records through the adoption period.

Do not advertise zero-loss delivery when the last unflushed window can be lost. Record the observed and intended loss boundary.

## If native behavior is inadequate

Make a deliberate choice among a narrow upstream-compatible fix, a small journal/uploader around the chosen interface, or a backend change.

A custom persistence path needs a coherent protocol: stable event IDs, bounded memory, a replayable durable spool, acknowledgment only after server commit, idempotent retries, partial-record recovery, and visible handling of permanent authentication or validation failures.

The persistence worker and network uploader should not share a lock that lets a slow HTTP request stop local recording. Enforce an explicit disk/memory budget and display degraded logging when the budget is exceeded.

Handle non-finite numeric values intentionally. Encode divergence as an explicit status or supported representation instead of silently dropping a complete batch or putting invalid JSON into an endless retry loop.

A completed/dead process must have a documented upload path if postmortem replay is a requirement. Do not assume `trackio.sync()` is that path: its documented deployment/sync workflow is tied to Hugging Face Spaces, and arbitrary self-hosted replay must be verified separately. [S18]

**Gate:** recovery is demonstrated with known synthetic event identities and counts. A statement that the SDK is asynchronous is not a test result.

# 12 Slurm status and per-cluster collectors

The dashboard should distinguish scheduler state, application outcome, logger liveness, training progress, and synchronization.

| Signal | What it establishes |
| --- | --- |
| Scheduler state and observation time | What Slurm last reported |
| Application outcome | What the program explicitly reported |
| Last heartbeat produced | When the logging process last reported liveness |
| Last advancing training step | When training last showed progress |
| Last upload received | When the server last received records |
| Collector freshness | Whether scheduler information is current |

A heartbeat thread can remain active while training is stuck. A healthy training process can lose connectivity. A missing heartbeat therefore produces a stale/unknown indication rather than an invented failed state.

Queued jobs require collector discovery or registration at submission, because the training process has not started. Maintain a mapping from cluster/job/array identifiers to logical runs when possible; show unmatched jobs honestly rather than fabricating experiment metadata.

Prefer an existing approved scheduler API or cached service. Otherwise run one permitted collector per cluster. Query only the user's jobs in batches, cache results centrally, and keep browser refreshes independent of scheduler queries.

Use `squeue` for current queue state and bounded `sacct` queries for terminal outcomes where accounting is configured. Detect supported output formats. Preserve the raw scheduler state alongside simplified display labels. Do not infer failure merely because a job disappeared from `squeue`. [S12] [S13] [S14]

A starting interval of roughly one batched current-user query per minute is a proposal to validate against each site's guidance, not a guaranteed allowed frequency. Back off after timeouts. Avoid a separate scheduler request per job or per browser.

Register metadata at submission if that fits the existing workflow, including tools such as the user's existing Slurm launcher. Preserve the batch process exit code. Slurm reads `#SBATCH` directives literally; shell variables inside them are not expanded as normal shell commands. [S15]

Collectors and relays should push outward from an appropriate approved host. The monitoring server does not need possession of the user's cluster private keys.

# 13 Performance requirements

The values below are proposed acceptance targets, not measured Trackio capabilities or unconditional promises. Adjust them against a representative workload and the user's actual phone connection.

| Area | Initial target |
| --- | --- |
| First useful overview with an existing login | Around 2 seconds on a normal phone connection |
| Cold browser load with an existing login | Around 3 seconds, with useful summaries before detailed graphs |
| Cached navigation between common views | Around 500 ms |
| Overview response | Approximately 200 KB or less for the first page of runs |
| Default chart response | Roughly 500 to 1000 points per selected series |
| Browser refresh while visible | Every 5 to 10 seconds initially |
| Metric delivery freshness during normal connectivity | Target roughly 20 seconds or better, subject to the measured SDK/storage cadence |
| Training impact | Aim for less than 1 percent additional wall time at the selected logging cadence |
| Logging-call latency | Record median, p95, and p99 under healthy and failed networking; investigate network-shaped stalls |
| Offline resource use | Explicit memory and disk budgets with a visible degraded state |

Record network conditions, cache state, fixture size, and whether authentication time is included. Separate server response time from browser rendering time. A synthetic toy curve proves connectivity, not practical performance.

Construct fixtures resembling the user's actual workload. If no inventory is yet available, begin with clearly synthetic fixtures such as 100 stored runs, a handful of visible active runs, several scalar metrics per run, and a long history with at least 100,000 points for a selected series. Expand only to address the observed workload or a concrete limit.

The first overview must remain bounded as total history grows. Fetch only the visible run page and selected summaries. Fetch chart detail and media on demand. Refresh incrementally and pause unnecessary refreshes when the page is hidden.

If Trackio's endpoints do not provide efficient bounds, add a small read adapter. Compute latest/best summaries incrementally or cache them; do not rescan all metric histories on each browser request.

For anomaly-sensitive curves, preserve extrema during downsampling. A min/max envelope per time or step bucket is a useful first design. Keep raw data available for zoom and export, and label smoothing or aggregation. Uniform sampling can hide short divergences.

# 14 Interface specification

## Overview

The default page shows active and recent runs, with one compact card or row per run. Include name, project, cluster, scheduler state when known, latest step, time since progress, last synchronization, the selected validation metric, and a small curve.

Make the distinction between stale data and failed execution visible without requiring a tooltip. Let the user pin a few metrics per project and filter by project, cluster, experiment label, and state.

Load the summary list first. A failed chart request must not prevent names, status, and last values from appearing.

## Run detail

Show selected scalar curves, configuration, code reference, attempt history, recent console output when explicitly enabled, and small scientific previews.

Use step, elapsed time, and wall-clock time appropriately and label the chosen axis. Preserve gaps; missing data should not become zero. Show attempt boundaries when a resumed checkpoint causes step rollback.

Keep large media behind thumbnails or an explicit open action. Start with a small number of field images or rollout clips. Keep multi-gigabyte checkpoints in their established storage, recording a useful reference if needed.

## Comparison

Select a small set of runs and compare consistent metrics, configuration differences, and chosen previews. Keep colors stable. Make differing units, resolutions, horizons, or datasets visible.

Add seed aggregation or confidence bands only when the statistical meaning and grouping are explicit. Do not average unrelated runs merely because their curve labels match.

## Implementation choice

First evaluate the standard dashboard on realistic data. If it meets the experience requirements, keep it and add only the missing Slurm/summary layer. Otherwise use the documented `--frontend` or `frontend_dir` extension. [S3]

Choose a modest frontend stack that the implementing agent can maintain and verify. A small static frontend is sufficient; a heavy framework is not a requirement. Conversely, framework choice cannot compensate for unbounded queries.

Use responsive layouts, readable touch targets, and clear empty/loading/error states. Preserve basic keyboard access and readable labels.

# 15 Validation matrix

Run destructive failure simulations only against disposable synthetic jobs or staging services. Keep the valuable research runs out of the test harness.

| Test | Required evidence |
| --- | --- |
| Server restart | Synthetic runs and configuration remain readable |
| Anonymous reads | Dashboard, API, and known media route reveal no experiment data |
| Incorrect machine token | Request is rejected clearly |
| Real SDK through final HTTPS URL | Initialize, log, upload a small image, and finish succeed |
| Server unavailable before initialization | Chosen wait budget is enforced, local recording continues, and recovery is demonstrated |
| Shutdown with an unreachable server | Chosen drain budget is enforced, pending records remain recoverable, and exit status is preserved |
| Mid-run server outage | Training/smoke progress continues; latency and buffer growth are recorded |
| Reconnection | Expected persisted records appear and duplicate behavior is established |
| Interrupted producer | Surviving records and lost tail are quantified |
| Disconnected normal exit | A subsequent supported recovery procedure is demonstrated |
| Restart or checkpoint resume | Logical experiment and attempt identities remain intelligible |
| Delayed old backlog | Current progress/status is not overwritten by older attempt data |
| Non-finite metric | Divergence is visible and does not poison unrelated logging |
| Invalid record | A permanent error is visible and does not loop indefinitely |
| Buffer or disk pressure | Resource use is bounded and degradation is visible |
| Two-process distributed smoke | Only the intended global metric stream is emitted |
| First cluster CPU job | Correct identity, visible progress, and honest terminal status |
| Second cluster CPU job | Its separate network/storage assumptions are verified |
| Real training overhead | Representative logging cadence is measured |
| Long-history phone view | Useful first screen and responsive selected curves meet the chosen budget |
| Backup restore | Runs, curves, configuration, and one referenced media item load |
| Existing sites | They remain available after deployment changes |

For native Trackio behavior that does not meet a desired test, record the failure and choose a documented workaround or change. Do not describe unimplemented custom features as existing backend capabilities.

# 16 Backups upgrades and operations

Back up the full persistent data tree, deployment manifest, and necessary configuration. Protect secrets separately. Record which databases, media, artifacts, and other files exist in the selected version.

Trackio's storage documentation describes per-project SQLite databases and startup migrations. Test upgrades against copies. Reinstalling an older package over migrated databases is not a complete rollback plan. [S10]

For the initial personal service, a short coordinated stop-and-copy backup is a reasonable option after outage/replay behavior has been validated. If online backups are needed, use SQLite's Online Backup API or another documented consistent snapshot method for each database, and coordinate media capture too. Copying a live database file alone is not an adequate general backup procedure. [S11]

Use an existing off-host destination where possible. A proposed starting retention is seven daily and four weekly backups, adjusted to available space and research requirements. This is a design default, not a scheduled action already created.

Demonstrate restore into an isolated directory and service. Verify data and media through the application. Record the restore steps and measured time.

An upgrade procedure should:

1. Record application/dependency/schema versions.
2. Preserve a consistent backup.
3. Test the new version on copied data.
4. Verify SDK compatibility, authentication, and important queries.
5. Switch the deployment deliberately.
6. Keep the prior application and matching data snapshot available.
7. Preserve post-upgrade data before any rollback so new writes are not silently discarded.

Include log rotation, disk-space monitoring, certificate/health visibility, and a credential-rotation procedure. Use the existing operations tools where possible. Add external notifications only after the user chooses the desired channel.

The runbook must answer: where is the service, where are data and pending client records, how is health checked, how is it restarted, how are tokens rotated, how are records recovered, how is a backup restored, and how is an upgrade rolled back?

# 17 Work sequence and decision gates

| Stage | Work | Completion gate |
| --- | --- | --- |
| 0 | Local execution and read-only inventory | Server and cluster routes are verified or precisely identified as blocked |
| 1 | Pinned Trackio contract and synthetic local trial | Actual SDK/API behavior and selected version are recorded |
| 2 | Private hosted staging service | Browser/SDK authentication, restart persistence, coexistence, and a small isolated backup restore pass |
| 3 | First cluster CPU smoke and outage tests | Compute-node connectivity and recovery behavior are demonstrated |
| 4 | One representative real training run | Correct metadata/rank behavior and acceptable overhead |
| 5 | Second and remaining clusters | Each transport and storage path is independently validated |
| 6 | Scheduler integration | Queued/terminal states and freshness are shown honestly |
| 7 | Representative UI evaluation | Decide whether stock UI is adequate |
| 8 | Targeted custom frontend/read adapter | Meet the chosen phone and history-size budgets |
| 9 | Operations review and final handoff | Working URL, versioned configuration, validation report, and runbook; repeat restore only if relevant configuration changed |

The first implementation session should focus on stages 0 to 2. Reaching a private working endpoint with a real SDK path is more valuable than starting with a polished mockup.

Within a stage, delegate independent work such as API-contract review, cluster discovery, or frontend fixtures. Keep deployment mutations and shared configuration edits under one owner so agents do not race on the server.

Use a short decision log at each gate: evidence, issue, chosen action, and remaining dependency. Do not continue optional testing once the relevant risk is resolved.

# 18 Criteria for keeping or replacing Trackio

Keep Trackio when private hosting, client recovery, identity, and the required read workload behave well enough. A custom frontend is justified by a specific interaction problem, not simply by a desire to use a preferred framework.

Add a read adapter when the backend is reliable but summaries or chart requests are too expensive. Keep it rebuildable and separate from vendor storage migrations.

Consider a small client journal or focused upstream-compatible fix when one clearly bounded reliability gap remains and the full protocol can be tested.

Reassess the backend if several core requirements need invasive changes: initialization stalls, persistent replay is unreliable, identity handling is unsuitable, and histories cannot be queried efficiently. Compare a thin UI over MLflow with a deliberately small custom ingestion service at that point. This is a fallback decision, not a reason to deploy multiple trackers now.

For a custom backend, define the complete event and persistence contract before implementation. A Python API, server-local SQLite, per-attempt records, and a small frontend are plausible components; their simplicity does not remove the need for idempotency, crash recovery, and truthful status.

# 19 Definition of done

The initial deployment is complete when:

- Sacha can open a stable private HTTPS URL on phone and laptop and promptly see useful run information.
- At least one synthetic or real job from every configured cluster reaches the dashboard through a verified route.
- One representative real training job demonstrates acceptable logging overhead.
- The behavior during service loss, process interruption, and resumption is documented with test results.
- Runs and attempts are identifiable, and stale data are not mistaken for failure or current progress.
- Scheduler information, when enabled, is separately timestamped and comes from an approved collector.
- Existing websites and services remain healthy.
- The service restarts automatically and retains its data.
- A backup has actually been restored, including referenced media.
- The implementation, dependency lock, deployment manifest, and runbook are available to the user.
- Any feature left incomplete is named explicitly, with its practical consequence and next action.

A local coding agent should carry the work through these gates rather than stop after producing configuration files.

# 20 Initial instruction for the local coding agent

```text
Implement this plan for Sacha Lewin.

Goal: a private, fast experiment monitor for several Slurm clusters, hosted
on sach@isach.be and usable from a phone or laptop.

Use my existing local SSH connections. First verify the actual execution
environment and inspect the server and cluster configuration. Recover
facts from existing configuration and working submission scripts rather
than asking me to repeat information that is already available.

Start with a pinned, supported Trackio release and its standard dashboard.
The researched baseline is 0.44.0. Verify the installed SDK/API contract,
including startup when the server is unavailable, write-token behavior,
read privacy, run identity, query sizes, and offline recovery.
Enforce explicit initialization and shutdown wait budgets with a working
local-recording fallback before adopting the logger for valuable runs.

Reuse the server's existing reverse proxy and service conventions. Deploy
an isolated service with persistent local storage, HTTPS, browser access
control, headless SDK authentication, restart behavior, and backups.
Protect read APIs and media as well as the HTML dashboard.
Restore a small staging backup before the first valuable training run.

Run short CPU smoke jobs on each cluster using its verified account and
partition. Test compute-node egress and use an approved relay if necessary.
Measure outage/replay behavior and integrate one real training project,
using global rank zero for the intended experiment metric stream.

Add honest scheduler status and freshness. Evaluate real phone usability
with representative histories. Build a custom frontend and compact read
adapter only where the measured workflow requires them.

Maintain an inventory, decision log, validation report, and runbook.
Proceed with the already requested setup and routine reversible work.
Ask only for genuinely missing access/MFA, material unresolved choices,
new costs, or changes that would disrupt unrelated systems.

Finish with the dashboard URL, exact deployment and client versions,
verified per-cluster integration, demonstrated recovery/restore steps,
and a precise list of any remaining limitations.
```

# 21 Sources

Sources were checked during planning on 2 November 2026. They establish documented product behavior; the acceptance targets and proposed architecture are implementation choices. The selected installed release remains the final compatibility reference.

- **S1** [Trackio 0.44.0 release metadata and requirements](https://pypi.org/project/trackio/0.44.0/)
- **S2** [Trackio self-hosted server](https://huggingface.co/docs/trackio/en/self_hosted_server)
- **S3** [Trackio dashboard and custom frontend](https://huggingface.co/docs/trackio/en/launch)
- **S4** [Trackio Python API reference](https://huggingface.co/docs/trackio/en/api)
- **S5** [Trackio environment variables and storage modes](https://huggingface.co/docs/trackio/en/environment_variables)
- **S6** [Trackio HTTP API and authentication behavior](https://huggingface.co/docs/trackio/en/api_mcp_server)
- **S7** [Trackio logging guide](https://huggingface.co/docs/trackio/en/track)
- **S8** [Trackio releases](https://github.com/gradio-app/trackio/releases) and [nonblocking logging fix](https://github.com/gradio-app/trackio/pull/704)
- **S9** [Trackio security policy](https://github.com/gradio-app/trackio/security)
- **S10** [Trackio storage schema and migrations](https://huggingface.co/docs/trackio/en/storage_schema)
- **S11** [SQLite WAL](https://www.sqlite.org/wal.html) and [consistent backups](https://www.sqlite.org/backup.html)
- **S12** [Slurm queue inspection](https://slurm.schedmd.com/squeue.html)
- **S13** [Slurm accounting](https://slurm.schedmd.com/sacct.html)
- **S14** [Slurm job states](https://slurm.schedmd.com/job_state_codes.html)
- **S15** [Slurm submission and environment](https://slurm.schedmd.com/sbatch.html)
- **S16** [PyTorch torchrun and rank semantics](https://docs.pytorch.org/docs/stable/elastic/run.html)
- **S17** [Local and cloud Codex environments](https://learn.chatgpt.com/docs/environments/modes)
- **S18** [Trackio deployment and synchronization workflows](https://huggingface.co/docs/trackio/en/deploy_embed)

