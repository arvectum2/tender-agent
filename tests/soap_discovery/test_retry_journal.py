import json
from datetime import UTC, datetime, timedelta

import pytest

from src.modules.daily_tender_run.soap_discovery.failure import Failure, FailureHold
from src.modules.daily_tender_run.soap_discovery.full_queue import FullQueue
from src.modules.daily_tender_run.soap_discovery.resumable import (
    CollectionHold,
    ident,
    js,
    put,
)
from src.modules.daily_tender_run.soap_discovery.soap_projection import digest

from .test_soap_catalog import K
from .test_soap_projection import archive, xml44

NOW = datetime(2026, 12, 7, 18, tzinfo=UTC)
URL = "https://int.zakupki.gov.ru/first.zip"
OTHER = "https://int.zakupki.gov.ru/second.zip"


class Source:
    def __init__(self, failures):
        self.failures = list(failures)
        self.calls = []

    def list(self, k):
        self.calls.append("LIST")
        return "completed", (URL, OTHER)

    def download_to(self, url, path):
        self.calls.append(url)
        if url == URL and self.failures:
            code = self.failures.pop(0)
            put(path, b"PK-previous-attempt-" + code.name.encode())
            raise FailureHold(code)
        b = archive(
            [
                (
                    "n.xml",
                    xml44().replace(
                        b"0123456789012345678",
                        b"1123456789012345678"
                        if url == OTHER
                        else b"0123456789012345678",
                    ),
                )
            ]
        )
        put(path, b)
        return digest(b)


@pytest.fixture
def fixture(tmp_path):
    base = tmp_path.resolve()
    keys = base / "keys"
    keys.mkdir(mode=0o700)
    key = keys / "key"
    put(key, b"q" * 32)
    return FullQueue.create(base / "queue"), key


def batch(q, key, t, now):
    return q.batch(K, t, key_file=key, clock=lambda: now, batch_size=2)


def test_retry_backoff_preserves_original_and_processes_other_archive(fixture):
    q, key = fixture
    t = Source([Failure.DOWNLOAD_TIMEOUT, Failure.DOWNLOAD_HTTP_RATE_LIMIT])
    r = batch(q, key, t, NOW)
    assert (
        r["pending"] == 1
        and r["retry_waiting"] == 1
        and r["verified"] == 1
        and r["next_retry_utc"] == (NOW + timedelta(seconds=60)).isoformat()
    )
    assert t.calls == ["LIST", URL, OTHER]
    d = q.store.cells / ident(K)
    initial = (d / "archive-00000001.part").read_bytes()
    failure = (d / "archive-00000001.failure.json").read_bytes()
    r = batch(FullQueue(q.root), key, t, NOW + timedelta(seconds=59))
    assert r["retry_waiting"] == 1 and t.calls == ["LIST", URL, OTHER]
    r = batch(FullQueue(q.root), key, t, NOW + timedelta(seconds=60))
    assert (
        r["retry_waiting"] == 1
        and r["next_retry_utc"] == (NOW + timedelta(seconds=180)).isoformat()
    )
    assert r["retry_reasons"] == {"DOWNLOAD_HTTP_RATE_LIMIT": 1}
    p = d / "archive-00000001.retries/00000001/archive.part"
    prior = p.read_bytes()
    r = batch(FullQueue(q.root), key, t, NOW + timedelta(seconds=180))
    assert r["status"] == "VERIFIED" and r["documents"] == 2
    assert (
        t.calls == ["LIST", URL, OTHER, URL, URL]
        and p.read_bytes() == prior
        and (d / "archive-00000001.part").read_bytes() == initial
        and (d / "archive-00000001.failure.json").read_bytes() == failure
    )
    assert len(list(q.iter_documents(K))) == 2
    assert batch(q, key, t, NOW + timedelta(seconds=181)) == r and t.calls == [
        "LIST",
        URL,
        OTHER,
        URL,
        URL,
    ]
    success = d / "archive-00000001.retries/00000002/success.json"
    e = json.loads(success.read_bytes())
    e["previous_failure_sha256"] = "0" * 64
    success.write_bytes(js(e))
    with pytest.raises(CollectionHold, match="retry_binding"):
        q.status(K)


def test_gone_no_blind_relist_or_get(fixture):
    q, key = fixture
    t = Source([Failure.DOWNLOAD_URL_GONE])
    r = batch(q, key, t, NOW)
    assert r["status"] == "REVIEW" and r["expired_links"] == 1 and r["verified"] == 1
    assert batch(q, key, t, NOW + timedelta(days=1)) == r and t.calls == [
        "LIST",
        URL,
        OTHER,
    ]


@pytest.mark.parametrize(
    "code", [Failure.DOWNLOAD_HTTP_AUTH, Failure.DOWNLOAD_TLS, Failure.DOWNLOAD_POLICY]
)
def test_nontransient_not_retried(fixture, code):
    q, key = fixture
    t = Source([code])
    with pytest.raises(FailureHold):
        batch(q, key, t, NOW)
    r = batch(q, key, t, NOW + timedelta(days=1))
    assert (
        r["status"] == "REVIEW"
        and r["verified"] == 1
        and t.calls == ["LIST", URL, OTHER]
    )


def test_local_recovery_after_success_before_transfer(fixture, monkeypatch):
    from src.modules.daily_tender_run.soap_discovery import full_queue

    q, key = fixture
    t = Source([Failure.DOWNLOAD_NETWORK])
    batch(q, key, t, NOW)
    original = full_queue.put

    def cut(path, raw):
        if path.name == "archive-00000001.transfer.json":
            raise KeyboardInterrupt
        return original(path, raw)

    monkeypatch.setattr(full_queue, "put", cut)
    with pytest.raises(KeyboardInterrupt):
        batch(q, key, t, NOW + timedelta(seconds=60))
    monkeypatch.setattr(full_queue, "put", original)
    assert q.status(K)["local_pending"] == 1
    assert batch(q, key, t, NOW + timedelta(seconds=61))[
        "status"
    ] == "VERIFIED" and t.calls == ["LIST", URL, OTHER, URL]


@pytest.mark.parametrize(
    "status,code",
    [
        (404, Failure.DOWNLOAD_URL_GONE),
        (410, Failure.DOWNLOAD_URL_GONE),
        (503, Failure.DOWNLOAD_HTTP_TRANSIENT),
        (408, Failure.DOWNLOAD_HTTP_TRANSIENT),
    ],
)
def test_stream_http_classification(monkeypatch, tmp_path, status, code):
    import ssl
    from types import SimpleNamespace
    from urllib.error import HTTPError

    from src.modules.daily_tender_run.soap_discovery import streaming

    p = tmp_path.resolve() / "private"
    p.mkdir(mode=0o700)

    def reject(*a, **kw):
        raise HTTPError(URL, status, "SYNTHETIC_HTTP_MARKER", {}, None)

    monkeypatch.setattr(
        streaming,
        "create_urllib_context",
        lambda url: (ssl.create_default_context(), None),
    )
    monkeypatch.setattr(
        streaming, "build_opener", lambda *a, **kw: SimpleNamespace(open=reject)
    )
    with pytest.raises(FailureHold) as e:
        streaming.stream_get(
            URL, {}, p / "archive.part", space=lambda: True, progress=lambda: None
        )
    assert (
        e.value.code is code
        and not list(p.iterdir())
        and "SYNTHETIC_HTTP_MARKER" not in str(e.value)
    )


def test_rate_limit_pauses_other_pending_requests(fixture):
    q, key = fixture
    t = Source([Failure.DOWNLOAD_HTTP_RATE_LIMIT])
    r = batch(q, key, t, NOW)
    assert (
        r["rate_limit_until_utc"] == (NOW + timedelta(seconds=60)).isoformat()
        and r["pending"] == 2
        and t.calls == ["LIST", URL]
    )
    assert batch(q, key, t, NOW + timedelta(seconds=59)) == r and t.calls == [
        "LIST",
        URL,
    ]
    r = batch(q, key, t, NOW + timedelta(seconds=60))
    assert r["status"] == "VERIFIED" and t.calls == ["LIST", URL, URL, OTHER]
