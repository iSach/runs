// Signed-in account menu in the run list header: who you are, account settings
// (passkeys, password), People for admins, and sign out. It stays hidden where
// /auth/me does not answer (the public demo site, a local static server).
const menu = document.getElementById('account');

async function load() {
  try {
    const res = await fetch('/auth/me', { credentials: 'same-origin', headers: { Accept: 'application/json' } });
    if (!res.ok) return;
    const me = await res.json();
    if (!me || !me.username) return;
    menu.querySelector('summary').textContent = me.username.toUpperCase();
    menu.querySelector('summary').title = `Signed in as ${me.display_name || me.username}`;
    menu.querySelector('[data-admin]').hidden = !me.is_admin;
    menu.hidden = false;
  } catch { /* no sign-in service here */ }
}

if (menu) {
  document.addEventListener('click', (e) => { if (menu.open && !menu.contains(e.target)) menu.open = false; });
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && menu.open) { menu.open = false; menu.querySelector('summary').focus(); }
  });
  load();
}
