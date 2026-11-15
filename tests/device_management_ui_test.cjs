const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');

const root = path.join(__dirname, '..');
const frontend = fs.readFileSync(path.join(root, 'static/js/device-control.js'), 'utf8');
const template = fs.readFileSync(path.join(root, 'templates/index.html'), 'utf8');
const backend = fs.readFileSync(path.join(root, 'app.py'), 'utf8');

function routeSource(name, nextName) {
  const start = backend.indexOf('def ' + name + '(');
  assert.notEqual(start, -1, 'Missing backend route: ' + name);
  const end = nextName ? backend.indexOf('def ' + nextName + '(', start + 1) : backend.length;
  return backend.slice(start, end === -1 ? backend.length : end);
}

test('Website Device page focuses on signed-in login sessions', () => {
  assert.match(template, /Devices &amp; Admin Security/);
  assert.match(template, /Signed-in devices/);
  assert.match(template, /id="authenticatedSessionList"/);
  assert.match(template, /id="refreshDevices"/);
  assert.doesNotMatch(template, /deviceTargetPlatform|deviceSessionType|deviceDurationHours/);
  assert.doesNotMatch(template, /Pair my owner mobile|Paired agents|Temporary duration|Permanent device session/);
  assert.doesNotMatch(frontend, /api\('\/api\/devices'\)/);
});

test('Session cards show device, platform, login time, last active and role', () => {
  assert.match(frontend, /item\.device_name/);
  assert.match(frontend, /item\.platform/);
  assert.match(frontend, /item\.login_at/);
  assert.match(frontend, /item\.last_active_at/);
  assert.match(frontend, /Admin protected/);
  assert.match(frontend, /This device/);
  assert.match(frontend, /Active now/);
  assert.match(frontend, /Last active/);
});

test('Admin session is protected while standard sessions can be signed out', () => {
  assert.match(frontend, /else if \(item\.is_admin\)/);
  assert.match(frontend, /protectedBadge\.textContent = 'Admin protected'/);
  assert.match(frontend, /const revoke = document\.createElement\('button'\)/);
  assert.match(frontend, /Sign out this device/);
  assert.match(frontend, /\/api\/device-management\/sessions\//);
  const revoke = routeSource('revoke_authenticated_session', 'admin_device_status');
  assert.match(revoke, /Only the current Admin Device can revoke sessions/);
  assert.match(revoke, /NOT EXISTS/);
  assert.match(revoke, /jarvis_session_admin/);
});

test('Admin transfer is bound to the selected active session and email OTP', () => {
  assert.match(frontend, /target_session_ref: item\.session_ref/);
  assert.match(frontend, /\/api\/device-management\/admin-transfer\/request/);
  assert.match(frontend, /\/api\/device-management\/admin-transfer\/verify/);
  const request = routeSource('request_admin_transfer', 'verify_admin_transfer');
  const verify = routeSource('verify_admin_transfer', 'list_paired_devices');
  assert.match(request, /Only the current Admin Device can transfer Admin access/);
  assert.match(request, /target_token_hash/);
  assert.match(verify, /UPDATE jarvis_session_admin SET token_hash/);
  assert.match(verify, /target_token_hash=\?/);
  assert.match(verify, /verified_by_target_device/);
  assert.match(frontend, /Accept Admin access on this device/);
  assert.match(frontend, /renderPendingAdminTransfer/);
  assert.match(frontend, /admin-transfer\/pending/);
  assert.match(verify, /pending\.expires_at/);
  assert.match(verify, /pending\.attempts/);
  assert.match(verify, /DELETE FROM jarvis_admin_transfer_otp/);
});

test('Email OTP UI shows expiry and resend cooldown', () => {
  assert.match(frontend, /function scheduleOtpResend/);
  assert.match(frontend, /function startOtpExpiry/);
  assert.match(frontend, /Email code expired\. Request a new code before verifying\./);
  assert.match(frontend, /scheduleOtpResend\(send, 'Resend email code'\)/);
  assert.match(frontend, /setInterval\(update, 1000\)/);
  assert.match(backend, /OTP_EXPIRY_SECONDS = 300/);
  assert.match(backend, /OTP_RESEND_SECONDS = 60/);
  assert.match(backend, /OTP_MAX_ATTEMPTS = 5/);
});

test('Initial Admin setup requires recovery-email verification and is single-use', () => {
  assert.match(frontend, /\/api\/device-management\/admin-bootstrap\/request/);
  assert.match(frontend, /\/api\/device-management\/admin-bootstrap\/verify/);
  const request = routeSource('request_initial_admin_claim', 'verify_initial_admin_claim');
  const verify = routeSource('verify_initial_admin_claim', 'request_admin_transfer');
  assert.match(request, /JARVIS_RECOVERY_EMAIL/);
  assert.match(verify, /otp\.requester_token_hash/);
  assert.match(verify, /otp\.target_token_hash/);
  assert.match(verify, /ON CONFLICT\(id\) DO NOTHING/);
  assert.match(verify, /DELETE FROM jarvis_admin_transfer_otp/);
});

test('Emergency Admin recovery is available to another signed-in device', () => {
  assert.match(frontend, /renderEmergencyAdminRecovery/);
  assert.match(frontend, /Recover Admin access/);
  assert.match(frontend, /\/api\/device-management\/admin-recovery\/request/);
  assert.match(frontend, /\/api\/device-management\/admin-recovery\/verify/);
  assert.match(frontend, /Verify and recover Admin/);
});

test('Emergency recovery OTP is device-bound, time-limited and rate-limited', () => {
  const request = routeSource('request_emergency_admin_recovery', 'verify_emergency_admin_recovery');
  assert.match(request, /_same_origin_device_request\(\)/);
  assert.match(request, /JARVIS_RECOVERY_EMAIL/);
  assert.match(request, /_device_secret_hash\("admin-recovery-otp", code\)/);
  assert.match(request, /target_token_hash/);
  assert.match(request, /previous_admin_token_hash/);
  assert.match(request, /now \+ OTP_EXPIRY_SECONDS/);
  assert.match(request, /now - OTP_RESEND_SECONDS/);
  assert.match(request, /revoked_at IS NULL AND s\.expires_at>\?/);
});

test('Emergency recovery atomically transfers Admin and revokes the former Admin session', () => {
  const verify = routeSource('verify_emergency_admin_recovery', 'list_paired_devices');
  assert.match(verify, /_same_origin_device_request\(\)/);
  assert.match(verify, /attempts<\?/);
  assert.match(verify, /hmac\.compare_digest/);
  assert.match(verify, /UPDATE jarvis_session_admin/);
  assert.match(verify, /previous_admin_token_hash/);
  // Former Admin revocation is performed by a SQLite trigger in the same
  // ownership UPDATE, not by a second statement in this route.
  assert.match(backend, /CREATE TRIGGER IF NOT EXISTS jarvis_recovery_revoke_previous_admin/);
  assert.match(backend, /AFTER UPDATE OF token_hash ON jarvis_session_admin/);
  assert.match(backend, /r\.previous_admin_token_hash = OLD\.token_hash/);
  assert.match(backend, /r\.target_token_hash = NEW\.token_hash/);
  assert.match(backend, /UPDATE jarvis_sessions\s+SET revoked_at = NEW\.assigned_at/);
  assert.match(backend, /DELETE FROM jarvis_session_metadata/);
  assert.doesNotMatch(verify, /UPDATE jarvis_sessions SET revoked_at/);
  assert.match(verify, /database trigger above revoked the former Admin session/);
  assert.match(verify, /DELETE FROM jarvis_admin_recovery_otp/);
  assert.match(verify, /previous_admin_session_revoked/);
});

test('All sensitive session mutations retain same-origin and live-session checks', () => {
  const revoke = routeSource('revoke_authenticated_session', 'admin_device_status');
  const request = routeSource('request_admin_transfer', 'verify_admin_transfer');
  const verify = routeSource('verify_admin_transfer', 'list_paired_devices');
  const recoveryRequest = routeSource('request_emergency_admin_recovery', 'verify_emergency_admin_recovery');
  const recoveryVerify = routeSource('verify_emergency_admin_recovery', 'list_paired_devices');
  assert.match(revoke, /_same_origin_device_request\(\)/);
  assert.match(request, /_same_origin_device_request\(\)/);
  assert.match(verify, /_same_origin_device_request\(\)/);
  assert.match(recoveryRequest, /_same_origin_device_request\(\)/);
  assert.match(recoveryVerify, /_same_origin_device_request\(\)/);
  assert.match(verify, /requester\.revoked_at IS NULL/);
  assert.match(verify, /target\.revoked_at IS NULL/);
  assert.match(verify, /requester\.expires_at>\?/);
  assert.match(verify, /target\.expires_at>\?/);
  assert.match(verify, /JOIN jarvis_security sec ON sec.id=1 AND sec.auth_epoch=requester\.auth_epoch/);
});
