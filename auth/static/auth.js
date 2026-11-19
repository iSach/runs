// Passkey buttons for the sign-in pages. No dependencies; options and
// responses travel as base64url JSON (WebAuthn Level 3 shape).
(() => {
  'use strict';
  const fromB64 = (s) => Uint8Array.from(atob(s.replace(/-/g, '+').replace(/_/g, '/') + '='.repeat((4 - s.length % 4) % 4)), (c) => c.charCodeAt(0)).buffer;
  const toB64 = (buf) => btoa(String.fromCharCode(...new Uint8Array(buf))).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
  const supported = !!(window.PublicKeyCredential && navigator.credentials);

  function creationOptions(o) {
    return {
      ...o,
      challenge: fromB64(o.challenge),
      user: { ...o.user, id: fromB64(o.user.id) },
      excludeCredentials: (o.excludeCredentials || []).map((c) => ({ ...c, id: fromB64(c.id) })),
    };
  }
  function requestOptions(o) {
    return {
      ...o,
      challenge: fromB64(o.challenge),
      allowCredentials: (o.allowCredentials || []).map((c) => ({ ...c, id: fromB64(c.id) })),
    };
  }
  function serialize(cred) {
    const r = cred.response;
    const response = { clientDataJSON: toB64(r.clientDataJSON) };
    if (r.attestationObject) {
      response.attestationObject = toB64(r.attestationObject);
      response.transports = r.getTransports ? r.getTransports() : [];
    } else {
      response.authenticatorData = toB64(r.authenticatorData);
      response.signature = toB64(r.signature);
      if (r.userHandle) response.userHandle = toB64(r.userHandle);
    }
    return {
      id: cred.id, rawId: toB64(cred.rawId), type: cred.type, response,
      authenticatorAttachment: cred.authenticatorAttachment || undefined,
      clientExtensionResults: cred.getClientExtensionResults ? cred.getClientExtensionResults() : {},
    };
  }
  function deviceName() {
    const ua = navigator.userAgent;
    if (/iPhone/.test(ua)) return 'iPhone';
    if (/iPad/.test(ua) || (/Macintosh/.test(ua) && navigator.maxTouchPoints > 1)) return 'iPad';
    if (/Macintosh/.test(ua)) return 'Mac';
    if (/Android/.test(ua)) return 'Android';
    if (/Windows/.test(ua)) return 'Windows';
    if (/Linux/.test(ua)) return 'Linux';
    return 'Passkey';
  }
  async function post(url, body) {
    const res = await fetch(url, {
      method: 'POST', credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw Object.assign(new Error(data.error || `Request failed (${res.status})`), { fromServer: true });
    return data;
  }
  function explain(err) {
    if (err && err.name === 'NotAllowedError') return 'Cancelled, or no passkey for this site was chosen.';
    if (err && err.name === 'InvalidStateError') return 'This device already has a passkey for this account.';
    if (err && err.name === 'AbortError') return '';
    return (err && err.message) || String(err);
  }

  let conditional = null; // AbortController for the autofill request

  // Invitation and reset links carry their token in the URL fragment, which
  // never reaches the server's logs. Take it out of the address bar at once.
  const invite = document.querySelector('[data-invite]');
  const linkToken = invite ? location.hash.slice(1) : '';
  if (invite && linkToken) history.replaceState(null, '', location.pathname);

  async function signIn(next, mediation) {
    const { flow, options } = await post('/auth/passkey/options');
    const signal = mediation ? (conditional = new AbortController()).signal : undefined;
    const cred = await navigator.credentials.get({ publicKey: requestOptions(options), mediation, signal });
    const data = await post('/auth/passkey', { flow, credential: serialize(cred), next });
    location.assign(data.next || '/');
  }

  async function register(btn) {
    const token = linkToken || undefined;
    const { flow, options } = await post(btn.dataset.options, { token });
    const cred = await navigator.credentials.create({ publicKey: creationOptions(options) });
    const data = await post(btn.dataset.finish, { token, flow, credential: serialize(cred), name: deviceName() });
    location.assign(data.next || btn.dataset.next || '/');
  }

  for (const btn of document.querySelectorAll('[data-passkey]')) {
    const errorBox = btn.parentElement.querySelector('[data-passkey-error]');
    const show = (msg) => { if (errorBox) { errorBox.textContent = msg; errorBox.hidden = !msg; } };
    if (!supported) {
      btn.disabled = true;
      show('This browser does not support passkeys.');
      continue;
    }
    btn.addEventListener('click', async () => {
      if (conditional) conditional.abort();
      btn.disabled = true;
      show('');
      try {
        if (btn.dataset.passkey === 'login') await signIn(btn.dataset.next);
        else await register(btn);
      } catch (err) {
        show(explain(err));
        btn.disabled = false;
      }
    });
  }

  // Offer saved passkeys in the username field's autofill (Safari, Chrome).
  const login = document.querySelector('[data-passkey="login"]');
  if (login && supported && PublicKeyCredential.isConditionalMediationAvailable) {
    PublicKeyCredential.isConditionalMediationAvailable().then((ok) => {
      if (!ok) return;
      const box = login.parentElement.querySelector('[data-passkey-error]');
      signIn(login.dataset.next, 'conditional').catch((err) => {
        const msg = explain(err);
        // Only report failures after a passkey was picked; the browser's own refusals stay silent.
        if (box && msg && err.fromServer) { box.textContent = msg; box.hidden = false; }
      });
    });
  }

  if (invite) {
    const say = (sel, msg) => { const el = invite.querySelector(sel); el.textContent = msg; el.hidden = !msg; };
    const intro = invite.querySelector('[data-invite-intro]');
    if (!linkToken) {
      intro.hidden = true;
      say('[data-invite-error]', 'This link is incomplete. Open the whole link you were sent.');
    } else {
      post('/auth/invite/inspect', { token: linkToken }).then((link) => {
        intro.textContent = link.kind === 'invite'
          ? `Hi ${link.display_name}. You were invited to view runs as ${link.username}. Choose how you will sign in.`
          : `Set up a new way to sign in as ${link.username}. Your previous passkeys and password will stop working.`;
        invite.querySelector('[data-invite-ready]').hidden = false;
      }).catch((err) => { intro.hidden = true; say('[data-invite-error]', explain(err)); });
    }
    const form = invite.querySelector('[data-invite-password]');
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      const button = form.querySelector('button');
      if (form.password.value !== form.confirm.value) { say('[data-password-error]', 'The passwords do not match.'); return; }
      button.disabled = true; say('[data-password-error]', '');
      try {
        const data = await post('/auth/invite/password', { token: linkToken, password: form.password.value });
        location.assign(data.next || '/');
      } catch (err) { say('[data-password-error]', explain(err)); button.disabled = false; }
    });
  }

  // Invite form: suggest a username from the email until one is typed.
  const inviteForm = document.querySelector('[data-invite-form]');
  if (inviteForm) {
    let typed = false;
    inviteForm.username.addEventListener('input', () => { typed = true; });
    inviteForm.email.addEventListener('input', () => {
      if (typed) return;
      inviteForm.username.value = inviteForm.email.value.split('@')[0].toLowerCase()
        .replace(/[^a-z0-9._-]/g, '').replace(/^[^a-z0-9]+/, '').slice(0, 32);
    });
  }

  for (const input of document.querySelectorAll('[data-select]')) input.addEventListener('focus', () => input.select());
  for (const btn of document.querySelectorAll('[data-copy]')) {
    btn.addEventListener('click', async () => {
      const input = btn.closest('section').querySelector('input');
      input.select();
      try { await navigator.clipboard.writeText(input.value); btn.textContent = 'Copied'; }
      catch { document.execCommand('copy'); btn.textContent = 'Copied'; }
    });
  }
  for (const form of document.querySelectorAll('form[data-confirm]')) {
    form.addEventListener('submit', (e) => { if (!confirm(form.dataset.confirm)) e.preventDefault(); });
  }
})();
