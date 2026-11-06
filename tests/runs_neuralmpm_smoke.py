"""Disposable CPU test of NeuralMPM's W&B mirror, using real gradient updates.

Run in the NeuralMPM environment on Alan, not in a research output directory.
"""
import json
import os
from pathlib import Path
from types import SimpleNamespace
import time

import torch
import wandb

from neuralmpm.training.runs_monitor import attach_runs


def main():
    torch.manual_seed(7)
    job = os.environ['SLURM_JOB_ID']
    name = 'neuralmpm-mirror-cpu-'+job
    output = Path.home()/'.local/share/runs-training/mirror-validation'/job
    output.mkdir(parents=True, exist_ok=False)
    args = SimpleNamespace(project='NeuralMPM-monitor-validation', name=name,
        dataset='synthetic-linear-validation', grid_size=16, seed=7,
        eval_max_frames=1, eval_max_sims=1, resume_checkpoint='', buffers=45)
    step = 0
    run = attach_runs(wandb.init(project=args.project,mode='disabled'),args,output,lambda:step,45)
    assert hasattr(run,'_runs'), 'mirror was not enabled'
    model = torch.nn.Linear(1,1)
    optimizer = torch.optim.SGD(model.parameters(),lr=.08)
    x = torch.linspace(-1,1,64)[:,None]
    for step in range(1,46):
        optimizer.zero_grad()
        prediction = model(x)
        loss = ((prediction-(2*x+1))**2).mean()
        loss.backward(); optimizer.step()
        run.log({'train/loss':loss.item(),'eval/selected_valid_legacy_mse':loss.item(),
                 'train/optimizer_step':step,'synthetic':1})
        if step % 10 == 0:
            checkpoint = output/'model.ckpt'
            torch.save(model.state_dict(),checkpoint)
            run.runs_checkpoint(checkpoint,step=step)
    from agent.runs_previews import render_fields
    import numpy as np
    values = np.tile(x.numpy().reshape(-1),(64,1))
    with torch.no_grad():
        predicted = np.tile(model(x).numpy().reshape(-1),(64,1))
    fields = render_fields(output/'fields',2*values+1,predicted)
    run._runs.preview(field='linear-field',step=45,unit='1',context={'dataset':args.dataset,'frame':0,'sample':'validation-only'},**fields)
    run.finish()
    print(json.dumps({'name':name,'output':str(output),'steps':step,'mse':loss.item(),
                      'identity':run._runs.identity,'local_error':run._runs.error}),flush=True)


if __name__ == '__main__':
    main()
