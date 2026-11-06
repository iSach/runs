import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import httpx

from agent.runs_observer_service import ObserverStore, PendingCapacityError, main


class ObserverServiceTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / 'state'
        self.store = ObserverStore(self.path,server='https://test.invalid',cluster='alan',user='test')

    def tearDown(self):
        self.store.close()
        self.temp.cleanup()

    def test_history_survives_accounting_window_and_requeue_overrides_terminal(self):
        at = 1800000000
        self.store.enqueue({'agent/heartbeat':1,'agent/observed_unix':at,'job/7/state':3})
        self.store.enqueue({'agent/heartbeat':1,'agent/observed_unix':at+8*86400})
        latest = json.loads(self.store.db.execute('SELECT metrics FROM pending ORDER BY observed DESC LIMIT 1').fetchone()[0])
        self.assertEqual(latest['job/7/state'],3)
        self.assertEqual(latest['job/7/observed_unix'],at)
        self.store.enqueue({'agent/heartbeat':1,'agent/observed_unix':at+9*86400,'job/7/state':2})
        latest = json.loads(self.store.db.execute('SELECT metrics FROM pending ORDER BY observed DESC LIMIT 1').fetchone()[0])
        self.assertEqual(latest['job/7/state'],2)
        self.assertNotIn('job/7/observed_unix',latest)

    def test_failed_collection_does_not_repeat_old_jobs_as_current(self):
        self.store.enqueue({'agent/heartbeat':1,'agent/observed_unix':100,'job/7/state':3})
        self.store.enqueue({'agent/heartbeat':1,'agent/observed_unix':200,'agent/error':1})
        latest = json.loads(self.store.db.execute('SELECT metrics FROM pending ORDER BY observed DESC LIMIT 1').fetchone()[0])
        self.assertNotIn('job/7/state',latest)

    def test_offline_and_lost_ack_retain_records_until_verified(self):
        for at in (100,200):
            self.store.enqueue({'agent/heartbeat':1,'agent/observed_unix':at})
        with httpx.Client(transport=httpx.MockTransport(lambda request: (_ for _ in ()).throw(httpx.ConnectError('offline')))) as client:
            with self.assertRaises(httpx.ConnectError):
                self.store.flush(client,'test-token')
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM pending').fetchone()[0],2)
        records = {}
        def server(request):
            if request.url.path == '/version':
                return httpx.Response(200,json={'version':'0.44.0'})
            body = json.loads(request.content)
            if request.url.path.endswith('get_run_configs'):
                return httpx.Response(200,json={'data':{self.store.run_id:self.store.config}})
            if request.url.path.endswith('bulk_log'):
                records.update({row['log_id']:row for row in body['logs']})
                return httpx.Response(200,json={'data':None})
            rows = [{'log_id':key,'run_id':row['run_id'],'step':row['step'],'metrics':json.dumps(row['metrics'])} for key,row in records.items()]
            return httpx.Response(200,json={'data':{'rows':rows}})
        with httpx.Client(transport=httpx.MockTransport(server)) as client:
            with self.assertRaisesRegex(RuntimeError,'lost ack'):
                self.store.flush(client,'test-token',after_send=lambda: (_ for _ in ()).throw(RuntimeError('lost ack')))
            self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM pending').fetchone()[0],2)
            self.assertEqual(self.store.flush(client,'test-token'),2)
            self.assertEqual(self.store.flush(client,'test-token'),0)
        self.assertEqual(len(records),2)

    def test_destination_binding_and_pending_budget(self):
        with self.assertRaisesRegex(RuntimeError,'another destination'):
            ObserverStore(self.path,server='https://other.invalid',cluster='alan',user='test')
        with self.assertRaisesRegex(RuntimeError,'storage limit'):
            self.store.enqueue({'agent/observed_unix':100},max_pending_bytes=1)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM pending').fetchone()[0],0)

    def test_full_queue_still_uploads_so_it_can_recover(self):
        token = Path(self.temp.name) / 'token'
        token.write_text('test-token')
        token.chmod(0o600)
        store = MagicMock()
        store.get.side_effect = lambda key, default=None: default
        store.enqueue.side_effect = PendingCapacityError('capacity')
        store.flush.return_value = 1
        with patch('agent.runs_observer_service.ObserverStore',return_value=store), patch('agent.runs_observer_service.observe',return_value={'agent/observed_unix':100}), patch('agent.runs_observer_service.httpx.Client'):
            result = main(['--cluster','alan','--server','https://test.invalid','--token-file',str(token),'--state-dir',str(Path(self.temp.name)/'full-queue')])
        self.assertEqual(result,1)
        store.flush.assert_called_once()


if __name__ == '__main__':
    unittest.main()
