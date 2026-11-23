const assert = require('node:assert/strict');
const fs = require('node:fs');
const http = require('node:http');
const net = require('node:net');
const path = require('node:path');
const { spawn } = require('node:child_process');
const { chromium } = require('playwright');
const test = require('node:test');

const root = path.join(__dirname, '..');
const templatePath = path.join(root, 'templates/index.html');
const html = fs.readFileSync(templatePath, 'utf8')
  .replace(
    "{{ url_for('static', filename='css/jarvis.css') }}",
    '/static/css/jarvis.css'
  )
  .replace(
    "{{ url_for('static', filename='js/jarvis.js') }}",
    '/static/js/jarvis.js'
  )
  .replace(
    "{{ url_for('static', filename='js/device-control.js') }}",
    '/static/js/device-control.js'
  );

let server;
let browser;
let baseUrl;
let backendProcess;
let backendUrl;
let backendOutput = '';

async function findFreePort() {
  const probe = net.createServer();
  await new Promise((resolve, reject) => {
    probe.once('error', reject);
    probe.listen(0, '127.0.0.1', resolve);
  });
  const port = probe.address().port;
  await new Promise(resolve => probe.close(resolve));
  return port;
}

async function startFlaskBackend() {
  const port = await findFreePort();
  backendUrl = `http://127.0.0.1:${port}`;
  backendProcess = spawn('python', [
    path.join(__dirname, 'browser_e2e_server.py')
  ], {
    env: { ...process.env, PORT: String(port) },
    stdio: ['ignore', 'pipe', 'pipe']
  });
  backendProcess.stdout.on('data', chunk => { backendOutput += chunk.toString(); });
  backendProcess.stderr.on('data', chunk => { backendOutput += chunk.toString(); });

  for (let attempt = 0; attempt < 60; attempt += 1) {
    if (backendProcess.exitCode !== null) {
      throw new Error(`Flask E2E server exited early:\\n${backendOutput}`);
    }
    try {
      const response = await fetch(`${backendUrl}/login`);
      if (response.ok) return;
    } catch (_error) {
      // The Python process may still be importing the Flask application.
    }
    await new Promise(resolve => setTimeout(resolve, 250));
  }
  throw new Error(`Flask E2E server did not become ready:\\n${backendOutput}`);
}

test.before(async () => {
  server = http.createServer((request, response) => {
    const pathname = new URL(request.url, 'http://localhost').pathname;
    if (pathname === '/') {
      response.writeHead(200, { 'content-type': 'text/html; charset=utf-8' });
      response.end(html);
      return;
    }
    const assets = {
      '/static/js/jarvis.js': ['static/js/jarvis.js', 'text/javascript'],
      '/static/js/device-control.js': ['static/js/device-control.js', 'text/javascript'],
      '/static/css/jarvis.css': ['static/css/jarvis.css', 'text/css']
    };
    if (assets[pathname]) {
      const [relativePath, type] = assets[pathname];
      response.writeHead(200, { 'content-type': type });
      response.end(fs.readFileSync(path.join(root, relativePath)));
      return;
    }
    response.writeHead(404);
    response.end('Not found');
  });

  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  baseUrl = `http://127.0.0.1:${server.address().port}`;
  browser = await chromium.launch({ headless: true });
  await startFlaskBackend();
});

test.after(async () => {
  if (browser) await browser.close();
  if (server) await new Promise(resolve => server.close(resolve));
  if (backendProcess && backendProcess.exitCode === null) {
    backendProcess.kill('SIGTERM');
    await new Promise(resolve => backendProcess.once('exit', resolve));
  }
});

async function openDashboard(
  page,
  chatHandler,
  historyMessages = [],
  simulateVoiceRecognition = false,
  deviceSessions = [],
  pendingAdminTransfer = { pending: false }
) {
  await page.route('**/usage', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({
      requests: 1, request_limit: 100, total_tokens: 20, token_limit: 1000,
      remaining_requests: 99, remaining_tokens: 980, prompt_tokens: 10,
      completion_tokens: 10, token_percentage: 2, date: '2026-11-01'
    })
  }));
  await page.route('**/history', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ messages: historyMessages })
  }));
  await page.route('**/api/devices', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ success: true, devices: [] })
  }));
  await page.route('**/api/device-management/admin-transfer/pending', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ success: true, ...pendingAdminTransfer })
  }));
  await page.route('**/api/device-management/sessions', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ success: true, sessions: deviceSessions })
  }));
  await page.route('**/chat', chatHandler);
  // Install a deterministic speech stub before the real deferred frontend script loads.
  await page.addInitScript((enableVoiceRecognition) => {
    Object.defineProperty(window, 'speechSynthesis', {
      configurable: true,
      value: {
        cancel() {},
        getVoices() { return []; },
        speak() {}
      }
    });

    if (enableVoiceRecognition) {
      window.SpeechRecognition = class FakeSpeechRecognition {
        start() {
          if (this.onerror) this.onerror({ error: 'not-allowed' });
          if (this.onend) this.onend();
        }
        stop() {}
      };
    }
  }, simulateVoiceRecognition);
  await page.goto(baseUrl);
  await page.locator('#send').waitFor({ state: 'visible' });
  await page.waitForFunction(() => !document.querySelector('#send').disabled);
}

test('Chromium loads dashboard and sends a chat message', async () => {
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  await openDashboard(page, async route => {
    const request = route.request();
    assert.equal(request.method(), 'POST');
    assert.equal(request.postDataJSON().message, 'Hello JARVIS');
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        reply: 'Vanakkam Boss!',
        usage: { requests: 2, request_limit: 100, total_tokens: 30,
          token_limit: 1000, remaining_requests: 98, remaining_tokens: 970,
          prompt_tokens: 15, completion_tokens: 15, token_percentage: 3 }
      })
    });
  });

  await page.locator('#message').fill('Hello JARVIS');
  await page.locator('#form').evaluate(form => form.requestSubmit());
  await page.getByText('Vanakkam Boss!', { exact: true }).waitFor();
  assert.equal(await page.locator('#requests').textContent(), '2 / 100');
  assert.equal(await page.locator('#percentage').textContent(), '3.00%');
  assert.equal(await page.locator('#send').isDisabled(), false);
  await page.close();
});

test('Chromium loads Device Management, protects Admin UI, and requests email transfer OTP', async () => {
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  const sessions = [
    {
      session_ref: 'a'.repeat(64),
      device_name: 'Admin laptop',
      platform: 'windows',
      login_at: 1793779200,
      last_active_at: 1793782800,
      is_admin: true,
      is_current: true
    },
    {
      session_ref: 'b'.repeat(64),
      device_name: 'Android phone',
      platform: 'android',
      login_at: 1793775600,
      last_active_at: 1793781000,
      is_admin: false,
      is_current: false
    }
  ];
  let transferRequest = null;
  let transferVerify = null;
  await page.route('**/api/device-management/admin-transfer/request', async route => {
    transferRequest = route.request().postDataJSON();
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ success: true, expires_in_seconds: 300 })
    });
  });
  await page.route('**/api/device-management/admin-transfer/verify', async route => {
    transferVerify = route.request().postDataJSON();
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ success: true })
    });
  });

  await openDashboard(page, async route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ reply: 'unused' })
  }), [], false, sessions);

  await page.locator('[data-view="devices"]').click();
  const sessionCards = page.locator('#authenticatedSessionList .device-item');
  await page.getByText('Admin laptop', { exact: true }).waitFor();
  await page.getByText('Android phone', { exact: true }).waitFor();
  assert.equal(await sessionCards.count(), 2);

  const adminCard = sessionCards.filter({ hasText: 'Admin laptop' });
  assert.equal(await adminCard.getByText('Admin protected', { exact: true }).count(), 1);
  assert.equal(await adminCard.getByText('This device', { exact: true }).count(), 1);
  assert.equal(await adminCard.getByRole('button', { name: 'Revoke' }).count(), 0);
  assert.equal(await adminCard.getByLabel('Six-digit email verification code').count(), 0);
  assert.equal(await adminCard.getByRole('button', { name: 'Confirm Admin transfer' }).count(), 0);

  const normalCard = sessionCards.filter({ hasText: 'Android phone' });
  const revoke = normalCard.getByRole('button', { name: 'Revoke' });
  assert.equal(await revoke.isDisabled(), false);

  page.once('dialog', dialog => dialog.accept());
  await normalCard.getByRole('button', { name: 'Make admin' }).click();
  await page.waitForResponse(response =>
    response.url().endsWith('/api/device-management/admin-transfer/request')
  );
  assert.deepEqual(transferRequest, { target_session_ref: 'b'.repeat(64) });

  const targetPage = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  await targetPage.route('**/api/device-management/admin-transfer/verify', async route => {
    transferVerify = route.request().postDataJSON();
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ success: true })
    });
  });
  await openDashboard(targetPage, async route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ reply: 'unused' })
  }), [], false, [], { pending: true, expires_in_seconds: 300 });
  await targetPage.locator('[data-view="devices"]').click();
  const pendingPanel = targetPage.locator('#authenticatedSessionList');
  await pendingPanel.getByText('Accept Admin access on this device', { exact: true }).waitFor();
  await pendingPanel.getByLabel('Six-digit email verification code').fill('123456');
  const verifyResponse = targetPage.waitForResponse(response =>
    response.url().endsWith('/api/device-management/admin-transfer/verify')
  );
  await pendingPanel.getByRole('button', { name: 'Verify and accept Admin access' }).click();
  await verifyResponse;
  assert.deepEqual(transferVerify, { otp: '123456' });
  await targetPage.close();
  await page.close();
});

test('Chromium disables initial Admin claim when the server says the OTP is already expired', async () => {
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  let bootstrapRequest = false;
  await page.route('**/api/device-management/admin-bootstrap/request', async route => {
    bootstrapRequest = true;
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ success: true, expires_in_seconds: 0 })
    });
  });

  await openDashboard(page, async route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ reply: 'unused' })
  }));
  await page.route('**/api/device-management/sessions', route => route.fulfill({
    status: 403,
    contentType: 'application/json',
    body: JSON.stringify({ success: false, error: 'Admin Device required.' })
  }));
  await page.route('**/api/device-management/admin-status', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ success: true, admin_configured: false })
  }));
  await page.locator('[data-view="devices"]').click();
  await page.locator('#refreshDevices').click();
  const claim = page.locator('#authenticatedSessionList');
  await claim.getByText('Set up your Admin Device', { exact: true }).waitFor();
  await claim.getByRole('button', { name: 'Send verification code' }).click();
  await claim.getByLabel('Six-digit email verification code').waitFor({ state: 'visible' });
  assert.equal(bootstrapRequest, true);
  assert.equal(await claim.getByRole('button', { name: 'Verify and protect this device' }).isDisabled(), true);
  await page.getByText('Email code expired. Request a new code before verifying.', { exact: true }).waitFor();
  await page.close();
});

test('Chromium keeps initial Admin verification disabled when a request fails after OTP expiry', async () => {
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  await openDashboard(page, async route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ reply: 'unused' })
  }));
  await page.route('**/api/device-management/sessions', route => route.fulfill({
    status: 403,
    contentType: 'application/json',
    body: JSON.stringify({ success: false, error: 'Admin Device required.' })
  }));
  await page.route('**/api/device-management/admin-status', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ success: true, admin_configured: false })
  }));
  await page.route('**/api/device-management/admin-bootstrap/request', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ success: true, expires_in_seconds: 3 })
  }));
  await page.route('**/api/device-management/admin-bootstrap/verify', async route => {
    await new Promise(resolve => setTimeout(resolve, 3500));
    await route.fulfill({
      status: 400,
      contentType: 'application/json',
      body: JSON.stringify({ success: false, error: 'Email code expired.' })
    });
  });

  await page.locator('[data-view="devices"]').click();
  await page.locator('#refreshDevices').click();
  const claim = page.locator('#authenticatedSessionList');
  await claim.getByText('Set up your Admin Device', { exact: true }).waitFor();
  await claim.getByRole('button', { name: 'Send verification code' }).click();
  const verify = claim.getByRole('button', { name: 'Verify and protect this device' });
  await claim.getByLabel('Six-digit email verification code').fill('123456');
  const verifyResponse = page.waitForResponse(response =>
    response.url().endsWith('/api/device-management/admin-bootstrap/verify')
  );
  await verify.click();
  await verifyResponse;
  await page.getByText('Email code expired. Request a new code before verifying.', { exact: true }).waitFor();
  assert.equal(await verify.isDisabled(), true);
  await page.close();
});

test('Chromium keeps Admin transfer verification disabled when the OTP expires during a failed request', async () => {
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  const sessions = [
    {
      session_ref: 'e'.repeat(64),
      device_name: 'Current Admin',
      platform: 'windows',
      login_at: 1793779200,
      last_active_at: 1793782800,
      is_admin: true,
      is_current: true
    },
    {
      session_ref: 'f'.repeat(64),
      device_name: 'Target phone',
      platform: 'android',
      login_at: 1793775600,
      last_active_at: 1793781000,
      is_admin: false,
      is_current: false
    }
  ];
  await page.route('**/api/device-management/admin-transfer/request', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ success: true, expires_in_seconds: 3 })
  }));
  await page.route('**/api/device-management/admin-transfer/verify', async route => {
    await new Promise(resolve => setTimeout(resolve, 3500));
    await route.fulfill({
      status: 400,
      contentType: 'application/json',
      body: JSON.stringify({ success: false, error: 'Email code expired.' })
    });
  });

  await openDashboard(page, async route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ reply: 'unused' })
  }), [], false, sessions);
  await page.locator('[data-view="devices"]').click();
  const targetCard = page.locator('#authenticatedSessionList .device-item')
    .filter({ hasText: 'Target phone' });
  page.once('dialog', dialog => dialog.accept());
  await targetCard.getByRole('button', { name: 'Make admin' }).click();
  await page.waitForResponse(response =>
    response.url().endsWith('/api/device-management/admin-transfer/request')
  );

  const targetPage = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  await targetPage.route('**/api/device-management/admin-transfer/verify', async route => {
    await new Promise(resolve => setTimeout(resolve, 3500));
    await route.fulfill({
      status: 400,
      contentType: 'application/json',
      body: JSON.stringify({ success: false, error: 'Email code expired.' })
    });
  });
  await openDashboard(targetPage, async route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ reply: 'unused' })
  }), [], false, [], { pending: true, expires_in_seconds: 3 });
  await targetPage.locator('[data-view="devices"]').click();
  const pendingPanel = targetPage.locator('#authenticatedSessionList');
  const code = pendingPanel.getByLabel('Six-digit email verification code');
  await code.waitFor({ state: 'visible' });
  await code.fill('123456');
  const verify = pendingPanel.getByRole('button', { name: 'Verify and accept Admin access' });
  const verifyResponse = targetPage.waitForResponse(response =>
    response.url().endsWith('/api/device-management/admin-transfer/verify')
  );
  await verify.click();
  await verifyResponse;
  await pendingPanel.getByText('Email code expired. Request a new code before verifying.', { exact: true }).waitFor();
  assert.equal(await verify.isDisabled(), true);
  await targetPage.close();
  await page.close();
});

test('Chromium lets the current Admin revoke another active login session', async () => {
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  const sessions = [
    {
      session_ref: 'c'.repeat(64),
      device_name: 'Current Admin',
      platform: 'windows',
      login_at: 1793779200,
      last_active_at: 1793782800,
      is_admin: true,
      is_current: true
    },
    {
      session_ref: 'd'.repeat(64),
      device_name: 'Old phone',
      platform: 'android',
      login_at: 1793775600,
      last_active_at: 1793781000,
      is_admin: false,
      is_current: false
    }
  ];
  let revokedSessionRef = null;
  await page.route('**/api/device-management/sessions/*', async route => {
    assert.equal(route.request().method(), 'DELETE');
    revokedSessionRef = route.request().url().split('/').pop();
    sessions.splice(1, 1);
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ success: true })
    });
  });

  await openDashboard(page, async route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ reply: 'unused' })
  }), [], false, sessions);
  await page.locator('[data-view="devices"]').click();

  const oldPhone = page.locator('#authenticatedSessionList .device-item')
    .filter({ hasText: 'Old phone' });
  await oldPhone.getByRole('button', { name: 'Revoke' }).waitFor();
  page.once('dialog', dialog => dialog.accept());
  const revokeResponse = page.waitForResponse(response =>
    response.url().includes('/api/device-management/sessions/') &&
    response.request().method() === 'DELETE'
  );
  await oldPhone.getByRole('button', { name: 'Revoke' }).click();
  await revokeResponse;
  assert.equal(revokedSessionRef, 'd'.repeat(64));
  await page.getByText('1 active login device(s).', { exact: true }).waitFor();
  assert.equal(await page.locator('#authenticatedSessionList .device-item').count(), 1);
  await page.close();
});

test('Chromium displays quota errors and renders hostile input as text', async () => {
  const page = await browser.newPage();
  await openDashboard(page, async route => route.fulfill({
    status: 429,
    contentType: 'application/json',
    body: JSON.stringify({ error: 'Daily quota reached' })
  }));

  const payload = '<img src=x onerror=alert(1)>';
  await page.locator('#message').fill(payload);
  await page.locator('#form').evaluate(form => form.requestSubmit());

  await page.getByText('Daily quota reached', { exact: true }).waitFor();
  const userMessage = page.locator('#chat .msg.user').last();
  assert.equal(await userMessage.textContent(), payload);
  assert.equal(await userMessage.locator('img').count(), 0);
  assert.equal(await page.locator('#send').isDisabled(), false);
  await page.close();
});


test('Chromium restores only user and assistant conversation history', async () => {
  const page = await browser.newPage();
  const hostileText = '<svg onload=alert(1)>saved message</svg>';
  await openDashboard(page, async route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ reply: 'unused' })
  }), [
    { role: 'user', content: 'Vanakkam JARVIS' },
    { role: 'system', content: 'must not be rendered' },
    { role: 'assistant', content: 'Vanakkam Boss!' },
    { role: 'assistant', content: hostileText },
    { role: 'assistant', content: 42 }
  ]);

  const messages = page.locator('#chat .msg');
  assert.equal(await messages.count(), 3);
  assert.equal(await messages.nth(0).textContent(), 'Vanakkam JARVIS');
  assert.equal(await messages.nth(1).textContent(), 'Vanakkam Boss!');
  assert.equal(await messages.nth(2).textContent(), hostileText);
  assert.equal(await messages.nth(2).locator('svg').count(), 0);
  await page.close();
});



test('Flask + Chromium rejects invalid PIN and protects private routes', async () => {
  const page = await browser.newPage();
  await page.goto(`${backendUrl}/login`);

  await page.locator('#loginPin').fill('123');
  await page.getByRole('button', { name: 'UNLOCK JARVIS' }).click();
  await page.getByText('Enter a valid 6-digit PIN.', { exact: true }).waitFor();
  assert.equal(new URL(page.url()).pathname, '/login');

  await page.locator('#loginPin').fill('000000');
  await page.getByRole('button', { name: 'UNLOCK JARVIS' }).click();
  await page.getByText('Incorrect PIN.', { exact: true }).waitFor();
  assert.equal(new URL(page.url()).pathname, '/login');

  await page.goto(`${backendUrl}/usage`);
  await page.waitForURL(`${backendUrl}/login`);
  await page.close();
});

test('Flask + Chromium completes real login, chat, history, and logout flow', async () => {
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  const pageErrors = [];
  // Device inventory has dedicated mocked UI coverage above; keep this legacy
  // login/chat E2E isolated from device-database setup.
  await page.route('**/api/devices', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ success: true, devices: [] })
  }));
  await page.route('**/api/device-management/sessions', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ success: true, sessions: [] })
  }));
  page.on('pageerror', error => pageErrors.push(error.message));

  await page.goto(`${backendUrl}/login`);
  await page.locator('#loginPin').fill('123456');
  await page.getByRole('button', { name: 'UNLOCK JARVIS' }).click();
  await page.waitForURL(`${backendUrl}/`);
  await page.locator('#send').waitFor({ state: 'visible' });
  await page.waitForFunction(() => !document.querySelector('#send').disabled);

  await page.locator('#message').fill('Hello from real Flask');
  await page.locator('#form').evaluate(form => form.requestSubmit());
  await page.locator('#chat').getByText('E2E assistant reply: Hello from real Flask', {
    exact: true
  }).waitFor();

  await page.reload();
  await page.locator('#chat').getByText('Hello from real Flask', { exact: true }).waitFor();
  await page.locator('#chat').getByText('E2E assistant reply: Hello from real Flask', {
    exact: true
  }).waitFor();

  page.once('dialog', dialog => dialog.accept());
  await page.locator('#logout').click();
  await page.waitForURL(`${backendUrl}/login`);
  await page.goto(`${backendUrl}/`);
  await page.waitForURL(`${backendUrl}/login`);

  assert.deepEqual(pageErrors, []);
  await page.close();
});


test('Chromium mobile voice UI recovers cleanly from microphone denial', async () => {
  const page = await browser.newPage({ viewport: { width: 360, height: 800 } });
  await openDashboard(page, async route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ reply: 'unused' })
  }), [], true);

  const voiceButton = page.locator('#voice');
  assert.equal(await voiceButton.isDisabled(), false);
  await voiceButton.click();
  await page.getByText(
    'Microphone permission denied. Browser site settings-la microphone allow pannunga.',
    { exact: true }
  ).waitFor();
  assert.equal(await voiceButton.textContent(), '🎙 Voice');
  assert.equal(await voiceButton.evaluate(button =>
    button.classList.contains('listening')
  ), false);

  const dimensions = await page.evaluate(() => ({
    viewport: document.documentElement.clientWidth,
    document: document.documentElement.scrollWidth
  }));
  assert.ok(dimensions.document <= dimensions.viewport + 1);
  await page.close();
});

test('Chromium dashboard remains within a narrow mobile viewport', async () => {
  const page = await browser.newPage({ viewport: { width: 360, height: 800 } });
  await openDashboard(page, async route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ reply: 'OK' })
  }));

  const dimensions = await page.evaluate(() => ({
    viewport: document.documentElement.clientWidth,
    document: document.documentElement.scrollWidth
  }));
  assert.ok(
    dimensions.document <= dimensions.viewport + 1,
    `Horizontal overflow: document ${dimensions.document}px > viewport ${dimensions.viewport}px`
  );
  await page.close();
});


test('Chromium AI Trading workspace navigation and tables fit a narrow mobile viewport', async () => {
  const tradingHtml = fs.readFileSync(path.join(root, 'templates/trading/index.html'), 'utf8');
  const tradingCss = fs.readFileSync(path.join(root, 'static/css/trading.css'), 'utf8');
  const mobilePage = tradingHtml
    .replace(/<link[^>]+trading\\.css[^>]*>/i, '<style>' + tradingCss + '</style>')
    .replace(/<script[\\s\\S]*?<\\/script>/gi, '');
  const page = await browser.newPage({ viewport: { width: 360, height: 800 } });
  await page.setContent(mobilePage);
  const result = await page.evaluate(() => {
    const nav = document.querySelector('.trading-quick-nav');
    const tableWrap = document.querySelector('.scanner-table-wrap');
    return {
      viewport: document.documentElement.clientWidth,
      document: document.documentElement.scrollWidth,
      navLinks: nav ? nav.querySelectorAll('a[href^="#"]').length : 0,
      navScrollable: nav ? nav.scrollWidth > nav.clientWidth : false,
      tableWrapWidth: tableWrap ? tableWrap.getBoundingClientRect().width : 0,
      tableWidth: tableWrap ? tableWrap.scrollWidth : 0,
      liveTradingLocked: document.body.innerText.includes('Live trading is locked.')
    };
  });
  assert.ok(result.document <= result.viewport + 1,
    'AI Trading page overflows mobile viewport: ' + JSON.stringify(result));
  assert.equal(result.navLinks, 6);
  assert.ok(result.navScrollable, 'Quick navigation should scroll horizontally on mobile');
  assert.ok(result.tableWrapWidth <= result.viewport);
  assert.ok(result.tableWidth >= result.tableWrapWidth);
  assert.ok(result.liveTradingLocked);
  await page.close();
});
