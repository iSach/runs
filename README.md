# Slurm experiment monitor: evaluation

This directory contains a private experiment monitor at the synthetic staging stage. The authenticated dashboard is at https://runs.isach.be, and a public demo with simulated data is at https://demo.runs.isach.be; no valuable training integration has been deployed. Start with [the runbook](docs/RUNBOOK.md), [inventory](docs/INVENTORY.md), [decisions](docs/DECISIONS.md), and [validation results](docs/VALIDATION.md). The supplied implementation plan is in [docs/PLAN.md](docs/PLAN.md).

The isolated `.venv` contains Trackio 0.44.0 and the dependency versions listed in `requirements-evaluation.txt`. This is an evaluation environment, not a deployment lock or a production configuration. Both trial scripts use disposable loopback services and temporary data. Run them with `.venv/bin/python scripts/local_trial.py` and `.venv/bin/python scripts/offline_trial.py`; loopback access must be permitted by the execution environment. The offline test currently exits with a failure because it reproduces an unresolved replay problem.

The [`auth/`](auth/) directory contains the passkey and machine-authentication staging configuration. `scripts/machine_auth_trial.py` checks its machine route locally. Screenshots of the stock and adjusted interfaces with synthetic data are in [`docs/`](docs/). Playwright was added to the evaluation environment for browser capture and is not included in the Trackio-only evaluation dependency snapshot.

Do not use this evaluation setup for valuable experiments until the privacy, recovery, and operational gates in the plan are met.
