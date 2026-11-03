"""Optional metadata helper; native Trackio offline reliability is unproven."""
import os


def runs_init(project, name, config, *, total_steps, primary_metric, primary_unit='', **kwargs):
    import trackio
    slurm = {'cluster': os.environ.get('RUNS_CLUSTER') or os.environ.get('SLURM_CLUSTER_NAME'),
             'job_id': os.environ.get('SLURM_JOB_ID'), 'node': os.environ.get('SLURMD_NODENAME'),
             'partition': os.environ.get('SLURM_JOB_PARTITION'), 'gpus': os.environ.get('SLURM_GPUS_ON_NODE')}
    runs = {'total_steps': total_steps, 'primary_metric': primary_metric, 'primary_unit': primary_unit}
    return trackio.init(project=project, name=name, config={**config, 'runs_slurm': slurm, 'runs_meta': runs},
                        server_url=os.environ.get('TRACKIO_SERVER_URL'), resume='allow', **kwargs)
