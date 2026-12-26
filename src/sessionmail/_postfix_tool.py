"""Find postconf and postmap when a launchd-style PATH lacks /usr/sbin."""
from __future__ import annotations

import os
import shutil

POSTFIX_DIRS = ("/usr/sbin", "/opt/homebrew/sbin", "/usr/local/sbin")


def postfix_tool(name: str, path: str | None = None) -> str | None:
    """Full path of NAME on PATH (default: the environment's), else in the
    first POSTFIX_DIRS entry holding an executable file; else None."""
    try:
        found = shutil.which(name, path=path)
        if found:
            return found
        for d in POSTFIX_DIRS:
            cand = os.path.join(d, name)
            if os.path.isfile(cand) and os.access(cand, os.X_OK):
                return cand
    except Exception:  # noqa: BLE001 - never raises: callers run where no handler catches
        return None
    return None


def postfix_missing(path: str | None = None) -> str | None:
    """None when postconf and postmap both resolve; else what is missing."""
    gone = [n for n in ("postconf", "postmap") if postfix_tool(n, path) is None]
    if not gone:
        return None
    return (f"{' and '.join(gone)} not found on PATH or in "
            f"{', '.join(POSTFIX_DIRS)}")
