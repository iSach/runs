import http.client
import tempfile
import threading
import unittest
from pathlib import Path

from auth.machine_auth import AuthServer


class MachineAuthTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.token = Path(self.tmp.name) / 'token'
        self.token.write_text('first-fixture-token\n')
        self.server = AuthServer(('127.0.0.1', 0), self.token)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.tmp.cleanup()

    def request(self, headers=(), path='/verify'):
        conn = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=3)
        conn.putrequest('GET', path)
        for name, value in headers:
            conn.putheader(name, value)
        conn.endheaders()
        result = conn.getresponse().status
        conn.close()
        return result

    def test_credentials_rotation_and_fail_closed(self):
        token = ('X-Trackio-Write-Token', 'first-fixture-token')
        self.assertEqual(self.request(), 403)
        self.assertEqual(self.request([('X-Trackio-Write-Token', '')]), 403)
        self.assertEqual(self.request([('X-Trackio-Write-Token', 'wrong')]), 403)
        self.assertEqual(self.request([token, token]), 403)
        self.assertEqual(self.request([token], '/other'), 403)
        self.assertEqual(self.request([token]), 204)
        self.assertEqual(self.request([token], '/verify?path=media%2Fsample.png'), 204)
        self.token.write_text('second-fixture-token\n')
        self.assertEqual(self.request([token]), 403)
        self.assertEqual(self.request([('X-Trackio-Write-Token', 'second-fixture-token')]), 204)
        self.token.unlink()
        self.assertEqual(self.request([token]), 403)


if __name__ == '__main__':
    unittest.main()
