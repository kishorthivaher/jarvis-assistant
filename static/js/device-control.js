(() => {
  'use strict';
  const byId = id => document.getElementById(id);
  const list = byId('deviceList'), status = byId('deviceStatus');
  const pairButton = byId('createDevicePairing'), refreshButton = byId('refreshDevices');
  const pairingPanel = byId('devicePairingPanel'), pairingCode = byId('devicePairingCode');
  const pairingExpiry = byId('devicePairingExpiry');
  let expiryTimer = null;
  if (!list || !pairButton || !refreshButton) return;

  function setStatus(message, error = false) {
    status.textContent = message;
    status.classList.toggle('error-text', error);
  }
  function formatDate(value) {
    if (!value) return 'Never connected';
    const date = new Date(Number(value) * 1000);
    return Number.isNaN(date.getTime()) ? 'Last seen unavailable' : date.toLocaleString();
  }
  async function api(url, options = {}) {
    const response = await fetch(url, {
      credentials: 'same-origin', cache: 'no-store', ...options,
      headers: {'Content-Type': 'application/json', ...(options.headers || {})}
    });
    if (response.status === 401) {
      window.location.assign('/login');
      throw new Error('Your JARVIS session has expired. Please sign in again.');
    }
    const body = await response.json().catch(() => ({}));
    if (!response.ok || body.success === false) throw new Error(body.error || 'Device request failed.');
    return body;
  }
  function renderDevices(devices) {
    list.replaceChildren();
    if (!Array.isArray(devices) || devices.length === 0) {
      const empty = document.createElement('div');
      empty.className = 'empty-state';
      empty.textContent = 'No devices paired yet. Create a one-time pairing code to connect your Windows PC or Android phone.';
      list.appendChild(empty);
      return;
    }
    devices.forEach(device => {
      const card = document.createElement('article'); card.className = 'device-item';
      const main = document.createElement('div'); main.className = 'device-copy';
      const title = document.createElement('strong'); title.className = 'device-title';
      title.textContent = device.device_name || 'Unnamed device';
      const meta = document.createElement('div'); meta.className = 'device-meta';
      meta.textContent = String(device.platform || 'unknown').toUpperCase() +
        ' · Paired ' + formatDate(device.created_at) + ' · ' + formatDate(device.last_seen_at);
      main.append(title, meta);
      const actions = document.createElement('div'); actions.className = 'device-actions';
      const online = Number(device.last_seen_at || 0) > 0 &&
        (Date.now() / 1000 - Number(device.last_seen_at)) <= 120;
      const state = document.createElement('span');
      state.className = 'device-state ' + (online ? 'online' : 'offline');
      state.textContent = online ? 'ONLINE' : 'OFFLINE';
      const revoke = document.createElement('button');
      revoke.type = 'button'; revoke.className = 'device-revoke'; revoke.textContent = 'Revoke';
      revoke.addEventListener('click', async () => {
        if (!window.confirm('Revoke access for ' + (device.device_name || 'this device') + '?')) return;
        revoke.disabled = true;
        try {
          await api('/api/devices/' + encodeURIComponent(device.device_id), {method: 'DELETE'});
          setStatus('Device access revoked.'); await loadDevices();
        } catch (error) { setStatus(error.message, true); revoke.disabled = false; }
      });
      actions.append(state, revoke); card.append(main, actions); list.appendChild(card);
    });
  }
  async function loadDevices() {
    refreshButton.disabled = true;
    try {
      const result = await api('/api/devices');
      renderDevices(result.devices);
      setStatus((result.devices || []).length + ' paired device(s).');
    } catch (error) {
      setStatus(error.message, true); list.replaceChildren();
      const empty = document.createElement('div'); empty.className = 'empty-state';
      empty.textContent = 'Could not load paired devices.'; list.appendChild(empty);
    } finally { refreshButton.disabled = false; }
  }
  function showPairingCode(code, seconds) {
    pairingPanel.hidden = false; pairingCode.textContent = code;
    let remaining = Math.max(0, Number(seconds) || 300);
    if (expiryTimer) window.clearInterval(expiryTimer);
    const update = () => {
      pairingExpiry.textContent = remaining > 0
        ? 'Expires in ' + Math.floor(remaining / 60) + ':' + String(remaining % 60).padStart(2, '0')
        : 'Pairing code expired. Generate a new code.';
      if (remaining <= 0) { window.clearInterval(expiryTimer); expiryTimer = null; }
      remaining -= 1;
    };
    update(); expiryTimer = window.setInterval(update, 1000);
  }
  pairButton.addEventListener('click', async () => {
    pairButton.disabled = true; setStatus('Creating secure one-time pairing code…');
    try {
      const result = await api('/api/devices/pairing', {method: 'POST', body: '{}'});
      showPairingCode(result.pairing_code, result.expires_in_seconds);
      setStatus('Pairing code created. It works once and expires after five minutes.');
    } catch (error) { setStatus(error.message, true); }
    finally { pairButton.disabled = false; }
  });
  refreshButton.addEventListener('click', loadDevices);
  window.jarvisLoadDevices = loadDevices;
  loadDevices();
})();
