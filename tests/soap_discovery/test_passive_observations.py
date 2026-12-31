from dataclasses import replace
from datetime import date

import pytest

from src.modules.daily_tender_run.soap_discovery.passive_observations import (
    read_admitted_eis_observations,
)
from src.modules.daily_tender_run.soap_discovery.resumable import CollectionHold
from src.modules.daily_tender_run.soap_discovery.soap_projection import ProjectionError

from .test_full_queue import (
    NOW,
    files,
)
from .test_soap_catalog import K
from .test_soap_projection import archive, xml44


@pytest.fixture
def setup(tmp_path):
    from src.modules.daily_tender_run.soap_discovery.full_queue import FullQueue
    from src.modules.daily_tender_run.soap_discovery.resumable import put

    base = tmp_path.resolve()
    keys = base / "keys"
    keys.mkdir(mode=0o700)
    key = keys / "fixture"
    put(key, b"k" * 32)
    return FullQueue.create(base / "queue"), key


class SyntheticSource:
    def __init__(self, *xml):
        self.xml = xml
        self.urls = tuple(
            f"https://int.zakupki.gov.ru/{i}.zip" for i in range(len(xml))
        )
        self.calls = 0

    def list(self, _):
        self.calls += 1
        return "completed", self.urls

    def download(self, url, _cap):
        self.calls += 1
        return archive([("notice.xml", self.xml[self.urls.index(url)])])


def fill(q, key, k, source, batch_size=10):
    return q.batch(
        k,
        source,
        key_file=key,
        clock=lambda: NOW,
        batch_size=batch_size,
        before_request=lambda: True,
    )


def test_verified_editions_locations_and_partial_scope(setup):
    q, key = setup
    other = replace(K, region="78")
    missing = replace(K, region="79")
    partial = replace(K, region="80")
    future = replace(K, day=date(2026, 12, 7))
    v1 = xml44()
    v2 = xml44(version=2, published="2026-12-06T11:00:00+03:00")
    a, b, c = SyntheticSource(v1, v2), SyntheticSource(v1), SyntheticSource(v1, v2)
    assert fill(q, key, K, a)["status"] == "VERIFIED"
    assert fill(q, key, other, b)["status"] == "VERIFIED"
    assert fill(q, key, partial, c, batch_size=1)["status"] == "PENDING"
    before = files(q.root)
    keys = (partial, future, other, missing, K)
    counts = a.calls, b.calls, c.calls
    result = read_admitted_eis_observations(q, keys, now=NOW)
    assert result.manifest["state"] == "INCOMPLETE_SCOPE"
    assert result.manifest["planned_cells"] == 5
    assert result.manifest["verified_cells"] == 2
    assert result.manifest["market_complete"] is False
    assert result.manifest["documents"] == 3
    assert [x.notice.version for x in result.observations] == [1, 2, 1]
    assert [x.archive_region for x in result.observations] == ["77", "77", "78"]
    assert all(
        x.wire["procurement_region"] == x.wire["lot"] == "UNKNOWN"
        for x in result.observations
    )
    assert all(
        x.wire["payload"]["current_status"] == "UNKNOWN" for x in result.observations
    )
    assert (
        result.manifest_sha256
        == read_admitted_eis_observations(q, reversed(keys), now=NOW).manifest_sha256
    )
    assert files(q.root) == before
    assert counts == (a.calls, b.calls, c.calls)


def test_conflicting_revision(setup):
    q, key = setup
    other = replace(K, region="78")
    fill(q, key, K, SyntheticSource(xml44()))
    fill(q, key, other, SyntheticSource(xml44(currency="USD")))
    with pytest.raises(ProjectionError, match="revision_conflict"):
        read_admitted_eis_observations(q, [K, other], now=NOW)


def test_bound_and_duplicate_scope(setup):
    q, key = setup
    fill(q, key, K, SyntheticSource(xml44(), xml44(version=2)))
    with pytest.raises(CollectionHold, match="passive_document_limit"):
        read_admitted_eis_observations(q, [K], now=NOW, max_documents=1)
    with pytest.raises(ValueError, match="passive_scope"):
        read_admitted_eis_observations(q, [K, K], now=NOW)


def test_actual_verified_blob_tamper(setup):
    q, key = setup
    fill(q, key, K, SyntheticSource(xml44()))
    blob = next(q.store.blobs.iterdir())
    blob.write_bytes(b"broken")
    with pytest.raises(CollectionHold):
        read_admitted_eis_observations(q, [K], now=NOW)


def test_both_laws_and_archived_event_preserved(setup):
    from src.modules.daily_tender_run.soap_discovery.cancellation import PURCHASE

    from .test_cancellation import event
    from .test_soap_catalog import K2
    from .test_soap_projection import xml223

    q, key = setup
    event_key = replace(K, document_type=PURCHASE)
    fill(q, key, K, SyntheticSource(xml44()))
    fill(q, key, K2, SyntheticSource(xml223(multi=True)))
    fill(q, key, event_key, SyntheticSource(event()))
    result = read_admitted_eis_observations(q, [K, K2, event_key], now=NOW)
    assert result.manifest["state"] == "VERIFIED_SCOPE_ONLY"
    assert result.manifest["market_complete"] is False
    assert len(result.observations) == 3
    rows = [x.wire for x in result.observations]
    assert {row["payload"]["law"] for row in rows} == {"44fz", "223fz"}
    assert {row["kind"] for row in rows} == {"NOTICE", "CANCELLATION_EVENT"}
    second = next(row for row in rows if row["payload"]["law"] == "223fz")
    assert second["payload"]["price_rub"] is None
    assert second["payload"]["published_utc"] is None
    assert second["lot"] == "UNKNOWN"


def test_scope_drift_detected(setup, monkeypatch):
    q, key = setup
    fill(q, key, K, SyntheticSource(xml44()))
    original = q.status
    calls = 0

    def status(*args, **kwargs):
        nonlocal calls
        calls += 1
        r = original(*args, **kwargs)
        return r if calls == 1 else {**r, "receipt_chain_sha256": "f" * 64}

    monkeypatch.setattr(q, "status", status)
    with pytest.raises(CollectionHold, match="passive_scope_changed"):
        read_admitted_eis_observations(q, [K], now=NOW)
