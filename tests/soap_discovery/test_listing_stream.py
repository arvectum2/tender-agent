import io
import json
import sqlite3
import ssl
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from src.modules.daily_tender_run.soap_discovery import listing_index, soap_listing
from src.modules.daily_tender_run.soap_discovery.failure import Failure, FailureHold
from src.modules.daily_tender_run.soap_discovery.full_queue import FullQueue
from src.modules.daily_tender_run.soap_discovery.resumable import (
    CollectionHold,
    ident,
    put,
)

from .test_soap_catalog import K

URL = "https://int.zakupki.gov.ru/synthetic-private-marker.zip"
PREFIX = b"<Envelope><Body><getDocsByOrgRegionResponse>"
SUFFIX = b"</getDocsByOrgRegionResponse></Body></Envelope>"
LINK = f"<archiveUrl>{URL}</archiveUrl>".encode()
NOW = datetime(2026, 12, 7, 18, tzinfo=UTC)


@pytest.mark.parametrize(
    "body,reason",
    [
        (PREFIX + LINK + b"<errorInfo/>" + SUFFIX, Failure.LISTING_PROVIDER_ERROR),
        (PREFIX + LINK + b"<noData>true</noData>" + SUFFIX, Failure.LISTING_NO_DATA),
        (
            PREFIX + LINK + b"<message>validation error</message>" + SUFFIX,
            Failure.LISTING_PROVIDER_ERROR,
        ),
        (PREFIX + LINK + SUFFIX + b"<extra/>", Failure.LISTING_RESPONSE_INVALID),
        (
            PREFIX
            + LINK
            + b"</getDocsByOrgRegionResponse><archiveurl>"
            + URL.encode()
            + b"</archiveurl></Body></Envelope>",
            Failure.LISTING_RESPONSE_INVALID,
        ),
        (PREFIX + LINK + b"<Fault/>" + SUFFIX, Failure.LISTING_SOAP_FAULT),
        (PREFIX + SUFFIX, Failure.LISTING_NO_ARCHIVE),
        (PREFIX + LINK + SUFFIX + b"\xff", Failure.LISTING_RESPONSE_INVALID),
    ],
)
def test_late_error_never_commits_listing(tmp_path, body, reason):
    root = tmp_path.resolve()
    keys = root / "keys"
    keys.mkdir(mode=0o700)
    key = keys / "key"
    put(key, b"k" * 32)
    q = FullQueue.create(root / "queue")

    class Source:
        def list_into(self, k, append):
            return soap_listing.parse_listing(
                (body[i : i + 7] for i in range(0, len(body), 7)), append
            )

        def download_to(self, *a):
            raise AssertionError("no download")

    with pytest.raises(FailureHold) as e:
        q.batch(K, Source(), key_file=key, clock=lambda: NOW, batch_size=1)
    assert e.value.code is reason and q.status(K)["status"] == "REVIEW"
    d = q.store.cells / ident(K)
    assert not (d / "listing-v2.json").exists()
    assert all(URL.encode() not in p.read_bytes() for p in d.iterdir() if p.is_file())


def test_split_entities_and_duplicate_order():
    body = (
        PREFIX
        + b"<archiveURL>https://int.zakupki.gov.ru/a.zip?x=1&amp;y=2</archiveURL>"
        + LINK
        + LINK
        + SUFFIX
    )
    urls = []
    assert (
        soap_listing.parse_listing(
            (body[i : i + 3] for i in range(0, len(body), 3)), urls.append
        )
        == "completed"
    )
    assert urls == ["https://int.zakupki.gov.ru/a.zip?x=1&y=2", URL, URL]


def test_index_over_32_mib_no_aggregate_cutoff(tmp_path):
    root = tmp_path.resolve() / "private"
    root.mkdir(mode=0o700)
    path = root / "listing.sealed"
    key = b"j" * 32
    intent = b"synthetic-intent"
    n = 9000

    def url(i):
        return f"https://int.zakupki.gov.ru/{i:05d}.zip?marker=" + ("x" * 4000)

    def produce(append):
        for i in range(n):
            append(url(i))
        append(url(0))
        append(url(n - 1))

    m = listing_index.create(path, intent, key, produce)
    assert (
        path.stat().st_size > 32 * 1024 * 1024
        and m["distinct_count"] == n
        and m["listed_count"] == n + 2
    )
    assert len(json.dumps(m)) < 512
    listing_index.validate(path, m, intent)
    urls = listing_index.URLs(path, intent, key)
    assert urls[0] == url(0) and urls[n - 1] == url(n - 1)
    with sqlite3.connect(path) as db:
        assert db.execute(
            "SELECT task FROM occurrences ORDER BY idx DESC LIMIT 2"
        ).fetchall() == [(n,), (1,)]
    with path.open("rb") as f:
        tail = b""
        while b := f.read(256 * 1024):
            assert b"https://int.zakupki.gov.ru/" not in tail + b
            tail = b[-40:]
    with pytest.raises(CollectionHold, match="sealed_listing_invalid"):
        listing_index.URLs(path, intent, b"z" * 32)
    with path.open("r+b") as f:
        f.seek(30000)
        b = f.read(1)
        f.seek(30000)
        f.write(bytes([b[0] ^ 1]))
    with pytest.raises(CollectionHold, match="sealed_listing_binding"):
        listing_index.validate(path, m, intent)


def test_post_body_larger_than_legacy_with_length_check(monkeypatch):
    body = PREFIX + LINK + b"<!--" + b"x" * (6 * 1024 * 1024) + b"-->" + LINK + SUFFIX

    class Response:
        status = 200

        def __init__(self, extra):
            self.f = io.BytesIO(body)
            self.headers = {"Content-Length": str(len(body) + extra)}

        def __enter__(self):
            return self

        def __exit__(self, *a):
            self.f.close()

        def read1(self, n):
            assert 0 < n <= soap_listing.CHUNK
            return self.f.read(n)

    monkeypatch.setattr(
        soap_listing,
        "create_urllib_context",
        lambda u: (ssl.create_default_context(), None),
    )
    urls = []
    ticks = []
    monkeypatch.setattr(
        soap_listing,
        "build_opener",
        lambda *a, **kw: SimpleNamespace(open=lambda *a, **kw: Response(0)),
    )
    assert (
        soap_listing.collect(
            URL,
            {},
            b"request",
            urls.append,
            space=lambda: True,
            progress=lambda: ticks.append(1),
        )
        == "completed"
        and urls == [URL, URL]
        and len(ticks) > 24
    )
    monkeypatch.setattr(
        soap_listing,
        "build_opener",
        lambda *a, **kw: SimpleNamespace(open=lambda *a, **kw: Response(1)),
    )
    with pytest.raises(CollectionHold, match="size_cap_or_truncation"):
        soap_listing.collect(
            URL,
            {},
            b"request",
            lambda u: None,
            space=lambda: True,
            progress=lambda: None,
        )
