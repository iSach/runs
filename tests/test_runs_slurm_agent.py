import subprocess
import unittest
from unittest.mock import patch

from agent.runs_slurm_agent import allocation_metrics, duration, observe, parse_estimates, parse_fairshare, parse_sacct, parse_squeue, requested_gpus


class SlurmAgentTest(unittest.TestCase):
    def test_slurm_durations(self):
        self.assertEqual(duration('1-02:03:04'), 93784)
        self.assertEqual(duration('12:34'), 754)
        self.assertEqual(duration('UNLIMITED'), -1)

    def test_current_state_overrides_accounting_and_preserves_terminal(self):
        queue = '100|RUNNING|None|02:03|1:00:00|2026-11-02T12:00:00\n'
        accounting = '100|PENDING|0:0|00:00|1:00:00|Priority|2026-11-02T12:00:00|Unknown|Unknown\n101|TIMEOUT|1:0|1:00:00|1:00:00|None|Unknown|Unknown|Unknown\n101.batch|FAILED|1:0|00:00|1:00:00|None|Unknown|Unknown|Unknown\n'
        responses = [subprocess.CompletedProcess([], 0, queue), subprocess.CompletedProcess([], 0, accounting), subprocess.CompletedProcess([], 0, ''), subprocess.CompletedProcess([], 0, '')]
        with patch('agent.runs_slurm_agent.subprocess.run', side_effect=responses) as runner:
            row = observe('sample', now=1800000000, runner=runner)
        self.assertEqual(row['job/100/state'], 2)
        self.assertEqual(row['job/101/state'], 5)
        self.assertFalse(any('101.batch' in key for key in row))
        self.assertEqual(row['agent/observed_unix'], 1800000000)

    def test_errors_do_not_publish_partial_jobs(self):
        def fail(*args, **kwargs):
            raise subprocess.TimeoutExpired('squeue', 8)
        row = observe('sample', now=10, runner=fail)
        self.assertEqual(row['agent/error'], 1)
        self.assertFalse(any(key.startswith('job/') for key in row))

    def test_invalid_rows_do_not_silently_look_healthy(self):
        with self.assertRaises(ValueError):
            parse_squeue('broken|row', 0)
        self.assertEqual(parse_sacct('123.batch|FAILED|1:0|00:00|00:01|None|Unknown|Unknown|Unknown', 0), {})

    def test_estimates_gpus_and_fairshare_preserve_unknowns(self):
        jobs = {'123':{'state':1}}
        parse_estimates('123|cpu|2030-01-01T00:00:00\n', jobs, 0)
        self.assertGreater(jobs['123']['est_start_s'],0)
        self.assertEqual(jobs['123']['queue_pos'],1)
        self.assertEqual(requested_gpus('cpu=4,gres/gpu=2,gres/gpu:a100=2'),2)
        self.assertIsNone(requested_gpus('cpu=4,mem=20G'))
        self.assertEqual(parse_fairshare('sample|0.75|\n','sample'),.75)
        self.assertIsNone(parse_fairshare('sample|unknown|\n','sample'))

    def test_allocation_data_is_validated_and_missing_is_omitted(self):
        self.assertEqual(allocation_metrics({'used_h':0,'total_h':100,'reset_ts':123}),{'cluster/alloc_used_h':0,'cluster/alloc_total_h':100,'cluster/alloc_reset_ts':123})
        self.assertEqual(allocation_metrics({'used_h':float('nan'),'total_h':-1,'reset_ts':None}),{})
        rows = parse_sacct('123|COMPLETED|0:0|01:00|02:00|None|Unknown|2026-01-01T00:00:00|2026-01-01T01:00:00|gres/gpu=4|gres/gpu=2', 0)
        self.assertEqual(rows['123']['req_gpus'],4)
        self.assertEqual(rows['123']['alloc_gpus'],2)
        self.assertIn('end_ts',rows['123'])


if __name__ == '__main__':
    unittest.main()
