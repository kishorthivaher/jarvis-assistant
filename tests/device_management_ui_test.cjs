const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');

const root = path.join(__dirname, '..');
const frontend = fs.readFileSync(path.join(root, 'static/js/device-control.js'), 'utf8');
const template = fs.readFileSync(path.join(root, 'templates/index.html'), 'utf8');
const backend = fs.readFileSync(path.join(root, 'app.py'), 'utf8');

function functionSource(source, name, nextName) {
  const start = source.indexOf('def ' + name + '(');
  assert.notEqual(start, -1, 'Missing backend function: ' + name);
  const end = nextName ? source.indexOf('def ' + nextName + '(', start + 1) : source.length;
  return source.slice(start, end === -1 ? source.length : end);
}

function frontendFunction(name, nextName) {
  const start = frontend.indexOf('function ' + name + '(');
  assert.notEqual(start, -1, 'Missing frontend function: ' + name);
  const end = nextName ? frontend.indexOf('function ' + nextName + '(', start + 1) : frontend.length;
  return frontend.slice(start, end === -1 ? frontend.length : end);
}

test('Device page exposes login sessions separately from paired agents', () => {
  assert.match(template, /Device &amp; Admin Security/);
  assert.match(template, /Account login sessions/);
  assert.match(template, /id="authenticatedSessionList"/);
  assert.match(template, /id="deviceList"/);
  assert.match(frontend, /api\('\/api\/device-management\/sessions'\)/);
  assert.match(frontend, /api\('\/api\/devices'\)/);
});

test('Session cards show device, login, last-active, role and session status', () => {
  const renderer = frontendFunction('renderAuthenticatedSessions', 'renderDevices');
  assert.match(renderer, /item\.device_name/);
  assert.match(renderer, /item\.platform/);
  assert.match(renderer, /item\.login_at/);
  assert.match(renderer, /item\.last_active_at/);
  assert.match(renderer, /ADMIN DEVICE/);
  assert.match(renderer, /CURRENT SESSION/);
  assert.match(renderer, /ACTIVE SESSION/);
});

test('Admin session is protected in the UI; normal sessions can be revoked', () => {
  const renderer = frontendFunction('renderAuthenticatedSessions', 'renderDevices');
  assert.match(renderer, /item\.is_admin \? 'Admin protected' : 'Revoke login'/);
  assert.match(renderer, /revoke\.disabled = Boolean\(item\.is_admin\)/);
  assert.match(renderer, /\/api\/device-management\/sessions\//);
  const revokeRoute = functionSource(backend, 'revoke_authenticated_session', 'admin_device_status');
  assert.match(revokeRoute, /Only the current Admin Device can revoke sessions/);
  assert.match(revokeRoute, /NOT EXISTS/);
  assert.match(revokeRoute, /jarvis_session_admin/);
});

test('Admin transfer is bound to an active target session and verified by email OTP', () => {
  const renderer = frontendFunction('renderAuthenticatedSessions', 'renderDevices');
  assert.match(renderer, /target_session_ref: select\.value/);
  assert.match(renderer, /\/api\/device-management\/admin-transfer\/request/);
  assert.match(renderer, /\/api\/device-management\/admin-transfer\/verify/);
  assert.match(renderer, /Choose a device that is already signed in/);

  const requestRoute = functionSource(backend, 'request_admin_transfer', 'verify_admin_transfer');
  const verifyRoute = functionSource(backend, 'verify_admin_transfer', 'list_paired_devices');
  assert.match(requestRoute, /Only the current Admin Device can transfer Admin access/);
  assert.match(requestRoute, /target_token_hash/);
  assert.match(requestRoute, /OTP_RESEND_SECONDS/);
  assert.match(verifyRoute, /UPDATE jarvis_session_admin SET token_hash/);
  assert.match(verifyRoute, /otp\.target_token_hash/);
  assert.match(verifyRoute, /otp\.expires_at/);
  assert.match(verifyRoute, /otp\.attempts/);
  assert.match(verifyRoute, /DELETE FROM jarvis_admin_transfer_otp/);
});

test('OTP UI communicates the resend cooldown and expiry without replacing server checks', () => {
  assert.match(frontend, /function scheduleOtpResend/);
  assert.match(frontend, /button\.textContent = label \+ ' \(' \+ remaining \+ 's\)'/);
  assert.match(frontend, /function startOtpExpiry/);
  assert.match(frontend, /startOtpExpiry\(codeExpiry, expiresIn, confirm\)/);
  assert.match(frontend, /Number\.isFinite\(Number\(otpResult\.expires_in_seconds\)\)/);
  assert.match(frontend, /Math\.max\(0, Number\(otpResult\.expires_in_seconds\)\)/);
  assert.match(frontend, /Email code expired\. Request a new code before verifying\./);
  assert.match(frontend, /verifyButton\.disabled = true/);
  assert.equal((frontend.match(/if \(!codeExpiry\.textContent\.startsWith\('Email code expired\.'\)\)/g) || []).length, 2);
  assert.match(frontend, /if \(remaining > 0\)/);
  assert.match(frontend, /Verification code sent to the registered recovery email\. It expires in/);
  assert.match(frontend, /startOtpExpiry\(codeExpiry, expiresIn, verify\)/);
  assert.match(frontend, /api\('\/api\/device-management\/admin-bootstrap\/request'/);
  assert.doesNotMatch(frontend, /otpResult\.expires_in_seconds \|\| 300/);
  assert.match(frontend, /setInterval\(update, 1000\)/);
  assert.match(backend, /OTP_EXPIRY_SECONDS = 300/);
  assert.match(backend, /OTP_RESEND_SECONDS = 60/);
  assert.match(backend, /OTP_MAX_ATTEMPTS = 5/);
});

test('Pairing-code countdown honors a zero-second server expiry without starting a timer', () => {
  const pairing = frontendFunction('showPairingCode', 'syncSessionControls');
  assert.match(pairing, /seconds == null \? 300 : Number\(seconds\)/);
  assert.match(pairing, /Number\.isFinite\(parsedSeconds\)/);
  assert.match(pairing, /Math\.max\(0, Math\.floor\(parsedSeconds\)\)/);
  assert.match(pairing, /Pairing code expired\. Generate a new code\./);
  assert.match(pairing, /if \(remaining > 0\) expiryTimer = window\.setInterval\(update, 1000\)/);
  assert.doesNotMatch(pairing, /Number\(seconds\) \|\| 300/);
});

test('Initial Admin bootstrap remains recovery-email verified and single-use', () => {
  assert.match(frontend, /\/api\/device-management\/admin-bootstrap\/request/);
  assert.match(frontend, /\/api\/device-management\/admin-bootstrap\/verify/);
  const requestRoute = functionSource(backend, 'request_initial_admin_claim', 'verify_initial_admin_claim');
  const verifyRoute = functionSource(backend, 'verify_initial_admin_claim', 'request_admin_transfer');
  assert.match(requestRoute, /JARVIS_RECOVERY_EMAIL/);
  assert.match(verifyRoute, /otp\.requester_token_hash/);
  assert.match(verifyRoute, /otp\.target_token_hash/);
  assert.match(verifyRoute, /ON CONFLICT\(id\) DO NOTHING/);
  assert.match(verifyRoute, /DELETE FROM jarvis_admin_transfer_otp/);
});

test('All device management mutations retain same-origin and live-session checks', () => {
  const revokeRoute = functionSource(backend, 'revoke_authenticated_session', 'admin_device_status');
  const requestRoute = functionSource(backend, 'request_admin_transfer', 'verify_admin_transfer');
  const verifyRoute = functionSource(backend, 'verify_admin_transfer', 'list_paired_devices');
  assert.match(revokeRoute, /_same_origin_device_request\(\)/);
  assert.match(requestRoute, /_same_origin_device_request\(\)/);
  assert.match(verifyRoute, /_same_origin_device_request\(\)/);
  assert.match(verifyRoute, /s\.revoked_at IS NULL/);
  assert.match(verifyRoute, /s\.expires_at>\?/);
  assert.match(verifyRoute, /JOIN jarvis_security sec ON sec\.id=1 AND sec\.auth_epoch=s\.auth_epoch/);
});
