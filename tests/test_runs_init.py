import sys
import unittest
from unittest.mock import MagicMock, patch

from agent.runs_init import runs_checkpoint, runs_fork, runs_init


class RunsInitTest(unittest.TestCase):
    def test_fork_metadata_and_attempt_event(self):
        trackio = MagicMock()
        with patch.dict(sys.modules, {'trackio':trackio}), patch.dict('os.environ', {'SLURM_JOB_ID':'741','RUNS_CLUSTER':'test'}):
            runs_fork('parent-project','parent-run',30,'child',project='child-project',config={'seed':3},total_steps=100,primary_metric='loss')
        args = trackio.init.call_args.kwargs
        self.assertEqual(args['config']['runs_meta']['parent']['step'],30)
        self.assertEqual(args['config']['runs_slurm']['job_id'],'741')
        trackio.log.assert_called_once_with({'_event/attempt':1,'_attempt/job_id':741,'_attempt/resume_step':30},step=30)

    def test_checkpoint_rejects_invalid_data(self):
        trackio = MagicMock()
        with patch.dict(sys.modules, {'trackio':trackio}):
            runs_checkpoint(20,1024)
            trackio.log.assert_called_once_with({'_event/ckpt':1,'_ckpt/bytes':1024},step=20)
            with self.assertRaises(ValueError):
                runs_checkpoint(-1,1024)
            with self.assertRaises(ValueError):
                runs_init('p','n',{},total_steps=100,primary_metric='loss',resume_step=True)


if __name__ == '__main__':
    unittest.main()
