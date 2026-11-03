"""Optional metadata helper; native Trackio offline reliability is unproven."""
import os


def runs_init(project, name, config, *, total_steps, primary_metric, primary_unit='', resume_step=0, **kwargs):
    import trackio
    if isinstance(resume_step, bool) or not isinstance(resume_step, int) or resume_step < 0:
        raise ValueError('resume_step must be a non-negative integer')
    slurm = {'cluster': os.environ.get('RUNS_CLUSTER') or os.environ.get('SLURM_CLUSTER_NAME'),
             'job_id': os.environ.get('SLURM_JOB_ID'), 'node': os.environ.get('SLURMD_NODENAME'),
             'partition': os.environ.get('SLURM_JOB_PARTITION'), 'gpus': os.environ.get('SLURM_GPUS_ON_NODE')}
    runs = {'total_steps': total_steps, 'primary_metric': primary_metric, 'primary_unit': primary_unit}
    run = trackio.init(project=project, name=name, config={**config, 'runs_slurm': slurm, 'runs_meta': runs},
                       server_url=os.environ.get('TRACKIO_SERVER_URL'), resume='allow', **kwargs)
    event = {'_event/attempt': 1, '_attempt/resume_step': resume_step}
    if slurm['job_id'] and slurm['job_id'].isdigit():
        event['_attempt/job_id'] = int(slurm['job_id'])
    trackio.log(event, step=resume_step)
    return run
