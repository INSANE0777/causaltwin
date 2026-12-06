"""Root entry point for hosts that serve a single ASGI app from the repo root.

Vercel's FastAPI preset looks for `app`, `main`, `index`, `server`, `asgi` or
`wsgi` at the project root and routes every request to it. `app/` is a package,
so the module has to be `main.py`; it re-exports the identical application.
"""

from __future__ import annotations

from app.api import app

__all__ = ["app"]
