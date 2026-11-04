(() => {
  'use strict';
  const byId = id => document.getElementById(id);
  const list = byId('deviceList'), status = byId('deviceStatus');
  const sessionList = byId('authenticatedSessionList');
  const pairButton = byId('createDevicePairing'), refreshButton = byId('refreshDevices');
  const pairingPanel = byId('devicePairingPanel'), pairingCode = byId('devicePairingCode');
  const pairingExpiry = byId('devicePairingExpiry');
  const targetPlatform = byId('deviceTargetPlatform');
  const sessionType = byId('deviceSessionType');
  const durationHours = byId('deviceDurationHours');
  const durationWrap = byId('deviceDurationWrap');
  let expiryTimer = null;
  const otpExpiryTimers = new WeakMap();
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
    const parsedSeconds = Number(seconds);
    let remaining = Number.isFinite(parsedSeconds) ? Math.max(0, Math.floor(parsedSeconds)) : 300;
    note.hidden = false;
    const update = () => {
      if (!note.isConnected) {
        stopOtpExpiry(note);
        return;
      }
      const minutes = Math.floor(remaining / 60);
      const secondsLeft = String(remaining % 60).padStart(2, '0');
      if (remaining <= 0) {
        note.textContent = 'Email code expired. Request a new code before verifying.';
        if (verifyButton) verifyButton.disabled = true;
        stopOtpExpiry(note);
        return;
      }
      note.textContent = 'Email code expires in ' + minutes + ':' + secondsLeft + '.';
      remaining -= 1;
    };
    update();
    if (remaining > 0) {
      const timer = window.setInterval(update, 1000);
      otpExpiryTimers.set(note, timer);
    }
  }
  function renderAuthenticatedSessions(sessions) {
    if (!sessionList) return;
    sessionList.replaceChildren();
    if (!Array.isArray(sessions) || !sessions.length) {
      const empty = document.createElement('div');
      empty.className = 'empty-state';
      empty.textContent = 'No active login sessions found.';
      sessionList.appendChild(empty);
      return;
    }
    sessions.forEach(item => {
      const card = document.createElement('article');
      card.className = 'device-item';
      const main = document.createElement('div');
      main.className = 'device-copy';
      const title = document.createElement('strong');
      title.className = 'device-title';
      title.textContent = item.device_name || 'Unknown device';
      const meta = document.createElement('div');
      meta.className = 'device-meta';
      meta.textContent = String(item.platform || 'unknown').toUpperCase() +
        ' · Login ' + formatDate(item.login_at) +
        ' · Last active ' + formatDate(item.last_active_at);
      main.append(title, meta);
      const actions = document.createElement('div');
      actions.className = 'device-actions';
      const role = document.createElement('span');
      role.className = 'device-state ' + (item.is_admin ? 'online' : 'offline');
      role.textContent = item.is_admin ? 'ADMIN DEVICE' : 'NORMAL';
      const sessionState = document.createElement('span');
      sessionState.className = 'device-state ' + (item.is_current ? 'online' : 'offline');
      sessionState.textContent = item.is_current ? 'CURRENT SESSION' : 'ACTIVE SESSION';
      actions.append(role, sessionState);
      if (item.is_current) {
        const current = document.createElement('span');
        current.className = 'device-state online';
        current.textContent = 'THIS DEVICE';
        actions.appendChild(current);
        if (item.is_admin) {
          const transfer = document.createElement('section');
          transfer.className = 'device-permissions';
          const heading = document.createElement('strong');
          heading.textContent = 'Admin transfer';
          const select = document.createElement('select');
          select.setAttribute('aria-label', 'New Admin device');
          const first = document.createElement('option');
          first.value = '';
          first.textContent = 'Select active device';
          select.appendChild(first);
          sessions.filter(candidate => candidate.session_ref !== item.session_ref).forEach(candidate => {
            const option = document.createElement('option');
            option.value = candidate.session_ref;
            option.textContent = (candidate.device_name || 'JARVIS device') + ' · ' + (candidate.platform || 'unknown');
            select.appendChild(option);
          });
          const send = document.createElement('button');
          send.type = 'button';
          send.className = 'device-permissions-toggle';
          send.textContent = 'Send email code';
          const code = document.createElement('input');
          code.type = 'text';
          code.inputMode = 'numeric';
          code.autocomplete = 'one-time-code';
          code.maxLength = 6;
          code.placeholder = '6-digit code';
          code.setAttribute('aria-label', 'Six-digit Admin transfer email code');
          code.setAttribute('pattern', '[0-9]{6}');
          code.hidden = true;
          const codeExpiry = document.createElement('p');
          codeExpiry.className = 'device-permission-note';
          codeExpiry.setAttribute('role', 'status');
          codeExpiry.hidden = true;
          const confirm = document.createElement('button');
          confirm.type = 'button';
          confirm.className = 'device-revoke';
          confirm.textContent = 'Confirm Admin transfer';
          confirm.hidden = true;
          send.addEventListener('click', async () => {
            if (!select.value) {
              setStatus('Select an active device first.', true);
              return;
            }
            send.disabled = true;
            try {
              const otpResult = await api('/api/device-management/admin-transfer/request', {
                method: 'POST',
                body: JSON.stringify({target_session_ref: select.value})
              });
              code.hidden = false;
              confirm.hidden = false;
              code.focus();
              const expiresIn = Number.isFinite(Number(otpResult.expires_in_seconds))
                ? Math.max(0, Number(otpResult.expires_in_seconds))
                : 300;
              startOtpExpiry(codeExpiry, expiresIn, confirm);
              scheduleOtpResend(send, 'Resend email code');
              const expiryMinutes = Math.floor(expiresIn / 60);
              const expirySeconds = String(expiresIn % 60).padStart(2, '0');
              setStatus('Verification code sent to the registered recovery email. It expires in ' +
                expiryMinutes + ':' + expirySeconds + '.');
            } catch (error) {
              setStatus(error.message, true);
              send.disabled = false;
            }
          });
          confirm.addEventListener('click', async () => {
            if (!/^[0-9]{6}$/.test(code.value.trim())) {
              setStatus('Enter the six-digit email code.', true);
              return;
            }
            confirm.disabled = true;
            try {
              await api('/api/device-management/admin-transfer/verify', {
                method: 'POST',
                body: JSON.stringify({otp: code.value.trim()})
              });
              stopOtpExpiry(codeExpiry);
              setStatus('Admin role transferred. Refreshing devices.');
              await loadDevices();
            } catch (error) {
              setStatus(error.message, true);
              if (!codeExpiry.textContent.startsWith('Email code expired.')) {
                confirm.disabled = false;
              }
            }
          });
          const transferNote = document.createElement('p');
          transferNote.className = 'device-permission-note';
          transferNote.textContent = 'Choose a device that is already signed in. Enter the recovery-email code on this current Admin Device; the selected device becomes Admin only after successful verification.';
          transfer.append(heading, transferNote, select, send, code, codeExpiry, confirm);
          card.appendChild(transfer);
        }
      } else {
        const revoke = document.createElement('button');
        revoke.type = 'button';
        revoke.className = 'device-revoke';
        revoke.textContent = item.is_admin ? 'Admin protected' : 'Revoke login';
        revoke.disabled = Boolean(item.is_admin);
        revoke.title = item.is_admin ? 'Transfer Admin before revoking this device.' : 'Invalidate this login session.';
        revoke.addEventListener('click', async () => {
          if (!window.confirm('Sign out ' + (item.device_name || 'this device') + ' from JARVIS?')) return;
          revoke.disabled = true;
          try {
            await api('/api/device-management/sessions/' + encodeURIComponent(item.session_ref), {method: 'DELETE'});
            setStatus('Device session revoked.');
            await loadDevices();
          } catch (error) {
            setStatus(error.message, true);
            revoke.disabled = false;
          }
        });
        actions.appendChild(revoke);
      }
      card.append(main, actions);
      sessionList.appendChild(card);
    });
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
      const sessionLabel = device.is_owner_device ? 'OWNER MOBILE' :
        String(device.session_type || 'permanent').toUpperCase() +
        (device.session_expires_at ? ' · EXPIRES ' + formatDate(device.session_expires_at) : '');
      meta.textContent = String(device.platform || 'unknown').toUpperCase() +
        ' · ' + sessionLabel + ' · Paired ' + formatDate(device.created_at) +
        ' · Last seen ' + formatDate(device.last_seen_at);
      main.append(title, meta);
      const actions = document.createElement('div'); actions.className = 'device-actions';
      const online = Number(device.last_seen_at || 0) > 0 &&
        (Date.now() / 1000 - Number(device.last_seen_at)) <= 120;
      const state = document.createElement('span');
      state.className = 'device-state ' + (online ? 'online' : 'offline');
      state.textContent = online ? 'ONLINE' : 'OFFLINE';
      const permissionsButton = document.createElement('button');
      permissionsButton.type = 'button';
      permissionsButton.className = 'device-permissions-toggle';
      permissionsButton.textContent = 'Permissions';
      const permissionPanel = document.createElement('div');
      permissionPanel.className = 'device-permissions';
      permissionPanel.hidden = true;
      let permissionsLoaded = false;
      permissionsButton.addEventListener('click', async () => {
        permissionPanel.hidden = !permissionPanel.hidden;
        if (permissionPanel.hidden || permissionsLoaded) return;
        permissionsButton.disabled = true;
        permissionPanel.textContent = 'Loading permission settings…';
        try {
          const data = await api('/api/devices/' + encodeURIComponent(device.device_id) + '/permissions');
          permissionPanel.replaceChildren();
          const heading = document.createElement('strong');
          heading.textContent = 'Allowed capabilities — ' + String(data.platform).toUpperCase();
          permissionPanel.appendChild(heading);
          const confirmationActions = new Set(data.confirmation_required || []);
          (data.available_actions || []).forEach(action => {
            const label = document.createElement('label');
            label.className = 'device-permission-row';
            const checkbox = document.createElement('input');
            checkbox.type = 'checkbox';
            checkbox.checked = Boolean(data.permissions && data.permissions[action]);
            checkbox.addEventListener('change', async () => {
              checkbox.disabled = true;
              try {
                await api('/api/devices/' + encodeURIComponent(device.device_id) + '/permissions', {
                  method: 'PUT',
                  body: JSON.stringify({permissions: {[action]: checkbox.checked}})
                });
                setStatus('Saved permission: ' + action);
              } catch (error) {
                checkbox.checked = !checkbox.checked;
                setStatus(error.message, true);
              } finally { checkbox.disabled = false; }
            });
            const name = document.createElement('span');
            name.textContent = action + (confirmationActions.has(action) ? ' · owner confirmation required' : '');
            label.append(checkbox, name);
            permissionPanel.appendChild(label);
          });
          const note = document.createElement('p');
          note.className = 'device-permission-note';
          note.textContent = 'Capability grants are checked again when an operation is approved and claimed. Every operation also needs a separate owner approval.';
          permissionPanel.appendChild(note);
          permissionsLoaded = true;
        } catch (error) {
          permissionPanel.textContent = error.message;
          setStatus(error.message, true);
        } finally { permissionsButton.disabled = false; }
      });

      const operationsButton = document.createElement('button');
      operationsButton.type = 'button';
      operationsButton.className = 'device-permissions-toggle';
      operationsButton.textContent = 'Operations';
      const operationsPanel = document.createElement('div');
      operationsPanel.className = 'device-operations';
      operationsPanel.hidden = true;

      async function loadOperations() {
        operationsPanel.replaceChildren();
        const heading = document.createElement('strong');
        heading.textContent = 'Remote operation requests';
        operationsPanel.appendChild(heading);
        try {
          const [permissionData, commandData] = await Promise.all([
            api('/api/devices/' + encodeURIComponent(device.device_id) + '/permissions'),
            api('/api/devices/' + encodeURIComponent(device.device_id) + '/commands')
          ]);
          const supported = permissionData.platform === 'android'
            ? ['device.status', 'apps.list']
            : ['device.status', 'apps.list', 'apps.launch'];
          const granted = supported.filter(action =>
            (permissionData.available_actions || []).includes(action) &&
            permissionData.permissions && permissionData.permissions[action] === true
          );
          if (!granted.length) {
            const note = document.createElement('p');
            note.className = 'device-permission-note';
            note.textContent = 'Grant at least one supported ' +
              String(permissionData.platform).toUpperCase() +
              ' capability in Permissions before requesting an operation.';
            operationsPanel.appendChild(note);
          } else {
            const form = document.createElement('form');
            form.className = 'device-operation-form';
            const actionSelect = document.createElement('select');
            actionSelect.setAttribute('aria-label', 'Operation');
            granted.forEach(action => {
              const option = document.createElement('option');
              option.value = action;
              option.textContent = action;
              actionSelect.appendChild(option);
            });
            const appSelect = document.createElement('select');
            appSelect.setAttribute('aria-label', 'Allowed app');
            [['notepad', 'Notepad'], ['calculator', 'Calculator'], ['paint', 'Paint']].forEach(([id, label]) => {
              const option = document.createElement('option');
              option.value = id;
              option.textContent = label;
              appSelect.appendChild(option);
            });
            const hasAppLaunch = granted.includes('apps.launch');
            const syncAppVisibility = () => {
              appSelect.hidden = !hasAppLaunch || actionSelect.value !== 'apps.launch';
            };
            actionSelect.addEventListener('change', syncAppVisibility);
            syncAppVisibility();
            const request = document.createElement('button');
            request.type = 'submit';
            request.textContent = 'Request owner approval';
            form.appendChild(actionSelect);
            if (hasAppLaunch) form.appendChild(appSelect);
            form.appendChild(request);
            form.addEventListener('submit', async event => {
              event.preventDefault();
              request.disabled = true;
              const action = actionSelect.value;
              const argumentsValue = action === 'apps.launch' ? {app_id: appSelect.value} : {};
              try {
                await api('/api/devices/' + encodeURIComponent(device.device_id) + '/commands', {
                  method: 'POST',
                  body: JSON.stringify({action, arguments: argumentsValue})
                });
                setStatus('Operation request created. Approve it below within two minutes.');
                await loadOperations();
              } catch (error) {
                setStatus(error.message, true);
                request.disabled = false;
              }
            });
            operationsPanel.appendChild(form);
          }

          const historyHeading = document.createElement('strong');
          historyHeading.textContent = 'Recent requests';
          operationsPanel.appendChild(historyHeading);
          const history = document.createElement('div');
          history.className = 'device-command-history';
          if (!Array.isArray(commandData.commands) || !commandData.commands.length) {
            const empty = document.createElement('p');
            empty.className = 'device-permission-note';
            empty.textContent = 'No operation requests yet.';
            history.appendChild(empty);
          } else {
            commandData.commands.forEach(command => {
              const item = document.createElement('div');
              item.className = 'device-command-item';
              const description = document.createElement('span');
              const argsText = command.arguments && command.arguments.app_id
                ? ' · ' + command.arguments.app_id : '';
              description.textContent = command.action + argsText + ' · ' + command.status.replaceAll('_', ' ');
              item.appendChild(description);
              if (command.status === 'pending_approval' && Number(command.expires_at) > Date.now() / 1000) {
                const approve = document.createElement('button');
                approve.type = 'button';
                approve.textContent = 'Approve';
                approve.addEventListener('click', async () => {
                  approve.disabled = true;
                  try {
                    await api('/api/devices/' + encodeURIComponent(device.device_id) +
                      '/commands/' + encodeURIComponent(command.command_id) + '/approve', {
                      method: 'POST', body: '{}'
                    });
                    setStatus('Operation approved. It is now queued for the paired device.');
                    await loadOperations();
                  } catch (error) {
                    setStatus(error.message, true);
                    approve.disabled = false;
                  }
                });
                item.appendChild(approve);
              }
              if (['pending_approval', 'queued'].includes(command.status) &&
                  Number(command.expires_at) > Date.now() / 1000) {
                const cancel = document.createElement('button');
                cancel.type = 'button';
                cancel.textContent = 'Cancel';
                cancel.addEventListener('click', async () => {
                  cancel.disabled = true;
                  try {
                    await api('/api/devices/' + encodeURIComponent(device.device_id) +
                      '/commands/' + encodeURIComponent(command.command_id) + '/cancel', {
                      method: 'POST', body: '{}'
                    });
                    setStatus('Operation request cancelled before device claim.');
                    await loadOperations();
                  } catch (error) {
                    setStatus(error.message, true);
                    cancel.disabled = false;
                  }
                });
                item.appendChild(cancel);
              }
              if (command.status === 'claimed') {
                const note = document.createElement('small');
                note.textContent = 'Already claimed — cancellation cannot guarantee stopping an operation in progress.';
                item.appendChild(note);
              }
              history.appendChild(item);
            });
          }
          operationsPanel.appendChild(history);
          const note = document.createElement('p');
          note.className = 'device-permission-note';
          note.textContent = 'Every request needs a separate approval and expires after two minutes. Actual execution remains disabled unless the local Windows agent and both server safety switches are explicitly enabled.';
          operationsPanel.appendChild(note);
        } catch (error) {
          const message = document.createElement('p');
          message.className = 'device-permission-note';
          message.textContent = error.message;
          operationsPanel.appendChild(message);
          setStatus(error.message, true);
        }
      }

      operationsButton.addEventListener('click', async () => {
        operationsPanel.hidden = !operationsPanel.hidden;
        if (!operationsPanel.hidden) {
          operationsButton.disabled = true;
          await loadOperations();
          operationsButton.disabled = false;
        }
      });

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
      actions.append(state, permissionsButton, operationsButton, revoke);
      card.append(main, actions, permissionPanel, operationsPanel);
      list.appendChild(card);
    });
  }
  function renderInitialAdminClaim() {
    if (!sessionList) return;
    sessionList.replaceChildren();
    const panel = document.createElement('section');
    panel.className = 'device-item';
    const title = document.createElement('strong');
    title.className = 'device-title';
    title.textContent = 'Set up the first Admin Device';
    const note = document.createElement('p');
    note.className = 'device-meta';
    note.textContent = 'Verify access through the registered recovery email. Only one device can claim Admin.';
    const send = document.createElement('button');
    send.type = 'button';
    send.className = 'device-permissions-toggle';
    send.textContent = 'Send verification code';
    const code = document.createElement('input');
    code.type = 'text';
    code.inputMode = 'numeric';
    code.autocomplete = 'one-time-code';
    code.maxLength = 6;
    code.placeholder = '6-digit email code';
    code.setAttribute('aria-label', 'Six-digit initial Admin email code');
    code.setAttribute('pattern', '[0-9]{6}');
    code.hidden = true;
    const codeExpiry = document.createElement('p');
    codeExpiry.className = 'device-permission-note';
    codeExpiry.setAttribute('role', 'status');
    codeExpiry.hidden = true;
    const verify = document.createElement('button');
    verify.type = 'button';
    verify.className = 'device-revoke';
    verify.textContent = 'Verify and claim Admin';
    verify.hidden = true;
    send.addEventListener('click', async () => {
      send.disabled = true;
      try {
        const otpResult = await api('/api/device-management/admin-bootstrap/request', {
          method: 'POST',
          body: JSON.stringify({})
        });
        code.hidden = false;
        verify.hidden = false;
        code.focus();
        const expiresIn = Number.isFinite(Number(otpResult.expires_in_seconds))
          ? Math.max(0, Number(otpResult.expires_in_seconds))
          : 300;
        startOtpExpiry(codeExpiry, expiresIn, verify);
        scheduleOtpResend(send, 'Resend verification code');
        const expiryMinutes = Math.floor(expiresIn / 60);
        const expirySeconds = String(expiresIn % 60).padStart(2, '0');
        setStatus('Verification code sent to the registered recovery email. It expires in ' +
          expiryMinutes + ':' + expirySeconds + '.');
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
        await api('/api/device-management/admin-bootstrap/verify', {
          method: 'POST',
          body: JSON.stringify({otp: code.value.trim()})
        });
        stopOtpExpiry(codeExpiry);
        setStatus('This device is now the initial Admin. Refreshing sessions.');
        await loadDevices();
      } catch (error) {
        setStatus(error.message, true);
        if (!codeExpiry.textContent.startsWith('Email code expired.')) {
          verify.disabled = false;
        }
      }
    });
    panel.append(title, note, send, code, codeExpiry, verify);
    sessionList.appendChild(panel);
  }

  async function loadDevices() {
    refreshButton.disabled = true;
    try {
      const result = await api('/api/devices');
      renderDevices(result.devices);
      try {
        const sessionResult = await api('/api/device-management/sessions');
        renderAuthenticatedSessions(sessionResult.sessions);
        setStatus((sessionResult.sessions || []).length + ' active login session(s) · ' + (result.devices || []).length + ' paired agent(s).');
      } catch (_sessionError) {
        try {
          const adminState = await api('/api/device-management/admin-status');
          if (!adminState.admin_configured) {
            renderInitialAdminClaim();
            setStatus('Initial Admin setup required · verify the registered recovery email.');
          } else if (sessionList) {
            sessionList.replaceChildren();
            const notice = document.createElement('div');
            notice.className = 'empty-state';
            notice.textContent = 'Login session management is available only to the Admin Device.';
            sessionList.appendChild(notice);
            setStatus((result.devices || []).length + ' paired agent(s).');
          }
        } catch (_statusError) {
          if (sessionList) {
            sessionList.replaceChildren();
            const notice = document.createElement('div');
            notice.className = 'empty-state';
            notice.textContent = 'Login session management is available only to the Admin Device.';
            sessionList.appendChild(notice);
          }
          setStatus((result.devices || []).length + ' paired agent(s).');
        }
      }
    } catch (error) {
      setStatus(error.message, true); list.replaceChildren();
      const empty = document.createElement('div'); empty.className = 'empty-state';
      empty.textContent = 'Could not load paired devices.'; list.appendChild(empty);
    } finally { refreshButton.disabled = false; }
  }
  function showPairingCode(code, seconds) {
    pairingPanel.hidden = false; pairingCode.textContent = code;
    if (expiryTimer) window.clearInterval(expiryTimer);
    expiryTimer = null;
    const parsedSeconds = seconds == null ? 300 : Number(seconds);
    let remaining = Number.isFinite(parsedSeconds)
      ? Math.max(0, Math.floor(parsedSeconds))
      : 300;
    const update = () => {
      pairingExpiry.textContent = remaining > 0
        ? 'Expires in ' + Math.floor(remaining / 60) + ':' + String(remaining % 60).padStart(2, '0')
        : 'Pairing code expired. Generate a new code.';
      if (remaining <= 0) {
        if (expiryTimer) window.clearInterval(expiryTimer);
        expiryTimer = null;
        return;
      }
      remaining -= 1;
    };
    update();
    if (remaining > 0) expiryTimer = window.setInterval(update, 1000);
  }
  function syncSessionControls() {
    const owner = sessionType.value === 'owner';
    durationWrap.hidden = sessionType.value !== 'temporary';
    if (owner) targetPlatform.value = 'android';
    Array.from(targetPlatform.options).forEach(option => { option.disabled = owner && option.value !== 'android'; });
  }
  sessionType.addEventListener('change', syncSessionControls);
  syncSessionControls();

  pairButton.addEventListener('click', async () => {
    const selectedType = sessionType.value;
    const selectedPlatform = targetPlatform.value;
    const hours = Number(durationHours.value);
    if (selectedType === 'temporary' &&
        (!Number.isInteger(hours) || hours < 1 || hours > 720)) {
      setStatus('Temporary access must be between 1 and 720 hours.', true);
      return;
    }
    const sessionDescription = selectedType === 'owner' ? 'your primary owner mobile' :
      selectedType === 'permanent' ? 'your one permanent device session' :
      'one temporary device session for ' + hours + ' hour(s)';
    const approved = window.confirm(
      'Approve pairing ' + selectedPlatform.toUpperCase() + ' as ' + sessionDescription + '?\n\n' +
      'Only proceed if this is your own device. The pairing code expires in 5 minutes and works once.'
    );
    if (!approved) {
      setStatus('New-device pairing cancelled. No code was created.');
      return;
    }
    pairButton.disabled = true; setStatus('Creating owner-approved pairing code…');
    try {
      const payload = {
        target_platform: selectedPlatform,
        session_type: selectedType
      };
      if (selectedType === 'temporary') payload.duration_hours = hours;
      const result = await api('/api/devices/pairing', {
        method: 'POST', body: JSON.stringify(payload)
      });
      showPairingCode(result.pairing_code, result.expires_in_seconds);
      setStatus('Owner-approved code created for ' + sessionDescription + '.');
    } catch (error) { setStatus(error.message, true); }
    finally { pairButton.disabled = false; }
  });
  refreshButton.addEventListener('click', loadDevices);
  window.jarvisLoadDevices = loadDevices;
  loadDevices();
})();
