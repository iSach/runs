"""Disposable CPU linear regression; demonstrates real gradients, save and resume.

Use --directory on persistent storage. This is a test model, not research data.
"""
import argparse
import json
import math
import os
from pathlib import Path
import random
import time

from agent.runs_training import TrainingRun


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory', type=Path, required=True)
    parser.add_argument('--token-file', type=Path)
    parser.add_argument('--destination', required=True, help='your Runs site, for example https://runs.example.org')
    parser.add_argument('--cluster', default='mycluster')
    parser.add_argument('--steps', type=int, default=60)
    parser.add_argument('--interval', type=float, default=1)
    parser.add_argument('--resume', type=Path)
    args = parser.parse_args()
    random.seed(7)
    train = [(random.uniform(-1, 1), random.gauss(0, .02)) for _ in range(64)]
    a, b, start, resume = 0., 0., 0, None
    if args.resume:
        saved = json.loads(args.resume.read_text())
        a, b, start, resume = saved['a'], saved['b'], saved['step'], saved['resume']
    name = 'linear-' + os.environ.get('SLURM_JOB_ID', str(time.time_ns()))
    with TrainingRun(project='runs-training-validation', name=name, directory=args.directory,
            destination=args.destination, token_file=args.token_file, cluster=args.cluster,
            config={'model': 'linear', 'dataset': 'synthetic-y=2x+1', 'seed': 7, 'lr': .08,
                    'synthetic': True, 'purpose': 'disposable adapter validation'},
            metrics={'train/mse': {'unit': '1', 'direction': 'min'},
                     'val/mse': {'unit': '1', 'direction': 'min'}},
            primary_metric='val/mse', total_steps=args.steps, resume=resume) as run:
        for step in range(start+1, args.steps+1):
            residuals = [(a*x+b-(2*x+1+noise), x) for x, noise in train]
            da = 2*sum(r*x for r,x in residuals)/len(train)
            db = 2*sum(r for r,_ in residuals)/len(train)
            a, b = a-.08*da, b-.08*db
            val = sum((a*x+b-(2*x+1))**2 for x in (-.9, -.3, .3, .9))/4
            run.log({'train/mse': sum(r*r for r,_ in residuals)/len(train),
                     'val/mse': val, 'grad_norm': math.hypot(da, db), 'lr': .08}, step=step)
            if step % 10 == 0:
                path = args.directory/'model.json'
                temp = path.with_suffix('.tmp')
                temp.write_text(json.dumps({'a': a, 'b': b, 'step': step,
                    'resume': {'project': 'runs-training-validation', 'run': name,
                               'step': step, **run.identity}}))
                os.replace(temp, path)
                run.checkpoint(path, step=step)
            time.sleep(args.interval)
    print(json.dumps({'name': name, 'steps': args.steps, 'val_mse': val, 'identity': run.identity,
                      'local_error': run.error, 'journal': str(args.directory)}))


if __name__ == '__main__':
    main()
