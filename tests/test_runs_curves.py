import builtins
import importlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import warnings

import numpy as np

from agent.runs_training import TrainingRun


class CurveRecordingTests(unittest.TestCase):
    def make(self, path):
        return TrainingRun(project='curves', name='run', directory=path, config={},
                           destination='https://offline.example.test', upload=False)

    def test_producer_is_stdlib_only_and_records_arrays_compactly(self):
        original = builtins.__import__

        def restricted(name, *args, **kwargs):
            if name.split('.')[0] in ('httpx', 'trackio', 'PIL'):
                raise AssertionError('producer imported optional/network code')
            return original(name, *args, **kwargs)

        with tempfile.TemporaryDirectory() as tmp:
            y = np.linspace(0, 1, 5) / 3
            with patch('builtins.__import__', side_effect=restricted):
                module = importlib.import_module('agent.runs_curves')
                importlib.reload(module)
                with self.make(Path(tmp)/'journal') as run:
                    self.assertTrue(run.curve('spectra/energy', y, x=np.arange(5), step=np.int64(10), x_label='k', y_scale='log'))
                    self.assertTrue(run.curve('profile/u', [1, float('nan'), 3], step=11))
            first, second = [json.loads(line) for line in (run.directory/'curves.jsonl').read_text().splitlines()]
            self.assertEqual(first['step'], 10)
            self.assertEqual(first['x'], [0.0, 1.0, 2.0, 3.0, 4.0])
            self.assertEqual(first['y'][1], 0.08333333)  # seven significant digits
            self.assertEqual((first['x_label'], first['y_scale'], first['x_scale']), ('k', 'log', None))
            self.assertEqual(second['y'], [1.0, None, 3.0])
            self.assertIsNone(second['x'])

    def test_invalid_curves_are_reported_without_stopping_scalars(self):
        with tempfile.TemporaryDirectory() as tmp, warnings.catch_warnings(record=True):
            warnings.simplefilter('always')
            with self.make(Path(tmp)/'journal') as run:
                self.assertFalse(run.curve('bad', [[1, 2], [3, 4]], step=1))          # not 1-D
                self.assertFalse(run.curve('bad', [1, 2], x=[0], step=1))             # length mismatch
                self.assertFalse(run.curve('bad', [1, 2], x=[0, float('inf')], step=1))  # x must be finite
                self.assertFalse(run.curve('_reserved', [1], step=1))
                self.assertFalse(run.curve('bad', list(range(5001)), step=1))
                self.assertFalse(run.curve('bad', [1], step=1, x_scale='cubic'))
                self.assertTrue(run.log({'train/loss': .5}, step=1))
            self.assertIn('curve was not recorded', run.error)
            self.assertFalse((run.directory/'curves.jsonl').exists())


if __name__ == '__main__':
    unittest.main()
