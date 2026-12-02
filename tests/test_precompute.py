"""The precompute cache: content-keyed, atomic, and number-identical on replay.

`conftest.py` gives the suite a fresh cache path, so the module-level
`app.api` import takes the cold path (a real build) and writes that cache. The
replay test then loads the file into a second `Cache` and asserts the endpoints
return the same numbers as the build that wrote it.
"""

from __future__ import annotations

import os
import time

import pytest

import app.precompute as pc
from app.api import WhatIfBody
from app.precompute import Cache, fingerprint, load, save


@pytest.fixture(scope="module")
def api():
    import app.api as module

    deadline = time.time() + 300
    while ((module.CACHE.warming or module.CACHE.recommending)
           and time.time() < deadline):
        time.sleep(0.2)
    assert not module.CACHE.warming and not module.CACHE.recommending, (
        "background warm did not finish within 300 s")
    assert module.CACHE.rec is not None, "intervention search warm failed"
    return module


def test_missing_cache_triggers_build(tmp_path, monkeypatch):
    monkeypatch.setattr(pc, "CACHE_PATH", tmp_path / "startup.pkl")
    cache = Cache()
    calls = []
    hit = pc.load_or_build(cache, lambda: calls.append("build"))
    assert hit is False
    assert calls == ["build"]
    # A miss leaves the cold path's flags alone: /state still says warming.
    assert cache.warming is True and cache.recommending is True


def test_fingerprint_is_content_not_mtime(tmp_path, monkeypatch):
    target = tmp_path / "plant_copy.py"
    target.write_text("seed = 1\n", encoding="utf-8")
    monkeypatch.setattr(pc, "HASHED_FILES",
                        {**pc.HASHED_FILES, "sim/plant.py": target})
    first = fingerprint()
    stat = target.stat()
    os.utime(target, ns=(stat.st_atime_ns, stat.st_mtime_ns - 10**9))
    assert fingerprint() == first           # mtime alone is not the key
    target.write_text("seed = 2\n", encoding="utf-8")
    assert fingerprint() != first           # the bytes are


def test_fingerprint_mismatch_triggers_rebuild(tmp_path, monkeypatch):
    target = tmp_path / "plant_copy.py"
    target.write_text("v1\n", encoding="utf-8")
    monkeypatch.setattr(pc, "CACHE_PATH", tmp_path / "startup.pkl")
    monkeypatch.setattr(pc, "HASHED_FILES",
                        {**pc.HASHED_FILES, "sim/plant.py": target})
    stamp = Cache()
    stamp.row = {"risk": 0.5}
    save(stamp)
    assert load(Cache()) is True

    # Same path, same mtime-independent file: only the content moves.
    target.write_text("v2\n", encoding="utf-8")
    calls = []
    stale = Cache()
    hit = pc.load_or_build(stale, lambda: calls.append("build"))
    assert hit is False
    assert calls == ["build"]                # the stale file forced a rebuild
    assert stale.warming is True
    assert load(Cache()) is False            # and the old file was not served


def test_cache_file_carries_the_fingerprint(tmp_path, monkeypatch):
    monkeypatch.setattr(pc, "CACHE_PATH", tmp_path / "startup.pkl")
    save(Cache())
    header, stored, _ = (tmp_path / "startup.pkl").read_bytes().split(b"\n", 2)
    assert header == f"{pc.CACHE_HEADER} {pc.CACHE_FORMAT}".encode()
    assert stored.decode("ascii") == fingerprint()


def test_corrupt_or_missing_cache_is_a_miss(tmp_path, monkeypatch):
    monkeypatch.setattr(pc, "CACHE_PATH", tmp_path / "startup.pkl")
    assert load(Cache()) is False            # missing file
    path = tmp_path / "startup.pkl"
    path.write_bytes(b"garbage\n")
    assert load(Cache()) is False            # wrong header
    path.write_bytes(
        f"{pc.CACHE_HEADER} {pc.CACHE_FORMAT}\n{fingerprint()}\n".encode()
        + b"not a pickle")
    assert load(Cache()) is False            # valid key, truncated payload


def test_save_is_atomic_and_keeps_the_previous_file(tmp_path, monkeypatch):
    monkeypatch.setattr(pc, "CACHE_PATH", tmp_path / "startup.pkl")
    good = Cache()
    good.row = {"v": 1.0}
    save(good)
    bad = Cache()
    bad.row = {"v": 2.0}

    def boom(*_args, **_kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(pc.os, "replace", boom)
    with pytest.raises(OSError):
        save(bad)
    loaded = Cache()
    assert load(loaded) is True
    assert loaded.row == {"v": 1.0}          # replace never happened
    assert not list(tmp_path.glob("*.tmp"))  # temp file was cleaned up


def test_cache_hit_reproduces_every_api_number(api, tmp_path, monkeypatch):
    path = tmp_path / "startup.pkl"
    save(api.CACHE, path)
    replay = Cache()
    assert load(replay, path) is True

    def snapshot(cache):
        monkeypatch.setattr(api, "CACHE", cache)
        applied = api.apply_endpoint(None)
        applied.pop("elapsed_ms")        # measured latency, not a computed number
        return {
            "state": api.state(),
            "graph": api.graph(),
            "recommend": api._rec_json(cache.rec),
            "apply": applied,
            "whatif": api.whatif(WhatIfBody(valve_pos=65.0, pump_rpm=2100.0)),
        }

    reference = snapshot(api.CACHE)          # the cold build that wrote the file
    replayed = snapshot(replay)              # the cache-hit process would serve
    assert replayed == reference
