"""Runtime logging helpers for Windows-friendly console output."""
from __future__ import annotations

import logging
import os
import sys


def _reconfigure_streams_for_utf8() -> None:
    """Best-effort UTF-8 console output on Python 3.7+."""
    for stream_name in ("stdout", "stderr"):
        stream = getattr(sys, stream_name, None)
        if stream is None:
            continue
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def configure_logging() -> None:
    """Configure app logging and avoid Windows console encoding crashes."""
    _reconfigure_streams_for_utf8()

    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO"),
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
        force=True,
    )

    # AgentOps emits emoji in startup messages, which breaks on legacy
    # Windows console encodings. Keep warnings/errors, suppress chatty info.
    logging.getLogger("agentops").setLevel(logging.WARNING)
    logging.getLogger("agentops.client").setLevel(logging.WARNING)
    logging.getLogger("agentops.client.api").setLevel(logging.WARNING)
    logging.getLogger("agentops.client.api.versions.v3").setLevel(logging.WARNING)
