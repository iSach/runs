import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from server import runs_read


class RunsReadTest(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'project.db'
        self.db = sqlite3.connect(self.path)
        self.addCleanup(self.db.close)
        self.db.executescript("""
            CREATE TABLE metrics (id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, run_name TEXT,
                step INTEGER, timestamp TEXT, metrics BLOB, log_id TEXT);
            CREATE INDEX metrics_step ON metrics(run_id, step);
            CREATE TABLE configs (run_id TEXT PRIMARY KEY, config BLOB);
            CREATE TABLE system_metrics (id INTEGER PRIMARY KEY, run_id TEXT);
        """)
        self.stamp = '2026-11-30T12:00:00Z'

    def log(self, run, step, metrics):
        return self.db.execute(
            'INSERT INTO metrics(run_id,run_name,step,timestamp,metrics) VALUES(?,?,?,?,?)',
            (run, run, step, self.stamp, json.dumps(metrics)),
        ).lastrowid

    def test_paginated_bootstrap_delta_and_mutations(self):
        for run in ['a', 'b', 'c', 'd', 'e']:
            self.log(run, 0, {'loss': 1, 'monitor/produced_unix': 1_798_000_000})
        self.db.execute('INSERT INTO configs VALUES (?, ?)', ('a', json.dumps({'runs_meta': {'primary_metric': 'loss'}, '_Command': 'secret'})))
        self.db.commit()
        with patch.object(runs_read, 'PAGE', 2):
            first = runs_read.read_project(self.path)
            self.assertTrue(first['reset'])
            self.assertEqual([run['id'] for run in first['runs']], ['a', 'b'])
            self.assertEqual(first['runs'][0]['primary']['value'], 1)
            self.assertEqual(first['runs'][0]['lastProducedAt'], 1_798_000_000_000)
            self.assertNotIn('_Command', first['runs'][0]['config'])
            second = runs_read.read_project(self.path, first['generation'], 0, first['revision'], *first['next'])
            self.assertEqual([run['id'] for run in second['runs']], ['c', 'd'])
            final = runs_read.read_project(self.path, first['generation'], 0, first['revision'], *second['next'])
            self.assertEqual([run['id'] for run in final['runs']], ['e'])
            self.assertIsNone(final['next'])
        generation, revision = first['generation'], first['revision']
        self.assertEqual(runs_read.read_project(self.path, generation, revision)['runs'], [])

        self.log('a', 1, {'loss': .5})
        self.db.execute("UPDATE metrics SET run_name = 'renamed' WHERE run_id = 'b'")
        self.db.execute("DELETE FROM metrics WHERE run_id = 'c'")
        self.db.commit()
        delta = runs_read.read_project(self.path, generation, revision)
        self.assertFalse(delta['reset'])
        self.assertEqual([(run['id'], run['rows'], run['name']) for run in delta['runs']], [('a', 2, 'a'), ('b', 1, 'renamed')])
        self.assertEqual(delta['runs'][0]['primary']['value'], .5)
        self.assertEqual(delta['removed'], ['c'])
        self.assertTrue(delta['runs'][1]['historyRevision'])
        self.assertTrue(runs_read.read_project(self.path, generation, delta['revision'] + 1)['reset'])

    def test_sample_preserves_sparse_events_and_per_step_corrections(self):
        for step in range(5000):
            for run in ('a', 'b', 'c'):
                values = {'loss': 20 if step == 230 else float(step % 12)}
                if step == 210:
                    values['image'] = {'_type': 'trackio.image', 'file_path': 'p/r/210/asset.png'}
                self.log(run, step, values)
        cursor = self.log('a', 100, {'loss': 100})
        self.db.commit()
        runs_read.read_project(self.path)
        overview = runs_read.read_history(self.path, 'a')
        points = {row['step']: row['metrics']['loss'] for row in overview['rows'] if 'loss' in row['metrics']}
        self.assertLess(len(points), 950)
        self.assertEqual(points[100], 100)
        self.assertEqual(points[230], 20)
        self.assertEqual(points[0], 0)
        self.assertIn('image', next(row['metrics'] for row in overview['rows'] if row['step'] == 210 and 'image' in row['metrics']))
        self.assertEqual(overview['cursor'], cursor)
        exact = runs_read.read_history(self.path, 'a', metric='loss', lower=99, upper=101)
        self.assertEqual([p['value'] for p in exact['points']], [3, 100, 5])
        self.assertEqual(runs_read.read_history(self.path, 'a', after=cursor)['rows'], [])
