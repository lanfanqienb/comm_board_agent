"""Local CLI and web identity. Callers cannot supply a claimed actor."""

from __future__ import annotations

import csv
import platform
import re
import subprocess


def local_os_identity() -> str:
    """Return the current Windows logon token SID, not a username or env var."""
    if platform.system() != "Windows":
        raise RuntimeError("Local OS SID identity is available only on Windows")
    result = subprocess.run(["whoami", "/user", "/fo", "csv", "/nh"],
                            capture_output=True, text=True, check=True, timeout=10)
    rows = list(csv.reader(result.stdout.splitlines()))
    if len(rows) != 1 or len(rows[0]) != 2 or not re.fullmatch(r"S-1-(?:\d+-)+\d+", rows[0][1]):
        raise RuntimeError("Could not read the current Windows SID")
    return rows[0][1]
