"""Platform-scoped allowlist for JARVIS device operations.

This module authorizes operation names only. It does not execute commands,
interpret shell strings, or grant access to arbitrary files or processes.
"""

WINDOWS_ACTIONS = frozenset({
    "device.status",
    "apps.list",
    "apps.launch",
    "volume.set",
    "media.play_pause",
    "media.next",
    "media.previous",
    "screenshot.capture",
    "system.lock",
    "system.sleep",
    "system.restart",
    "system.shutdown",
})

ANDROID_ACTIONS = frozenset({
    "device.status",
    "apps.list",
    "apps.launch",
    "volume.set",
    "media.play_pause",
    "media.next",
    "media.previous",
    "notifications.list",
})

# These actions always need a fresh, explicit owner confirmation, even when
# the device has the relevant capability enabled.
CONFIRMATION_REQUIRED = frozenset({
    "screenshot.capture",
    "notifications.list",
    "system.lock",
    "system.sleep",
    "system.restart",
    "system.shutdown",
})

# App launch is intentionally limited to an agent-maintained app identifier
# allowlist. The server never accepts executable paths or shell fragments.
ARGUMENT_RULES = {
    "device.status": frozenset(),
    "apps.list": frozenset(),
    "apps.launch": frozenset({"app_id"}),
    "volume.set": frozenset({"level"}),
    "media.play_pause": frozenset(),
    "media.next": frozenset(),
    "media.previous": frozenset(),
    "screenshot.capture": frozenset(),
    "system.lock": frozenset(),
    "system.sleep": frozenset(),
    "system.restart": frozenset(),
    "system.shutdown": frozenset(),
    "notifications.list": frozenset(),
}


def supported_actions(platform):
    """Return the immutable action allowlist for a supported platform."""
    platform = str(platform).strip().lower()
    if platform == "windows":
        return WINDOWS_ACTIONS
    if platform == "android":
        return ANDROID_ACTIONS
    return frozenset()


def validate_operation(platform, action, arguments):
    """Validate a structured operation without ever parsing shell commands.

    Returns (allowed, reason). Extra arguments are rejected to prevent
    smuggling executable paths, scripts, or undocumented parameters.
    """
    action = action if isinstance(action, str) else ""
    if action not in supported_actions(platform):
        return False, "operation_not_supported"

    if not isinstance(arguments, dict):
        return False, "invalid_arguments"

    expected = ARGUMENT_RULES[action]
    if frozenset(arguments.keys()) != expected:
        return False, "invalid_arguments"

    if action == "apps.launch":
        app_id = arguments.get("app_id")
        if not isinstance(app_id, str) or not app_id or len(app_id) > 100:
            return False, "invalid_app_id"

    if action == "volume.set":
        level = arguments.get("level")
        if type(level) is not int or not 0 <= level <= 100:
            return False, "invalid_volume_level"

    return True, "ok"


def requires_owner_confirmation(action):
    """Return True for operations that need a fresh owner approval."""
    return action in CONFIRMATION_REQUIRED
