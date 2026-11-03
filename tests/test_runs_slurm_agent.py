import subprocess
import unittest
from unittest.mock import patch

from agent.runs_slurm_agent import duration, observe, parse_sacct, parse_squeue


class SlurmAgentTest(unittest.TestCase):
    def test_slurm_durations(self):
        self.assertEqual(duration('1-02:03:04'), 93784)
        self.assertEqual(duration('12:34'), 754)
        self.assertEqual(duration('UNLIMITED'), -1)

    def test_current_state_overrides_accounting_and_preserves_terminal(self):
        queue = '100|RUNNING|None|02:03|1:00:00|2026-11-02T12:00:00\n'
        accounting = '100|PENDING|0:0|00:00|1:00:00|Priority|2026-11-02T12:00:00|Unknown|Unknown\n101|TIMEOUT|1:0|1:00:00|1:00:00|None|Unknown|Unknown|Unknown\n101.batch|FAILED|1:0|00:00|1:00:00|None|Unknown|Unknown|Unknown\n'
        responses = [subprocess.CompletedProcess([], 0, queue), subprocess.CompletedProcess([], 0, accounting)]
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


if __name__ == '__main__':
    unittest.main()
