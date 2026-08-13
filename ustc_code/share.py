from __future__ import annotations

import os
from pathlib import Path


def get_share_dir() -> Path:
    """Get the share directory path."""
    if share_dir := os.getenv("USTC_CODE_SHARE_DIR") or os.getenv("KIMI_CODE_SHARE_DIR"):
        share_dir = Path(share_dir)
    else:
        share_dir = Path.home() / ".ustc_code"
    share_dir.mkdir(parents=True, exist_ok=True)
    return share_dir
