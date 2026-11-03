"""Optional metadata helper; native Trackio offline reliability is unproven."""
import os


def runs_init(project, name, config, *, total_steps, primary_metric, primary_unit='', resume_step=0,
              ckpt_dir=None, ckpt_path_template=None, resume_cmd=None, parent=None, **kwargs):
    import trackio
    if isinstance(resume_step, bool) or not isinstance(resume_step, int) or resume_step < 0:
        raise ValueError('resume_step must be a non-negative integer')
    slurm = {'cluster': os.environ.get('RUNS_CLUSTER') or os.environ.get('SLURM_CLUSTER_NAME'),
             'job_id': os.environ.get('SLURM_JOB_ID'), 'node': os.environ.get('SLURMD_NODENAME'),
             'partition': os.environ.get('SLURM_JOB_PARTITION'), 'gpus': os.environ.get('SLURM_GPUS_ON_NODE')}
    runs = {'total_steps': total_steps, 'primary_metric': primary_metric, 'primary_unit': primary_unit}
    for key, value in {'ckpt_dir':ckpt_dir, 'ckpt_path_template':ckpt_path_template,
                       'resume_cmd':resume_cmd, 'parent':parent}.items():
        if value is not None:
            runs[key] = value
    kwargs.setdefault('auto_log_gpu', True)
    kwargs.setdefault('auto_log_cpu', True)
    run = trackio.init(project=project, name=name, config={**config, 'runs_slurm': slurm, 'runs_meta': runs},
                       server_url=os.environ.get('TRACKIO_SERVER_URL'), resume='allow', **kwargs)
    event = {'_event/attempt': 1, '_attempt/resume_step': resume_step}
    if slurm['job_id'] and slurm['job_id'].isdigit():
        event['_attempt/job_id'] = int(slurm['job_id'])
    trackio.log(event, step=resume_step)
    return run


def runs_checkpoint(step, size_bytes):
    import trackio
    if isinstance(step, bool) or not isinstance(step, int) or step < 0:
        raise ValueError('step must be a non-negative integer')
    if isinstance(size_bytes, bool) or not isinstance(size_bytes, int) or size_bytes < 0:
        raise ValueError('size_bytes must be a non-negative integer')
    trackio.log({'_event/ckpt': 1, '_ckpt/bytes': size_bytes}, step=step)


def runs_fork(parent_project, parent_run, step, name, *, project, config, parent_id=None, **kwargs):
    if isinstance(step, bool) or not isinstance(step, int) or step < 0:
        raise ValueError('fork step must be a non-negative integer')
    parent = {'project':parent_project, 'run':parent_run, 'step':step}
    if parent_id is not None:
        parent['id'] = parent_id
    return runs_init(project, name, config, parent=parent, resume_step=step, **kwargs)
