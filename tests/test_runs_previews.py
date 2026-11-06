import builtins
import importlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

from agent.runs_previews import render_fields
from agent.runs_training import TrainingRun


class ScientificPreviewTests(unittest.TestCase):
    def test_linear_shared_scale_and_signed_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            reference = np.array([[0., 1.], [2., 3.]])
            prediction = reference+np.array([[-1., 0.], [0., 1.]])
            result = render_fields(tmp, reference, prediction)
            self.assertEqual(result['limits'], [-1., 4.])
            self.assertEqual(result['error_limits'], [-1., 1.])
            with Image.open(result['images']['error']) as image:
                self.assertEqual(image.getpixel((0, 0)), 0)
                self.assertEqual(image.getpixel((1, 1)), 255)
                self.assertEqual(image.getpixel((1, 0)), 128)
            with self.assertRaises(ValueError):
                render_fields(tmp, reference, prediction[:, :1])
            unsigned = render_fields(tmp, np.array([[255]],dtype='uint8'), np.array([[0]],dtype='uint8'))
            self.assertEqual(unsigned['error_limits'], [-255.,255.])
            with Image.open(unsigned['images']['error']) as image:
                self.assertEqual(image.getpixel((0,0)), 0)

    def test_producer_preview_needs_no_network_dependencies(self):
        original = builtins.__import__

        def restricted(name, *args, **kwargs):
            if name == 'httpx' or name.startswith('client.upload') or name == 'client.replay':
                raise AssertionError('producer imported network code')
            return original(name, *args, **kwargs)

        with tempfile.TemporaryDirectory() as tmp, patch('builtins.__import__', side_effect=restricted):
            module = importlib.import_module('agent.runs_previews')
            importlib.reload(module)
            path = Path(tmp)/'image.png'
            Image.new('L', (2, 2), 128).save(path)
            with TrainingRun(project='p',name='r',directory=Path(tmp)/'journal',config={},
                    destination='https://offline.example.test',upload=False) as run:
                self.assertTrue(run.preview(images={'prediction':path},field='density',step=1))
            manifest = json.loads((Path(tmp)/'journal/previews.jsonl').read_text())
            self.assertEqual(manifest['field'], 'density')
            self.assertIsNone(manifest['limits'])


if __name__ == '__main__':
    unittest.main()
