"""One short temp dir for every test that needs a short path (a socket)."""
from __future__ import annotations

import os
import tempfile

import pytest

LIMIT = 100  # sun_path is ~104 bytes; keep a margin


def short_tmp(prefix: str, tail: str = "s" * 24) -> str:
    """A fresh dir whose path plus `tail` fits LIMIT bytes.

    Tries $SESSIONMAIL_TEST_SHORT_DIR, then /tmp, then tempfile.gettempdir().
    """
    bases = []
    override = os.environ.get("SESSIONMAIL_TEST_SHORT_DIR")
    if override:
        bases.append(override)
    bases += ["/tmp", tempfile.gettempdir()]
    for base in bases:
        try:
            os.makedirs(base, exist_ok=True)
            d = tempfile.mkdtemp(prefix=prefix, dir=base)
        except OSError:
            continue
        if len(os.fsencode(os.path.join(d, tail))) <= LIMIT:
            return d
        os.rmdir(d)
    pytest.fail("no short temp dir fits the 100-byte socket limit: "
                "set SESSIONMAIL_TEST_SHORT_DIR to a short writable folder")
