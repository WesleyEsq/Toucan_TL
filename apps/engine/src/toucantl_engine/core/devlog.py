# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Wesley Esquivel

"""Opt-in stderr/file diagnostic logging for local development (`TOUCANTL_DEV_LOG=1`).

Disabled by default so production runs never emit OCR text, translations, or frame metadata.
Never pass API keys, authorization headers, or raw frame bytes to `dev_log`.
"""

from __future__ import annotations

import os
import sys
import threading
from datetime import datetime

DEV_LOG_ENV = "TOUCANTL_DEV_LOG"
DEV_LOG_FILE_ENV = "TOUCANTL_DEV_LOG_FILE"
_TRUTHY = frozenset({"1", "true", "yes", "on"})
_WRITE_LOCK = threading.Lock()


def is_dev_log_enabled() -> bool:
    """Return True when `TOUCANTL_DEV_LOG` is explicitly enabled in the environment."""
    return os.environ.get(DEV_LOG_ENV, "").strip().lower() in _TRUTHY


def dev_log(tag: str, message: str) -> None:
    """Write a single timestamped `[dev][tag]` line to stderr (and optional log file)."""
    if not is_dev_log_enabled():
        return
    ts = datetime.now().strftime("%H:%M:%S.%f")[:-3]
    line = f"{ts} [dev][{tag}] {message}\n"
    log_file = os.environ.get(DEV_LOG_FILE_ENV, "").strip()
    with _WRITE_LOCK:
        sys.stderr.write(line)
        sys.stderr.flush()
        if log_file:
            try:
                with open(log_file, "a", encoding="utf-8") as handle:
                    handle.write(line)
            except OSError:
                pass
