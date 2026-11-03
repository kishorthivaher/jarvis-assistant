(() => {
  'use strict';
  const byId = id => document.getElementById(id);
  const list = byId('deviceList'), status = byId('deviceStatus');
  const pairButton = byId('createDevicePairing'), refreshButton = byId('refreshDevices');
  const pairingPanel = byId('devicePairingPanel'), pairingCode = byId('devicePairingCode');
  const pairingExpiry = byId('devicePairingExpiry');
  const targetPlatform = byId('deviceTargetPlatform');
  const sessionType = byId('deviceSessionType');
  const durationHours = byId('deviceDurationHours');
  const durationWrap = byId('deviceDurationWrap');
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
  function requestOwnerPin() {
    return new Promise(resolve => {
      const dialog = document.createElement('dialog');
      const form = document.createElement('form');
      form.method = 'dialog';
      const heading = document.createElement('h3');
      heading.textContent = 'Confirm owner recovery';
      const label = document.createElement('label');
      label.textContent = 'Current 6-digit JARVIS PIN';
      const input = document.createElement('input');
      input.type = 'password';
      input.inputMode = 'numeric';
      input.autocomplete = 'current-password';
      input.maxLength = 6;
      input.pattern = '[0-9]{6}';
      input.required = true;
      input.setAttribute('aria-label', 'Current 6-digit JARVIS PIN');
      const cancel = document.createElement('button');
      cancel.type = 'button';
      cancel.textContent = 'Cancel';
      const submit = document.createElement('button');
      submit.type = 'submit';
      submit.textContent = 'Verify PIN and recover';
      label.appendChild(input);
      form.append(heading, label, cancel, submit);
      dialog.appendChild(form);
      document.body.appendChild(dialog);
      let settled = false;
      const finish = value => {
        if (settled) return;
        settled = true;
        input.value = '';
        dialog.close();
        dialog.remove();
        resolve(value);
      };
      cancel.addEventListener('click', () => finish(''));
      dialog.addEventListener('cancel', event => {
        event.preventDefault();
        finish('');
      });
      form.addEventListener('submit', event => {
        event.preventDefault();
        if (!/^[0-9]{6}$/.test(input.value)) {
          input.setCustomValidity('Enter exactly 6 digits.');
          input.reportValidity();
          return;
        }
        finish(input.value);
      });
      input.addEventListener('input', () => input.setCustomValidity(''));
      dialog.addEventListener('close', () => finish(''));
      dialog.showModal();
      input.focus();
    });
  }
  async function api(url, options = {}) {
    const headers = {'Content-Type': 'application/json', ...(options.headers || {})};
    const csrfToken = document.querySelector('meta[name="jarvis-csrf-token"]')?.content || '';
    if (csrfToken) headers['X-JARVIS-CSRF'] = csrfToken;
    const response = await fetch(url, {
      credentials: 'same-origin', cache: 'no-store', ...options, headers
    });
    if (response.status === 401 || response.redirected) {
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
      revoke.type = 'button';
      revoke.className = 'device-revoke';
      revoke.textContent = device.is_owner_device ? 'Recover owner mobile' : 'Revoke';
      revoke.addEventListener('click', async () => {
        const isOwner = Boolean(device.is_owner_device);
        const promptText = isOwner
          ? 'Owner recovery will disconnect this primary Android phone. Enter your current 6-digit JARVIS PIN to continue.'
          : 'Revoke access for ' + (device.device_name || 'this device') + '?';
        if (!window.confirm(promptText)) return;
        let pin = '';
        if (isOwner) {
          pin = await requestOwnerPin();
          if (!pin) {
            setStatus('Owner recovery cancelled.');
            return;
          }
        }
        revoke.disabled = true;
        try {
          if (isOwner) {
            await api('/api/devices/' + encodeURIComponent(device.device_id) + '/owner-recovery', {
              method: 'POST', body: JSON.stringify({pin})
            });
            setStatus('Owner mobile revoked. Pair your replacement Android phone now.');
          } else {
            await api('/api/devices/' + encodeURIComponent(device.device_id), {method: 'DELETE'});
            setStatus('Device access revoked.');
          }
          await loadDevices();
        } catch (error) {
          setStatus(error.message, true);
          revoke.disabled = false;
        }
      });
      actions.append(state, permissionsButton, operationsButton, revoke);
      card.append(main, actions, permissionPanel, operationsPanel);
      list.appendChild(card);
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
