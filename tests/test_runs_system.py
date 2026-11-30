import builtins
import importlib
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from agent import runs_system
from agent.runs_system import GpuReader, SystemSampler, _cgroup_memory, _node_memory, cpu_utilization, system_pending, visible_gpus
from agent.runs_training import TrainingRun

FAKE_SMI = '''#!/bin/sh
case "$1" in
  --query-gpu=index,*)
    echo "0, GPU-aaaa, 87, 40, 30720, 81920, 66, 312.5, 400.00"
    echo "1, GPU-bbbb, [N/A], 0, 1024, 81920, 35, 60.1, 400.00"
    echo "2, GPU-cccc, 5, 1, 0, 81920, 30, 50.0, 400.00" ;;
  --query-gpu=uuid,clocks_event_reasons.*) exit 2 ;;  # old driver: unknown field
  --query-gpu=uuid,clocks_throttle_reasons.*)
    echo "GPU-aaaa, Active, Not Active, Not Active"
    echo "GPU-bbbb, Not Active, Not Active, Not Active"
    echo "GPU-cccc, Not Active, [N/A], Not Active" ;;
esac
'''


class SystemSamplingTests(unittest.TestCase):
    def test_cpu_utilization_uses_deltas_of_allowed_cores(self):
        before = {0: (100, 1000), 1: (0, 1000)}
        after = {0: (600, 2000), 1: (0, 2000), 5: (999, 999)}   # core 5 has no baseline
        self.assertAlmostEqual(cpu_utilization(before, after), 25.0)
        self.assertIsNone(cpu_utilization(after, after))

    def test_memory_prefers_the_nearest_cgroup_with_a_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            job = root/'system.slice/slurmstepd.scope/job_42'
            task = job/'step_0/user/task_0'
            task.mkdir(parents=True)
            (task/'memory.max').write_text('max\n'); (task/'memory.current').write_text('100\n')
            (job/'memory.max').write_text(str(8*1024**3)); (job/'memory.current').write_text(str(2*1024**3))
            proc = root/'proc-cgroup'; proc.write_text('0::/system.slice/slurmstepd.scope/job_42/step_0/user/task_0\n')
            self.assertEqual(_cgroup_memory(str(root), str(proc)), (2*1024**3, 8*1024**3))
            proc.write_text('0::/\n')
            (root/'memory.max').write_text('max')
            self.assertIsNone(_cgroup_memory(str(root), str(proc)))       # unlimited: use the node
            meminfo = root/'meminfo'; meminfo.write_text('MemTotal:       1000 kB\nMemFree: 1 kB\nMemAvailable:    250 kB\n')
            self.assertEqual(_node_memory(str(meminfo)), (750*1024, 1000*1024))

    def test_visible_gpus_follow_cuda_visible_devices(self):
        rows = [{'index': str(i), 'uuid': f'GPU-{i}{i}{i}'} for i in range(4)]
        self.assertEqual(visible_gpus(rows, None), rows)
        self.assertEqual([r['index'] for r in visible_gpus(rows, '3,1')], ['3', '1'])
        self.assertEqual([r['index'] for r in visible_gpus(rows, 'GPU-222')], ['2'])
        self.assertEqual(visible_gpus(rows, ''), [])
        # A device cgroup shows (and renumbers) only this job's two GPUs.
        self.assertEqual(visible_gpus(rows[:2], '5,6'), rows[:2])

    def test_gpu_reader_parses_nvidia_smi_and_old_throttle_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            smi = Path(tmp)/'nvidia-smi'; smi.write_text(FAKE_SMI); smi.chmod(0o700)
            reader = GpuReader(str(smi))
            with patch.dict(os.environ, {'CUDA_VISIBLE_DEVICES': '0,1'}):
                metrics = reader.read()
            self.assertEqual(reader.throttle_prefix, 'clocks_throttle_reasons')
        self.assertEqual(metrics['gpu/0/utilization'], 87)
        self.assertEqual(metrics['gpu/0/allocated_memory'], 30)          # MiB -> GiB
        self.assertEqual(metrics['gpu/0/total_memory'], 80)
        self.assertEqual((metrics['gpu/0/power'], metrics['gpu/0/power_limit'], metrics['gpu/0/temp']), (312.5, 400, 66))
        self.assertEqual((metrics['gpu/0/throttle_thermal'], metrics['gpu/0/throttle_power']), (1, 0))
        self.assertNotIn('gpu/1/utilization', metrics)                   # [N/A] is unknown, not zero
        self.assertEqual(metrics['gpu/mean_utilization'], 87)
        self.assertNotIn('gpu/2/temp', metrics)                          # not visible to this job
        self.assertEqual(GpuReader('/nonexistent/nvidia-smi').read(), {})
        with patch('shutil.which', return_value=None):
            self.assertEqual(GpuReader().read(), {})

    def test_training_run_samples_in_the_background_with_stdlib_only(self):
        original = builtins.__import__

        def restricted(name, *args, **kwargs):
            if name.split('.')[0] in ('httpx', 'trackio', 'psutil', 'pynvml'):
                raise AssertionError('producer imported optional/network code')
            return original(name, *args, **kwargs)

        with tempfile.TemporaryDirectory() as tmp, patch('shutil.which', return_value=None):
            with patch('builtins.__import__', side_effect=restricted):
                importlib.reload(runs_system)
                with TrainingRun(project='system', name='run', directory=Path(tmp)/'journal', config={},
                                 destination='https://offline.example.test', upload=False, system_interval=.1) as run:
                    deadline = time.monotonic()+5
                    while run.system.count < 2 and time.monotonic() < deadline:
                        time.sleep(.05)
                    run.log({'train/loss': 1.0}, step=1)
            importlib.reload(runs_system)
            records = [json.loads(line) for line in (run.directory/'system.jsonl').read_text().splitlines()]
            self.assertGreaterEqual(len(records), 2)
            self.assertFalse(run.system._thread.is_alive())
            self.assertIsNone(run.error)
            for record in records:
                self.assertEqual((record['type'], record['schema_version']), ('system', 1))
                self.assertTrue(0 <= record['metrics']['cpu/utilization'] <= 100)
                self.assertTrue(0 < record['metrics']['memory/percent'] <= 100)
                self.assertFalse(any(key.startswith('gpu/') for key in record['metrics']))
            self.assertTrue(system_pending(run.directory))

    def test_sampling_can_be_disabled_and_failures_only_warn(self):
        with tempfile.TemporaryDirectory() as tmp:
            with TrainingRun(project='system', name='off', directory=Path(tmp)/'off', config={},
                             destination='https://offline.example.test', upload=False, system_interval=None) as run:
                self.assertIsNone(run.system)
            self.assertFalse((run.directory/'system.jsonl').exists())
            messages = []
            sampler = SystemSampler(Path(tmp)/'missing-dir', on_error=messages.append)
            self.assertFalse(sampler.append({'cpu/utilization': 1.0}))
            self.assertFalse(sampler.append({'cpu/utilization': 1.0}))
            self.assertEqual(messages, ['system samples not recorded: FileNotFoundError'])
            with self.assertRaises(ValueError):
                SystemSampler(tmp, interval=0)

    def test_incomplete_tail_is_not_pending(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            sampler = SystemSampler(directory)
            sampler.append({'cpu/utilization': 1.0})
            size = (directory/'system.jsonl').stat().st_size
            (directory/'system-checkpoint.json').write_text(json.dumps({'attempt_id': 'x', 'offset': size}))
            self.assertFalse(system_pending(directory))
            with (directory/'system.jsonl').open('ab') as file:
                file.write(b'{"type":"sys')                                  # killed mid-write
            self.assertFalse(system_pending(directory))


if __name__ == '__main__':
    unittest.main()
