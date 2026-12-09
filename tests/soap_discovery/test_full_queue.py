from datetime import UTC, datetime

import pytest

from src.modules.daily_tender_run.soap_discovery.full_queue import FullQueue
from src.modules.daily_tender_run.soap_discovery.resumable import (
    CollectionHold,
    Store,
    ident,
    put,
)

from .test_soap_catalog import K
from .test_soap_projection import archive, xml44

NOW = datetime(2026, 12, 7, 18, tzinfo=UTC)
SECRET = "SYNTHETIC_QUEUE_URL_MARKER"


class Source:
    def __init__(self, n=20, documents=110, fail=None):
        self.urls = tuple(
            f"https://int.zakupki.gov.ru/{i}.zip?token={SECRET}" for i in range(n)
        )
        self.calls = []
        self.documents = documents
        self.fail = fail

    def list(self, k):
        self.calls.append("LIST")
        return "completed", self.urls

    def download(self, url, cap):
        self.calls.append(url)
        i = self.urls.index(url)
        if i == self.fail:
            raise CollectionHold("synthetic_uncertain")
        return archive(
            [
                (
                    f"n-{j}.xml",
                    xml44().replace(
                        b"0123456789012345678",
                        f"{i * self.documents + j:019d}".encode(),
                    ),
                )
                for j in range(self.documents)
            ]
        )


@pytest.fixture
def setup(tmp_path):
    base = tmp_path.resolve()
    keys = base / "keys"
    keys.mkdir(mode=0o700)
    key = keys / "fixture"
    put(key, b"k" * 32)
    q = FullQueue.create(base / "queue")
    return q, key


def batch(q, key, t, n=3, gate=lambda: True):
    return q.batch(
        K, t, key_file=key, clock=lambda: NOW, batch_size=n, before_request=gate
    )


def files(root):
    return {
        str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file()
    }


def test_full_scope_not_limited(setup):
    q, key = setup
    t = Source()
    r = batch(q, key, t)
    assert (r["listed"], r["verified"], r["pending"]) == (20, 3, 17)
    assert r["status"] == "PENDING" and t.calls == ["LIST", *t.urls[:3]]
    for _ in range(6):
        q = FullQueue(q.root)
        r = batch(q, key, t)
    assert r["status"] == "VERIFIED" and (
        r["verified"],
        r["documents"],
        r["pending"],
        r["review"],
    ) == (20, 2200, 0, 0)
    assert t.calls == ["LIST", *t.urls]
    assert len({n.registry for n in q.iter_documents(K)}) == 2200
    before = files(q.root)
    assert all(SECRET.encode() not in b and b"k" * 32 not in b for b in before.values())
    assert (
        batch(q, key, t) == r
        and t.calls == ["LIST", *t.urls]
        and before == files(q.root)
    )


def test_pause_and_resume_after_listing(setup):
    q, key = setup
    t = Source(5, 1)
    g = iter([True, False])
    r = batch(q, key, t, gate=lambda: next(g))
    assert r["pending"] == 5 and t.calls == ["LIST"]
    assert batch(FullQueue(q.root), key, t, 5)["status"] == "VERIFIED"
    assert t.calls == ["LIST", *t.urls]


def test_uncertain_get_does_not_discard_remaining(setup):
    q, key = setup
    t = Source(5, 1, fail=1)
    with pytest.raises(CollectionHold, match="synthetic_uncertain"):
        batch(q, key, t)
    r = q.status(K)
    assert (r["verified"], r["review"], r["pending"]) == (1, 1, 3)
    r = batch(FullQueue(q.root), key, t, 5)
    assert r["status"] == "REVIEW" and (r["verified"], r["review"], r["pending"]) == (
        4,
        1,
        0,
    )
    assert t.calls == ["LIST", *t.urls]
    assert batch(q, key, t) == r and t.calls == ["LIST", *t.urls]
    with pytest.raises(CollectionHold, match="queue_not_complete"):
        list(q.iter_documents(K))


def test_wrong_key_or_tamper_no_requests(setup):
    q, key = setup
    t = Source(5, 1)
    batch(q, key, t, 1)
    calls = t.calls[:]
    before = files(q.root)
    wrong = key.parent / "wrong"
    put(wrong, b"z" * 32)
    with pytest.raises(CollectionHold, match="sealed_listing_invalid"):
        batch(q, wrong, t)
    assert files(q.root) == before and t.calls == calls
    d = q.store.cells / ident(K)
    p = d / "listing.sealed"
    p.write_bytes(b"corrupt")
    with pytest.raises(CollectionHold, match="sealed_listing_binding"):
        batch(q, key, t)
    assert t.calls == calls


def test_legacy_and_invalid_key_no_network(setup):
    q, key = setup
    t = Source(1, 1)
    with pytest.raises(CollectionHold, match="queue_format"):
        Store(q.root).existing(K, NOW, None)
    with pytest.raises(OSError):
        batch(q, key.parent / "missing", t)
    assert t.calls == [] and q.status(K)["status"] == "MISSING"


def test_duplicate_url_count_preserved(setup):
    q, key = setup
    t = Source(3, 1)
    original = t.urls
    t.urls = (*original, original[0])
    r = batch(q, key, t, 3)
    assert (r["listed"], r["distinct"], r["verified"], r["documents"]) == (4, 3, 3, 3)
    assert t.calls == ["LIST", *original]


def test_archive_with_more_than_256_documents(setup):
    q, key = setup
    t = Source(1, 300)
    r = batch(q, key, t)
    assert r["status"] == "VERIFIED" and r["documents"] == 300
    assert sum(1 for _ in q.iter_documents(K)) == 300


def test_full_profile_export_no_row_cutoff(setup):
    import json

    from src.modules.daily_tender_run.soap_discovery.full_screen import export_screened

    q, key = setup
    t = Source(20, 110)
    batch(q, key, t, 20)
    out = key.parent / "screened"
    r = export_screened(
        q, (K,), ("arvectum-it", "arvectum-it-223"), now=NOW, output=out
    )
    assert (
        r["status"] == "OBSERVED_SCOPE_SCREENED"
        and r["documents"] == r["selected"] == 2200
    )
    assert (
        r["profiles"]["arvectum-it"]["screened"] == 2200
        and r["profiles"]["arvectum-it-223"]["screened"] == 0
    )
    assert not r["current_market_complete"] and not r["cancellation_scope_verified"]
    rows = [
        json.loads(line) for line in (out / "screened.jsonl").read_text().splitlines()
    ]
    assert len(rows) == 2200 and len({row["registry"] for row in rows}) == 2200
    assert all(row["eligibility"] == "UNVERIFIED" for row in rows)


def test_partial_verified_archives_are_screened(setup):
    from src.modules.daily_tender_run.soap_discovery.full_screen import export_screened

    q, key = setup
    t = Source(5, 1, fail=1)
    with pytest.raises(CollectionHold):
        batch(q, key, t)
    r = batch(q, key, t, 5)
    assert r["review"] == 1 and r["verified"] == 4
    r = export_screened(
        q, (K,), ("arvectum-it",), now=NOW, output=key.parent / "partial"
    )
    assert (
        r["status"] == "PARTIAL_OR_REVIEW"
        and r["selected"] == 4
        and r["profiles"]["arvectum-it"]["screened"] == 4
    )
    assert not r["current_market_complete"]


def test_full_plan_regions_and_dates_not_capped(setup):
    from src.modules.daily_tender_run.soap_discovery.backlog import load_plan
    from src.modules.daily_tender_run.soap_discovery.resumable import js
    from src.modules.daily_tender_run.soap_discovery.soap_projection import digest

    q, _key = setup
    raw = js(
        {
            "schema": 2,
            "first_day": "2026-11-01",
            "last_day": "2026-12-07",
            "regions": ["77", "78", "50", "47"],
            "document_types": ["epNotificationEF2020", "purchaseNotice"],
        }
    )
    put(q.root / "plan.json", raw)
    plan = load_plan(q.root, digest(raw), full=True)
    assert len(plan.keys()) == 37 * 4 * 2
