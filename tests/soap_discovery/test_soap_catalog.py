import json
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import pytest

from src.modules.daily_tender_run.soap_discovery.soap_catalog import (
    Evidence,
    SliceKey,
    build_snapshot,
)
from src.modules.daily_tender_run.soap_discovery.soap_projection import digest

from .test_soap_projection import archive, xml44, xml223

NOW = datetime(2026, 12, 7, 18, tzinfo=UTC)
K = SliceKey("PRIZ", "77", date(2026, 12, 6))
K2 = SliceKey("RI223", "77", K.day)
K3 = SliceKey("PRIZ", "78", K.day)


def evidence(k=K, docs=None, **changes):
    if docs is None:
        docs = [xml44()] if k.law == "44fz" else [xml223()]
    archives = tuple(archive([("n.xml", doc)]) for doc in docs)
    r = {
        "schema_version": "mi-eis-soap-receipt/0.1",
        "subsystem": k.subsystem,
        "region": k.region,
        "exact_date": k.day.isoformat(),
        "document_type": k.document_type,
        "attempt_utc": NOW.isoformat(),
        "status": "complete_with_archive_scan",
        "archive_scan_complete": True,
        "soap_status": "completed",
        "archive_count": len(archives),
        "archives": [
            {"index": i, "archive_sha256": digest(a), "xml_documents_inspected": 1}
            for i, a in enumerate(archives, 1)
        ],
    }
    r.update(changes)
    b = json.dumps(r).encode()
    return Evidence(b, digest(b), archives)


def build(e, expected=(K,), **kw):
    return build_snapshot(
        expected,
        e,
        now=kw.get("now", NOW),
        max_age=kw.get("max_age", timedelta(days=2)),
    )


def test_two_laws():
    s = build({K: evidence(), K2: evidence(K2)}, (K, K2))
    assert s.scope_verified and len(s.notices) == 2 and not s.current_market_complete
    assert len(s.for_law("44fz")) == 1 and len(s.for_law("223fz")) == 1
    assert s.missing_or_review == () and all(
        n.current_status == "UNKNOWN" for n in s.notices
    )


def test_missing():
    s = build({K: evidence()}, (K, K2))
    assert not s.scope_verified and s.missing_or_review == (K2,) and len(s.notices) == 1


def test_zero_not_complete():
    s = build({K: evidence(docs=[])})
    assert (
        s.cells[0].reason == "zero_archives_unverified"
        and not s.scope_verified
        and not s.notices
    )


@pytest.mark.parametrize(
    "change",
    [
        {"status": "retryable_network_failure"},
        {"archive_scan_complete": False},
        {"soap_status": "pending"},
    ],
)
def test_incomplete(change):
    s = build({K: evidence(**change)})
    assert s.cells[0].status == "INCOMPLETE" and not s.notices and not s.scope_verified


@pytest.mark.parametrize(
    "change",
    [
        {"region": "78"},
        {"exact_date": "2026-12-05"},
        {"document_type": "purchaseNotice"},
        {"archive_count": True},
        {"archive_count": 2},
        {"schema_version": "other"},
        {"attempt_utc": "2026-12-08T10:00:00+00:00"},
        {"attempt_utc": "2026-12-06T10:00:00"},
    ],
)
def test_invalid(change):
    s = build({K: evidence(**change)})
    assert s.cells[0].status == "INVALID" and not s.notices and not s.scope_verified


def test_stale():
    s = build({K: evidence(attempt_utc="2026-12-01T10:00:00+00:00")})
    assert s.cells[0].status == "STALE" and not s.scope_verified


def test_receipt_pin():
    s = build({K: replace(evidence(), receipt_sha256="0" * 64)})
    assert s.cells[0].status == "INVALID"


def test_archive_pin():
    s = build({K: replace(evidence(), archives=(b"wrong",))})
    assert s.cells[0].status == "INVALID"


def test_xml_count():
    e = evidence()
    r = json.loads(e.receipt_bytes)
    r["archives"][0]["xml_documents_inspected"] = 2
    b = json.dumps(r).encode()
    assert (
        build({K: replace(e, receipt_bytes=b, receipt_sha256=digest(b))})
        .cells[0]
        .status
        == "INVALID"
    )


def test_duplicate_keys():
    e = evidence()
    b = b'{"region":"78",' + e.receipt_bytes[1:]
    assert (
        build({K: replace(e, receipt_bytes=b, receipt_sha256=digest(b))})
        .cells[0]
        .status
        == "INVALID"
    )


def test_duplicate_archive():
    assert build({K: evidence(docs=[xml44(), xml44()])}).cells[0].status == "INVALID"


def test_cross_slice_dedup():
    s = build({K: evidence(), K3: evidence(K3)}, (K, K3))
    assert s.scope_verified and len(s.notices) == 1 and len(s.cells) == 2


def test_cross_slice_conflict():
    s = build(
        {K: evidence(), K3: evidence(K3, [xml44(currency="USD")]), K2: evidence(K2)},
        (K, K3, K2),
    )
    assert (
        not s.scope_verified
        and len(s.conflicts) == 1
        and len(s.notices) == 1
        and s.notices[0].law == "223fz"
    )


def test_new_revision():
    s = build(
        {K: evidence(), K3: evidence(K3, [xml44(2, "2026-12-07T10:00:00+03:00")])},
        (K, K3),
    )
    assert s.scope_verified and len(s.notices) == 1 and s.notices[0].version == 2


def test_extra_scope():
    with pytest.raises(ValueError, match="scope"):
        build({K2: evidence(K2)})


def test_duplicate_scope():
    with pytest.raises(ValueError, match="scope"):
        build({}, (K, K))


def test_budget(monkeypatch):
    monkeypatch.setattr(
        "src.modules.daily_tender_run.soap_discovery.soap_catalog.MAX_BATCH_BYTES", 1
    )
    with pytest.raises(ValueError, match="batch_budget"):
        build({K: evidence()})


def test_reuse(monkeypatch):
    from src.modules.daily_tender_run.soap_discovery import soap_catalog

    calls = []
    original = soap_catalog.scan

    def traced(*a):
        calls.append(a[2])
        return original(*a)

    monkeypatch.setattr(soap_catalog, "scan", traced)
    s = build({K: evidence(), K2: evidence(K2)}, (K, K2))
    for _ in range(10):
        assert len(s.for_law("44fz")) == 1 and len(s.for_law("223fz")) == 1
    assert calls == ["44fz", "223fz"]
