#!/usr/bin/env python3
"""Invite-only browser sign-in for the Runs site: passwords and passkeys.

Caddy serves /auth/* from this service and asks GET /auth/verify before every
other request. There is no self-registration. An admin creates a one-time link
on /auth/admin: an invitation for a new person, or a password reset for an
existing one. It is emailed when SMTP is configured (RUNS_SMTP_* variables),
or copied by hand. The recipient creates
a passkey (for example in iCloud Keychain) or chooses a password. Links carry their token in the URL fragment, so it never
reaches a server log, and only its hash is stored. Everything lives in one
SQLite file that must stay private.

    runs_auth.py serve --db PATH --origin https://runs.example.org [--host 127.0.0.1] [--port 19093]
    runs_auth.py add-admin --db PATH USERNAME          # asks for a password
    runs_auth.py invite --db PATH --origin URL USERNAME [--email ADDRESS]
"""
import argparse
import base64
import getpass
import hashlib
import hmac
import html
import json
import os
import re
import secrets
import smtplib
import ssl
import sqlite3
import sys
import threading
import time
from contextlib import closing
from email.message import EmailMessage
from email.utils import parseaddr
from pathlib import Path
from urllib.parse import quote, urlsplit

from anyio import CapacityLimiter, to_thread
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.routing import Route
from webauthn import (generate_authentication_options, generate_registration_options, options_to_json,
                      verify_authentication_response, verify_registration_response)
from webauthn.helpers.structs import (AuthenticatorSelectionCriteria, PublicKeyCredentialDescriptor,
                                      ResidentKeyRequirement, UserVerificationRequirement)

STATIC = Path(__file__).resolve().parent / 'static'
COOKIE = 'runs_session'
SESSION_DAYS = 30
LINK_HOURS = 72
FLOW_SECONDS = 300
USERNAME = re.compile(r'^[a-z0-9][a-z0-9._-]{0,31}$')
MIN_PASSWORD = 12
LOCKOUT_FAILURES, LOCKOUT_SECONDS = 10, 15 * 60
SCHEMA_VERSION = 3
EMAIL = re.compile(r"[a-z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?\.[a-z]{2,63}")

SCHEMA = '''
CREATE TABLE IF NOT EXISTS users (
  username TEXT PRIMARY KEY, display_name TEXT NOT NULL, is_admin INTEGER NOT NULL DEFAULT 0,
  password_hash TEXT, user_handle BLOB NOT NULL UNIQUE, created_at INTEGER NOT NULL,
  disabled INTEGER NOT NULL DEFAULT 0, email TEXT);
CREATE TABLE IF NOT EXISTS credentials (
  id BLOB PRIMARY KEY, username TEXT NOT NULL REFERENCES users(username) ON DELETE CASCADE,
  public_key BLOB NOT NULL, sign_count INTEGER NOT NULL, name TEXT NOT NULL, synced INTEGER NOT NULL,
  created_at INTEGER NOT NULL, last_used_at INTEGER);
-- One pending link per username: an invitation (new account) or a reset (existing account).
CREATE TABLE IF NOT EXISTS links (
  username TEXT PRIMARY KEY, token_hash BLOB NOT NULL UNIQUE, kind TEXT NOT NULL CHECK (kind IN ('invite', 'reset')),
  display_name TEXT NOT NULL, user_handle BLOB NOT NULL, created_by TEXT NOT NULL,
  created_at INTEGER NOT NULL, expires_at INTEGER NOT NULL, email TEXT);
CREATE TABLE IF NOT EXISTS sessions (
  token_hash BLOB PRIMARY KEY, username TEXT NOT NULL REFERENCES users(username) ON DELETE CASCADE,
  created_at INTEGER NOT NULL, expires_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS flows (
  id TEXT PRIMARY KEY, purpose TEXT NOT NULL, subject TEXT, challenge BLOB NOT NULL, expires_at INTEGER NOT NULL);
'''


# ---------------------------------------------------------------- storage

def connect(path):
    conn = sqlite3.connect(path, timeout=10, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA foreign_keys = ON')
    return conn


def init_db(path):
    path = Path(path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not path.exists():
        os.close(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
    with closing(connect(path)) as conn:
        conn.execute('PRAGMA journal_mode = WAL')
        if conn.execute('PRAGMA user_version').fetchone()[0] < 2:
            columns = [r[1] for r in conn.execute('PRAGMA table_info(users)')]
            if columns and 'disabled' not in columns:
                conn.execute('ALTER TABLE users ADD COLUMN disabled INTEGER NOT NULL DEFAULT 0')
            conn.execute('DROP TABLE IF EXISTS invites')  # version 1 kept plain-text tokens
        conn.executescript(SCHEMA)
        for table in ('users', 'links'):  # version 3 added email addresses
            if 'email' not in [r[1] for r in conn.execute(f'PRAGMA table_info({table})')]:
                conn.execute(f'ALTER TABLE {table} ADD COLUMN email TEXT')
        conn.execute('CREATE UNIQUE INDEX IF NOT EXISTS users_email ON users (email COLLATE NOCASE)')
        conn.execute(f'PRAGMA user_version = {SCHEMA_VERSION}')


def hash_password(password):
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**15, r=8, p=1, maxmem=64 * 1024 * 1024)
    return 'scrypt$32768$8$1$%s$%s' % (b64e(salt), b64e(digest))


def check_password(password, stored):
    try:
        scheme, n, r, p, salt, digest = (stored or '').split('$')
        if scheme != 'scrypt':
            return False
        candidate = hashlib.scrypt(password.encode(), salt=b64d(salt), n=int(n), r=int(r), p=int(p),
                                   maxmem=64 * 1024 * 1024)
        return hmac.compare_digest(candidate, b64d(digest))
    except (ValueError, TypeError):
        return False


def b64e(data):
    return base64.urlsafe_b64encode(data).rstrip(b'=').decode()


def b64d(text):
    return base64.urlsafe_b64decode(text + '=' * (-len(text) % 4))


def digest(token):
    return hashlib.sha256(str(token).encode()).digest()


def now():
    return int(time.time())


def email_address(value):
    value = str(value or '').strip().lower()
    if len(value) > 254 or not EMAIL.fullmatch(value):
        raise ValueError('Enter a valid email address.')
    return value


def add_user(conn, username, display_name, password=None, is_admin=False, user_handle=None, email=None):
    conn.execute('INSERT INTO users (username, display_name, is_admin, password_hash, user_handle, created_at, email) '
                 'VALUES (?, ?, ?, ?, ?, ?, ?)',
                 (username, display_name, int(is_admin), hash_password(password) if password else None,
                  user_handle or secrets.token_bytes(32), now(), email))


def prepare_link(conn, username, created_by, display_name='', kind='invite', email=None):
    """Check and describe a new link for a username without storing it yet.

    The caller emails it first (if asked) and stores it only after that
    succeeds, so a failed send leaves any earlier link working."""
    user = conn.execute('SELECT * FROM users WHERE username = ?', (username,)).fetchone()
    if kind == 'invite':
        if not USERNAME.match(username):
            raise ValueError('Usernames use lowercase letters, digits, dots, dashes or underscores (at most 32).')
        if user:
            raise ValueError(f'{username} already has an account. Use its reset link instead.')
        if email:
            email = email_address(email)
            if conn.execute('SELECT 1 FROM users WHERE email = ? COLLATE NOCASE', (email,)).fetchone():
                raise ValueError(f'{email} already belongs to an account.')
        handle, name = secrets.token_bytes(32), display_name or username
    else:
        if not user:
            raise ValueError(f'There is no account called {username}.')
        if user['disabled']:
            raise ValueError(f'Enable {username} before creating a reset link.')
        handle, name, email = user['user_handle'], user['display_name'], user['email']
    return {'token': secrets.token_urlsafe(32), 'username': username, 'kind': kind, 'display_name': name,
            'user_handle': handle, 'created_by': created_by, 'email': email or None}


def store_link(conn, link):
    """Save a prepared link, replacing that person's previous one."""
    conn.execute('INSERT OR REPLACE INTO links (username, token_hash, kind, display_name, user_handle, created_by, '
                 'created_at, expires_at, email) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
                 (link['username'], digest(link['token']), link['kind'], link['display_name'], link['user_handle'],
                  link['created_by'], now(), now() + LINK_HOURS * 3600, link['email']))
    return link['token']


def create_link(conn, username, created_by, display_name='', kind='invite', email=None):
    """Create (or replace) the one pending link for a username and return its token."""
    return store_link(conn, prepare_link(conn, username, created_by, display_name, kind, email))


class MailError(Exception):
    pass


class Mailer:
    """Sends link emails over SMTP. Configured with RUNS_SMTP_HOST,
    RUNS_SMTP_PORT (587), RUNS_SMTP_SECURITY (starttls or ssl), RUNS_SMTP_USERNAME,
    RUNS_SMTP_PASSWORD and RUNS_SMTP_FROM (default Runs <runs@DOMAIN>, where
    DOMAIN is the site's host name)."""

    def __init__(self, env=None, domain='localhost'):
        env = os.environ if env is None else env
        self.host = env.get('RUNS_SMTP_HOST', '').strip()
        self.port = int(env.get('RUNS_SMTP_PORT') or 587)
        self.security = env.get('RUNS_SMTP_SECURITY') or 'starttls'
        self.username = env.get('RUNS_SMTP_USERNAME', '')
        self.password = env.get('RUNS_SMTP_PASSWORD', '')
        self.sender = env.get('RUNS_SMTP_FROM') or f'Runs <runs@{domain}>'
        if self.security not in ('starttls', 'ssl'):
            raise ValueError('RUNS_SMTP_SECURITY must be starttls or ssl')
        if self.host:
            email_address(parseaddr(self.sender)[1])

    @property
    def enabled(self):
        return bool(self.host)

    def send(self, to, subject, body):
        message = EmailMessage()
        message['Subject'], message['From'], message['To'] = subject, self.sender, to
        message.set_content(body)
        client = smtplib.SMTP_SSL if self.security == 'ssl' else smtplib.SMTP
        kwargs = {'host': self.host, 'port': self.port, 'timeout': 15}
        if self.security == 'ssl':
            kwargs['context'] = ssl.create_default_context()
        try:
            with client(**kwargs) as smtp:
                if self.security == 'starttls':
                    smtp.starttls(context=ssl.create_default_context())
                if self.username:
                    smtp.login(self.username, self.password)
                smtp.send_message(message)
        except (OSError, smtplib.SMTPException):
            # Never echo credentials, server replies or the link itself.
            raise MailError('The email server could not send it. Try again, or create a link instead.')


def link_email(kind, url, display_name, site, admin_name):
    if kind == 'invite':
        return ("You're invited to Runs",
                f'Hi {display_name},\n\n{admin_name} invited you to follow training runs on {site}.\n\n'
                f'Create your account with this link:\n{url}\n\n'
                'You can sign in with a passkey (on an iPhone, iPad or Mac it is saved in iCloud Keychain) '
                'or with a password.\n\n'
                f'The link works once and expires in {LINK_HOURS} hours. '
                "If you weren't expecting this, you can ignore this email.\n")
    return ('Reset your Runs sign-in',
            f'Hi {display_name},\n\nUse this link to set up a new passkey or password for {site}:\n{url}\n\n'
            'Once you use it, your previous passkeys and password stop working. '
            f'The link works once and expires in {LINK_HOURS} hours. '
            f"If you didn't ask for this, tell {admin_name}.\n")


def link_url(origin, token):
    return f'{origin.rstrip("/")}/auth/invite#{token}'


# ---------------------------------------------------------------- app

class Lockout:
    """Count failures per key (a username or a client address) in a sliding window."""

    def __init__(self):
        self.lock = threading.Lock()
        self.failures = {}

    def _recent(self, key):
        cutoff = time.monotonic() - LOCKOUT_SECONDS
        self.failures[key] = [t for t in self.failures.get(key, []) if t > cutoff]
        return self.failures[key]

    def blocked(self, *keys):
        with self.lock:
            return any(len(self._recent(k)) >= LOCKOUT_FAILURES for k in keys)

    def fail(self, *keys):
        with self.lock:
            for k in keys:
                self._recent(k).append(time.monotonic())


class Refused(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def build_app(db_path, origin, mailer=None):
    origin = origin.rstrip('/')
    mailer = mailer or Mailer(domain=urlsplit(origin).hostname or 'localhost')
    parts = urlsplit(origin)
    rp_id = parts.hostname
    secure = parts.scheme == 'https'
    lockout = Lockout()
    password_workers = CapacityLimiter(2)

    def db():
        return closing(connect(db_path))

    # ------------------------------------------------ helpers

    def current_user(request):
        token = request.cookies.get(COOKIE)
        if not token:
            return None
        with db() as conn:
            row = conn.execute('SELECT u.*, s.expires_at AS session_expires FROM sessions s '
                               'JOIN users u USING (username) WHERE s.token_hash = ? AND s.expires_at > ? '
                               'AND u.disabled = 0', (digest(token), now())).fetchone()
            if row and row['session_expires'] - now() < (SESSION_DAYS - 1) * 86400:
                # Sliding expiry, refreshed at most once a day.
                conn.execute('UPDATE sessions SET expires_at = ? WHERE token_hash = ?',
                             (now() + SESSION_DAYS * 86400, digest(token)))
            return row

    def start_session(response, username):
        token = secrets.token_urlsafe(32)
        with db() as conn:
            conn.execute('DELETE FROM sessions WHERE expires_at <= ?', (now(),))
            conn.execute('INSERT INTO sessions VALUES (?, ?, ?, ?)',
                         (digest(token), username, now(), now() + SESSION_DAYS * 86400))
        response.set_cookie(COOKIE, token, max_age=SESSION_DAYS * 86400, path='/', secure=secure,
                            httponly=True, samesite='lax')
        return response

    def safe_next(value):
        value = value or '/'
        if (not value.startswith('/') or value.startswith('//') or '\\' in value
                or (value.startswith('/auth/') and value not in ('/auth/account', '/auth/admin'))):
            return '/'
        return value

    def same_origin(request):
        return request.headers.get('origin') == origin

    def client_ip(request):
        forwarded = request.headers.get('x-forwarded-for', '')
        return 'ip:' + (forwarded.split(',')[-1].strip() if forwarded else (request.client.host if request.client else ''))

    def nav(user, current):
        if not user:
            return '<p class="brand">Runs</p>'
        items = [('/', 'Runs'), ('/auth/account', 'Account')]
        if user['is_admin']:
            items.append(('/auth/admin', 'Admin'))
        links = ''.join(f'<a href="{href}"{" aria-current=page" if href == current else ""}>{label}</a>'
                        for href, label in items)
        return (f'<nav class="nav" aria-label="Account">{links}<form method="post" action="/auth/logout">'
                f'<button type="submit" class="link">Sign out</button></form></nav>')

    def page(title, body, status=200, user=None, current=''):
        doc = f'''<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><meta name="robots" content="noindex">
<title>{html.escape(title)} - Runs</title><link rel="stylesheet" href="/auth/static/auth.css"></head>
<body><main>{nav(user, current)}<h1>{html.escape(title)}</h1>{body}</main>
<script src="/auth/static/auth.js"></script></body></html>'''
        return HTMLResponse(doc, status, headers=PAGE_HEADERS)

    def notice(message='', error=''):
        return ((f'<p class="ok" role="status">{html.escape(message)}</p>' if message else '')
                + (f'<p class="error" role="alert">{html.escape(error)}</p>' if error else ''))

    def new_flow(conn, purpose, subject, challenge):
        flow = secrets.token_urlsafe(16)
        conn.execute('DELETE FROM flows WHERE expires_at <= ?', (now(),))
        conn.execute('INSERT INTO flows VALUES (?, ?, ?, ?, ?)', (flow, purpose, subject, challenge, now() + FLOW_SECONDS))
        return flow

    def take_flow(conn, flow, purpose, subject):
        row = conn.execute('DELETE FROM flows WHERE id = ? AND purpose = ? AND expires_at > ? RETURNING challenge, subject',
                           (str(flow), purpose, now())).fetchone()
        if not row or row['subject'] != subject:
            raise Refused('This passkey request expired. Try again.')
        return row['challenge']

    def registration_options(conn, username, display_name, user_handle, purpose, exclude=True):
        existing = conn.execute('SELECT id FROM credentials WHERE username = ?', (username,)).fetchall() if exclude else []
        options = generate_registration_options(
            rp_id=rp_id, rp_name='Runs', user_name=username, user_id=user_handle,
            user_display_name=display_name,
            exclude_credentials=[PublicKeyCredentialDescriptor(id=r['id']) for r in existing],
            authenticator_selection=AuthenticatorSelectionCriteria(
                resident_key=ResidentKeyRequirement.REQUIRED,
                user_verification=UserVerificationRequirement.REQUIRED))
        flow = new_flow(conn, purpose, username, options.challenge)
        return JSONResponse({'flow': flow, 'options': json.loads(options_to_json(options))})

    def save_credential(conn, username, challenge, payload):
        try:
            verified = verify_registration_response(credential=payload.get('credential'), expected_challenge=challenge,
                                                    expected_rp_id=rp_id, expected_origin=origin,
                                                    require_user_verification=True)
        except Exception as error:  # The library's message names the failed check, never a secret.
            raise Refused(f'The passkey could not be verified: {error}')
        name = str(payload.get('name') or 'Passkey')[:40]
        conn.execute('INSERT INTO credentials VALUES (?, ?, ?, ?, ?, ?, ?, NULL)',
                     (verified.credential_id, username, verified.credential_public_key, verified.sign_count,
                      name, int(verified.credential_backed_up), now()))

    async def json_body(request):
        try:
            data = await request.json()
            return data if isinstance(data, dict) else {}
        except ValueError:
            return {}

    def refusal(error):
        return JSONResponse({'error': str(error)}, error.status)

    def when(ts):
        return time.strftime('%Y-%m-%d', time.gmtime(ts)) if ts else 'never'

    def when_exact(ts):
        return time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime(ts))

    # ------------------------------------------------ forward auth

    async def verify(request):
        user = await run_in_threadpool(current_user, request)
        if user:
            return Response(status_code=200, headers={'Remote-User': user['username'], 'Cache-Control': 'no-store'})
        method = request.headers.get('x-forwarded-method', 'GET')
        uri = request.headers.get('x-forwarded-uri', '/')
        if method in ('GET', 'HEAD') and 'text/html' in request.headers.get('accept', ''):
            return RedirectResponse('/auth/login?next=' + quote(safe_next(uri), safe=''), 302,
                                    headers={'Cache-Control': 'no-store'})
        return Response('Sign in at /auth/login\n', 401, headers={'Cache-Control': 'no-store'})

    async def me(request):
        user = current_user(request)
        if not user:
            return JSONResponse({'error': 'Not signed in'}, 401, headers={'Cache-Control': 'no-store'})
        return JSONResponse({'username': user['username'], 'display_name': user['display_name'],
                             'is_admin': bool(user['is_admin'])}, headers={'Cache-Control': 'no-store'})

    # ------------------------------------------------ sign in / out

    def login_page(request, error='', status=200, username=''):
        nxt = safe_next(request.query_params.get('next') or '/')
        return page('Sign in', f'''{notice(error=error)}
<section>
<button type="button" class="primary" data-passkey="login" data-next="{html.escape(nxt)}">Sign in with a passkey</button>
<p class="hint">Uses Face ID, Touch ID or your device's lock. On a computer you can scan a code with your iPhone.</p>
<p class="error" data-passkey-error hidden role="alert"></p>
</section>
<form method="post" action="/auth/login" class="stack">
<p class="or">or with a password</p>
<input type="hidden" name="next" value="{html.escape(nxt)}">
<label>Username or email <input name="username" autocomplete="username webauthn" autocapitalize="none" required value="{html.escape(username)}"></label>
<label>Password <input name="password" type="password" autocomplete="current-password" required></label>
<button type="submit">Sign in</button>
</form>
<p class="hint">Accounts are by invitation only.</p>''', status)

    async def login(request):
        if request.method == 'GET':
            if current_user(request):
                return RedirectResponse(safe_next(request.query_params.get('next')), 303)
            return login_page(request)
        if not same_origin(request):
            return Response('Bad origin', 403)
        form = await request.form()
        username = str(form.get('username', '')).strip().lower()
        password = str(form.get('password', ''))
        keys = ('user:' + username, client_ip(request))
        if lockout.blocked(*keys):
            return login_page(request, 'Too many failed attempts. Wait 15 minutes or use a passkey.', 429, username)
        with db() as conn:
            row = conn.execute('SELECT username, password_hash, disabled FROM users WHERE username = ? '
                               'OR (email IS NOT NULL AND email = ? COLLATE NOCASE)', (username, username)).fetchone()
        if not row or not await to_thread.run_sync(check_password, password, row['password_hash'], limiter=password_workers):
            lockout.fail(*keys)
            return login_page(request, 'Wrong username or password.', 401, username)
        # Recheck after hashing in case an admin reset or disabled the account.
        with db() as conn:
            current = conn.execute('SELECT password_hash, disabled FROM users WHERE username = ?', (row['username'],)).fetchone()
        if current is None or current['password_hash'] != row['password_hash']:
            return login_page(request, 'Wrong username or password.', 401, username)
        if current['disabled']:
            return login_page(request, 'This account is disabled. Ask the admin.', 403, username)
        return start_session(RedirectResponse(safe_next(str(form.get('next', '/'))), 303), row['username'])

    async def passkey_login_options(request):
        if not same_origin(request):
            return refusal(Refused('Bad origin', 403))
        options = generate_authentication_options(rp_id=rp_id, user_verification=UserVerificationRequirement.REQUIRED)
        with db() as conn:
            flow = new_flow(conn, 'login', None, options.challenge)
        return JSONResponse({'flow': flow, 'options': json.loads(options_to_json(options))})

    async def passkey_login(request):
        if not same_origin(request):
            return refusal(Refused('Bad origin', 403))
        data = await json_body(request)
        credential = data.get('credential') or {}
        try:
            credential_id = b64d(str(credential.get('rawId') or credential.get('id') or ''))
            with db() as conn:
                challenge = take_flow(conn, data.get('flow'), 'login', None)
                row = conn.execute('SELECT c.*, u.user_handle, u.disabled FROM credentials c JOIN users u USING (username) '
                                   'WHERE c.id = ?', (credential_id,)).fetchone()
                if not row:
                    raise Refused('This passkey is not registered here. It may have been removed.', 401)
                if row['disabled']:
                    raise Refused('This account is disabled. Ask the admin.', 403)
                handle = (credential.get('response') or {}).get('userHandle')
                if handle and b64d(handle) != row['user_handle']:
                    raise Refused('This passkey belongs to a different account.', 401)
                try:
                    verified = verify_authentication_response(
                        credential=credential, expected_challenge=challenge, expected_rp_id=rp_id,
                        expected_origin=origin, credential_public_key=row['public_key'],
                        credential_current_sign_count=row['sign_count'], require_user_verification=True)
                except Exception as error:
                    raise Refused(f'Passkey sign-in failed: {error}', 401)
                conn.execute('UPDATE credentials SET sign_count = ?, last_used_at = ? WHERE id = ?',
                             (verified.new_sign_count, now(), credential_id))
        except Refused as error:
            return refusal(error)
        except ValueError:
            return refusal(Refused('Malformed passkey response.'))
        return start_session(JSONResponse({'next': safe_next(data.get('next'))}), row['username'])

    async def logout(request):
        if not same_origin(request):
            return Response('Bad origin', 403)
        token = request.cookies.get(COOKIE)
        if token:
            with db() as conn:
                conn.execute('DELETE FROM sessions WHERE token_hash = ?', (digest(token),))
        response = RedirectResponse('/auth/login', 303)
        response.delete_cookie(COOKIE, path='/', secure=secure, httponly=True, samesite='lax')
        return response

    # ------------------------------------------------ invitation and reset links

    async def invite_page(request):
        # The token is in the URL fragment; auth.js reads it and asks /auth/invite/inspect.
        return page('Welcome', f'''<div data-invite>
<p class="error" data-invite-error role="alert" hidden></p>
<p data-invite-intro>Checking your link…</p>
<div data-invite-ready hidden>
<section>
<h2>Create a passkey</h2>
<p class="hint">Recommended. On an iPhone, iPad or Mac it is saved in iCloud Keychain and works on all your Apple devices.</p>
<button type="button" class="primary" data-passkey="register" data-options="/auth/invite/passkey/options" data-finish="/auth/invite/passkey" data-next="/">Create a passkey</button>
<p class="error" data-passkey-error hidden role="alert"></p>
</section>
<form class="stack" data-invite-password>
<h2>Or choose a password</h2>
<label>Password <input name="password" type="password" autocomplete="new-password" minlength="{MIN_PASSWORD}" maxlength="1000" required></label>
<label>Confirm password <input name="confirm" type="password" autocomplete="new-password" minlength="{MIN_PASSWORD}" maxlength="1000" required></label>
<p class="hint">At least {MIN_PASSWORD} characters.</p>
<p class="error" data-password-error hidden role="alert"></p>
<button type="submit">Save password</button>
</form>
</div>
<p><a href="/auth/login">Back to sign in</a></p>
</div>''')

    def link_row(conn, token):
        return conn.execute('SELECT l.* FROM links l LEFT JOIN users u USING (username) '
                            'WHERE l.token_hash = ? AND l.expires_at > ? AND COALESCE(u.disabled, 0) = 0',
                            (digest(token), now())).fetchone()

    def checked_link(request, conn, data):
        """Look up the link a JSON request names; count bad tokens per client address."""
        key = 'link:' + client_ip(request)
        if not same_origin(request):
            raise Refused('Bad origin', 403)
        if lockout.blocked(key):
            raise Refused('Too many invalid links. Wait 15 minutes.', 429)
        link = link_row(conn, data.get('token') or '')
        if not link:
            lockout.fail(key)
            raise Refused('This link is invalid, already used or expired. Ask the admin for a new one.', 404)
        return link

    def use_link(conn, link, password=None):
        if link['kind'] == 'invite':
            add_user(conn, link['username'], link['display_name'], password, user_handle=link['user_handle'],
                     email=link['email'])
        else:
            # A reset replaces every way into the account: sessions, passkeys and the old password.
            conn.execute('DELETE FROM sessions WHERE username = ?', (link['username'],))
            conn.execute('DELETE FROM credentials WHERE username = ?', (link['username'],))
            conn.execute('UPDATE users SET password_hash = ? WHERE username = ?',
                         (hash_password(password) if password else None, link['username']))
        conn.execute('DELETE FROM links WHERE username = ?', (link['username'],))

    async def invite_inspect(request):
        data = await json_body(request)
        try:
            with db() as conn:
                link = checked_link(request, conn, data)
        except Refused as error:
            return refusal(error)
        return JSONResponse({'username': link['username'], 'display_name': link['display_name'], 'kind': link['kind'],
                             'min_password': MIN_PASSWORD})

    async def invite_password(request):
        data = await json_body(request)
        password = str(data.get('password') or '')
        def finish():
            with db() as conn:
                conn.execute('BEGIN IMMEDIATE')
                try:
                    link = checked_link(request, conn, data)
                    if not MIN_PASSWORD <= len(password) <= 1000:
                        raise Refused(f'Use a password with at least {MIN_PASSWORD} characters.')
                    use_link(conn, link, password)
                    conn.execute('COMMIT')
                except BaseException:
                    conn.execute('ROLLBACK')
                    raise
            return start_session(JSONResponse({'next': '/'}), link['username'])
        try:
            return await to_thread.run_sync(finish, limiter=password_workers)
        except Refused as error:
            return refusal(error)

    async def invite_passkey_options(request):
        data = await json_body(request)
        try:
            with db() as conn:
                link = checked_link(request, conn, data)
                # A reset removes the old passkeys, so they are not excluded here.
                return registration_options(conn, link['username'], link['display_name'], link['user_handle'],
                                            'link', exclude=False)
        except Refused as error:
            return refusal(error)

    async def invite_passkey(request):
        data = await json_body(request)
        try:
            with db() as conn:
                conn.execute('BEGIN IMMEDIATE')
                try:
                    link = checked_link(request, conn, data)
                    challenge = take_flow(conn, data.get('flow'), 'link', link['username'])
                    use_link(conn, link)
                    save_credential(conn, link['username'], challenge, data)
                    conn.execute('COMMIT')
                except BaseException:
                    conn.execute('ROLLBACK')
                    raise
        except Refused as error:
            return refusal(error)
        return start_session(JSONResponse({'next': '/'}), link['username'])

    # ------------------------------------------------ account

    def require_user(request, admin=False):
        user = current_user(request)
        if not user:
            if request.method == 'GET':
                return None, RedirectResponse('/auth/login?next=' + quote(request.url.path, safe=''), 303)
            return None, Response('Sign in first', 401)
        if admin and not user['is_admin']:
            return None, Response('Admins only', 403)
        if request.method == 'POST' and not same_origin(request):
            return None, Response('Bad origin', 403)
        return user, None

    def account_page(user, message='', error='', status=200):
        with db() as conn:
            creds = conn.execute('SELECT * FROM credentials WHERE username = ? ORDER BY created_at',
                                 (user['username'],)).fetchall()
        rows = ''.join(f'''<li><span><b>{html.escape(c["name"])}</b><br><small>{"Synced" if c["synced"] else "This device only"}, added {when(c["created_at"])}, last used {when(c["last_used_at"])}</small></span>
<form method="post" action="/auth/account/passkeys/{b64e(c["id"])}/delete" data-confirm="Remove the passkey {html.escape(c["name"])}?"><button type="submit" class="quiet">Remove</button></form></li>'''
                       for c in creds) or '<li class="hint">No passkeys yet.</li>'
        has_password = bool(user['password_hash'])
        body = f'''{notice(message, error)}
<p>Signed in as <b>{html.escape(user["display_name"])}</b> ({html.escape(user["username"])}){", admin" if user["is_admin"] else ""}.</p>
<form method="post" action="/auth/account/email" class="stack"><h2>Email</h2>
<label>Email <input name="email" type="email" autocomplete="email" value="{html.escape(user["email"] or "")}" required></label>
{'<label>Current password <input name="current" type="password" autocomplete="current-password" required></label>' if has_password else ''}
<p class="hint">Where reset links are sent. You can also sign in with it instead of your username.</p>
<button type="submit">Save email</button></form>
<section><h2>Passkeys</h2><ul class="list">{rows}</ul>
<button type="button" class="primary" data-passkey="register" data-options="/auth/account/passkeys/options" data-finish="/auth/account/passkeys" data-next="/auth/account?done=passkey">Add a passkey</button>
<p class="hint">On an iPhone, iPad or Mac, save it in iCloud Keychain to use it on all your Apple devices.</p>
<p class="error" data-passkey-error hidden role="alert"></p></section>
<form method="post" action="/auth/account/password" class="stack"><h2>{"Change" if has_password else "Set a"} password</h2>
{'<label>Current password <input name="current" type="password" autocomplete="current-password" required></label>' if has_password else ''}
<label>New password <input name="password" type="password" autocomplete="new-password" minlength="{MIN_PASSWORD}" maxlength="1000" required></label>
<label>Confirm new password <input name="confirm" type="password" autocomplete="new-password" minlength="{MIN_PASSWORD}" maxlength="1000" required></label>
<p class="hint">At least {MIN_PASSWORD} characters. Saving signs you out on your other devices.</p>
<button type="submit">Save password</button></form>'''
        return page('Account', body, status, user, '/auth/account')

    MESSAGES = {'password': 'Password saved. Your other devices are signed out.', 'passkey': 'Passkey added.',
                'removed': 'Passkey removed.', 'email': 'Email saved.'}

    async def account(request):
        user, refused = require_user(request)
        if refused:
            return refused
        return account_page(user, MESSAGES.get(request.query_params.get('done', ''), ''))

    async def account_passkey_options(request):
        user, refused = require_user(request)
        if refused:
            return refused
        with db() as conn:
            return registration_options(conn, user['username'], user['display_name'], user['user_handle'], 'add')

    async def account_passkey(request):
        user, refused = require_user(request)
        if refused:
            return refused
        data = await json_body(request)
        try:
            with db() as conn:
                challenge = take_flow(conn, data.get('flow'), 'add', user['username'])
                save_credential(conn, user['username'], challenge, data)
        except Refused as error:
            return refusal(error)
        return JSONResponse({'next': '/auth/account?done=passkey'})

    async def account_passkey_delete(request):
        user, refused = require_user(request)
        if refused:
            return refused
        with db() as conn:
            remaining = conn.execute('SELECT COUNT(*) FROM credentials WHERE username = ?', (user['username'],)).fetchone()[0]
            if remaining <= 1 and not user['password_hash']:
                return account_page(user, error='Set a password before removing your last passkey.', status=400)
            try:
                cid = b64d(request.path_params['cid'])
            except ValueError:
                cid = b''
            conn.execute('DELETE FROM credentials WHERE username = ? AND id = ?', (user['username'], cid))
        return RedirectResponse('/auth/account?done=removed', 303)

    async def account_password(request):
        user, refused = require_user(request)
        if refused:
            return refused
        form = await request.form()
        password = str(form.get('password', ''))
        keys = ('user:' + user['username'], client_ip(request))
        if user['password_hash']:
            if lockout.blocked(*keys):
                return account_page(user, error='Too many wrong passwords. Wait 15 minutes.', status=429)
            if not await to_thread.run_sync(check_password, str(form.get('current', '')), user['password_hash'], limiter=password_workers):
                lockout.fail(*keys)
                return account_page(user, error='The current password is wrong.', status=400)
        if not MIN_PASSWORD <= len(password) <= 1000:
            return account_page(user, error=f'Use a password with at least {MIN_PASSWORD} characters.', status=400)
        if password != str(form.get('confirm', '')):
            return account_page(user, error='The new passwords do not match.', status=400)
        new_hash = await to_thread.run_sync(hash_password, password, limiter=password_workers)
        with db() as conn:
            updated = conn.execute('UPDATE users SET password_hash = ? WHERE username = ? AND password_hash IS ? AND disabled = 0',
                                   (new_hash, user['username'], user['password_hash']))
            if not updated.rowcount:
                return account_page(user, error='Your sign-in changed. Sign in again.', status=409)
            conn.execute('DELETE FROM sessions WHERE username = ? AND token_hash != ?',
                         (user['username'], digest(request.cookies.get(COOKIE))))
        return RedirectResponse('/auth/account?done=password', 303)

    async def account_email(request):
        user, refused = require_user(request)
        if refused:
            return refused
        form = await request.form()
        keys = ('user:' + user['username'], client_ip(request))
        if user['password_hash']:
            if lockout.blocked(*keys):
                return account_page(user, error='Too many wrong passwords. Wait 15 minutes.', status=429)
            if not await to_thread.run_sync(check_password, str(form.get('current', '')), user['password_hash'], limiter=password_workers):
                lockout.fail(*keys)
                return account_page(user, error='The current password is wrong.', status=400)
        try:
            address = email_address(form.get('email'))
        except ValueError as error:
            return account_page(user, error=str(error), status=400)
        with db() as conn:
            if conn.execute('SELECT 1 FROM users WHERE email = ? COLLATE NOCASE AND username != ?',
                            (address, user['username'])).fetchone():
                return account_page(user, error=f'{address} already belongs to another account.', status=400)
            updated = conn.execute('UPDATE users SET email = ? WHERE username = ? AND password_hash IS ? AND disabled = 0',
                                   (address, user['username'], user['password_hash']))
            if not updated.rowcount:
                return account_page(user, error='Your sign-in changed. Sign in again.', status=409)
        return RedirectResponse('/auth/account?done=email', 303)

    async def send_link(link, sender, send=True):
        """Email a prepared link if asked and possible, then store it (so a failed send changes
        nothing). Returns the URL when it was not emailed; it is shown once and never stored."""
        url = link_url(origin, link['token'])
        if send and mailer.enabled and link['email']:
            subject, body = link_email(link['kind'], url, link['display_name'], origin.split('//', 1)[-1],
                                       sender['display_name'])
            await run_in_threadpool(mailer.send, link['email'], subject, body)
            url = None
        with db() as conn:
            store_link(conn, link)
        return url

    # ------------------------------------------------ people (admin)

    def admin_page(user, message='', error='', created=None, status=200):
        with db() as conn:
            people = conn.execute('SELECT u.*, (SELECT COUNT(*) FROM credentials c WHERE c.username = u.username) AS n, '
                                  '(SELECT MAX(created_at) FROM sessions s WHERE s.username = u.username) AS seen '
                                  'FROM users u ORDER BY u.created_at').fetchall()
            pending = conn.execute('SELECT * FROM links WHERE expires_at > ? ORDER BY created_at', (now(),)).fetchall()
        result = ''
        if created:
            kind, username, url, address = created
            what = 'Invitation' if kind == 'invite' else 'Password reset link'
            text = (f'You are invited to view runs on {origin.split("//", 1)[-1]}. Open this link to create your account:'
                    if kind == 'invite' else 'Open this link to set up a new passkey or password for runs:')
            mail = f'mailto:{quote(address or "")}?subject={quote("Runs " + ("invitation" if kind == "invite" else "password reset"))}' \
                   f'&body={quote(f"{text}{chr(10)}{chr(10)}{url}{chr(10)}{chr(10)}It works once and expires in {LINK_HOURS} hours.")}'
            result = f'''<section class="result" role="status"><h2>{what} for {html.escape(username)}</h2>
<p class="hint">Copy it now: it is only shown here once. Send it privately. It works once and expires in {LINK_HOURS} hours.</p>
<input readonly class="link" value="{html.escape(url)}" aria-label="{what} link" data-select>
<div class="actions"><button type="button" data-copy>Copy link</button><a class="button" href="{html.escape(mail)}">Open in email app</a></div></section>'''

        def person(p):
            state = 'disabled' if p['disabled'] else 'admin' if p['is_admin'] else 'active'
            how = [f'{p["n"]} passkey{"" if p["n"] == 1 else "s"}'] + (['password'] if p['password_hash'] else [])
            actions = ''
            if p['username'] != user['username']:
                u = quote(p['username'])
                toggle = ('enable', 'Enable', '') if p['disabled'] else \
                         ('disable', 'Disable', f' data-confirm="Disable {html.escape(p["username"])}? They are signed out everywhere."')
                actions = (('' if p['disabled'] else
                            f'<form method="post" action="/auth/admin/people/{u}/reset" data-confirm="{"Email" if mailer.enabled and p["email"] else "Create"} a reset link for {html.escape(p["username"])}? Using it removes their passkeys and password."><button type="submit" class="quiet">{"Email reset link" if mailer.enabled and p["email"] else "Reset link"}</button></form>')
                           + f'<form method="post" action="/auth/admin/people/{u}/{toggle[0]}"{toggle[2]}><button type="submit" class="quiet">{toggle[1]}</button></form>')
            return (f'<li><span><b>{html.escape(p["username"])}</b> {html.escape(p["display_name"])}'
                    f'{" (" + html.escape(p["email"]) + ")" if p["email"] else ""}<br>'
                    f'<small>{state.capitalize()}, {", ".join(how)}, last sign-in {when(p["seen"])}</small></span>{actions}</li>')

        links = ''.join(f'''<li><span><b>{html.escape(l["username"])}</b> {"invitation" if l["kind"] == "invite" else "password reset"}{" to " + html.escape(l["email"]) if l["email"] else ""}<br>
<small>expires {when_exact(l["expires_at"])}</small></span>
<form method="post" action="/auth/admin/links/{quote(l["username"])}/revoke"><button type="submit" class="quiet">Revoke</button></form></li>'''
                        for l in pending) or '<li class="hint">No pending links.</li>'
        body = f'''{notice(message, error)}{result}
<form method="post" action="/auth/admin/invite" class="stack" data-invite-form><h2>Invite someone</h2>
<label>Email <input name="email" type="email" autocomplete="off" autocapitalize="none" required></label>
<label>Username <input name="username" pattern="[a-z0-9][a-z0-9._\\-]{{0,31}}" autocapitalize="none" autocomplete="off" required></label>
<label>Name <input name="display_name" autocomplete="off" placeholder="optional"></label>
<p class="hint">{f"Sends a link from {html.escape(mailer.sender)}" if mailer.enabled else "Email is not set up on the server, so this creates a link for you to send"}. It works once and expires in {LINK_HOURS} hours. A new link replaces that person's previous one.</p>
{'<button type="submit" class="primary" name="delivery" value="email">Send invitation</button><button type="submit" name="delivery" value="link">Create link only</button>' if mailer.enabled else '<button type="submit" class="primary" name="delivery" value="link">Create invitation link</button>'}</form>
<section><h2>People</h2><ul class="list">{''.join(person(p) for p in people)}</ul></section>
<section><h2>Pending links</h2><ul class="list">{links}</ul></section>'''
        return page('Admin', body, status, user, '/auth/admin')

    async def admin(request):
        user, refused = require_user(request, admin=True)
        if refused:
            return refused
        return admin_page(user)

    async def admin_invite(request):
        user, refused = require_user(request, admin=True)
        if refused:
            return refused
        form = await request.form()
        username = str(form.get('username', '')).strip().lower()
        try:
            address = email_address(form.get('email'))
            with db() as conn:
                link = prepare_link(conn, username, user['username'], str(form.get('display_name', '')).strip()[:60],
                                    email=address)
            emailing = form.get('delivery') == 'email'
            if emailing and not mailer.enabled:
                raise MailError('Email is not set up on the server. Create a link instead.')
            url = await send_link(link, user, send=emailing)
        except (ValueError, MailError) as error:
            return admin_page(user, error=str(error), status=400 if isinstance(error, ValueError) else 502)
        if url is None:
            return admin_page(user, f'Invitation sent to {address}.')
        return admin_page(user, created=('invite', username, url, address))

    async def admin_person(request):
        user, refused = require_user(request, admin=True)
        if refused:
            return refused
        target, action = request.path_params['username'], request.path_params['action']
        if target == user['username']:
            return admin_page(user, error='Manage your own account on the Account page.', status=400)
        with db() as conn:
            if not conn.execute('SELECT 1 FROM users WHERE username = ?', (target,)).fetchone():
                return admin_page(user, error=f'There is no account called {target}.', status=404)
            if action == 'reset':
                try:
                    link = prepare_link(conn, target, user['username'], kind='reset')
                except ValueError as error:
                    return admin_page(user, error=str(error), status=400)
            elif action == 'disable':
                conn.execute('UPDATE users SET disabled = 1 WHERE username = ?', (target,))
                conn.execute('DELETE FROM sessions WHERE username = ?', (target,))
                conn.execute('DELETE FROM links WHERE username = ?', (target,))
                message = f'{target} is disabled and signed out everywhere.'
            elif action == 'enable':
                conn.execute('UPDATE users SET disabled = 0 WHERE username = ?', (target,))
                message = f'{target} can sign in again.'
            else:
                return Response(status_code=404)
        if action == 'reset':
            try:
                url = await send_link(link, user)
            except MailError as error:
                return admin_page(user, error=str(error), status=502)
            if url is None:
                return admin_page(user, f'Reset link sent to {link["email"]}.')
            return admin_page(user, created=('reset', target, url, link['email']))
        return admin_page(user, message)

    async def admin_revoke(request):
        user, refused = require_user(request, admin=True)
        if refused:
            return refused
        with db() as conn:
            conn.execute('DELETE FROM links WHERE username = ?', (request.path_params['username'],))
        return admin_page(user, 'Link revoked.')

    async def static(request):
        name = request.path_params['name']
        if name not in ('auth.css', 'auth.js'):
            return Response(status_code=404)
        return FileResponse(STATIC / name, headers={'Cache-Control': 'no-cache', 'X-Content-Type-Options': 'nosniff'})

    routes = [
        Route('/auth/verify', verify),
        Route('/auth/me', me),
        Route('/auth/login', login, methods=['GET', 'POST']),
        Route('/auth/logout', logout, methods=['POST']),
        Route('/auth/passkey/options', passkey_login_options, methods=['POST']),
        Route('/auth/passkey', passkey_login, methods=['POST']),
        Route('/auth/invite', invite_page),
        Route('/auth/invite/inspect', invite_inspect, methods=['POST']),
        Route('/auth/invite/password', invite_password, methods=['POST']),
        Route('/auth/invite/passkey/options', invite_passkey_options, methods=['POST']),
        Route('/auth/invite/passkey', invite_passkey, methods=['POST']),
        Route('/auth/account', account),
        Route('/auth/account/passkeys/options', account_passkey_options, methods=['POST']),
        Route('/auth/account/passkeys', account_passkey, methods=['POST']),
        Route('/auth/account/passkeys/{cid}/delete', account_passkey_delete, methods=['POST']),
        Route('/auth/account/password', account_password, methods=['POST']),
        Route('/auth/account/email', account_email, methods=['POST']),
        Route('/auth/admin', admin),
        Route('/auth/admin/invite', admin_invite, methods=['POST']),
        Route('/auth/admin/people/{username}/{action}', admin_person, methods=['POST']),
        Route('/auth/admin/links/{username}/revoke', admin_revoke, methods=['POST']),
        Route('/auth/static/{name}', static),
    ]
    return Starlette(routes=routes)


PAGE_HEADERS = {
    'Cache-Control': 'no-store',
    'X-Content-Type-Options': 'nosniff',
    'Referrer-Policy': 'same-origin',  # 'no-referrer' makes form posts send Origin: null
    'Content-Security-Policy': "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; "
                               "connect-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
}


# ---------------------------------------------------------------- command line

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='command', required=True)
    serve = sub.add_parser('serve')
    serve.add_argument('--db', required=True)
    serve.add_argument('--origin', required=True)
    serve.add_argument('--host', default='127.0.0.1')
    serve.add_argument('--port', type=int, default=19093)
    admin = sub.add_parser('add-admin', help='create an admin, or reset an existing user\'s password and make them admin')
    admin.add_argument('--db', required=True)
    admin.add_argument('username')
    admin.add_argument('--display-name')
    admin.add_argument('--password-stdin', action='store_true')
    invite = sub.add_parser('invite', help='print a one-time invitation link')
    invite.add_argument('--db', required=True)
    invite.add_argument('--origin', required=True)
    invite.add_argument('username')
    invite.add_argument('--display-name', default='')
    invite.add_argument('--email', help='stored on the account; the link is printed, not sent')
    args = parser.parse_args(argv)

    init_db(args.db)
    if args.command == 'serve':
        import uvicorn
        uvicorn.run(build_app(args.db, args.origin), host=args.host, port=args.port,
                    access_log=False, log_level='warning', proxy_headers=False)
    elif args.command == 'add-admin':
        password = sys.stdin.readline().rstrip('\n') if args.password_stdin else getpass.getpass('Password: ')
        if not password:
            sys.exit('empty password')
        with closing(connect(args.db)) as conn:
            if conn.execute('SELECT 1 FROM users WHERE username = ?', (args.username,)).fetchone():
                conn.execute('UPDATE users SET password_hash = ?, is_admin = 1, disabled = 0 WHERE username = ?',
                             (hash_password(password), args.username))
            else:
                add_user(conn, args.username, args.display_name or args.username, password, is_admin=True)
        print(f'{args.username} is an admin and can sign in with that password')
    elif args.command == 'invite':
        with closing(connect(args.db)) as conn:
            token = create_link(conn, args.username, 'command line', args.display_name, email=args.email)
        print(link_url(args.origin, token))


if __name__ == '__main__':
    main()
