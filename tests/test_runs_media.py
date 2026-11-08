import builtins
import hashlib
import importlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import warnings

import numpy as np

from agent.runs_training import TrainingRun

FIXTURES = Path(__file__).parent/'fixtures/ingest'


class MediaReceivingTests(unittest.TestCase):
    def make(self, path, **kwargs):
        return TrainingRun(project='media',name='run',directory=path,config={},
                           destination='https://offline.example.test',upload=False,**kwargs)

    def test_media_producer_is_dependency_free_and_snapshots_original_bytes(self):
        original = builtins.__import__

        def restricted(name, *args, **kwargs):
            if name.split('.')[0] in ('httpx','trackio','PIL','numpy'):
                raise AssertionError('producer imported optional/network code')
            return original(name,*args,**kwargs)

        with tempfile.TemporaryDirectory() as tmp, patch('builtins.__import__',side_effect=restricted):
            module = importlib.import_module('agent.runs_media')
            importlib.reload(module)
            path = Path(tmp)/'source.gif'
            expected = (FIXTURES/'animation.gif').read_bytes()
            path.write_bytes(expected)
            with self.make(Path(tmp)/'journal') as run:
                self.assertTrue(run.media('rollout/gif',path,step=7,caption='frames',metadata={'frame':12}))
                path.write_bytes(b'reused by trainer')
            record = json.loads((run.directory/'media.jsonl').read_text())
            self.assertEqual((run.directory/'media-assets'/record['asset']).read_bytes(),expected)
            self.assertEqual(record['sha256'],hashlib.sha256(expected).hexdigest())
            self.assertEqual(record['kind'],'animation')
            self.assertEqual(record['metadata'],{'frame':12})
            self.assertEqual(record['step'],7)

    def test_limits_and_bad_formats_are_visible_without_stopping_scalar_recording(self):
        with tempfile.TemporaryDirectory() as tmp, warnings.catch_warnings(record=True) as notices:
            warnings.simplefilter('always')
            with self.make(Path(tmp)/'journal',max_media_file_bytes=10) as run:
                self.assertFalse(run.media('rollout',FIXTURES/'rollout.mp4',step=1))
                self.assertTrue(run.log({'custom/score':np.float32(.75),'custom/count':np.int64(8)},step=np.int64(1)))
            self.assertIn('limit',run.error)
            self.assertEqual(len(notices),1)
            rows = [json.loads(line) for line in (run.directory/'events.jsonl').read_text().splitlines()]
            self.assertEqual(rows[2]['metrics'],{'custom/score':.75,'custom/count':8})
            bad = Path(tmp)/'not-video.mp4'; bad.write_bytes(b'not really a movie')
            with self.make(Path(tmp)/'bad') as run:
                self.assertFalse(run.media('rollout',bad,step=1))
            self.assertIn('header',run.error)
            self.assertFalse((run.directory/'media.jsonl').exists())

    def test_rank_filter_and_total_budget_do_not_delete_originals(self):
        with tempfile.TemporaryDirectory() as tmp, warnings.catch_warnings(record=True):
            base = Path(tmp)
            with self.make(base/'rank',rank=1) as rank:
                self.assertFalse(rank.media('x',FIXTURES/'rollout.mp4',step=0))
            self.assertFalse((base/'rank').exists())
            with self.make(base/'full',max_media_bytes=1) as run:
                self.assertFalse(run.media('x',FIXTURES/'image.png',step=0))
                self.assertTrue(run.log({'loss':.1},step=0))
            self.assertTrue((FIXTURES/'image.png').exists())
            self.assertFalse((base/'full/media.jsonl').exists())


if __name__ == '__main__':
    unittest.main()
