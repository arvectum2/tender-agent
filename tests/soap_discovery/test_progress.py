import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from src.modules.daily_tender_run.soap_discovery.progress import acquire_slice
from src.modules.daily_tender_run.soap_discovery.resumable import (
    CollectionHold,
    Store,
    ident,
)
from src.modules.daily_tender_run.soap_discovery.schedule_policy import plan

from .test_soap_catalog import K
from .test_soap_projection import archive, xml44

NOW = datetime(2026, 12, 7, 18, tzinfo=UTC)
AGE = timedelta(days=2)
URLS = (
    "https://int.zakupki.gov.ru/a.zip?secret=test1",
    "https://int.zakupki.gov.ru/b.zip?secret=test2",
)


class Transport:
    def __init__(self):
        self.calls = []

    def list(self, key):
        self.calls.append("list")
        return "completed", URLS

    def resume_list(self, key, expected):
        self.calls.append("relist")
        return URLS

    def download(self, url, cap):
        self.calls.append(url)
        return archive(
            [
                (
                    "n.xml",
                    xml44(
                        version=1 if url == URLS[0] else 2,
                        published="2026-12-06T10:00:00+03:00"
                        if url == URLS[0]
                        else "2026-12-06T11:00:00+03:00",
                    ),
                )
            ]
        )


@pytest.fixture
def store(tmp_path):
    return Store.create(tmp_path.resolve() / "store")


def run(store, t, **kw):
    return acquire_slice(store, K, t, clock=lambda: NOW, max_age=AGE, **kw)


def stop_after(monkeypatch, store, index):
    from src.modules.daily_tender_run.soap_discovery import progress

    real = progress.put

    def put(p, b):
        real(p, b)
        if p.name == f"archive-{index:03d}.json":
            raise KeyboardInterrupt

    monkeypatch.setattr(progress, "put", put)
    t = Transport()
    with pytest.raises(KeyboardInterrupt):
        run(store, t)
    monkeypatch.setattr(progress, "put", real)
    return t


def test_normal(store):
    t = Transport()
    e = run(store, t)
    assert t.calls == ["list", *URLS] and len(e.archives) == 2
    t2 = Transport()
    assert run(Store(store.root), t2) == e and not t2.calls
    for p in store.root.rglob("*"):
        if p.is_file():
            assert b"secret=test" not in p.read_bytes()


def test_review_then_resume(monkeypatch, store):
    t = stop_after(monkeypatch, store, 1)
    assert t.calls == ["list", URLS[0]]
    t = Transport()
    with pytest.raises(CollectionHold, match="resume_review_required"):
        run(Store(store.root), t)
    assert not t.calls
    e = run(Store(store.root), t, resume_authorized=True)
    assert len(e.archives) == 2 and t.calls == ["relist", URLS[1]]


def test_all_saved_no_network(monkeypatch, store):
    stop_after(monkeypatch, store, 2)
    t = Transport()
    assert len(run(Store(store.root), t).archives) == 2 and not t.calls


def test_changed_listing(monkeypatch, store):
    stop_after(monkeypatch, store, 1)
    t = Transport()
    t.resume_list = lambda *args: tuple(reversed(URLS))
    with pytest.raises(CollectionHold, match="listing_changed"):
        run(store, t, resume_authorized=True)
    assert not t.calls
    with pytest.raises(FileExistsError):
        run(store, t, resume_authorized=True)


def test_corrupt_prefix(monkeypatch, store):
    stop_after(monkeypatch, store, 1)
    next(store.blobs.iterdir()).write_bytes(b"wrong")
    t = Transport()
    with pytest.raises((CollectionHold, ValueError)):
        run(store, t, resume_authorized=True)
    assert not t.calls


def test_ambiguous_get(store):
    t = Transport()

    def stop(*args):
        raise KeyboardInterrupt

    t.download = stop
    with pytest.raises(KeyboardInterrupt):
        run(store, t)
    t = Transport()
    with pytest.raises(CollectionHold, match="download_unknown"):
        run(store, t, resume_authorized=True)
    assert not t.calls


def test_zero(store):
    t = Transport()
    t.list = lambda key: ("no_data", ())
    with pytest.raises(CollectionHold, match="provider_incomplete"):
        run(store, t)
    assert not (store.cells / ident(K) / "commit.json").exists()


def test_budget(store):
    t = Transport()
    with pytest.raises(CollectionHold, match="listing_budget"):
        run(store, t, archive_budget=1)
    assert t.calls == ["list"]


def test_plan():
    a, b = plan(
        now=NOW,
        regions=("77", "78"),
        lookback=2,
        states={K: "VERIFIED_SLICE"},
        governor="normal",
        budget=8,
    )
    assert len(a) == 2 and K not in a and not b
    a, b = plan(
        now=NOW,
        regions=("77",),
        lookback=1,
        states={K: "STALE"},
        governor="reduced",
        budget=8,
    )
    assert len(a) == 1 and b == (K,)
    a, b = plan(
        now=NOW, regions=("77",), lookback=1, states={}, governor="hold", budget=8
    )
    assert not a and not b


def test_real_exit_prefix(store):
    code = """from pathlib import Path\nfrom soap_discovery.test_progress import Transport,run\nfrom src.modules.daily_tender_run.soap_discovery.resumable import Store\nfrom src.modules.daily_tender_run.soap_discovery import progress\nimport os,sys\nreal=progress.put\ndef stop(p,b):\n real(p,b)\n if p.name=="archive-001.json":os._exit(92)\nprogress.put=stop\nrun(Store(Path(sys.argv[1])),Transport())"""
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
    assert q.returncode == 92
    t = Transport()
    assert len(
        run(Store(store.root), t, resume_authorized=True).archives
    ) == 2 and t.calls == ["relist", URLS[1]]
