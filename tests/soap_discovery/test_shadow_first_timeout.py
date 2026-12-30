"""Exact GET-resume admission with a deterministic fake transport."""

from datetime import timedelta

import pytest

from src.modules.daily_tender_run.soap_discovery.failure import Failure, FailureHold
from src.modules.daily_tender_run.soap_discovery.full_queue import FullQueue
from src.modules.daily_tender_run.soap_discovery.resumable import (
    CollectionHold,
    ident,
    put,
)

from .test_retry_journal import NOW, OTHER, URL, K, Source


@pytest.fixture
def fixture(tmp_path):
    base = tmp_path.resolve()
    keys = base / "keys"
    keys.mkdir(mode=0o700)
    key = keys / "file"
    put(key, b"d" * 32)
    return FullQueue.create(base / "queue"), key


def run(queue, key, source, at=NOW, claim=None, size=1):
    return queue.batch(
        K,
        source,
        key_file=key,
        clock=lambda: at,
        batch_size=size,
        first_timeout_sha256=claim,
    )


def test_bounded_resume_no_new_listing_or_other_archive(fixture):
    q, key = fixture
    t = Source([Failure.DOWNLOAD_TIMEOUT])
    assert run(q, key, t)["retry_waiting"] == 1
    i, due, claim = q.first_timeout_claim(K, NOW)
    assert i == 1 and due == NOW + timedelta(seconds=60)
    d = q.store.cells / ident(K)
    prior = (d / "archive-00000001.part").read_bytes()
    q = FullQueue(q.root)
    with pytest.raises(CollectionHold, match="timeout_resume_claim"):
        run(q, key, t, NOW + timedelta(seconds=59), claim)
    with pytest.raises(CollectionHold, match="timeout_resume_claim"):
        run(q, key, t, due, "0" * 64)
    with pytest.raises(CollectionHold, match="timeout_resume_claim"):
        run(q, key, t, due, claim, size=2)
    assert t.calls == ["LIST", URL]
    r = run(q, key, t, due, claim)
    assert t.calls == ["LIST", URL, URL]
    assert r["verified"] == r["pending"] == 1 and not r["retry_waiting"]
    assert (d / "archive-00000001.part").read_bytes() == prior
    with pytest.raises(CollectionHold):
        run(q, key, t, due, claim)
    assert t.calls == ["LIST", URL, URL]
    r = run(q, key, t, due)
    assert r["status"] == "VERIFIED" and t.calls == ["LIST", URL, URL, OTHER]


def test_repeat_timeout_never_enters_another_bounded_resume(fixture):
    q, key = fixture
    t = Source([Failure.DOWNLOAD_TIMEOUT] * 2)
    run(q, key, t)
    _, due, claim = q.first_timeout_claim(K, NOW)
    r = run(q, key, t, due, claim)
    assert r["retry_waiting"] == 1 and r["verified"] == 0
    with pytest.raises(CollectionHold, match="timeout_resume_not_first"):
        run(q, key, t, due + timedelta(seconds=120), claim)
    assert t.calls == ["LIST", URL, URL]


@pytest.mark.parametrize(
    "failure",
    [
        Failure.DOWNLOAD_UNCLASSIFIED,
        Failure.DOWNLOAD_TLS,
        Failure.DOWNLOAD_URL_GONE,
        Failure.DOWNLOAD_HTTP_RATE_LIMIT,
        Failure.DOWNLOAD_HTTP_TRANSIENT,
        Failure.DOWNLOAD_NETWORK,
    ],
)
def test_ambiguous_expired_or_other_failure_never_admitted(fixture, failure):
    q, key = fixture
    t = Source([failure])
    try:
        run(q, key, t)
    except FailureHold:
        pass
    with pytest.raises(CollectionHold):
        q.first_timeout_claim(K, NOW + timedelta(minutes=10))
    assert t.calls == ["LIST", URL]


def test_old_listing_or_mutated_failure_proof_holds(fixture):
    q, key = fixture
    t = Source([Failure.DOWNLOAD_TIMEOUT])
    run(q, key, t)
    _, due, claim = q.first_timeout_claim(K, NOW)
    with pytest.raises(CollectionHold, match="timeout_resume_window"):
        run(q, key, t, NOW + timedelta(hours=1, seconds=1), claim)
    d = q.store.cells / ident(K)
    record = d / "archive-00000001.failure.json"
    record.write_bytes(record.read_bytes().replace(b'"index":1', b'"index":2'))
    with pytest.raises(CollectionHold, match="retry_binding"):
        run(q, key, t, due, claim)
    assert t.calls == ["LIST", URL]
