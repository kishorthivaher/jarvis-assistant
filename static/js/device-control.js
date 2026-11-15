(() => {
  'use strict';

  const byId = id => document.getElementById(id);
  const sessionList = byId('authenticatedSessionList');
  const status = byId('deviceStatus');
  const refreshButton = byId('refreshDevices');
  const otpExpiryTimers = new WeakMap();

  if (!sessionList || !status || !refreshButton) return;

  function setStatus(message, error = false) {
    status.textContent = message;
    status.classList.toggle('error-text', error);
  }

  function formatDate(value) {
    if (!value) return 'Unavailable';
    const date = new Date(Number(value) * 1000);
    return Number.isNaN(date.getTime()) ? 'Unavailable' : date.toLocaleString();
  }

  async function api(url, options = {}) {
    const response = await fetch(url, {
      credentials: 'same-origin',
      cache: 'no-store',
      ...options,
      headers: { 'Content-Type': 'application/json', ...(options.headers || {}) }
    });
    if (response.status === 401) {
      window.location.assign('/login');
      throw new Error('Your JARVIS session has expired. Please sign in again.');
    }
    const body = await response.json().catch(() => ({}));
    if (!response.ok || body.success === false) {
      throw new Error(body.error || 'Device request failed.');
    }
    return body;
  }

  function scheduleOtpResend(button, label, seconds = 60) {
    let remaining = Math.max(1, Number(seconds) || 60);
    button.disabled = true;
    button.textContent = label + ' (' + remaining + 's)';
    const timer = window.setInterval(() => {
      if (!button.isConnected) {
        window.clearInterval(timer);
        return;
      }
      remaining -= 1;
      if (remaining <= 0) {
        window.clearInterval(timer);
        button.disabled = false;
        button.textContent = label;
        return;
      }
      button.textContent = label + ' (' + remaining + 's)';
    }, 1000);
  }

  function stopOtpExpiry(note) {
    const timer = otpExpiryTimers.get(note);
    if (timer) window.clearInterval(timer);
    otpExpiryTimers.delete(note);
  }

  function startOtpExpiry(note, seconds = 300, verifyButton = null) {
    stopOtpExpiry(note);
    if (verifyButton) verifyButton.disabled = false;
    const parsed = Number(seconds);
    let remaining = Number.isFinite(parsed) ? Math.max(0, Math.floor(parsed)) : 300;
    note.hidden = false;
    const update = () => {
      if (!note.isConnected) {
        stopOtpExpiry(note);
        return;
      }
      if (remaining <= 0) {
        note.textContent = 'Email code expired. Request a new code before verifying.';
        if (verifyButton) verifyButton.disabled = true;
        stopOtpExpiry(note);
        return;
      }
      note.textContent = 'Email code expires in ' + Math.floor(remaining / 60) +
        ':' + String(remaining % 60).padStart(2, '0') + '.';
      remaining -= 1;
    };
    update();
    if (remaining > 0) {
      otpExpiryTimers.set(note, window.setInterval(update, 1000));
    }
  }

  function createOtpControls(options) {
    const { requestUrl, verifyUrl, requestBody, getRequestBody, requestLabel, verifyLabel, onVerified, onRequested } = options;
    const panel = document.createElement('section');
    panel.className = 'device-permissions';
    const send = document.createElement('button');
    send.type = 'button';
    send.className = 'device-permissions-toggle';
    send.textContent = requestLabel;

    const code = document.createElement('input');
    code.type = 'text';
    code.inputMode = 'numeric';
    code.autocomplete = 'one-time-code';
    code.maxLength = 6;
    code.pattern = '[0-9]{6}';
    code.placeholder = '6-digit email code';
    code.setAttribute('aria-label', 'Six-digit email verification code');
    code.hidden = true;

    const expiry = document.createElement('p');
    expiry.className = 'device-permission-note';
    expiry.setAttribute('role', 'status');
    expiry.hidden = true;

    const verify = document.createElement('button');
    verify.type = 'button';
    verify.className = 'device-revoke';
    verify.textContent = verifyLabel;
    verify.hidden = true;

    send.addEventListener('click', async () => {
      send.disabled = true;
      try {
        const result = await api(requestUrl, {
          method: 'POST',
          body: JSON.stringify(typeof getRequestBody === 'function' ? getRequestBody() : (requestBody || {}))
        });
        if (!options.verifyOnTarget) {
          code.hidden = false;
          verify.hidden = false;
          code.focus();
        }
        code.value = '';
        if (typeof onRequested === 'function') onRequested(result);
        const seconds = Number.isFinite(Number(result.expires_in_seconds))
          ? Math.max(0, Number(result.expires_in_seconds))
          : 300;
        startOtpExpiry(expiry, seconds, verify);
        scheduleOtpResend(send, 'Resend email code');
        setStatus('Verification code sent to the registered recovery email. It expires in ' +
          Math.floor(seconds / 60) + ':' + String(seconds % 60).padStart(2, '0') + '.');
      } catch (error) {
        setStatus(error.message, true);
        send.disabled = false;
      }
    });

    verify.addEventListener('click', async () => {
      if (!/^[0-9]{6}$/.test(code.value.trim())) {
        setStatus('Enter the six-digit email code.', true);
        return;
      }
      verify.disabled = true;
      try {
        await api(verifyUrl, {
          method: 'POST',
          body: JSON.stringify({ otp: code.value.trim() })
        });
        stopOtpExpiry(expiry);
        setStatus('Email verified successfully. Refreshing device security.');
        await onVerified();
      } catch (error) {
        setStatus(error.message, true);
        if (!expiry.textContent.startsWith('Email code expired.')) {
          verify.disabled = false;
        }
      }
    });

    if (options.verifyOnTarget) {
      code.hidden = true;
      verify.hidden = true;
    }
    panel.append(send, code, expiry, verify);
    return panel;
  }

  function renderInitialAdminClaim() {
    sessionList.replaceChildren();
    const panel = document.createElement('section');
    panel.className = 'device-item';
    const copy = document.createElement('div');
    copy.className = 'device-copy';
    const title = document.createElement('strong');
    title.className = 'device-title';
    title.textContent = 'Set up your Admin Device';
    const note = document.createElement('p');
    note.className = 'device-meta';
    note.textContent = 'No Admin Device is registered yet. Verify the registered recovery email to make this signed-in device the first Admin Device.';
    copy.append(title, note);
    const otp = createOtpControls({
      requestUrl: '/api/device-management/admin-bootstrap/request',
      verifyUrl: '/api/device-management/admin-bootstrap/verify',
      requestLabel: 'Send verification code',
      verifyLabel: 'Verify and protect this device',
      onVerified: loadDevices
    });
    panel.append(copy, otp);
    sessionList.appendChild(panel);
  }

  function renderAuthenticatedSessions(sessions) {
    sessionList.replaceChildren();
    if (!Array.isArray(sessions) || sessions.length === 0) {
      const empty = document.createElement('div');
      empty.className = 'empty-state';
      empty.textContent = 'No active login devices found.';
      sessionList.appendChild(empty);
      return;
    }

    sessions.forEach(item => {
      const card = document.createElement('article');
      card.className = 'device-item device-card';
      const identity = document.createElement('div');
      identity.className = 'device-identity';
      const tile = document.createElement('span');
      tile.className = 'device-icon-tile';
      const platform = String(item.platform || '').toLowerCase();
      tile.textContent = platform.includes('android') ? 'A' :
        (platform.includes('windows') ? 'W' : 'D');

      const main = document.createElement('div');
      main.className = 'device-copy';
      const title = document.createElement('strong');
      title.className = 'device-title';
      title.textContent = item.device_name || 'Unknown device';
      const meta = document.createElement('div');
      meta.className = 'device-meta';
      meta.textContent = String(item.platform || 'unknown').toUpperCase() +
        ' · Signed in ' + formatDate(item.login_at);
      const lastActive = document.createElement('div');
      lastActive.className = 'device-last-active';
      lastActive.textContent = item.is_current ? 'Active now' :
        'Last active ' + formatDate(item.last_active_at);
      main.append(title, meta, lastActive);
      identity.append(tile, main);

      const actions = document.createElement('div');
      actions.className = 'device-actions device-card-actions';
      if (item.is_current) {
        if (item.is_admin) {
          const protectedBadge = document.createElement('span');
          protectedBadge.className = 'device-current-badge';
          protectedBadge.textContent = 'Admin protected';
          actions.appendChild(protectedBadge);
        }
        const current = document.createElement('span');
        current.className = 'device-current-badge';
        current.textContent = 'This device';
        actions.appendChild(current);
      } else if (item.is_admin) {
        const protectedBadge = document.createElement('span');
        protectedBadge.className = 'device-current-badge';
        protectedBadge.textContent = 'Admin protected';
        actions.appendChild(protectedBadge);
      } else {
        const makeAdmin = document.createElement('button');
        makeAdmin.type = 'button';
        makeAdmin.className = 'device-make-admin';
        makeAdmin.textContent = 'Make admin';
        makeAdmin.addEventListener('click', async () => {
          if (!window.confirm('Send an Admin transfer code to the registered recovery email for ' +
              (item.device_name || 'this device') + '? The new device must enter the code before Admin access changes.')) return;
          makeAdmin.disabled = true;
          try {
            const result = await api('/api/device-management/admin-transfer/request', {
              method: 'POST',
              body: JSON.stringify({ target_session_ref: item.session_ref })
            });
            setStatus('Email code sent. On the selected device, open Devices and tap Refresh login devices to verify the code.');
            makeAdmin.textContent = 'Code sent';
            scheduleOtpResend(makeAdmin, 'Resend code', 60);
          } catch (error) {
            setStatus(error.message, true);
            makeAdmin.disabled = false;
          }
        });

        const revoke = document.createElement('button');
        revoke.type = 'button';
        revoke.className = 'device-revoke';
        revoke.textContent = 'Revoke';
        revoke.title = 'Sign out this device';
        revoke.addEventListener('click', async () => {
          if (!window.confirm('Sign out ' + (item.device_name || 'this device') + ' from JARVIS?')) return;
          revoke.disabled = true;
          try {
            await api('/api/device-management/sessions/' + encodeURIComponent(item.session_ref), {
              method: 'DELETE'
            });
            setStatus('Device signed out successfully.');
            await loadDevices();
          } catch (error) {
            setStatus(error.message, true);
            revoke.disabled = false;
          }
        });
        actions.append(makeAdmin, revoke);
      }
      card.append(identity, actions);
      sessionList.appendChild(card);
    });
  }

  async function renderPendingAdminTransfer(pending) {
    sessionList.replaceChildren();
    const card = document.createElement('section');
    card.className = 'device-item';
    const copy = document.createElement('div');
    copy.className = 'device-copy';
    const title = document.createElement('strong');
    title.className = 'device-title';
    title.textContent = 'Accept Admin access on this device';
    const note = document.createElement('p');
    note.className = 'device-meta';
    note.textContent = 'The current Admin Device selected this signed-in device. Enter the 6-digit code sent to the registered recovery email. Admin access changes only after this device verifies it.';
    const code = document.createElement('input');
    code.type = 'text';
    code.inputMode = 'numeric';
    code.autocomplete = 'one-time-code';
    code.maxLength = 6;
    code.pattern = '[0-9]{6}';
    code.placeholder = '6-digit email code';
    code.setAttribute('aria-label','Six-digit email verification code');
    const verify = document.createElement('button');
    verify.type = 'button';
    verify.className = 'device-revoke';
    verify.textContent = 'Verify and accept Admin access';
    const expiry = document.createElement('p');
    expiry.className = 'device-permission-note';
    expiry.setAttribute('role','status');
    copy.append(title,note,code,verify,expiry);
    card.appendChild(copy);
    sessionList.appendChild(card);
    startOtpExpiry(expiry,pending.expires_in_seconds,verify);
    verify.addEventListener('click',async()=>{
      if(!/^[0-9]{6}$/.test(code.value.trim())){
        setStatus('Enter the six-digit email code.',true);
        return;
      }
      verify.disabled=true;
      try{
        await api('/api/device-management/admin-transfer/verify',{
          method:'POST',body:JSON.stringify({otp:code.value.trim()})
        });
        stopOtpExpiry(expiry);
        setStatus('This device is now the verified Admin Device.');
        await loadDevices();
      }catch(error){
        setStatus(error.message,true);
        if(!expiry.textContent.startsWith('Email code expired.')) verify.disabled=false;
      }
    });
    setStatus('Admin transfer is waiting for verification on this device.');
  }

  function renderEmergencyAdminRecovery() {
    sessionList.replaceChildren();
    const panel = document.createElement('section');
    panel.className = 'device-item';
    const copy = document.createElement('div');
    copy.className = 'device-copy';
    const title = document.createElement('strong');
    title.className = 'device-title';
    title.textContent = 'Recover Admin access';
    const note = document.createElement('p');
    note.className = 'device-meta';
    note.textContent = 'If your previous Admin device is lost, stolen, or unavailable, verify the registered recovery email to make this signed-in device the new Admin Device. The former Admin session will be signed out.';
    copy.append(title, note);
    const controls = createOtpControls({
      requestUrl: '/api/device-management/admin-recovery/request',
      verifyUrl: '/api/device-management/admin-recovery/verify',
      requestLabel: 'Send recovery code',
      verifyLabel: 'Verify and recover Admin',
      onVerified: loadDevices
    });
    panel.append(copy, controls);
    sessionList.appendChild(panel);
  }

  async function loadDevices() {
    refreshButton.disabled = true;
    try {
      const pending = await api('/api/device-management/admin-transfer/pending');
      if (pending.pending) {
        await renderPendingAdminTransfer(pending);
        return;
      }
      const result = await api('/api/device-management/sessions');
      renderAuthenticatedSessions(result.sessions);
      setStatus((result.sessions || []).length + ' active login device(s).');
    } catch (error) {
      try {
        const adminState = await api('/api/device-management/admin-status');
        if (!adminState.admin_configured) {
          renderInitialAdminClaim();
          setStatus('Initial Admin setup required · verify the registered recovery email.');
        } else {
          renderEmergencyAdminRecovery();
          setStatus('Admin Device unavailable? Verify the registered recovery email to recover Admin access.', true);
        }
      } catch (_statusError) {
        sessionList.replaceChildren();
        const notice = document.createElement('div');
        notice.className = 'empty-state';
        notice.textContent = error.message || 'Could not load signed-in devices.';
        sessionList.appendChild(notice);
        setStatus(error.message || 'Could not load signed-in devices.', true);
      }
    } finally {
      refreshButton.disabled = false;
    }
  }

  window.jarvisLoadDevices = loadDevices;
  refreshButton.addEventListener('click', loadDevices);
  loadDevices();
})();
