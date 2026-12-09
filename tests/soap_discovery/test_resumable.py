import os
import subprocess
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from src.modules.daily_tender_run.soap_discovery.resumable import (
    CollectionHold,
    Store,
    ident,
)
from src.modules.daily_tender_run.soap_discovery.soap_catalog import (
    SliceKey,
    build_snapshot,
)
from src.modules.daily_tender_run.soap_discovery.soap_projection import digest

from .test_soap_catalog import K2, K, evidence

NOW = datetime(2026, 12, 7, 18, tzinfo=UTC)
AGE = timedelta(days=2)


def run(store, fetch, keys=(K, K2), budget=2, now=NOW):
    return store.collect(keys, fetch, clock=lambda: now, max_age=AGE, budget=budget)


def fetch(k, byte_cap, archive_cap):
    assert byte_cap > 0 and archive_cap > 0
    return "completed", evidence(k).archives


def forbidden(*args):
    pytest.fail("unexpected source call")


@pytest.fixture
def store(tmp_path):
    return Store.create(tmp_path.resolve() / "store")


def test_restart_and_budget(store):
    a, n, h = run(store, fetch, budget=1)
    assert n == 1 and len(a) == 1 and not h
    b, n, h = run(Store(store.root), fetch, budget=1)
    assert n == 1 and len(b) == 2 and not h
    c, n, h = run(Store(store.root), forbidden)
    assert n == 0 and c == b and not h
    assert build_snapshot((K, K2), c, now=NOW, max_age=AGE).scope_verified


def test_admit_original(store):
    e = evidence()
    assert store.admit(K, e, now=NOW, max_age=AGE)
    assert not store.admit(K, e, now=NOW, max_age=AGE)
    a, n, h = run(store, forbidden, keys=(K,))
    assert a[K] == e and n == 0 and not h
    with pytest.raises(CollectionHold):
        store.admit(
            K, evidence(attempt_utc="2026-12-07T17:00:00+00:00"), now=NOW, max_age=AGE
        )


def test_dedup_bytes(store):
    other = SliceKey("PRIZ", "78", K.day)
    a, n, h = run(store, fetch, keys=(K, other))
    assert len(a) == 2 and n == 2 and not h
    assert len(list(store.blobs.iterdir())) == 1


def test_incomplete_breaks_batch(store):
    a, n, h = run(store, lambda *a: ("pending", ()))
    assert not a and n == 1 and h == {K: "attempt_outcome_review"}
    a, n, h = run(store, fetch)
    assert n == 1 and set(a) == {K2} and h == {K: "stored_evidence_hold"}


def test_missing_or_zero_never_complete(store):
    a, n, h = run(store, lambda *a: ("completed", ()), keys=(K,))
    assert n == 1 and not a and h
    a, n, h = run(store, forbidden, keys=(K,))
    assert n == 0 and not a and h


def test_corrupt_blob(store):
    a, _, _ = run(store, fetch, keys=(K,))
    p = store.blobs / digest(a[K].archives[0])
    p.write_bytes(b"wrong")
    a, n, h = run(store, forbidden, keys=(K,))
    assert not a and n == 0 and h


def test_corrupt_commit(store):
    run(store, fetch, keys=(K,))
    (store.cells / ident(K) / "commit.json").write_text("{}")
    assert run(store, forbidden, keys=(K,))[2]


def test_stale(store):
    run(store, fetch, keys=(K,))
    a, n, h = run(store, forbidden, keys=(K,), now=NOW + timedelta(days=3))
    assert n == 0 and not a and h


def test_lock(store):
    with store.locked(), pytest.raises(CollectionHold, match="busy"):
        run(Store(store.root), forbidden)


def test_symlink_blob(store):
    a, _, _ = run(store, fetch, keys=(K,))
    p = store.blobs / digest(a[K].archives[0])
    raw = p.read_bytes()
    p.unlink()
    q = store.root / "outside"
    q.write_bytes(raw)
    p.symlink_to(q)
    assert run(store, forbidden, keys=(K,))[2]


def test_no_open_day(store):
    with pytest.raises(ValueError):
        run(store, forbidden, keys=(SliceKey("PRIZ", "77", date(2026, 12, 7)),))


def test_budget_zero(store):
    assert run(store, forbidden, budget=0) == ({}, 0, {})


def test_crash_before_commit(store):
    code = """from pathlib import Path\nfrom src.modules.daily_tender_run.soap_discovery.resumable import Store\nfrom soap_discovery.test_resumable import K,NOW,run\nimport os,sys\ndef stop(*args):os._exit(91)\nrun(Store(Path(sys.argv[1])),stop,keys=(K,))"""
    q = subprocess.run(
        [sys.executable, "-B", "-c", code, str(store.root)],
        env={
            **os.environ,
            "PYTHONPATH": os.pathsep.join(
                (
                    str(Path(__file__).resolve().parents[2]),
                    str(Path(__file__).resolve().parents[1]),
                )
            ),
        },
        capture_output=True,
        timeout=8,
        check=False,
    )
    assert q.returncode == 91
    assert (store.cells / ident(K) / "intent.json").is_file()
    assert not (store.cells / ident(K) / "commit.json").exists()
    a, n, h = run(Store(store.root), forbidden, keys=(K,))
    assert not a and n == 0 and h
