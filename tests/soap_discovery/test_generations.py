import json
from datetime import UTC, datetime, timedelta

import pytest

from src.modules.daily_tender_run.soap_discovery.failure import Failure, FailureHold
from src.modules.daily_tender_run.soap_discovery.full_queue import FullQueue
from src.modules.daily_tender_run.soap_discovery.full_screen import export_screened
from src.modules.daily_tender_run.soap_discovery.generations import GenerationQueue
from src.modules.daily_tender_run.soap_discovery.resumable import (
    CollectionHold,
    js,
    put,
)
from src.modules.daily_tender_run.soap_discovery.soap_projection import digest

from .test_soap_catalog import K
from .test_soap_projection import archive, xml44

NOW = datetime(2026, 12, 7, 18, tzinfo=UTC)
GONE = "https://int.zakupki.gov.ru/gone.zip"
OLD = "https://int.zakupki.gov.ru/old.zip"
NEW = "https://int.zakupki.gov.ru/new.zip"


class Source:
    def __init__(self):
        self.calls = []
        self.generation = -1

    def list(self, k):
        self.generation += 1
        self.calls.append("LIST")
        return "completed", (GONE, OLD) if self.generation == 0 else (OLD, NEW)

    def download_to(self, url, path):
        self.calls.append(url)
        if url == GONE:
            raise FailureHold(Failure.DOWNLOAD_URL_GONE)
        # A reused URL isn't assumed unchanged: new listing contains a new record.
        index = 0 if self.generation == 0 else 1 if url == OLD else 0
        b = archive(
            [
                (
                    "n.xml",
                    xml44().replace(b"0123456789012345678", f"{index:019d}".encode()),
                )
            ]
        )
        put(path, b)
        return digest(b)


@pytest.fixture
def fixture(tmp_path):
    root = tmp_path.resolve()
    keys = root / "keys"
    keys.mkdir(mode=0o700)
    key = keys / "key"
    put(key, b"x" * 32)
    q = FullQueue.create(root / "queue")
    return GenerationQueue(q.root), key


def batch(q, key, t, now, n=2, gate=lambda: True):
    return q.batch(
        K, t, key_file=key, clock=lambda: now, batch_size=n, before_request=gate
    )


def test_new_generation_and_union(fixture):
    q, key = fixture
    t = Source()
    r = batch(q, key, t, NOW)
    assert (
        r["generation_count"] == 1
        and r["expired_links"] == 1
        and not r["refresh_ready"]
        and r["documents"] == 1
    )
    original = {
        str(p.relative_to(q.root)): digest(p.read_bytes())
        for p in q.root.rglob("*")
        if p.is_file()
    }
    assert t.calls == ["LIST", GONE, OLD]
    assert batch(q, key, t, NOW + timedelta(seconds=59)) == r and t.calls == [
        "LIST",
        GONE,
        OLD,
    ]
    r = batch(q, key, t, NOW + timedelta(seconds=60), n=1, gate=lambda: False)
    assert r["refresh_ready"] and not q._root(K).exists()
    r = batch(GenerationQueue(q.root), key, t, NOW + timedelta(seconds=60), n=1)
    assert (
        r["generation_count"] == 2
        and r["status"] == "PENDING"
        and r["documents"] == 2
        and r["pending"] == 1
    )
    r = batch(GenerationQueue(q.root), key, t, NOW + timedelta(seconds=61))
    assert (
        r["status"] == "REVIEW"
        and r["latest_generation_status"] == "VERIFIED"
        and r["historical_gaps"]
        and r["documents"] == 3
        and r["verified"] == 3
    )
    assert t.calls == ["LIST", GONE, OLD, "LIST", OLD, NEW]
    assert all(digest((q.root / p).read_bytes()) == h for p, h in original.items())
    assert batch(q, key, t, NOW + timedelta(seconds=1000)) == r and len(t.calls) == 6
    out = key.parent / "screen"
    report = export_screened(
        q, (K,), ("arvectum-it",), now=NOW + timedelta(seconds=1000), output=out
    )
    assert (
        report["status"] == "PARTIAL_OR_REVIEW"
        and report["documents"] == 3
        and report["selected"] == 2
        and report["profiles"]["arvectum-it"]["screened"] == 2
    )
    link = q._root(K) / "00000001/generation.json"
    e = json.loads(link.read_bytes())
    e["parent_status_sha256"] = "0" * 64
    link.write_bytes(js(e))
    with pytest.raises(CollectionHold, match="generation_binding"):
        q.status(K)
    assert len(t.calls) == 6


def test_generation_repeated_gone_paced(fixture):
    q, key = fixture
    t = Source()
    t.list = lambda k: (t.calls.append("LIST") or "completed", (GONE,))
    r = batch(q, key, t, NOW)
    assert r["refresh_after_utc"] == (NOW + timedelta(seconds=60)).isoformat()
    r = batch(q, key, t, NOW + timedelta(seconds=60))
    assert (
        r["generation_count"] == 2
        and r["refresh_after_utc"] == (NOW + timedelta(seconds=180)).isoformat()
    )
    assert t.calls == ["LIST", GONE, "LIST", GONE]
    r = batch(q, key, t, NOW + timedelta(seconds=179))
    assert not r["refresh_ready"] and len(t.calls) == 4
    r = batch(q, key, t, NOW + timedelta(seconds=180))
    assert r["generation_count"] == 3 and r["expired_links"] == 3 and len(t.calls) == 6


def test_stock_fresh_generation(tmp_path):
    import os
    import subprocess
    import sys

    from src.modules.daily_tender_run.soap_discovery.queue_runner import closed_day
    from src.modules.daily_tender_run.soap_discovery.soap_catalog import SliceKey

    from .test_admission_cli_chain import HOOK, SCRIPT, SOURCE
    from .test_runner import gov

    base = tmp_path.resolve()
    root = base / "root"
    root.mkdir(mode=0o700)
    (root / "scratch").mkdir(mode=0o700)
    FullQueue.create(root / "store")
    put(root / "cycle.lock", b"")
    keys = base / "keys"
    keys.mkdir(mode=0o700)
    key = keys / "key"
    put(key, b"q" * 32)
    day = closed_day(datetime.now(UTC))
    k = SliceKey("PRIZ", "77", day)
    raw = js(
        {
            "schema": 2,
            "first_day": day.isoformat(),
            "last_day": day.isoformat(),
            "regions": ["77"],
            "document_types": [k.document_type],
        }
    )
    put(root / "plan.json", raw)
    pin = digest(raw)
    g = base / "governor.json"
    put(g, gov(checked_at_utc=datetime.now(UTC).isoformat()))
    hook = base / "hooks"
    hook.mkdir(mode=0o700)
    put(hook / "one.zip", archive([("good.xml", xml44())]))
    put(
        hook / "two.zip",
        archive(
            [
                (
                    "good.xml",
                    xml44().replace(b"0123456789012345678", b"1123456789012345678"),
                )
            ]
        ),
    )
    put(
        hook / "response.xml",
        b"<Envelope><Body><getDocsByOrgRegionResponse><archiveUrl>https://int.zakupki.gov.ru/one.zip</archiveUrl><archiveUrl>https://int.zakupki.gov.ru/two.zip</archiveUrl></getDocsByOrgRegionResponse></Body></Envelope>",
    )
    extra = """
    from src.modules.daily_tender_run.soap_discovery import streaming
    from urllib.parse import urlsplit
    import ssl
    from urllib.error import HTTPError
    from datetime import timedelta
    from src.modules.daily_tender_run.soap_discovery import retry_journal
    real_failure=retry_journal.failure_record
    retry_journal.failure_record=lambda path,expected,exc,now,number:real_failure(path,expected,exc,now-timedelta(seconds=61),number)
    class Response:
        status=200
        def __init__(self,p):self.f=p.open('rb');self.headers={'Content-Length':str(p.stat().st_size)}
        def __enter__(self):return self
        def __exit__(self,*a):self.f.close()
        def read1(self,n):return self.f.read(n)
    def open_fixture(req,timeout):
        assert req.get_method()=='GET'
        record('GET')
        if urlsplit(req.full_url).path.endswith("one.zip"):
            raise HTTPError(req.full_url,410,"SYNTHETIC_GONE",{},None)
        return Response(base/Path(urlsplit(req.full_url).path).name)
    streaming.create_urllib_context=lambda url:(ssl.create_default_context(),None)
    streaming.build_opener=lambda *a,**kw:SimpleNamespace(open=open_fixture)
"""
    put(
        hook / "sitecustomize.py",
        HOOK.replace(
            "except BaseException:\n", extra + "except BaseException:\n", 1
        ).encode(),
    )
    for name in ("home", "tmp"):
        (base / name).mkdir(mode=0o700)
    env = {
        "PATH": os.defpath,
        "HOME": str(base / "home"),
        "TMPDIR": str(base / "tmp"),
        "PYTHONPATH": os.pathsep.join((str(hook), str(SOURCE))),
        "PYTHONNOUSERSITE": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "SOAP_TEST_ROOT": str(root),
        "SOAP_TEST_DAY": day.isoformat(),
    }

    def invoke(*args):
        g.write_bytes(gov(checked_at_utc=datetime.now(UTC).isoformat()))
        cmd = [
            sys.executable,
            "-B",
            str(SCRIPT),
            "--full-queue",
            "--store-root",
            str(root),
            "--plan-sha256",
            pin,
            *args,
        ]
        p = subprocess.Popen(
            cmd,
            cwd=base,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        out, err = p.communicate(timeout=40)
        assert not err and p.returncode == 20, (p.returncode, err, out)
        return json.loads(out), p.pid

    def calls():
        return [
            json.loads(line) for line in (hook / "calls.jsonl").read_text().splitlines()
        ]

    args = (
        "--collect",
        "--governor",
        str(g),
        "--queue-key-file",
        str(key),
        "--archive-batch",
        "2",
    )
    r, pid = invoke(*args)
    c = r["cells"][0]
    assert (
        c["status"] == "REVIEW"
        and c["refresh_ready"]
        and c["documents"] == 1
        and c["expired_links"] == 1
    )
    assert [x["kind"] for x in calls()] == ["settings", "POST", "GET", "GET"]
    assert all(x["parent"] == pid and x["pid"] != pid for x in calls())
    original = {
        str(p.relative_to(root)): digest(p.read_bytes())
        for p in root.rglob("*")
        if p.is_file()
    }
    # New generation reuses two.zip but the contents changed; new three.zip repeats original notice.
    (hook / "two.zip").write_bytes(
        archive(
            [
                (
                    "good.xml",
                    xml44().replace(b"0123456789012345678", b"2123456789012345678"),
                )
            ]
        )
    )
    put(
        hook / "three.zip",
        archive(
            [
                (
                    "good.xml",
                    xml44().replace(b"0123456789012345678", b"1123456789012345678"),
                )
            ]
        ),
    )
    (hook / "response.xml").write_bytes(
        b"<Envelope><Body><getDocsByOrgRegionResponse><archiveUrl>https://int.zakupki.gov.ru/two.zip</archiveUrl><archiveUrl>https://int.zakupki.gov.ru/three.zip</archiveUrl></getDocsByOrgRegionResponse></Body></Envelope>"
    )
    r, pid = invoke(*args)
    c = r["cells"][0]
    assert (
        c["status"] == "REVIEW"
        and c["latest_generation_status"] == "VERIFIED"
        and c["generation_count"] == 2
        and c["documents"] == 3
        and c["historical_gaps"]
    )
    prior = calls()
    assert [x["kind"] for x in prior] == ["settings", "POST", "GET", "GET"] * 2
    assert all(x["parent"] == pid and x["pid"] != pid for x in prior[-4:])
    assert all(digest((root / p).read_bytes()) == h for p, h in original.items())
    r, _ = invoke(*args)
    assert r["cycle"] is None and calls() == prior
    out = keys / "screen"
    r, _ = invoke("--screen-output", str(out), "--profile", "arvectum-it")
    assert (
        r["status"] == "PARTIAL_OR_REVIEW"
        and r["selected"] == 2
        and r["profiles"]["arvectum-it"]["screened"] == 2
        and r["documents"] == 3
        and calls() == prior
    )
