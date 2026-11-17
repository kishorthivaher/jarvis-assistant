"""Shared JARVIS release-version rules.

Version format: MAJOR.MINOR.PATCH.
Within a minor series, PATCH advances through 10; the next release rolls
forward to the next MINOR and starts at patch 1 (1.1.10 -> 1.2.1).
Android versionCode is a monotonically increasing integer using
MAJOR*10000 + MINOR*100 + PATCH.
"""
import re

_VERSION_RE = re.compile(r"^(0|[1-9][0-9]*)\\.(0|[1-9][0-9]*)\\.(0|[1-9][0-9]*)$")


def parse_version(value):
    if not isinstance(value, str):
        raise ValueError("Version must be a string.")
    match = _VERSION_RE.fullmatch(value.strip())
    if not match:
        raise ValueError("Version must use MAJOR.MINOR.PATCH format.")
    major, minor, patch = (int(part) for part in match.groups())
    if major > 9999 or minor > 99 or patch > 99:
        raise ValueError("Version component exceeds the supported range.")
    return major, minor, patch


def version_code(value):
    major, minor, patch = parse_version(value)
    return major * 10000 + minor * 100 + patch


def next_version(value):
    major, minor, patch = parse_version(value)
    if patch < 10:
        patch += 1
    else:
        minor += 1
        patch = 1
    if minor > 99:
        major += 1
        minor = 1
        patch = 1
    if major > 9999:
        raise ValueError("Major version limit reached.")
    return f"{major}.{minor}.{patch}"


def is_newer(candidate, installed):
    return parse_version(candidate) > parse_version(installed)
