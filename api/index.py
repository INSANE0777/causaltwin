"""Vercel entry point: the same ASGI app, unchanged.

Vercel's Python runtime imports this module and looks for `app`. The only thing
that differs from running locally is where the startup cache lives, and that is
set by `CAUSALTWIN_CACHE` in `vercel.json` - Vercel's filesystem is read-only
except `/tmp`, so the cache is written there and rebuilt on a cold instance.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.api import app  # noqa: E402  (path must be set first)

__all__ = ["app"]
