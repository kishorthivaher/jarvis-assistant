const assert = require('node:assert/strict');
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');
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
  );

let server;
let browser;
let baseUrl;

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
});

test.after(async () => {
  if (browser) await browser.close();
  if (server) await new Promise(resolve => server.close(resolve));
});

async function openDashboard(page, chatHandler, historyMessages = []) {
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
  await page.route('**/chat', chatHandler);
  // Install a deterministic speech stub before the real deferred frontend script loads.
  await page.addInitScript(() => {
    Object.defineProperty(window, 'speechSynthesis', {
      configurable: true,
      value: {
        cancel() {},
        getVoices() { return []; },
        speak() {}
      }
    });
  });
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
