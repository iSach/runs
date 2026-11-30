# Slurm observer

The observer reads your jobs from `squeue` and `sacct` and sends their states to your Runs server. Runs uses these states to show LIVE, QUEUED, STALE, TIMEOUT, OOM and the other statuses.

## Test without sending data

On a login node:

```bash
RUNS_CLUSTER=mycluster python3 agent/runs_slurm_agent.py --dry-run
```

Make sure that the job IDs and states are correct. Each run queries `squeue` and seven days of `sacct`. Read the policy of your cluster before you start recurring queries.

## Start the observer

`runs_observer_service.py` does one observation and one upload, then stops. Start it one time each minute with cron:

```
* * * * * cd $HOME/runs && python3 agent/runs_observer_service.py --cluster mycluster --server https://runs.example.org --token-file $HOME/.config/runs/write-token --state-dir $HOME/.local/state/runs
```

- `--cluster` must be the same as `cluster=` in `TrainingRun`.
- The token file must be readable only by you (mode 600).
- The Python in the cron line must have `httpx`.

If your cluster lets you use systemd user services, use `runs-agent.service.example` and `runs-agent.timer.example` in place of cron. Copy them to `~/.config/systemd/user/` with the names `runs-agent.service` and `runs-agent.timer`, and change the paths.

## How it keeps data

- The observer writes each observation to a local SQLite queue first. It deletes an observation only after the server confirms it. A retry uses the same IDs.
- A lock stops two observers at the same time. Each run stops after 55 seconds.
- If a query or an upload fails, the observer waits longer before the next try, up to 15 minutes.
- The queue can hold 32 MiB. When the queue is full, new observations stop, but old observations stay.
- The observer keeps the final state of a job for 90 days.
- If a Slurm query fails, the observer sends `agent/error=1` and no job states. Runs then shows the state as unknown.

The observer cannot recover a job state that Slurm did not return. It also cannot recover data that was lost with the host.

## Training metadata helper

`runs_init.runs_init` adds `runs_slurm` and `runs_meta` metadata to a Trackio run. It uses the Trackio SDK, which can lose data when the network stops. For important runs, use `TrainingRun` from `runs_training.py`.
