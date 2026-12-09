import io
import os
import ssl
import sys
import time
import zipfile
from types import SimpleNamespace

import pytest

from src.modules.daily_tender_run.soap_discovery import full_queue, streaming
from src.modules.daily_tender_run.soap_discovery.failure import Failure, FailureHold
from src.modules.daily_tender_run.soap_discovery.progress_supervisor import (
    supervise_progress,
)
from src.modules.daily_tender_run.soap_discovery.resumable import (
    CollectionHold,
    ident,
    put,
)
from src.modules.daily_tender_run.soap_discovery.soap_projection import digest

from .test_full_queue import NOW, K, Source
from .test_soap_projection import xml44


@pytest.fixture(name="setup")
def queue_setup(tmp_path):
    base = tmp_path.resolve()
    keys = base / "keys"
    keys.mkdir(mode=0o700)
    key = keys / "fixture"
    put(key, b"k" * 32)
    return full_queue.FullQueue.create(base / "queue"), key


class Response:
    status = 200

    def __init__(self, b, size=None):
        self.f = io.BytesIO(b)
        self.headers = {"Content-Length": str(len(b) if size is None else size)}
        self.reads = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.f.close()

    def read1(self, n):
        assert 0 < n <= streaming.CHUNK
        self.reads.append(n)
        return self.f.read(n)


def install(monkeypatch, r):
    monkeypatch.setattr(
        streaming,
        "create_urllib_context",
        lambda url: (ssl.create_default_context(), None),
    )
    monkeypatch.setattr(
        streaming,
        "build_opener",
        lambda *a, **kw: SimpleNamespace(open=lambda *a, **kw: r),
    )


def test_stream_get_large_and_hash(monkeypatch, tmp_path):
    p = tmp_path.resolve() / "private"
    p.mkdir(mode=0o700)
    b = b"PK" + b"X" * (11 * 1024 * 1024)
    r = Response(b)
    install(monkeypatch, r)
    ticks = []
    path = p / "archive.part"
    h = streaming.stream_get(
        "https://int.zakupki.gov.ru/archive.zip",
        {},
        path,
        space=lambda: True,
        progress=lambda: ticks.append(1),
    )
    assert (
        h == digest(b)
        and path.read_bytes() == b
        and len(ticks) > 40
        and len(r.reads) > 40
    )


def test_nonzip_not_persisted(monkeypatch, tmp_path):
    p = tmp_path.resolve() / "private"
    p.mkdir(mode=0o700)
    install(monkeypatch, Response(b"NOT-ZIP-SYNTHETIC-SECRET"))
    with pytest.raises(FailureHold) as e:
        streaming.stream_get(
            "https://int.zakupki.gov.ru/archive.zip",
            {},
            p / "archive.part",
            space=lambda: True,
            progress=lambda: None,
        )
    assert e.value.code is Failure.ARCHIVE_INVALID and not list(p.iterdir())


def test_truncation_and_disk_hold_preserve_prefix(monkeypatch, tmp_path):
    p = tmp_path.resolve() / "private"
    p.mkdir(mode=0o700)
    b = b"PK" + b"x" * 100
    install(monkeypatch, Response(b, size=len(b) + 1))
    with pytest.raises(CollectionHold, match="size_cap_or_truncation"):
        streaming.stream_get(
            "https://int.zakupki.gov.ru/archive.zip",
            {},
            p / "a.part",
            space=lambda: True,
            progress=lambda: None,
        )
    assert (p / "a.part").read_bytes() == b
    install(monkeypatch, Response(b))
    g = iter([True, True, False])
    with pytest.raises(CollectionHold, match="disk_admission"):
        streaming.stream_get(
            "https://int.zakupki.gov.ru/archive.zip",
            {},
            p / "b.part",
            space=lambda: next(g),
            progress=lambda: None,
        )
    assert (p / "b.part").read_bytes() == b"PK"


def test_expanded_archive_over_64_mib(setup):
    q, key = setup
    t = Source(1, 1)

    def download_to(url, path):
        t.calls.append(url)
        with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as z:
            for j in range(70):
                raw = xml44().replace(b"0123456789012345678", f"{j:019d}".encode())
                z.writestr(f"n-{j}.xml", raw + b"<!--" + b"x" * (1024 * 1024) + b"-->")
        os.chmod(path, 0o600)
        with streaming.open_blob(path) as f:
            return streaming.hash_stream(f)

    t.download_to = download_to
    r = q.batch(K, t, key_file=key, clock=lambda: NOW, batch_size=1)
    assert (
        r["status"] == "VERIFIED"
        and r["documents"] == 70
        and t.calls == ["LIST", *t.urls]
    )
    assert sum(1 for _ in q.iter_documents(K)) == 70


@pytest.mark.parametrize("stage", ["before_scan", "after_seal"])
def test_local_resume_after_completed_transfer(setup, monkeypatch, stage):
    q, key = setup
    t = Source(1, 1)
    if stage == "before_scan":
        name = "iter_queue_documents"
        real = getattr(full_queue, name)

        def interrupt(*a, **kw):
            raise KeyboardInterrupt

        monkeypatch.setattr(full_queue, name, interrupt)
    else:
        name = "seal_blob"
        real = getattr(streaming, name)

        def interrupt(*a, **kw):
            real(*a, **kw)
            raise KeyboardInterrupt

        monkeypatch.setattr(streaming, name, interrupt)
    with pytest.raises(KeyboardInterrupt):
        q.batch(K, t, key_file=key, clock=lambda: NOW, batch_size=1)
    monkeypatch.setattr(full_queue if stage == "before_scan" else streaming, name, real)
    r = q.status(K)
    assert r["local_pending"] == 1 and r["status"] == "PENDING"
    r = full_queue.FullQueue(q.root).batch(
        K, t, key_file=key, clock=lambda: NOW, batch_size=1
    )
    assert (
        r["status"] == "VERIFIED"
        and t.calls == ["LIST", *t.urls]
        and r["documents"] == 1
    )


def test_invalid_transferred_archive_review(setup):
    q, key = setup
    t = Source(1, 1)

    def broken(url, cap):
        t.calls.append(url)
        return b"PKbroken"

    t.download = broken
    with pytest.raises(ValueError):
        q.batch(K, t, key_file=key, clock=lambda: NOW, batch_size=1)
    r = q.status(K)
    assert r["status"] == "REVIEW" and r["review"] == 1 and r["pending"] == 0
    assert (q.store.cells / ident(K) / "archive-00000001.invalid.json").is_file()
    assert q.batch(
        K, t, key_file=key, clock=lambda: NOW, batch_size=1
    ) == r and t.calls == ["LIST", *t.urls]


def test_progress_supervisor_long_active_and_idle(tmp_path):
    p = tmp_path.resolve() / "lock"
    put(p, b"")
    fd = os.open(p, os.O_RDONLY)
    try:
        start = time.monotonic()
        r = supervise_progress(
            [
                sys.executable,
                "-B",
                "-c",
                'import os,sys,time;f=int(sys.argv[1]);[(os.write(f,b"."),time.sleep(.15)) for _ in range(8)]',
            ],
            lock_fd=fd,
            idle=0.5,
        )
        assert r == "EXIT_OK" and time.monotonic() - start > 1
        start = time.monotonic()
        r = supervise_progress(
            [sys.executable, "-B", "-c", "import time;time.sleep(5)"],
            lock_fd=fd,
            idle=0.5,
        )
        assert r == "TIMEOUT_HOLD" and time.monotonic() - start < 3
    finally:
        os.close(fd)
