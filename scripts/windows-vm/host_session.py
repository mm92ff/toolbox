"""Serialize our SPICE agent helpers; existing viewers are never terminated."""

import fcntl
import hashlib
import os
from pathlib import Path
import tempfile


def claim(uri):
    key = hashlib.sha256(uri.encode("utf-8")).hexdigest()[:20]
    path = Path(tempfile.gettempdir()) / f"toolbox-spice-{os.getuid()}-{key}.lock"
    descriptor = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    lock = os.fdopen(descriptor, "r+")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        lock.close()
        raise RuntimeError("Another Toolbox SPICE helper already controls this URI") from None
    return lock
