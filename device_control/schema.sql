-- JARVIS Universal Device Control: pairing metadata only.
-- No remote command queue or shell execution is included in this stage.
CREATE TABLE IF NOT EXISTS jarvis_device_pairings (
    code_hash TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL,
    expires_at INTEGER NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    session_type TEXT NOT NULL DEFAULT 'permanent'
        CHECK (session_type IN ('temporary', 'permanent', 'owner')),
    session_expires_at INTEGER,
    target_platform TEXT NOT NULL DEFAULT 'any'
        CHECK (target_platform IN ('windows', 'android', 'any'))
);

CREATE TABLE IF NOT EXISTS jarvis_devices (
    device_id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL,
    device_name TEXT NOT NULL,
    platform TEXT NOT NULL CHECK (platform IN ('windows', 'android')),
    token_hash TEXT NOT NULL UNIQUE,
    created_at INTEGER NOT NULL,
    last_seen_at INTEGER,
    revoked_at INTEGER,
    session_type TEXT NOT NULL DEFAULT 'permanent'
        CHECK (session_type IN ('temporary', 'permanent', 'owner')),
    session_expires_at INTEGER,
    is_owner_device INTEGER NOT NULL DEFAULT 0 CHECK (is_owner_device IN (0, 1)),
    credential_expires_at INTEGER,
    pending_rotation_nonce_hash TEXT,
    pending_rotation_token_hash TEXT,
    pending_rotation_expires_at INTEGER
);

CREATE INDEX IF NOT EXISTS idx_jarvis_devices_owner
ON jarvis_devices(owner_id, revoked_at);

 
-- Per-source rate limit for pairing-code guesses (10 attempts per 10-minute window).
CREATE TABLE IF NOT EXISTS jarvis_device_pairing_limits (
    ip_hash TEXT PRIMARY KEY,
    window_started_at INTEGER NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0
);


-- Owner-controlled per-device action grants. No action is enabled by default.
CREATE TABLE IF NOT EXISTS jarvis_device_permissions (
    device_id TEXT NOT NULL,
    action TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 0 CHECK (enabled IN (0, 1)),
    updated_at INTEGER NOT NULL,
    PRIMARY KEY (device_id, action),
    FOREIGN KEY (device_id) REFERENCES jarvis_devices(device_id)
);


-- Heartbeat throttle: one accepted heartbeat per device every 10 seconds.
CREATE TABLE IF NOT EXISTS jarvis_device_heartbeat_limits (
    device_id TEXT PRIMARY KEY,
    last_request_at INTEGER NOT NULL,
    FOREIGN KEY (device_id) REFERENCES jarvis_devices(device_id)
);


-- Structured device operation requests. No shell text or executable paths.
-- Every request requires a separate owner approval before it becomes claimable.
CREATE TABLE IF NOT EXISTS jarvis_device_commands (
    command_id TEXT PRIMARY KEY,
    device_id TEXT NOT NULL,
    action TEXT NOT NULL,
    arguments_json TEXT NOT NULL,
    status TEXT NOT NULL CHECK (
        status IN ('pending_approval', 'queued', 'claimed', 'completed', 'failed', 'expired', 'cancelled')
    ),
    created_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL,
    approved_at INTEGER,
    claimed_at INTEGER,
    claim_lease_expires_at INTEGER,
    completed_at INTEGER,
    result_code TEXT,
    result_summary TEXT,
    FOREIGN KEY (device_id) REFERENCES jarvis_devices(device_id)
);

CREATE INDEX IF NOT EXISTS idx_jarvis_device_commands_claim
ON jarvis_device_commands(device_id, status, expires_at);
