"""Shared subprocess helpers."""

from __future__ import annotations

import subprocess

CREATE_NO_WINDOW = (
    subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0
)


def drain_stderr(stream: object) -> None:
    """Prevent FFmpeg stderr pipe from filling and blocking the process."""
    try:
        if stream is None:
            return
        for _ in iter(lambda: stream.read(65536), b""):
            pass
    except Exception:
        pass
