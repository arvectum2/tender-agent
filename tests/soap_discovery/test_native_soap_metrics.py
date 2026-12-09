import json
from datetime import timedelta

import pytest

from scripts.diagnostics.eis_native_soap_metrics import project
from src.modules.daily_tender_run.soap_discovery.full_queue import FullQueue
from src.modules.daily_tender_run.soap_discovery.resumable import (
    CollectionHold,
    ident,
    js,
)
from src.modules.daily_tender_run.soap_discovery.soap_projection import digest

from . import test_retry_journal
from .test_provider_retry_after import Provider
from .test_retry_journal import NOW, OTHER, URL, batch
from .test_soap_catalog import K

queue_fixture = test_retry_journal.fixture


def pin(q):
    return digest(
        js(json.loads((q.store.cells / ident(K) / "listing-v2.json").read_bytes()))
    )


def snapshot(q):
    return {
        str(p.relative_to(q.root)): digest(p.read_bytes())
        for p in q.root.rglob("*")
        if p.is_file()
    }


def metrics(q, now):
    before = snapshot(q)
    r = project(q.root, K, as_of=now, expected_listing_sha256=pin(q))
    assert snapshot(q) == before
    return r


def test_native_queue_pause_retry_and_completed_archives(queue_fixture):
    q, key = queue_fixture
    t = Provider([(429, 300), (503, 120)])
    batch(q, key, t, NOW)
    r = metrics(q, NOW)
    assert (
        r["archive_inventory"] == 2
        and r["verified_archives"] == 0
        and r["pending_archives"] == 2
    )
    assert r["recorded_failure_reasons"] == {"DOWNLOAD_HTTP_RATE_LIMIT": 1} and r[
        "typed_access_reasons"
    ] == {"http_429": 1}
    assert r["provider_pause_until_utc"] == (NOW + timedelta(seconds=300)).isoformat()
    assert (
        r["physical_http_requests"] is None
        and r["verified_original_documents"] is None
        and r["package_latency_seconds"] is None
    )
    t.now = NOW + timedelta(seconds=300)
    batch(q, key, t, t.now)
    r = metrics(FullQueue(q.root), t.now)
    assert r["recorded_retry_intents"] == 1 and r["typed_access_reasons"] == {
        "http_429": 1,
        "http_503": 1,
    }
    t.now += timedelta(seconds=120)
    batch(q, key, t, t.now)
    r = metrics(q, t.now)
    assert (
        r["verified_archives"] == 2
        and r["xml_documents_inspected"] == 2
        and r["recorded_retry_intents"] == 2
        and r["recorded_retry_successes"] == 1
    )
    assert t.calls == ["LIST", URL, URL, URL, OTHER]
    assert r["operational_baseline"] is None and r["provider_pause_until_utc"] is None


def test_wrong_pin_and_future_failure_rejected(queue_fixture):
    q, key = queue_fixture
    t = Provider([(429, 300)])
    batch(q, key, t, NOW)
    with pytest.raises(CollectionHold, match="listing_pin"):
        project(q.root, K, as_of=NOW, expected_listing_sha256="0" * 64)
    with pytest.raises(CollectionHold, match="observation_after_snapshot"):
        metrics(q, NOW - timedelta(seconds=1))
    assert t.calls == ["LIST", URL]


def test_tampered_native_failure_refused(queue_fixture):
    q, key = queue_fixture
    t = Provider([(429, 300)])
    batch(q, key, t, NOW)
    p = q.store.cells / ident(K) / "archive-00000001.failure.json"
    data = json.loads(p.read_bytes())
    data["not_before"] = NOW.isoformat()
    p.write_bytes(js(data))
    with pytest.raises(CollectionHold, match="retry_binding"):
        metrics(q, NOW)


def test_missing_cell_is_not_zero_inventory(queue_fixture):
    q, _ = queue_fixture
    with pytest.raises((CollectionHold, OSError)):
        project(q.root, K, as_of=NOW, expected_listing_sha256="0" * 64)


def test_legacy_timeout_and_uncertain_retry(queue_fixture):
    from src.modules.daily_tender_run.soap_discovery import retry_journal
    from src.modules.daily_tender_run.soap_discovery.failure import Failure
    from src.modules.daily_tender_run.soap_discovery.full_queue import record

    from .test_retry_journal import Source

    q, key = queue_fixture
    t = Source([Failure.DOWNLOAD_TIMEOUT])
    batch(q, key, t, NOW)
    r = metrics(q, NOW)
    assert r["recorded_failure_reasons"] == {"DOWNLOAD_TIMEOUT": 1}
    assert r["typed_access_reasons"] == {} and r["verified_archives"] == 1
    d = q.store.cells / ident(K)
    expected = q._expected(d, 1, pin(q))
    state = retry_journal.state(d, 1, expected, record)
    retry_journal.begin(d, 1, expected, state)
    r = metrics(q, NOW + timedelta(seconds=60))
    assert r["uncertain_retry_intents"] == 1 and r["recorded_retry_intents"] == 1
    assert r["recorded_retry_successes"] == 0 and r["review_archives"] == 1
    assert r["slice_sha256"] == digest(ident(K).encode())
    assert r["evidence_scope"] == "frozen_cell_not_historical_reconstruction"
