import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import warnings

from agent.runs_training import TrainingRun
from agent.runs_training_upload import pending


class TrainingIntegrationTests(unittest.TestCase):
    def test_rank_filter_resume_identity_and_checkpoint(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            kwargs = dict(project='science', name='trial', config={'seed': 7},
                          destination='https://ingest.example.test', upload=False)
            with patch.dict(os.environ, {'RANK': '1', 'LOCAL_RANK': '0'}):
                with TrainingRun(directory=base/'rank1', **kwargs) as run:
                    self.assertFalse(run.log({'loss': .1}, step=1))
                self.assertFalse((base/'rank1').exists())
            with patch.dict(os.environ, {'RANK': '0', 'SLURM_JOB_ID': '17'}):
                with TrainingRun(directory=base/'first', cluster='alan', **kwargs) as first:
                    first.log({'loss': float('nan')}, step=1)
                    ckpt = base/'checkpoint'
                    ckpt.write_bytes(b'atomic checkpoint')
                    first.checkpoint(ckpt, step=1)
            resume = {'project': 'science', 'run': 'trial', 'step': 1, **first.identity}
            with TrainingRun(directory=base/'resumed', resume=resume, **kwargs) as second:
                second.log({'loss': .05}, step=2)
            self.assertEqual(first.identity['logical_run_id'], second.identity['logical_run_id'])
            self.assertNotEqual(first.identity['id'], second.identity['id'])
            rows = [json.loads(line) for line in (base/'first/events.jsonl').read_text().splitlines()]
            self.assertEqual(rows[0]['config']['runs_slurm']['job_id'], '17')
            self.assertEqual(rows[2]['nonfinite'], {'loss': 'nan'})
            self.assertEqual(rows[3]['metrics'], {'_event/ckpt': 1})
            self.assertTrue(pending(base/'first'))

    def test_offline_does_not_mask_training_error_or_send_network(self):
        with tempfile.TemporaryDirectory() as tmp, patch('httpx.Client', side_effect=AssertionError('producer used network')):
            path = Path(tmp)/'run'
            with self.assertRaisesRegex(RuntimeError, 'trainer error'):
                with TrainingRun(project='science', name='trial', directory=path,
                        config={}, destination='https://offline.example.test', upload=False) as run:
                    self.assertTrue(run.log({'loss': .1}, step=2))
                    raise RuntimeError('trainer error')
            last = json.loads((path/'events.jsonl').read_text().splitlines()[-1])
            self.assertEqual((last['outcome'], last['step']), ('failed', 2), 'the outcome carries the last logged step')

    def test_storage_full_is_visible_and_training_continues(self):
        with tempfile.TemporaryDirectory() as tmp, warnings.catch_warnings(record=True) as notices:
            warnings.simplefilter('always')
            with TrainingRun(project='science', name='trial', directory=Path(tmp)/'run',
                    config={}, destination='https://offline.example.test', max_bytes=1024, upload=False) as run:
                for step in range(50):
                    run.log({'loss': .1}, step=step)
            self.assertIn('budget', run.error)
            self.assertEqual(len(notices), 1)

    def test_batched_journal_syncs_groups_and_finish(self):
        with tempfile.TemporaryDirectory() as tmp, patch('client.journal.os.fsync') as sync:
            with TrainingRun(project='science', name='trial', directory=Path(tmp)/'run',
                    config={}, destination='https://offline.example.test', upload=False,
                    system_interval=None, sync_every=3) as run:
                # The header and directory are durable before the first log.
                self.assertEqual(sync.call_count, 2)
                run.log({'loss': .3}, step=1)
                self.assertEqual(sync.call_count, 2)
                run.log({'loss': .2}, step=2)
                self.assertEqual(sync.call_count, 3)
                run.log({'loss': .1}, step=3)
            self.assertEqual(sync.call_count, 4)


if __name__ == '__main__':
    unittest.main()
