import os
import re
import ast
import operator
import secrets
import requests
import hashlib
import hmac
import json

from functools import wraps
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from flask import (
    Flask, render_template, request, jsonify,
    session, redirect, url_for, render_template_string
)


# =========================================================
# FLASK CONFIGURATION
# =========================================================

app = Flask(__name__)

SECRET_KEY = os.environ.get("SECRET_KEY", "")

if not SECRET_KEY:
    raise RuntimeError("SECRET_KEY is missing in Render Environment.")

app.secret_key = SECRET_KEY

app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(days=30)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SECURE"] = bool(os.environ.get("RENDER"))
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "")
GROQ_MODEL = os.environ.get(
    "GROQ_MODEL",
    "llama-3.3-70b-versatile"
)

TURSO_DATABASE_URL = os.environ.get(
    "TURSO_DATABASE_URL", ""
).replace("libsql://", "https://").rstrip("/")

TURSO_AUTH_TOKEN = os.environ.get("TURSO_AUTH_TOKEN", "")

# BREVO EMAIL CONFIGURATION
BREVO_API_KEY = os.environ.get("BREVO_API_KEY", "")
BREVO_SENDER_EMAIL = os.environ.get("BREVO_SENDER_EMAIL", "")
BREVO_SENDER_NAME = os.environ.get("BREVO_SENDER_NAME", "JARVIS")
JARVIS_RECOVERY_EMAIL = os.environ.get(
    "JARVIS_RECOVERY_EMAIL",
    BREVO_SENDER_EMAIL
)

BREVO_API_URL = "https://api.brevo.com/v3/smtp/email"
INITIAL_PIN = os.environ.get("JARVIS_PIN", "")
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"

REQUEST_LIMIT = int(os.environ.get("REQUEST_LIMIT", "1000"))
TOKEN_LIMIT = int(os.environ.get("TOKEN_LIMIT", "200000"))

IST = ZoneInfo("Asia/Kolkata")

PIN_ITERATIONS = 310000
OTP_EXPIRY_SECONDS = 300
OTP_RESEND_SECONDS = 60
OTP_MAX_ATTEMPTS = 5
LOGIN_MAX_ATTEMPTS = 5
LOGIN_LOCK_SECONDS = 300


# =========================================================
# TIME HELPERS
# =========================================================

def current_time():
    return datetime.now(IST)


def today_string():
    return current_time().strftime("%Y-%m-%d")


def unix_time():
    return int(datetime.now().timestamp())


# =========================================================
# TURSO HTTP PIPELINE
# =========================================================

def execute_turso_sql(statement, params=None):
    if not TURSO_DATABASE_URL or not TURSO_AUTH_TOKEN:
        raise Exception("Turso credentials missing")

    if params is None:
        params = []

    url = f"{TURSO_DATABASE_URL}/v2/pipeline"
    headers = {
        "Authorization": f"Bearer {TURSO_AUTH_TOKEN}",
        "Content-Type": "application/json"
    }

    formatted_params = []

    for value in params:
        if value is None:
            formatted_params.append({"type": "null"})
        elif isinstance(value, bool):
            formatted_params.append({
                "type": "integer",
                "value": "1" if value else "0"
            })
        elif isinstance(value, int):
            formatted_params.append({
                "type": "integer",
                "value": str(value)
            })
        elif isinstance(value, float):
            formatted_params.append({
                "type": "float",
                "value": str(value)
            })
        else:
            formatted_params.append({
                "type": "text",
                "value": str(value)
            })

    payload = {
        "requests": [
            {
                "type": "execute",
                "stmt": {
                    "sql": statement,
                    "args": formatted_params
                }
            },
            {"type": "close"}
        ]
    }

    response = requests.post(
        url,
        json=payload,
        headers=headers,
        timeout=15
    )
    response.raise_for_status()

    result_json = response.json()
    result = result_json["results"][0]

    if result.get("type") == "error":
        raise Exception(
            result.get("error", {}).get(
                "message", "Unknown Turso SQL error"
            )
        )

    return result["response"]["result"]


class TursoCursor:
    def __init__(self, data):
        self.cols = [
            col["name"]
            for col in data.get("cols", [])
        ]
        self.rows = data.get("rows", [])

    def fetchall(self):
        output = []

        for row in self.rows:
            item = {}
            for index, value in enumerate(row):
                name = self.cols[index]
                value_type = value.get("type")
                raw_value = value.get("value")

                if raw_value is None:
                    parsed_value = None
                elif value_type == "integer":
                    parsed_value = int(raw_value)
                elif value_type == "float":
                    parsed_value = float(raw_value)
                else:
                    parsed_value = raw_value

                item[name] = parsed_value
            output.append(item)

        return output

    def fetchone(self):
        rows = self.fetchall()
        return rows[0] if rows else None


class TursoConnection:
    def execute(self, sql, params=None):
        result = execute_turso_sql(sql, params)
        return TursoCursor(result)


def get_db():
    return TursoConnection()


# =========================================================
# SECURITY AUDIT LOGGING (TURSO-COMPATIBLE)
# =========================================================

def log_audit(action, target=None, status="success", details=None):
    """Write a security event to Turso; never store secrets or OTP/PIN values."""
    try:
        if not isinstance(action, str) or not action.strip():
            return False

        if status not in {"success", "failed", "blocked"}:
            status = "failed"

        safe_details = details if isinstance(details, dict) else {}

        get_db().execute("""
            INSERT INTO jarvis_audit_log (
                action, target, status, details, created_at
            )
            VALUES (?, ?, ?, ?, ?)
        """, (
            action.strip()[:100],
            str(target)[:500] if target is not None else None,
            status,
            json.dumps(safe_details, ensure_ascii=False)[:4000],
            current_time().isoformat()
        ))
        return True

    except Exception as error:
        # Audit failures must not break login, chat, or recovery workflows.
        print("JARVIS audit logging error:", type(error).__name__)
        return False


# =========================================================
# DATABASE INITIALIZATION
# =========================================================

def init_db():
    conn = get_db()

    # Existing tables: preserve all existing data.
    conn.execute("""
        CREATE TABLE IF NOT EXISTS personal_memory (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            memory_key TEXT UNIQUE,
            memory_value TEXT
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS conversations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT NOT NULL,
            role TEXT NOT NULL,
            message TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS api_usage (
            usage_date TEXT PRIMARY KEY,
            requests INTEGER NOT NULL DEFAULT 0,
            prompt_tokens INTEGER NOT NULL DEFAULT 0,
            completion_tokens INTEGER NOT NULL DEFAULT 0,
            total_tokens INTEGER NOT NULL DEFAULT 0
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS jarvis_security (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            pin_salt TEXT NOT NULL,
            pin_hash TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS jarvis_otp (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            code_hash TEXT NOT NULL,
            expires_at INTEGER NOT NULL,
            attempts INTEGER NOT NULL DEFAULT 0,
            last_sent_at INTEGER NOT NULL
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS jarvis_login_attempts (
            ip_key TEXT PRIMARY KEY,
            attempts INTEGER NOT NULL DEFAULT 0,
            locked_until INTEGER NOT NULL DEFAULT 0
        )
    """)

    # Additive migration only: this creates a new table and does not
    # modify or delete rows from any existing table.
    conn.execute("""
        CREATE TABLE IF NOT EXISTS jarvis_audit_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            action TEXT NOT NULL,
            target TEXT,
            status TEXT NOT NULL,
            details TEXT,
            created_at TEXT NOT NULL
        )
    """)

    print("JARVIS database initialized.")


# =========================================================
# PIN SECURITY
# =========================================================

def hash_pin(pin, salt):
    return hashlib.pbkdf2_hmac(
        "sha256",
        pin.encode("utf-8"),
        bytes.fromhex(salt),
        PIN_ITERATIONS
    ).hex()


def initialize_first_pin():
    existing = get_db().execute("""
        SELECT id FROM jarvis_security WHERE id = 1
    """).fetchone()

    if existing:
        print("JARVIS PIN already initialized.")
        return

    if not re.fullmatch(r"[0-9]{6}", INITIAL_PIN):
        raise RuntimeError(
            "First PIN setup required. Add JARVIS_PIN as a 6-digit "
            "Environment Variable in Render."
        )

    salt = secrets.token_hex(16)
    pin_hash = hash_pin(INITIAL_PIN, salt)

    get_db().execute("""
        INSERT INTO jarvis_security (
            id, pin_salt, pin_hash, created_at
        )
        VALUES (1, ?, ?, ?)
    """, (
        salt,
        pin_hash,
        current_time().isoformat()
    ))

    print("Initial JARVIS PIN securely initialized.")


def verify_pin(pin):
    row = get_db().execute("""
        SELECT pin_salt, pin_hash
        FROM jarvis_security
        WHERE id = 1
    """).fetchone()

    if not row:
        return False

    calculated = hash_pin(pin, row["pin_salt"])
    return hmac.compare_digest(calculated, row["pin_hash"])


def update_pin(new_pin):
    if not re.fullmatch(r"[0-9]{6}", new_pin):
        return False

    salt = secrets.token_hex(16)
    pin_hash = hash_pin(new_pin, salt)

    get_db().execute("""
        UPDATE jarvis_security
        SET pin_salt = ?,
            pin_hash = ?,
            created_at = ?
        WHERE id = 1
    """, (
        salt,
        pin_hash,
        current_time().isoformat()
    ))

    return True


# =========================================================
# LOGIN SECURITY
# =========================================================

def client_ip_key():
    ip = request.remote_addr or "unknown"
    return hmac.new(
        SECRET_KEY.encode("utf-8"),
        ip.encode("utf-8"),
        hashlib.sha256
    ).hexdigest()


def login_lock_status():
    row = get_db().execute("""
        SELECT attempts, locked_until
        FROM jarvis_login_attempts
        WHERE ip_key = ?
    """, (client_ip_key(),)).fetchone()

    if not row:
        return False, 0

    remaining = int(row["locked_until"]) - unix_time()
    return remaining > 0, max(0, remaining)


def record_failed_login():
    key = client_ip_key()
    row = get_db().execute("""
        SELECT attempts
        FROM jarvis_login_attempts
        WHERE ip_key = ?
    """, (key,)).fetchone()

    attempts = (int(row["attempts"]) if row else 0) + 1
    locked_until = 0

    if attempts >= LOGIN_MAX_ATTEMPTS:
        locked_until = unix_time() + LOGIN_LOCK_SECONDS
        attempts = 0

    get_db().execute("""
        INSERT INTO jarvis_login_attempts (
            ip_key, attempts, locked_until
        )
        VALUES (?, ?, ?)
        ON CONFLICT(ip_key)
        DO UPDATE SET
            attempts = excluded.attempts,
            locked_until = excluded.locked_until
    """, (key, attempts, locked_until))


def clear_login_attempts():
    get_db().execute("""
        DELETE FROM jarvis_login_attempts
        WHERE ip_key = ?
    """, (client_ip_key(),))


def login_required(function):
    @wraps(function)
    def wrapper(*args, **kwargs):
        if not session.get("jarvis_authenticated"):
            return redirect(url_for("login_page"))
        return function(*args, **kwargs)
    return wrapper


# =========================================================
# BREVO OTP SECURITY
# =========================================================

def otp_digest(code):
    return hmac.new(
        SECRET_KEY.encode("utf-8"),
        code.encode("utf-8"),
        hashlib.sha256
    ).hexdigest()


def send_recovery_email(code):
    if not BREVO_API_KEY:
        raise Exception("BREVO_API_KEY is missing")
    if not BREVO_SENDER_EMAIL:
        raise Exception("BREVO_SENDER_EMAIL is missing")
    if not BREVO_SENDER_NAME:
        raise Exception("BREVO_SENDER_NAME is missing")
    if not JARVIS_RECOVERY_EMAIL:
        raise Exception("Recovery email is missing")

    headers = {
        "accept": "application/json",
        "api-key": BREVO_API_KEY,
        "content-type": "application/json"
    }

    payload = {
        "sender": {
            "name": BREVO_SENDER_NAME,
            "email": BREVO_SENDER_EMAIL
        },
        "to": [{"email": JARVIS_RECOVERY_EMAIL}],
        "subject": "JARVIS PIN Reset OTP",
        "textContent": (
            "Your JARVIS PIN reset verification code is:\n\n"
            f"{code}\n\n"
            "This code expires in 5 minutes and can only be used once.\n"
            "If you did not request this, ignore this email."
        )
    }

    response = requests.post(
        BREVO_API_URL,
        headers=headers,
        json=payload,
        timeout=20
    )

    if not response.ok:
        print(
            "JARVIS Brevo API Error:",
            response.status_code,
            response.text[:500]
        )
        response.raise_for_status()

    print("JARVIS recovery email accepted by Brevo.")


def create_and_send_otp():
    now = unix_time()

    existing = get_db().execute("""
        SELECT last_sent_at
        FROM jarvis_otp
        WHERE id = 1
    """).fetchone()

    if existing:
        elapsed = now - int(existing["last_sent_at"])
        if elapsed < OTP_RESEND_SECONDS:
            return False, "Please wait before requesting another OTP."

    code = f"{secrets.randbelow(1000000):06d}"

    get_db().execute("""
        INSERT INTO jarvis_otp (
            id, code_hash, expires_at, attempts, last_sent_at
        )
        VALUES (1, ?, ?, 0, ?)
        ON CONFLICT(id)
        DO UPDATE SET
            code_hash = excluded.code_hash,
            expires_at = excluded.expires_at,
            attempts = 0,
            last_sent_at = excluded.last_sent_at
    """, (
        otp_digest(code),
        now + OTP_EXPIRY_SECONDS,
        now
    ))

    try:
        send_recovery_email(code)
        return True, "OTP email accepted by Brevo. Check your inbox."
    except Exception as error:
        print(
            "JARVIS Brevo Email Error:",
            type(error).__name__,
            str(error)
        )
        return False, "Email delivery failed. Check Brevo settings."


def verify_otp_code(code):
    if not re.fullmatch(r"[0-9]{6}", code):
        return False

    row = get_db().execute("""
        SELECT code_hash, expires_at, attempts
        FROM jarvis_otp
        WHERE id = 1
    """).fetchone()

    if not row:
        return False

    now = unix_time()

    if now > int(row["expires_at"]):
        get_db().execute("DELETE FROM jarvis_otp WHERE id = 1")
        return False

    if int(row["attempts"]) >= OTP_MAX_ATTEMPTS:
        get_db().execute("DELETE FROM jarvis_otp WHERE id = 1")
        return False

    calculated = otp_digest(code)

    if not hmac.compare_digest(calculated, row["code_hash"]):
        get_db().execute("""
            UPDATE jarvis_otp
            SET attempts = attempts + 1
            WHERE id = 1
        """)
        return False

    # One-time use.
    get_db().execute("DELETE FROM jarvis_otp WHERE id = 1")
    return True


# =========================================================
# LOGIN PAGE
# =========================================================

LOGIN_PAGE = """
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>JARVIS Secure Login</title>
<style>
* { box-sizing: border-box; }
body {
    margin: 0; min-height: 100vh; display: flex;
    justify-content: center; align-items: center;
    background: #070b16; color: #eaf5ff;
    font-family: Arial, sans-serif;
}
.container {
    width: 92%; max-width: 390px; padding: 30px;
    border: 1px solid #174b68; border-radius: 18px;
    background: #101a2b; box-shadow: 0 0 35px #006b9c35;
}
h1 { text-align: center; color: #36caff; letter-spacing: 5px; }
.subtitle { text-align: center; color: #9bb4c8; margin-bottom: 28px; }
input {
    width: 100%; padding: 14px; margin: 9px 0;
    border: 1px solid #31516a; border-radius: 9px;
    outline: none; background: #07111f; color: white;
    font-size: 17px; text-align: center; letter-spacing: 5px;
}
button {
    width: 100%; padding: 13px; margin-top: 12px;
    border: none; border-radius: 9px; background: #08a9e8;
    color: white; font-size: 16px; font-weight: bold; cursor: pointer;
}
button:hover { background: #008ac5; }
.secondary { background: #253b52; }
.link { display: block; text-align: center; color: #42caff; margin-top: 18px; cursor: pointer; }
.hidden { display: none; }
#status {
    min-height: 24px; text-align: center; color: #ffc66d;
    margin-top: 15px; font-size: 14px; line-height: 1.5;
}
</style>
</head>
<body>
<div class="container">
    <h1>JARVIS</h1>
    <p class="subtitle">SECURE ACCESS SYSTEM</p>
    <div id="loginBox">
        <h3 style="text-align:center">Enter Your PIN</h3>
        <input id="loginPin" type="password" inputmode="numeric" maxlength="6" placeholder="6-Digit PIN" autocomplete="current-password">
        <button onclick="login()">UNLOCK JARVIS</button>
        <span class="link" onclick="showForgot()">Forgot PIN?</span>
    </div>
    <div id="forgotBox" class="hidden">
        <h3 style="text-align:center">Reset PIN</h3>
        <p style="color:#9bb4c8;text-align:center">Request a recovery OTP through your recovery email.</p>
        <button onclick="sendOtp()">SEND OTP TO EMAIL</button>
        <input id="otp" inputmode="numeric" maxlength="6" placeholder="Enter OTP">
        <button onclick="verifyOtp()">VERIFY OTP</button>
        <div id="resetBox" class="hidden">
            <input id="newPin" type="password" inputmode="numeric" maxlength="6" placeholder="New 6-Digit PIN" autocomplete="new-password">
            <input id="confirmPin" type="password" inputmode="numeric" maxlength="6" placeholder="Confirm New PIN" autocomplete="new-password">
            <button onclick="resetPin()">SAVE NEW PIN</button>
        </div>
        <span class="link" onclick="showLogin()">Back to Login</span>
    </div>
    <div id="status"></div>
</div>
<script>
const statusBox = document.getElementById("status");
function showMessage(message) { statusBox.textContent = message; }
function showForgot() {
    document.getElementById("loginBox").classList.add("hidden");
    document.getElementById("forgotBox").classList.remove("hidden");
    showMessage("");
}
function showLogin() {
    document.getElementById("forgotBox").classList.add("hidden");
    document.getElementById("loginBox").classList.remove("hidden");
    document.getElementById("resetBox").classList.add("hidden");
    showMessage("");
}
async function postData(url, data = {}) {
    const response = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(data)
    });
    return await response.json();
}
async function login() {
    const pin = document.getElementById("loginPin").value;
    if (!/^[0-9]{6}$/.test(pin)) { showMessage("Enter a valid 6-digit PIN."); return; }
    try {
        const result = await postData("/auth/login", {pin});
        if (result.success) { window.location.href = "/"; return; }
        showMessage(result.message || "Incorrect PIN.");
    } catch (error) { showMessage("Connection problem. Please try again."); }
}
async function sendOtp() {
    try {
        const result = await postData("/auth/forgot");
        showMessage(result.message || "Request processed.");
    } catch (error) { showMessage("Could not send OTP. Please try again."); }
}
async function verifyOtp() {
    const otp = document.getElementById("otp").value;
    if (!/^[0-9]{6}$/.test(otp)) { showMessage("Enter the 6-digit OTP."); return; }
    try {
        const result = await postData("/auth/verify-otp", {otp});
        if (result.success) {
            document.getElementById("resetBox").classList.remove("hidden");
            showMessage("OTP verified. Enter your new PIN.");
        } else { showMessage(result.message || "Invalid or expired OTP."); }
    } catch (error) { showMessage("Verification failed. Try again."); }
}
async function resetPin() {
    const pin = document.getElementById("newPin").value;
    const confirm = document.getElementById("confirmPin").value;
    if (!/^[0-9]{6}$/.test(pin)) { showMessage("New PIN must contain exactly 6 digits."); return; }
    if (pin !== confirm) { showMessage("PINs do not match."); return; }
    try {
        const result = await postData("/auth/reset-pin", {pin});
        if (result.success) {
            document.getElementById("loginPin").value = "";
            document.getElementById("newPin").value = "";
            document.getElementById("confirmPin").value = "";
            showLogin();
            showMessage("PIN updated successfully. Please log in.");
        } else { showMessage(result.message || "PIN reset failed."); }
    } catch (error) { showMessage("Could not reset PIN. Try again."); }
}
document.getElementById("loginPin").addEventListener("keydown", function(event) {
    if (event.key === "Enter") login();
});
</script>
</body>
</html>
"""


@app.route("/login")
def login_page():
    if session.get("jarvis_authenticated"):
        return redirect(url_for("index"))
    return render_template_string(LOGIN_PAGE)


# =========================================================
# AUTHENTICATION ROUTES
# =========================================================

@app.route("/auth/status")
def auth_status():
    return jsonify({
        "authenticated": bool(session.get("jarvis_authenticated")),
        "recovery_enabled": bool(
            BREVO_API_KEY and BREVO_SENDER_EMAIL
            and BREVO_SENDER_NAME and JARVIS_RECOVERY_EMAIL
        )
    })


@app.route("/auth/login", methods=["POST"])
def auth_login():
    data = request.get_json(silent=True) or {}
    pin = str(data.get("pin", "")).strip()

    if not re.fullmatch(r"[0-9]{6}", pin):
        log_audit("login", status="blocked", details={"reason": "invalid_pin_format"})
        return jsonify({
            "success": False,
            "message": "Enter a valid 6-digit PIN."
        }), 400

    try:
        locked, remaining = login_lock_status()
        if locked:
            log_audit("login", status="blocked", details={"reason": "rate_limited"})
            return jsonify({
                "success": False,
                "message": f"Too many attempts. Try again in {remaining} seconds."
            }), 429

        if verify_pin(pin):
            clear_login_attempts()
            session.clear()
            session.permanent = True
            session["jarvis_authenticated"] = True
            session["jarvis_session_id"] = secrets.token_urlsafe(32)
            log_audit("login", status="success", details={"method": "pin"})
            return jsonify({"success": True, "message": "Login successful."})

        record_failed_login()
        log_audit("login", status="failed", details={"reason": "incorrect_pin"})
        return jsonify({"success": False, "message": "Incorrect PIN."}), 401

    except Exception:
        print("Login verification failed.")
        log_audit("login", status="failed", details={"reason": "service_error"})
        return jsonify({
            "success": False,
            "message": "Login service temporarily unavailable."
        }), 500


@app.route("/auth/logout", methods=["POST"])
def auth_logout():
    was_authenticated = bool(session.get("jarvis_authenticated"))
    session.clear()
    if was_authenticated:
        log_audit("logout", status="success")
    return jsonify({"success": True})


@app.route("/auth/forgot", methods=["POST"])
def auth_forgot():
    # A previous OTP verification must not authorize a later reset request.
    session.pop("pin_reset_authorized_until", None)
    try:
        success, message = create_and_send_otp()
        log_audit(
            "otp_request",
            status="success" if success else "failed",
            details={"reason": "sent" if success else "not_sent"}
        )
        if success:
            return jsonify({"success": True, "message": message})
        return jsonify({"success": False, "message": message}), (
            429 if "wait" in message.lower() else 503
        )
    except Exception:
        print("Forgot PIN request failed.")
        log_audit("otp_request", status="failed", details={"reason": "service_error"})
        return jsonify({
            "success": False,
            "message": "Recovery service temporarily unavailable."
        }), 500


@app.route("/auth/verify-otp", methods=["POST"])
def auth_verify_otp():
    data = request.get_json(silent=True) or {}
    otp = str(data.get("otp", "")).strip()

    # Clear any old authorization before checking this OTP.
    session.pop("pin_reset_authorized_until", None)

    try:
        if verify_otp_code(otp):
            session["pin_reset_authorized_until"] = unix_time() + 300
            log_audit("otp_verify", status="success")
            return jsonify({"success": True, "message": "OTP verified."})

        log_audit("otp_verify", status="failed", details={"reason": "invalid_or_expired"})
        return jsonify({
            "success": False,
            "message": "Invalid or expired OTP."
        }), 400

    except Exception:
        print("OTP verification failed.")
        log_audit("otp_verify", status="failed", details={"reason": "service_error"})
        return jsonify({
            "success": False,
            "message": "OTP verification service unavailable."
        }), 500


@app.route("/auth/reset-pin", methods=["POST"])
def auth_reset_pin():
    data = request.get_json(silent=True) or {}
    new_pin = str(data.get("pin", "")).strip()
    allowed_until = int(session.get("pin_reset_authorized_until", 0))

    if unix_time() > allowed_until:
        session.pop("pin_reset_authorized_until", None)
        log_audit("pin_reset", status="blocked", details={"reason": "otp_authorization_expired"})
        return jsonify({
            "success": False,
            "message": "OTP verification expired. Request a new OTP."
        }), 401

    if not re.fullmatch(r"[0-9]{6}", new_pin):
        log_audit("pin_reset", status="blocked", details={"reason": "invalid_pin_format"})
        return jsonify({
            "success": False,
            "message": "PIN must contain exactly 6 digits."
        }), 400

    try:
        if not update_pin(new_pin):
            log_audit("pin_reset", status="failed", details={"reason": "update_failed"})
            return jsonify({"success": False, "message": "PIN update failed."}), 500

        session.clear()
        log_audit("pin_reset", status="success")
        return jsonify({"success": True, "message": "PIN updated successfully."})

    except Exception:
        print("PIN update failed.")
        log_audit("pin_reset", status="failed", details={"reason": "service_error"})
        return jsonify({"success": False, "message": "Could not update PIN."}), 500


# =========================================================
# GLOBAL MEMORY SYSTEM
# =========================================================

def get_memory_columns():
    rows = get_db().execute(
        "PRAGMA table_info(personal_memory)"
    ).fetchall()
    return {row["name"]: row for row in rows}


def save_memory(key, value):
    try:
        columns = get_memory_columns()
        if "memory_key" not in columns or "memory_value" not in columns:
            raise Exception("Unexpected personal_memory schema")

        names = []
        values = []
        if "session_id" in columns:
            names.append("session_id")
            values.append("shared")

        names.extend(["memory_key", "memory_value"])
        values.extend([key, value])

        if "updated_at" in columns:
            names.append("updated_at")
            values.append(current_time().isoformat())

        placeholders = ", ".join(["?"] * len(values))
        column_sql = ", ".join(names)
        updates = ["memory_value = excluded.memory_value"]

        if "session_id" in columns:
            updates.append("session_id = excluded.session_id")
        if "updated_at" in columns:
            updates.append("updated_at = excluded.updated_at")

        update_sql = ", ".join(updates)
        sql = f"""
            INSERT INTO personal_memory ({column_sql})
            VALUES ({placeholders})
            ON CONFLICT DO UPDATE SET {update_sql}
        """
        get_db().execute(sql, values)
        return True

    except Exception as error:
        print("Memory save error:", error)
        return False


def get_memories():
    try:
        columns = get_memory_columns()
        if not columns:
            raise Exception("personal_memory table not found")

        rows = get_db().execute("""
            SELECT memory_key, memory_value
            FROM personal_memory
            ORDER BY rowid ASC
        """).fetchall()

        memories = {}
        for row in rows:
            if row.get("memory_key"):
                memories[row["memory_key"]] = row.get("memory_value")
        return memories

    except Exception as error:
        print("Memory retrieval error:", error)
        return {}


# =========================================================
# PREFERENCE EXTRACTION
# =========================================================

PREFERENCE_CATEGORIES = {
    "movie": "favorite_movie",
    "actor": "favorite_actor",
    "bike": "favorite_bike",
    "car": "favorite_car",
    "colour": "favorite_colour",
    "color": "favorite_colour",
    "food": "favorite_food",
    "phone": "favorite_phone",
    "game": "favorite_game",
    "sport": "favorite_sport",
    "team": "favorite_team"
}


def extract_preference(message):
    pattern = (
        r"\bmy\s+"
        r"(?:favorite|favourite|fav|favoutre|favourtie)\s+"
        r"(movie|actor|bike|car|colour|color|food|phone|game|sport|team)"
        r"\s*(?:is|=|:)\s*(.+?)\s*[.!?]*$"
    )
    match = re.search(pattern, message, re.IGNORECASE)
    if match:
        category = match.group(1).lower()
        value = match.group(2).strip()
        key = PREFERENCE_CATEGORIES.get(category)
        if key and value:
            return key, value

    pattern_without_is = (
        r"\bmy\s+"
        r"(?:favorite|favourite|fav|favoutre|favourtie)\s+"
        r"(movie|actor|bike|car|colour|color|food|phone|game|sport|team)"
        r"\s+([a-zA-Z0-9][a-zA-Z0-9\s'-]*)$"
    )
    match = re.search(pattern_without_is, message, re.IGNORECASE)
    if match:
        category = match.group(1).lower()
        value = match.group(2).strip()
        key = PREFERENCE_CATEGORIES.get(category)
        if key and value:
            return key, value

    name_match = re.search(
        r"\bmy name is\s+(.+?)\s*[.!?]*$",
        message,
        re.IGNORECASE
    )
    if name_match:
        value = name_match.group(1).strip()
        if value:
            return "user_name", value

    return None


def migrate_legacy_memories():
    old_memories = get_memories()
    for old_key, old_value in old_memories.items():
        if not old_value:
            continue
        if old_key.startswith(("pref_", "memory_")):
            extracted = extract_preference(str(old_value))
            if extracted:
                key, value = extracted
                save_memory(key, value)


def preference_question(message):
    pattern = (
        r"\b(?:what(?:'s|s)?|what\s+is|tell me)\s+"
        r"(?:my\s+)?"
        r"(?:favorite|favourite|fav|favoutre|favourtie)\s+"
        r"(movie|actor|bike|car|colour|color|food|phone|game|sport|team)\b"
    )
    match = re.search(pattern, message, re.IGNORECASE)
    if match:
        category = match.group(1).lower()
        return PREFERENCE_CATEGORIES.get(category)
    return None


def build_memory_context():
    memories = get_memories()
    if not memories:
        return "No saved memories yet."
    return "\n".join(
        f"- {key}: {value}"
        for key, value in memories.items()
    )


# =========================================================
# CONVERSATION HISTORY
# =========================================================

def get_session_id():
    session.permanent = True
    if "jarvis_session_id" not in session:
        session["jarvis_session_id"] = secrets.token_urlsafe(32)
    return session["jarvis_session_id"]


def save_message(session_id, role, message):
    try:
        get_db().execute("""
            INSERT INTO conversations (
                session_id, role, message, created_at
            )
            VALUES (?, ?, ?, ?)
        """, (
            session_id,
            role,
            message,
            current_time().isoformat()
        ))

        get_db().execute("""
            DELETE FROM conversations
            WHERE session_id = ?
            AND id NOT IN (
                SELECT id
                FROM conversations
                WHERE session_id = ?
                ORDER BY id DESC
                LIMIT 20
            )
        """, (session_id, session_id))

    except Exception as error:
        print("Conversation save error:", error)


def get_history(session_id):
    try:
        rows = get_db().execute("""
            SELECT role, message
            FROM conversations
            WHERE session_id = ?
            ORDER BY id DESC
            LIMIT 20
        """, (session_id,)).fetchall()
        rows.reverse()
        return [
            {"role": row["role"], "content": row["message"]}
            for row in rows
        ]
    except Exception as error:
        print("History error:", error)
        return []


# =========================================================
# SAFE CALCULATOR
# =========================================================

BINARY_OPERATORS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow
}

UNARY_OPERATORS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg
}


def safe_calculate(expression):
    expression = expression.replace("×", "*")
    expression = expression.replace("÷", "/")
    expression = expression.replace(",", "")

    if not re.fullmatch(r"[0-9+\-*/().%\s]+", expression):
        raise ValueError("Invalid calculation")

    tree = ast.parse(expression, mode="eval")

    def evaluate(node):
        if isinstance(node, ast.Expression):
            return evaluate(node.body)
        if isinstance(node, ast.Constant):
            if type(node.value) in (int, float):
                return node.value
            raise ValueError("Invalid number")
        if isinstance(node, ast.BinOp):
            operator_type = type(node.op)
            if operator_type not in BINARY_OPERATORS:
                raise ValueError("Unsupported operator")
            left = evaluate(node.left)
            right = evaluate(node.right)
            if operator_type is ast.Pow and abs(right) > 100:
                raise ValueError("Power too large")
            result = BINARY_OPERATORS[operator_type](left, right)
            if abs(result) > 1e100:
                raise ValueError("Result too large")
            return result
        if isinstance(node, ast.UnaryOp):
            operator_type = type(node.op)
            if operator_type not in UNARY_OPERATORS:
                raise ValueError("Unsupported operator")
            return UNARY_OPERATORS[operator_type](evaluate(node.operand))
        raise ValueError("Invalid expression")

    return evaluate(tree)


def calculator_command(message):
    text = message.strip()
    prefixes = ["calculate ", "calculator ", "what is ", "what's "]
    lower = text.lower()
    for prefix in prefixes:
        if lower.startswith(prefix):
            text = text[len(prefix):].strip()
            break

    if not re.search(r"\d", text):
        return None
    if not re.fullmatch(r"[0-9+\-*/().%×÷,\s]+", text):
        return None

    try:
        result = safe_calculate(text)
        return f"Answer: {result}"
    except Exception:
        return None


# =========================================================
# LOCAL COMMANDS
# =========================================================

def local_command(message):
    text = message.strip().lower()

    if text in ["hi", "hello", "hey", "vanakkam"]:
        return "Vanakkam Boss! How can I help you today?"

    if any(x in text for x in ["who are you", "your name", "introduce yourself"]):
        return "I am JARVIS, your personal AI assistant, Boss."

    if any(x in text for x in ["my name", "who am i"]):
        memories = get_memories()
        name = memories.get("user_name")
        if name:
            return f"Your name is {name}, Boss."
        return "You haven't told me your name yet, Boss."

    if "time" in text:
        return "Current time is " + current_time().strftime("%I:%M %p") + ", Boss."

    if "date" in text or "today" in text:
        return "Today's date is " + current_time().strftime("%d-%m-%Y") + ", Boss."

    if text in ["help", "commands", "what can you do"]:
        return (
            "Boss, I can chat with you, remember your preferences, "
            "calculate numbers, tell time and date, and continue "
            "your conversation history."
        )

    return None


# =========================================================
# API USAGE TRACKING
# =========================================================

def record_usage(prompt_tokens, completion_tokens, total_tokens):
    try:
        get_db().execute("""
            INSERT INTO api_usage (
                usage_date, requests, prompt_tokens,
                completion_tokens, total_tokens
            )
            VALUES (?, 1, ?, ?, ?)
            ON CONFLICT(usage_date)
            DO UPDATE SET
                requests = requests + 1,
                prompt_tokens = prompt_tokens + excluded.prompt_tokens,
                completion_tokens = completion_tokens + excluded.completion_tokens,
                total_tokens = total_tokens + excluded.total_tokens
        """, (
            today_string(), prompt_tokens,
            completion_tokens, total_tokens
        ))
    except Exception as error:
        print("Usage tracking error:", error)


def get_today_usage():
    row = get_db().execute("""
        SELECT requests, prompt_tokens, completion_tokens, total_tokens
        FROM api_usage
        WHERE usage_date = ?
    """, (today_string(),)).fetchone()

    if not row:
        return {
            "requests": 0,
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0
        }
    return row


# =========================================================
# GROQ AI
# =========================================================

def ask_groq(user_message, session_id):
    if not GROQ_API_KEY:
        raise Exception("GROQ_API_KEY is missing")

    history = get_history(session_id)
    if (
        history
        and history[-1]["role"] == "user"
        and history[-1]["content"] == user_message
    ):
        history.pop()

    memory_context = build_memory_context()
    system_prompt = (
        "You are JARVIS, a friendly personal AI assistant.\n"
        "Address the user as Boss.\n"
        "Speak in a natural mix of English, Tamil and Tanglish.\n"
        "You have access to the user's permanent shared memory.\n"
        "Use stored facts accurately. Never invent personal facts.\n"
        "If a fact is not stored, honestly say you do not know.\n\n"
        "Permanent shared memories:\n"
        f"{memory_context}"
    )

    messages = [{"role": "system", "content": system_prompt}]
    for item in history:
        if item["role"] in ["user", "assistant"]:
            messages.append({
                "role": item["role"],
                "content": item["content"]
            })
    messages.append({"role": "user", "content": user_message})

    headers = {
        "Authorization": f"Bearer {GROQ_API_KEY}",
        "Content-Type": "application/json"
    }
    payload = {
        "model": GROQ_MODEL,
        "messages": messages,
        "temperature": 0.7,
        "max_tokens": 700
    }

    response = requests.post(
        GROQ_URL,
        headers=headers,
        json=payload,
        timeout=45
    )
    response.raise_for_status()
    result = response.json()
    reply = result["choices"][0]["message"]["content"]
    usage = result.get("usage", {})

    prompt_tokens = int(usage.get("prompt_tokens", 0))
    completion_tokens = int(usage.get("completion_tokens", 0))
    total_tokens = int(usage.get(
        "total_tokens", prompt_tokens + completion_tokens
    ))

    record_usage(prompt_tokens, completion_tokens, total_tokens)
    return reply


# =========================================================
# FLASK ROUTES
# =========================================================

@app.route("/")
@login_required
def index():
    get_session_id()
    return render_template("index.html")


@app.route("/health")
def health():
    try:
        result = get_db().execute("SELECT 1 AS ok").fetchone()
        if not result or result.get("ok") != 1:
            raise Exception("Database test failed")

        return jsonify({
            "status": "healthy",
            "database": "Turso connected",
            "ai": "Groq configured" if GROQ_API_KEY else "Groq API key missing",
            "memory": "Global shared memory enabled",
            "history": "Enabled",
            "authentication": "Enabled",
            "audit_log": "Enabled",
            "email": (
                "Brevo configured"
                if BREVO_API_KEY and BREVO_SENDER_EMAIL and JARVIS_RECOVERY_EMAIL
                else "Brevo not configured"
            )
        })
    except Exception:
        return jsonify({
            "status": "unhealthy",
            "database": "Connection failed"
        }), 500


@app.route("/usage")
@login_required
def usage():
    try:
        data = get_today_usage()
        requests_used = data["requests"]
        tokens_used = data["total_tokens"]
        percentage = (
            round((tokens_used / TOKEN_LIMIT) * 100, 2)
            if TOKEN_LIMIT > 0 else 0
        )

        return jsonify({
            "date": today_string(),
            "requests": requests_used,
            "request_limit": REQUEST_LIMIT,
            "remaining_requests": max(0, REQUEST_LIMIT - requests_used),
            "prompt_tokens": data["prompt_tokens"],
            "completion_tokens": data["completion_tokens"],
            "total_tokens": tokens_used,
            "token_limit": TOKEN_LIMIT,
            "remaining_tokens": max(0, TOKEN_LIMIT - tokens_used),
            "token_percentage": percentage
        })
    except Exception:
        return jsonify({"error": "Usage information unavailable."}), 500


@app.route("/chat", methods=["POST"])
@login_required
def chat():
    data = request.get_json(silent=True) or {}
    user_message = str(data.get("message", "")).strip()

    if not user_message:
        return jsonify({"reply": "Please type a message, Boss."})
    if len(user_message) > 10000:
        return jsonify({"reply": "Message is too long, Boss."}), 400

    session_id = get_session_id()
    save_message(session_id, "user", user_message)

    # 1. Save a specific preference.
    extracted = extract_preference(user_message)
    if extracted:
        key, value = extracted
        if save_memory(key, value):
            category = key.replace("favorite_", "").replace("_", " ")
            reply = (
                f"Got it Boss! I saved your {category} "
                f"as {value}. I'll remember it across your devices."
            )
            save_message(session_id, "assistant", reply)
            log_audit("memory_save", target=key, status="success")
            return jsonify({"reply": reply})

        log_audit("memory_save", target=key, status="failed")
        return jsonify({
            "reply": "Boss, I couldn't save that memory. Please try again."
        }), 500

    # 2. Answer favourite questions directly from Turso.
    requested_key = preference_question(user_message)
    if requested_key:
        memories = get_memories()
        value = memories.get(requested_key)
        category = requested_key.replace("favorite_", "").replace("_", " ")
        if value:
            reply = f"Your favourite {category} is {value}, Boss."
        else:
            reply = f"Boss, you haven't told me your favourite {category} yet."
        save_message(session_id, "assistant", reply)
        return jsonify({"reply": reply})

    # 3. Safe calculator.
    calculation = calculator_command(user_message)
    if calculation:
        save_message(session_id, "assistant", calculation)
        return jsonify({"reply": calculation})

    # 4. Local commands.
    local_reply = local_command(user_message)
    if local_reply:
        save_message(session_id, "assistant", local_reply)
        return jsonify({"reply": local_reply})

    # 5. Groq AI.
    try:
        reply = ask_groq(user_message, session_id)
        save_message(session_id, "assistant", reply)
        return jsonify({"reply": reply})
    except Exception as error:
        print("Groq request failed:", type(error).__name__)
        reply = (
            "Sorry Boss, AI connection-la problem irukku. "
            "Konjam neram kazhithu try pannunga."
        )
        save_message(session_id, "assistant", reply)
        return jsonify({"reply": reply})


# =========================================================
# STARTUP
# =========================================================

init_db()
initialize_first_pin()
migrate_legacy_memories()


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
