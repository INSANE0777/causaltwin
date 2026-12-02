"""Give every test session its own precompute cache path.

The path is fresh, so `app.api` takes the cold (cache-miss) path exactly as a
first deployment does: partial build, background warm, then a cache write. That
build is the reference the cache round-trip test replays, and a developer's
`cache/startup.pkl` can never leak stale numbers into the suite.
"""

from __future__ import annotations

import atexit
import os
import shutil
import tempfile

_TMP = tempfile.mkdtemp(prefix="causaltwin-test-cache-")
atexit.register(shutil.rmtree, _TMP, True)
os.environ["CAUSALTWIN_CACHE"] = os.path.join(_TMP, "startup.pkl")
