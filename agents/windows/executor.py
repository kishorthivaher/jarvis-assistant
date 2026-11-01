"""Constrained Windows operation executor for the JARVIS device agent.

Only a tiny local app-ID allowlist is executable. No shell, arbitrary paths,
PowerShell, scripts, file browsing, or destructive operations are supported.
Remote callers must pass the server relay flags, owner approval, capability grant,
expiry/lease checks, and local opt-in before reaching this executor.
"""
import os
import platform
import subprocess

from device_control.permissions import validate_operation


APP_ALLOWLIST = {
    "notepad": ("Notepad", "notepad.exe"),
    "calculator": ("Calculator", "calc.exe"),
    "paint": ("Paint", "mspaint.exe"),
}


def _windows_system_executable(executable):
    """Resolve an allowlisted executable inside Windows System32 only."""
    if platform.system() != "Windows":
        raise RuntimeError("Windows operation executor must run on Windows.")
    system_root = os.environ.get("SystemRoot", r"C:\Windows")
    system32 = os.path.realpath(os.path.join(system_root, "System32"))
    candidate = os.path.realpath(os.path.join(system32, executable))
    if os.path.commonpath([system32, candidate]).casefold() != system32.casefold():
        raise RuntimeError("Executable escaped the Windows system directory.")
    return candidate


def list_allowed_apps():
    """Return only app identifiers that the agent can launch."""
    return [
        {"app_id": app_id, "name": label}
        for app_id, (label, _executable) in sorted(APP_ALLOWLIST.items())
    ]


def execute_operation(action, arguments):
    """Execute one locally allowlisted, non-sensitive operation.

    Remote callers must still pass server-side owner approval, a capability
    grant, expiry checks, and agent-side validation before calling this API.
    """
    valid, reason = validate_operation("windows", action, arguments)
    if not valid:
        return {"ok": False, "code": reason}

    if action == "device.status":
        return {
            "ok": True,
            "code": "device_status",
            "data": {
                "platform": "windows",
                "hostname": platform.node()[:80],
                "release": platform.release()[:40],
            },
        }

    if action == "apps.list":
        return {"ok": True, "code": "apps_list", "data": list_allowed_apps()}

    if action == "apps.launch":
        app_id = arguments["app_id"]
        app = APP_ALLOWLIST.get(app_id)
        if not app:
            return {"ok": False, "code": "app_not_allowlisted"}
        try:
            executable = _windows_system_executable(app[1])
            subprocess.Popen(
                [executable],
                shell=False,
                close_fds=True,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
            )
        except (OSError, RuntimeError):
            return {"ok": False, "code": "app_launch_failed"}
        return {"ok": True, "code": "app_launched", "data": {"app_id": app_id}}

    # All other actions, including screenshots, lock/sleep/restart/shutdown,
    # media, and volume operations, remain unsupported in this first executor.
    return {"ok": False, "code": "executor_action_not_implemented"}
