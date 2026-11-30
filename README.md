# Runs

Runs shows the status of your Slurm training jobs on your phone. It is a small dashboard that you install on your own server.

**[Open the demo](https://demo.runs.isach.be)**. The demo uses simulated data. You do not need an account.

<p>
  <img src="docs/readme/phone.png" alt="Run list on a phone: two live runs, one queued, one that hit its time limit, one finished" width="300">
  &nbsp;
  <img src="docs/readme/stale.png" alt="A run that Slurm reports as running, with no data for two hours and both GPUs idle" width="520">
</p>

*Right: Slurm reports that the job runs. But no data came for two hours, and the two GPUs show 0 % use. Runs shows the run as STALE and the GPUs as IDLE.*

## Features

- **Slurm status.** An observer reads `squeue` and `sacct` one time each minute. Each run gets one status: LIVE, QUEUED, STALE, DONE, FAILED, TIMEOUT, OOM, PREEMPTED or CANCELLED.
- **Phone first.** The run list shows problems first. Drag on a chart to read the values. The last data opens from the cache, also when you are offline.
- **Charts and media.** Each metric gets a chart. You can compare up to eight runs. On an installed Runs server, open an enlarged chart to export exact CSV. Runs also shows images, videos, curves, and GPU and CPU use.
- **Small page.** The page is HTML, CSS and JavaScript, with no framework and no build step. The demo loads 17 requests and 80 KB. A public W&B workspace loads 690 requests and 7.3 MB (measured on 18 November 2026).
- **Your data stays on your server.** Runs keeps the data in [Trackio](https://github.com/gradio-app/trackio), which keeps each project in one SQLite file.

Runs does not have reports, sweeps, artifact versions or alerts.

## Run Runs on your computer

You must have Python 3.10 or later.

1. Get the code and install it:
   ```bash
   git clone https://github.com/iSach/runs && cd runs
   python3 -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt
   ```
2. Start Runs:
   ```bash
   trackio show --frontend ./runs-ui
   ```
3. Open [http://127.0.0.1:7860/?demo=1](http://127.0.0.1:7860/?demo=1). Runs shows three simulated projects. If Trackio shows a different address, use that address.

To see your own data, log it with the Trackio API. Then open [http://127.0.0.1:7860](http://127.0.0.1:7860) without `?demo=1`.

```python
import trackio

trackio.init(project="quickstart", name="lr-3e-4", config={"lr": 3e-4})
for step in range(200):
    trackio.log({"train/loss": 1 / (step + 1)}, step=step)
trackio.finish()
```

This local server has no sign-in. Do not make it available on a network. To install Runs for a team, refer to [Install a server](#install-a-server).

## Install a server

You must have:

- A Linux server with Docker and Docker Compose.
- A DNS name for the server, for example `runs.example.org`.
- Ports 80 and 443 open on the server.

Do these steps on the server:

1. Get the code and make your settings file:
   ```bash
   git clone https://github.com/iSach/runs && cd runs && cp .env.example .env
   ```
2. In `.env`, set `RUNS_DOMAIN` to your DNS name.
3. Start Runs. Caddy gets a TLS certificate automatically.
   ```bash
   docker compose up -d
   ```
4. Make an admin account. The command asks for a password.
   ```bash
   docker compose exec runs add-admin alice
   ```
5. Open `https://runs.example.org` and sign in.

To add more people, open the account menu, select **Admin**, and send an invitation. Each person signs in with a passkey or a password. To send invitations by email, set the `RUNS_SMTP_*` values in `.env`.

Trackio lets all persons read all projects. Thus, Runs does not expose Trackio directly. Caddy sends each request through one of two checks:

- A request with the upload token goes to Trackio only if the token is correct.
- All other requests must come from a person who signed in. These requests can only read data.

For more data, refer to [auth/README.md](auth/README.md).

**Update:** `git pull && docker compose up -d --build`

**Back up:** All data is in the Docker volume `runs-data`. To copy it to a file, stop Runs for a short time:

```bash
docker compose stop runs
docker compose run --rm -T runs tar czf - -C /data . > runs-backup.tgz
docker compose start runs
```

## Send data from a cluster

1. On the server, show the upload token:
   ```bash
   docker compose exec runs write-token
   ```
2. On the cluster, put the token in a file that only you can read. Paste the token, then push Ctrl-D.
   ```bash
   mkdir -p ~/.config/runs && (umask 077; cat > ~/.config/runs/write-token)
   ```
3. On the cluster, get the code and install `httpx`:
   ```bash
   git clone https://github.com/iSach/runs ~/runs && pip install --user httpx
   ```
4. In your job script, add `~/runs` to `PYTHONPATH`. In your training script, use `TrainingRun`:
   ```python
   from agent.runs_training import TrainingRun

   with TrainingRun(project="my-project", name="model-seed7",
                    directory="/persistent/runs/attempt-001",
                    destination="https://runs.example.org",
                    token_file="~/.config/runs/write-token", cluster="mycluster",
                    config={"seed": 7, "lr": 3e-4},
                    primary_metric="val/loss", total_steps=100_000) as run:
       for step in range(100_000):
           ...
           run.log({"train/loss": loss, "val/loss": val}, step=step)
   ```
5. Start the Slurm observer. Add this line to your crontab (`crontab -e`). Use the same cluster name as in `TrainingRun`.
   ```
   * * * * * cd $HOME/runs && python3 agent/runs_observer_service.py --cluster mycluster --server https://runs.example.org --token-file $HOME/.config/runs/write-token --state-dir $HOME/.local/state/runs
   ```

`TrainingRun` writes each metric to a journal on the disk. A different process sends the journal to the server. Thus, your training loop does not wait for the network. If the network stops, the data stays on the disk until the next upload. Only rank 0 records data, so multi-GPU jobs need no changes.

`TrainingRun` also records GPU and CPU use, images (`run.media`), curves (`run.curve`) and checkpoints. For more data, refer to [docs/runs-ui/TRAINING.md](docs/runs-ui/TRAINING.md).

Before you add the cron line, make sure that your cluster lets you run cron jobs on the login node. To test the observer without sending data, refer to [agent/README.md](agent/README.md).

## Status

Runs is new. The author uses it on a small number of HPC clusters. Runs has unit tests, browser tests in Chromium and WebKit, and fault tests for the uploader. For important runs, also keep your usual logger until Runs has more use.

The interface uses the [Berkeley Mono](https://usgraphics.com/products/berkeley-mono) font if you install it in `runs-ui/fonts/`. This font is not free, so Runs does not include it. If the font is not installed, Runs uses JetBrains Mono or your system monospace font.

Reports and questions from other Slurm sites are welcome. Open an issue.

## Development

You must have Python 3.10 or later, Node.js 20 or later, and Playwright with Chromium.

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt playwright && .venv/bin/playwright install chromium
```

```bash
scripts/check
```

`scripts/check` runs the unit tests in about 3 seconds. `scripts/check ui` also runs the browser test. `scripts/check all` also runs the server tests. [CLAUDE.md](CLAUDE.md) tells when to use each check.

Design notes: [SPEC](docs/runs-ui/SPEC.md), [implementation notes](docs/runs-ui/IMPLEMENTATION.md).

## License

MIT. Refer to [LICENSE](LICENSE).
