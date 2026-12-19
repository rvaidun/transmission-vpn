// NordVPN panel for the Transmission web UI, added by vpn-panel (panel.py).
// A toolbar button shows the tunnel state and server load; clicking it opens
// the server's details, "switch to best", and a picker of Nord's P2P servers.
(() => {
  'use strict';

  const API = './vpn-api/';
  const POLL_MS = 15000;
  const POLL_FAST_MS = 2000;

  let state = null;
  let pollTimer = null;
  let countriesLoaded = false;
  let lastSwitchSeen = null;

  const h = (tag, attrs = {}, ...kids) => {
    const node = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (v == null || v === false) continue;
      if (k === 'class') node.className = v;
      else if (k.startsWith('on')) node.addEventListener(k.slice(2), v);
      else if (v === true) node.setAttribute(k, '');
      else node.setAttribute(k, v);
    }
    for (const kid of kids.flat()) {
      if (kid != null) node.append(kid);
    }
    return node;
  };

  const api = async (path, options) => {
    const resp = await fetch(API + path, { credentials: 'same-origin', ...options });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) throw new Error(data.error || `HTTP ${resp.status}`);
    return data;
  };

  const place = (s) => (s && s.city ? `${s.city}, ${s.code}` : '');
  const shortHost = (host) => (host || '').replace('.nordvpn.com', '');

  // --- toolbar button -------------------------------------------------------

  const dot = h('span', { class: 'vpn-dot' });
  const label = h('span', { class: 'vpn-label' }, 'VPN');
  const button = h('button', {
    class: 'vpn-button',
    id: 'toolbar-vpn',
    type: 'button',
    'aria-haspopup': 'dialog',
    'aria-expanded': 'false',
    title: 'NordVPN',
    onclick: (e) => { e.stopPropagation(); toggle(); },
  }, dot, label);

  // --- popover --------------------------------------------------------------

  const rows = h('dl', { class: 'vpn-rows' });
  const message = h('p', { class: 'vpn-message', role: 'status' });
  const bestButton = h('button', { class: 'vpn-primary', type: 'button', onclick: () => switchTo({ best: true }) },
    'Switch to best server');
  const bestNote = h('p', { class: 'vpn-note' });
  const countrySelect = h('select', { class: 'vpn-country', 'aria-label': 'Country', onchange: () => loadServers() },
    h('option', { value: '' }, 'Recommended (nearest)'));
  const serverList = h('ul', { class: 'vpn-servers' });

  const popover = h('div', { class: 'vpn-popover', role: 'dialog', 'aria-label': 'NordVPN', hidden: '' },
    h('div', { class: 'vpn-head' },
      h('strong', {}, 'NordVPN'),
      h('button', { class: 'vpn-close', type: 'button', 'aria-label': 'Close', onclick: () => toggle(false) }, '×')),
    rows,
    message,
    h('section', { class: 'vpn-section' }, bestButton, bestNote),
    h('section', { class: 'vpn-section' },
      h('div', { class: 'vpn-section-title' }, 'Pick a server'),
      countrySelect,
      serverList),
    h('p', { class: 'vpn-note' }, 'Switching restarts Transmission; torrents resume on their own in about 20 seconds.'));

  popover.addEventListener('click', (e) => e.stopPropagation());
  document.addEventListener('click', () => toggle(false));
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape') toggle(false); });

  function toggle(open = popover.hidden) {
    popover.hidden = !open;
    button.setAttribute('aria-expanded', String(open));
    if (open) {
      if (!countriesLoaded) loadCountries();
      loadServers();
      refresh();
    }
  }

  // --- rendering ------------------------------------------------------------

  function render() {
    const s = state;
    const switching = s && s.switch.active;
    let tone = 'down';
    let text = 'VPN down';
    if (!s) { tone = 'unknown'; text = 'VPN …'; }
    else if (switching) { tone = 'busy'; text = 'VPN switching…'; }
    else if (s.connected) {
      tone = 'up';
      text = s.server && s.server.load != null ? `VPN ${s.server.load}%` : 'VPN';
    }
    dot.dataset.tone = tone;
    label.textContent = text;
    button.title = s && s.server
      ? `NordVPN: ${shortHost(s.server.hostname)} ${place(s.server)}`.trim()
      : 'NordVPN';

    rows.replaceChildren();
    const row = (k, v) => rows.append(h('dt', {}, k), h('dd', {}, v || '—'));
    if (!s) {
      row('Status', 'loading…');
    } else {
      row('Status', switching ? `switching to ${shortHost(s.switch.target)}…`
        : s.connected ? 'connected' : s.container_running ? 'tunnel down' : 'Transmission not running');
      row('Server', s.server ? `${shortHost(s.server.hostname)} · ${place(s.server)}` : null);
      row('Load', s.server && s.server.load != null ? `${s.server.load}%` : null);
      row('VPN IP', s.public_ip);
      row('Pinned', s.pinned ? shortHost(s.pinned) : 'no (Nord picked at boot)');
    }

    if (s && s.best) {
      const onBest = s.server && s.best.hostname === s.server.hostname;
      bestNote.textContent = onBest
        ? `You're on Nord's top pick (${s.best.load}% load).`
        : `Nord's top pick: ${shortHost(s.best.hostname)} · ${place(s.best)} · ${s.best.load}% load.`;
    } else {
      bestNote.textContent = '';
    }
    bestButton.disabled = !!switching;
    for (const b of serverList.querySelectorAll('button')) b.disabled = !!switching;

    const sw = s && s.switch;
    if (sw && !sw.active && sw.finished && sw.finished !== lastSwitchSeen) {
      lastSwitchSeen = sw.finished;
      if (!sw.ok) showMessage(`Switch failed: ${(sw.log || '').trim().split('\n').pop()}`, true);
      else showMessage(`Switched to ${shortHost(sw.target)}.`);
    }
  }

  function showMessage(text, isError = false) {
    message.textContent = text;
    message.classList.toggle('vpn-error', isError);
  }

  // --- data -----------------------------------------------------------------

  async function refresh() {
    clearTimeout(pollTimer);
    try {
      state = await api('status');
    } catch (err) {
      state = null;
      showMessage(`Couldn't reach the VPN panel: ${err.message}`, true);
    }
    render();
    const fast = state && (state.switch.active || !state.connected);
    pollTimer = setTimeout(refresh, fast ? POLL_FAST_MS : POLL_MS);
  }

  async function loadCountries() {
    try {
      const list = await api('countries');
      countrySelect.append(...list.map((c) => h('option', { value: String(c.id) }, c.name)));
      countriesLoaded = true;
    } catch (err) {
      showMessage(`Couldn't load countries: ${err.message}`, true);
    }
  }

  async function loadServers() {
    serverList.replaceChildren(h('li', { class: 'vpn-empty' }, 'Loading…'));
    try {
      const country = countrySelect.value;
      const list = await api(`servers${country ? `?country=${country}` : ''}`);
      if (!list.length) {
        serverList.replaceChildren(h('li', { class: 'vpn-empty' }, 'No P2P servers there.'));
        return;
      }
      const current = state && state.server && state.server.hostname;
      serverList.replaceChildren(...list.map((s) => h('li', { class: s.hostname === current ? 'vpn-current' : '' },
        h('span', { class: 'vpn-host' }, shortHost(s.hostname)),
        h('span', { class: 'vpn-place' }, place(s)),
        h('span', { class: 'vpn-load' }, `${s.load}%`),
        s.hostname === current
          ? h('span', { class: 'vpn-tag' }, 'current')
          : h('button', {
            type: 'button',
            disabled: !!(state && state.switch.active),
            onclick: () => switchTo({ hostname: s.hostname }),
          }, 'Connect'))));
    } catch (err) {
      serverList.replaceChildren(h('li', { class: 'vpn-empty' }, `Couldn't load servers: ${err.message}`));
    }
  }

  async function switchTo(body) {
    const what = body.best ? "Nord's best P2P server" : shortHost(body.hostname);
    if (!confirm(`Switch the VPN to ${what}? Transmission restarts and torrents resume in about 20 seconds.`)) return;
    try {
      const r = await api('switch', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      showMessage(`Switching to ${shortHost(r.switching_to)}…`);
    } catch (err) {
      showMessage(`Couldn't switch: ${err.message}`, true);
    }
    refresh();
  }

  // --- mount ----------------------------------------------------------------

  function mount() {
    const toolbar = document.getElementById('mainwin-toolbar');
    if (!toolbar) return false;
    const anchor = document.getElementById('toolbar-inspector');
    if (anchor) toolbar.insertBefore(button, anchor);
    else toolbar.append(button);
    document.body.append(popover);
    refresh();
    return true;
  }

  if (!mount()) {
    document.addEventListener('DOMContentLoaded', () => {
      if (!mount()) new MutationObserver((_, obs) => { if (mount()) obs.disconnect(); })
        .observe(document.body, { childList: true, subtree: true });
    });
  }
})();
