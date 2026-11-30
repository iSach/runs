import hashlib
import io
import json
import os
import re
import tempfile
import unittest
from contextlib import closing, redirect_stdout
from pathlib import Path
from unittest import mock

import cbor2
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from starlette.testclient import TestClient

from auth import runs_auth
from auth.runs_auth import b64d, b64e

ORIGIN = 'http://testserver'


class FakeMailer:
    enabled = True
    sender = 'Runs <runs@example.org>'

    def __init__(self, fail=False):
        self.sent, self.fail = [], fail

    def send(self, to, subject, body):
        if self.fail:
            raise runs_auth.MailError('The email server could not send it. Try again, or create a link instead.')
        self.sent.append((to, subject, body))

    def token(self):
        return re.search(r'/auth/invite#([\w-]+)', self.sent[-1][2]).group(1)


class SoftPasskey:
    """A synced ES256 passkey that behaves like iCloud Keychain: no attestation, sign count 0."""

    def __init__(self, origin=ORIGIN, rp_id='testserver'):
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.id = os.urandom(16)
        self.origin, self.rp_id = origin, rp_id
        self.user_handle = os.urandom(32)

    def _client_data(self, kind, challenge):
        return json.dumps({'type': kind, 'challenge': challenge, 'origin': self.origin, 'crossOrigin': False}).encode()

    def create(self, options):
        self.user_handle = b64d(options['user']['id'])
        numbers = self.key.public_key().public_numbers()
        cose = cbor2.dumps({1: 2, 3: -7, -1: 1, -2: numbers.x.to_bytes(32, 'big'), -3: numbers.y.to_bytes(32, 'big')})
        flags = 0x01 | 0x04 | 0x08 | 0x10 | 0x40  # present, verified, backup eligible, backed up, attested data
        auth_data = (hashlib.sha256(self.rp_id.encode()).digest() + bytes([flags]) + bytes(4) + bytes(16)
                     + len(self.id).to_bytes(2, 'big') + self.id + cose)
        attestation = cbor2.dumps({'fmt': 'none', 'attStmt': {}, 'authData': auth_data})
        client_data = self._client_data('webauthn.create', options['challenge'])
        return {'id': b64e(self.id), 'rawId': b64e(self.id), 'type': 'public-key', 'clientExtensionResults': {},
                'response': {'clientDataJSON': b64e(client_data), 'attestationObject': b64e(attestation)}}

    def get(self, options, user_verified=True):
        flags = 0x01 | (0x04 if user_verified else 0) | 0x08 | 0x10
        auth_data = hashlib.sha256(self.rp_id.encode()).digest() + bytes([flags]) + bytes(4)
        client_data = self._client_data('webauthn.get', options['challenge'])
        signature = self.key.sign(auth_data + hashlib.sha256(client_data).digest(), ec.ECDSA(hashes.SHA256()))
        return {'id': b64e(self.id), 'rawId': b64e(self.id), 'type': 'public-key', 'clientExtensionResults': {},
                'response': {'clientDataJSON': b64e(client_data), 'authenticatorData': b64e(auth_data),
                             'signature': b64e(signature), 'userHandle': b64e(self.user_handle)}}


class RunsAuthTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / 'auth' / 'auth.sqlite3'
        runs_auth.init_db(self.db)
        with closing(runs_auth.connect(self.db)) as conn:
            runs_auth.add_user(conn, 'sach', 'Sacha', 'sach', is_admin=True)
        self.app = runs_auth.build_app(self.db, ORIGIN, runs_auth.Mailer(env={}))

    def tearDown(self):
        self.tmp.cleanup()

    def client(self):
        return TestClient(self.app, base_url=ORIGIN, follow_redirects=False, headers={'origin': ORIGIN})

    def sign_in(self, username='sach', password='sach'):
        c = self.client()
        r = c.post('/auth/login', data={'username': username, 'password': password, 'next': '/'})
        self.assertEqual(r.status_code, 303, r.text)
        return c

    def verify(self, c, accept='text/html'):
        return c.get('/auth/verify', headers={'accept': accept, 'x-forwarded-method': 'GET',
                                              'x-forwarded-uri': '/runs?project=a'})

    def invite(self, admin, username='alice', path='/auth/admin/invite', data=None):
        r = admin.post(path, data=data if data is not None else {
            'username': username, 'display_name': 'Alice', 'email': f'{username}@example.org', 'delivery': 'link'})
        self.assertEqual(r.status_code, 200, r.text)
        token = re.search(r'/auth/invite#([\w-]+)"', r.text).group(1)
        with closing(runs_auth.connect(self.db)) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM links WHERE CAST(token_hash AS TEXT) LIKE ?",
                                          (f'%{token}%',)).fetchone()[0], 0, 'only a hash is stored')
        return token

    def passkey_sign_in(self, key, user_verified=True):
        c = self.client()
        start = c.post('/auth/passkey/options').json()
        self.assertEqual(start['options']['userVerification'], 'required')
        r = c.post('/auth/passkey', json={'flow': start['flow'], 'credential': key.get(start['options'], user_verified),
                                          'next': '/runs'})
        return c, r

    def test_anonymous_requests_are_sent_to_sign_in(self):
        c = self.client()
        r = self.verify(c)
        self.assertEqual(r.status_code, 302)
        self.assertEqual(r.headers['location'], '/auth/login?next=%2Fruns%3Fproject%3Da')
        self.assertEqual(self.verify(c, accept='application/json').status_code, 401)
        c.cookies.set(runs_auth.COOKIE, 'forged')
        self.assertEqual(self.verify(c, accept='*/*').status_code, 401)

    def test_admin_password_sign_in_and_sign_out(self):
        c = self.client()
        self.assertEqual(c.post('/auth/login', data={'username': 'sach', 'password': 'nope'}).status_code, 401)
        r = c.post('/auth/login', data={'username': 'sach', 'password': 'sach', 'next': '//evil.example/x'})
        self.assertEqual(r.headers['location'], '/')
        self.assertIn('httponly', r.headers['set-cookie'].lower())
        r = self.verify(c)
        self.assertEqual((r.status_code, r.headers['remote-user']), (200, 'sach'))
        self.assertIn('Invite someone', c.get('/auth/admin').text)
        self.assertEqual(c.post('/auth/logout').status_code, 303)
        self.assertEqual(self.verify(c).status_code, 302)

    def test_posts_from_other_origins_are_refused(self):
        c = self.sign_in()
        r = c.post('/auth/admin/invite', data={'username': 'mallory'}, headers={'origin': 'https://evil.example'})
        self.assertEqual(r.status_code, 403)
        r = c.post('/auth/login', data={'username': 'sach', 'password': 'sach'}, headers={'origin': 'https://evil.example'})
        self.assertEqual(r.status_code, 403)

    def register(self, c, token, key):
        start = c.post('/auth/invite/passkey/options', json={'token': token}).json()
        self.assertEqual(start['options']['authenticatorSelection']['residentKey'], 'required')
        return c.post('/auth/invite/passkey', json={'token': token, 'flow': start['flow'],
                                                     'credential': key.create(start['options']), 'name': 'iPhone'})

    def test_invited_user_creates_icloud_style_passkey_and_signs_in_with_it(self):
        admin = self.sign_in()
        token = self.invite(admin)
        self.assertIn('alice', admin.get('/auth/admin').text)

        # The page itself holds no token; the browser sends the fragment's token.
        newcomer = self.client()
        self.assertIn('Create a passkey', newcomer.get('/auth/invite').text)
        self.assertEqual(newcomer.post('/auth/invite/inspect', json={'token': 'wrong'}).status_code, 404)
        info = newcomer.post('/auth/invite/inspect', json={'token': token}).json()
        self.assertEqual((info['username'], info['kind']), ('alice', 'invite'))
        key = SoftPasskey()
        r = self.register(newcomer, token, key)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self.verify(newcomer).headers['remote-user'], 'alice')
        self.assertEqual(newcomer.get('/auth/me').json(), {'username': 'alice', 'display_name': 'Alice', 'is_admin': False})
        page = newcomer.get('/auth/account').text
        self.assertIn('Synced', page)
        self.assertIn('Sign out', page)
        self.assertNotIn('/auth/admin', page)

        # The link works once.
        self.assertEqual(self.client().post('/auth/invite/inspect', json={'token': token}).status_code, 404)

        # A fresh browser signs in with the passkey alone; the challenge can't be replayed.
        c, r = self.passkey_sign_in(key)
        self.assertEqual((r.status_code, r.json()['next']), (200, '/runs'), r.text)
        self.assertEqual(self.verify(c).headers['remote-user'], 'alice')
        _, r = self.passkey_sign_in(key, user_verified=False)
        self.assertEqual(r.status_code, 401)
        _, r = self.passkey_sign_in(SoftPasskey())
        self.assertEqual(r.status_code, 401)
        key.origin = 'https://evil.example'  # a phishing page relaying the passkey
        _, r = self.passkey_sign_in(key)
        self.assertEqual(r.status_code, 401)
        key.origin = ORIGIN

        # Alice cannot remove her only passkey without a password; she is not an admin.
        r = c.post(f'/auth/account/passkeys/{b64e(key.id)}/delete')
        self.assertEqual(r.status_code, 400)
        self.assertEqual(c.get('/auth/admin').status_code, 403)
        self.assertEqual(c.post('/auth/admin/invite', data={'username': 'bob'}).status_code, 403)

        # Disabling signs her out everywhere and stops her passkey; enabling lets her back in.
        admin.post('/auth/admin/people/alice/disable')
        self.assertEqual(self.verify(c).status_code, 302)
        _, r = self.passkey_sign_in(key)
        self.assertEqual(r.status_code, 403)
        admin.post('/auth/admin/people/alice/enable')
        _, r = self.passkey_sign_in(key)
        self.assertEqual(r.status_code, 200)

    def test_reset_link_replaces_passkeys_password_and_sessions(self):
        admin = self.sign_in()
        alice = self.client()
        old_key = SoftPasskey()
        self.register(alice, self.invite(admin), old_key)
        token = self.invite(admin, path='/auth/admin/people/alice/reset', data={})
        self.assertEqual(self.client().post('/auth/invite/inspect', json={'token': token}).json()['kind'], 'reset')
        new = self.client()
        self.assertEqual(new.post('/auth/invite/password', json={'token': token, 'password': 'short'}).status_code, 400)
        r = new.post('/auth/invite/password', json={'token': token, 'password': 'a new long password'})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self.verify(alice).status_code, 302, 'old sessions end')
        _, r = self.passkey_sign_in(old_key)
        self.assertEqual(r.status_code, 401, 'old passkeys stop working')
        self.sign_in('alice', 'a new long password')
        # Admins cannot reset or disable themselves from People.
        self.assertEqual(admin.post('/auth/admin/people/sach/disable').status_code, 400)

    def test_password_change_needs_current_password_and_signs_out_other_devices(self):
        token = self.invite(self.sign_in(), 'bob')
        c = self.client()
        r = c.post('/auth/invite/password', json={'token': token, 'password': 'long enough pass'})
        self.assertEqual(r.status_code, 200, r.text)
        other = self.sign_in('bob', 'long enough pass')
        form = {'current': 'long enough pass', 'password': 'another long pass', 'confirm': 'another long pass'}
        self.assertEqual(c.post('/auth/account/password', data={**form, 'current': 'wrong'}).status_code, 400)
        self.assertEqual(c.post('/auth/account/password', data={**form, 'confirm': 'mismatch'}).status_code, 400)
        self.assertIn('done=password', c.post('/auth/account/password', data=form).headers['location'])
        self.assertEqual(self.verify(c).headers['remote-user'], 'bob')
        self.assertEqual(self.verify(other).status_code, 302)
        # Adding a passkey later, then removing it again (a password remains).
        start = c.post('/auth/account/passkeys/options').json()
        key = SoftPasskey()
        r = c.post('/auth/account/passkeys', json={'flow': start['flow'], 'credential': key.create(start['options'])})
        self.assertEqual(r.status_code, 200, r.text)
        _, r = self.passkey_sign_in(key)
        self.assertEqual(r.status_code, 200)
        r = c.post(f'/auth/account/passkeys/{b64e(key.id)}/delete')
        self.assertIn('done=removed', r.headers['location'])

    def test_invites_reject_existing_and_malformed_usernames(self):
        admin = self.sign_in()
        for name in ('sach', 'Bad Name', '../x'):
            r = admin.post('/auth/admin/invite', data={'username': name, 'email': 'x@example.org', 'delivery': 'link'})
            self.assertEqual(r.status_code, 400, name)
        r = admin.post('/auth/admin/invite', data={'username': 'carol', 'email': 'not an email', 'delivery': 'link'})
        self.assertEqual(r.status_code, 400)

    def test_email_invitation_reset_and_sign_in_by_email(self):
        mailer = FakeMailer()
        self.app = runs_auth.build_app(self.db, ORIGIN, mailer)
        admin = self.sign_in()
        self.assertIn('Send invitation', admin.get('/auth/admin').text)
        r = admin.post('/auth/admin/invite', data={'username': 'dana', 'display_name': 'Dana', 'email': 'Dana@Example.org',
                                                   'delivery': 'email'})
        self.assertIn('Invitation sent to dana@example.org', r.text)
        self.assertNotIn('/auth/invite#', r.text, 'an emailed link is never shown')
        to, subject, body = mailer.sent[-1]
        self.assertEqual((to, subject), ('dana@example.org', "You're invited to Runs"))
        self.assertIn('Hi Dana,', body)
        self.assertIn('Sacha invited you', body)
        c = self.client()
        r = c.post('/auth/invite/password', json={'token': mailer.token(), 'password': 'dana long password'})
        self.assertEqual(r.status_code, 200, r.text)
        # The address from the invitation is on the account and works as a sign-in name.
        self.sign_in('DANA@example.org', 'dana long password')
        self.assertIn('dana@example.org', admin.get('/auth/admin').text)
        # The same address cannot be invited twice.
        r = admin.post('/auth/admin/invite', data={'username': 'dana2', 'email': 'dana@example.org', 'delivery': 'email'})
        self.assertEqual(r.status_code, 400)

        # Reset links go to the account's address.
        r = admin.post('/auth/admin/people/dana/reset')
        self.assertIn('Reset link sent to dana@example.org', r.text)
        self.assertEqual(mailer.sent[-1][1], 'Reset your Runs sign-in')
        r = self.client().post('/auth/invite/password', json={'token': mailer.token(), 'password': 'dana newer password'})
        self.assertEqual(r.status_code, 200, r.text)
        self.sign_in('dana', 'dana newer password')

    def test_a_failed_email_keeps_the_previous_link(self):
        mailer = FakeMailer()
        self.app = runs_auth.build_app(self.db, ORIGIN, mailer)
        admin = self.sign_in()
        admin.post('/auth/admin/invite', data={'username': 'erin', 'email': 'erin@example.org', 'delivery': 'email'})
        first = mailer.token()
        mailer.fail = True
        r = admin.post('/auth/admin/invite', data={'username': 'erin', 'email': 'erin@example.org', 'delivery': 'email'})
        self.assertEqual(r.status_code, 502)
        self.assertIn('could not send', r.text)
        self.assertEqual(self.client().post('/auth/invite/inspect', json={'token': first}).status_code, 200)

    def test_email_setting_needs_current_password(self):
        c = self.sign_in()
        self.assertEqual(c.post('/auth/account/email', data={'email': 'me@example.org', 'current': 'wrong'}).status_code, 400)
        self.assertIn('done=email', c.post('/auth/account/email', data={'email': 'me@example.org', 'current': 'sach'}).headers['location'])
        self.assertIn('me@example.org', c.get('/auth/account').text)
        self.sign_in('me@example.org', 'sach')

    def test_smtp_message_comes_from_runs_at_the_site_domain(self):
        mailer = runs_auth.Mailer(domain='runs.example.org', env={'RUNS_SMTP_HOST': 'smtp.example.org', 'RUNS_SMTP_USERNAME': 'u', 'RUNS_SMTP_PASSWORD': 'p'})
        with mock.patch.object(runs_auth.smtplib, 'SMTP') as smtp:
            mailer.send('dana@example.org', 'Subject', 'Body')
        server = smtp.return_value.__enter__.return_value
        smtp.assert_called_once_with(host='smtp.example.org', port=587, timeout=15)
        server.starttls.assert_called_once()
        server.login.assert_called_once_with('u', 'p')
        message = server.send_message.call_args[0][0]
        self.assertEqual((message['From'], message['To']), ('Runs <runs@runs.example.org>', 'dana@example.org'))
        with mock.patch.object(runs_auth.smtplib, 'SMTP', side_effect=OSError('refused')):
            with self.assertRaises(runs_auth.MailError):
                mailer.send('dana@example.org', 'Subject', 'Body')
        self.assertFalse(runs_auth.Mailer(env={}).enabled)

    def test_upgrades_a_version_one_database(self):
        old = Path(self.tmp.name) / 'old.sqlite3'
        with closing(runs_auth.connect(old)) as conn:
            conn.executescript("""CREATE TABLE users (username TEXT PRIMARY KEY, display_name TEXT NOT NULL,
              is_admin INTEGER NOT NULL DEFAULT 0, password_hash TEXT, user_handle BLOB NOT NULL UNIQUE, created_at INTEGER NOT NULL);
              CREATE TABLE invites (username TEXT PRIMARY KEY, token TEXT NOT NULL UNIQUE);""")
            conn.execute("INSERT INTO users VALUES ('sach', 'Sacha', 1, ?, x'01', 0)", (runs_auth.hash_password('sach'),))
        runs_auth.init_db(old)
        self.app = runs_auth.build_app(old, ORIGIN, runs_auth.Mailer(env={}))
        self.assertEqual(self.sign_in().get('/auth/me').json()['is_admin'], True)
        with closing(runs_auth.connect(old)) as conn:
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        self.assertEqual(('invites' in tables, 'links' in tables), (False, True))

    def test_repeated_wrong_passwords_lock_the_account_temporarily(self):
        c = self.client()
        for _ in range(runs_auth.LOCKOUT_FAILURES):
            c.post('/auth/login', data={'username': 'sach', 'password': 'wrong'})
        r = c.post('/auth/login', data={'username': 'sach', 'password': 'sach'})
        self.assertEqual(r.status_code, 429)

    def test_command_line_invite_and_admin_password_reset(self):
        out = io.StringIO()
        with redirect_stdout(out):
            runs_auth.main(['invite', '--db', str(self.db), '--origin', 'https://runs.example/', 'carol'])
        self.assertRegex(out.getvalue(), r'^https://runs\.example/auth/invite#\S+\n$')
        with mock.patch('sys.stdin', io.StringIO('new-password\n')), redirect_stdout(io.StringIO()):
            runs_auth.main(['add-admin', '--db', str(self.db), 'sach', '--password-stdin'])
        self.sign_in('sach', 'new-password')
        self.assertEqual(self.db.stat().st_mode & 0o077, 0)


if __name__ == '__main__':
    unittest.main()
