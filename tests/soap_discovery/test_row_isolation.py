import json
from datetime import UTC, datetime

import pytest

from src.modules.daily_tender_run.soap_discovery.full_queue import FullQueue
from src.modules.daily_tender_run.soap_discovery.full_screen import export_screened
from src.modules.daily_tender_run.soap_discovery.resumable import (
    CollectionHold,
    ident,
    js,
    put,
)
from src.modules.daily_tender_run.soap_discovery.soap_projection import (
    MAX_XML,
    ProjectionError,
    digest,
    scan,
)

from .test_soap_catalog import K
from .test_soap_projection import archive, xml44

NOW = datetime(2026, 12, 7, 18, tzinfo=UTC)
MARKER = "SYNTHETIC_PRIVATE_MEMBER_MARKER"
URL = "https://int.zakupki.gov.ru/archive.zip"


class Source:
    def __init__(self, entries):
        self.raw = archive(entries)
        self.calls = []

    def list(self, k):
        self.calls.append("LIST")
        return "completed", (URL,)

    def download(self, url, cap):
        self.calls.append(url)
        return self.raw


@pytest.fixture
def fixture(tmp_path):
    base = tmp_path.resolve()
    keys = base / "keys"
    keys.mkdir(mode=0o700)
    key = keys / "key"
    put(key, b"q" * 32)
    return FullQueue.create(base / "queue"), key


def batch(q, key, t):
    return q.batch(K, t, key_file=key, clock=lambda: NOW, batch_size=2)


def witness(q):
    return {
        str(p.relative_to(q.root)): digest(p.read_bytes())
        for p in q.root.rglob("*")
        if p.is_file()
    }


def test_mixed_archive_keeps_all_valid_notices_and_explicit_review(fixture):
    q, key = fixture
    t = Source(
        [
            ("first.xml", xml44()),
            (MARKER + ".xml", b"<bad>" + MARKER.encode()),
            ("too-large.xml", b"x" * (MAX_XML + 1)),
            (
                "last.xml",
                xml44().replace(b"0123456789012345678", b"1123456789012345678"),
            ),
        ]
    )
    r = batch(q, key, t)
    assert (
        r["status"] == "REVIEW"
        and r["documents"] == 2
        and r["rejected_members"] == 2
        and r["partial_archives"] == 1
        and r["pending"] == 0
    )
    assert t.calls == ["LIST", URL]
    d = q.store.cells / ident(K)
    assert not (d / "complete-v2.json").exists()
    receipt = json.loads((d / "archive-00000001.json").read_bytes())
    assert receipt["rejected_members"] == 2 and receipt["xml_documents_inspected"] == 2
    before = witness(q)
    assert (
        batch(FullQueue(q.root), key, t) == r
        and t.calls == ["LIST", URL]
        and witness(q) == before
    )
    with pytest.raises(CollectionHold, match="queue_not_complete"):
        list(q.iter_documents(K))
    rejects = []
    rows = list(q.iter_documents(K, allow_partial=True, on_reject=rejects.append))
    assert (
        len(rows) == 2
        and [e["reason"] for e in rejects] == ["XML_PARSE", "XML_PARSE"]
        and [e["member_index"] for e in rejects] == [2, 3]
    )
    assert receipt["rejection_chain_sha256"] == digest(b"".join(js(e) for e in rejects))
    assert MARKER not in json.dumps(rejects)
    out = key.parent / "screen"
    report = export_screened(q, (K,), ("arvectum-it",), now=NOW, output=out)
    records = [
        json.loads(line) for line in (out / "screened.jsonl").read_text().splitlines()
    ]
    assert (
        report["status"] == "PARTIAL_OR_REVIEW"
        and report["rejected_members"] == 2
        and report["profiles"]["arvectum-it"]["screened"] == 2
    )
    assert [x["kind"] for x in records].count("member_review") == 2 and [
        x["kind"] for x in records
    ].count("screened") == 2
    assert all(
        not x["coverage_complete"] for x in records
    ) and MARKER not in json.dumps(records)
    assert witness(q) == before
    # Missing or manipulated rejection evidence must never imply completion.
    receipt["rejection_chain_sha256"] = "0" * 64
    (d / "archive-00000001.json").write_bytes(js(receipt))
    with pytest.raises(CollectionHold, match="archive_binding"):
        q.status(K)
    assert t.calls == ["LIST", URL]


def test_all_members_invalid_is_not_empty_market(fixture):
    q, key = fixture
    t = Source([("bad.xml", b"bad")])
    r = batch(q, key, t)
    assert (
        r["status"] == "REVIEW"
        and r["documents"] == 0
        and r["rejected_members"] == 1
        and r["partial_archives"] == 1
    )
    out = key.parent / "screen"
    report = export_screened(q, (K,), ("arvectum-it",), now=NOW, output=out)
    assert (
        report["status"] == "PARTIAL_OR_REVIEW"
        and report["rejected_members"] == 1
        and report["selected"] == 0
    )
    assert json.loads((out / "screened.jsonl").read_text())["kind"] == "member_review"


def test_structural_unsafe_archive_remains_review_and_legacy_strict(fixture):
    q, key = fixture
    t = Source([("good.xml", xml44()), ("../bad.xml", xml44())])
    with pytest.raises(ProjectionError):
        batch(q, key, t)
    r = q.status(K)
    assert r["status"] == "REVIEW" and r["documents"] == 0
    with pytest.raises(ProjectionError):
        scan(
            archive([("good.xml", xml44()), ("bad.xml", b"bad")]),
            digest(archive([("good.xml", xml44()), ("bad.xml", b"bad")])),
            "44fz",
        )


def test_crc_failure_is_local_to_member(fixture):
    import io
    import zipfile

    q, key = fixture
    t = Source([])
    buf = io.BytesIO()
    unique = b"CORRUPT-MEMBER-CONTENT-ABC"
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_STORED) as z:
        z.writestr("before.xml", xml44())
        z.writestr("corrupt.xml", unique)
        z.writestr(
            "after.xml", xml44().replace(b"0123456789012345678", b"1123456789012345678")
        )
    raw = buf.getvalue()
    assert raw.count(unique) == 1
    t.raw = raw.replace(unique, b"X" + unique[1:])
    r = batch(q, key, t)
    assert (
        r["status"] == "REVIEW" and r["documents"] == 2 and r["rejected_members"] == 1
    )
    rejects = []
    assert (
        len(list(q.iter_documents(K, allow_partial=True, on_reject=rejects.append)))
        == 2
    )
    assert rejects[0]["reason"] == "MEMBER_CRC" and rejects[0]["member_index"] == 2


@pytest.mark.parametrize("retry", [False, True])
def test_stock_partial_archive_then_pending_archive_and_screen(tmp_path, retry):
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
    q = FullQueue.create(root / "store")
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
    put(hook / "one.zip", archive([("good.xml", xml44()), (MARKER + ".xml", b"<bad>")]))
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
    class Response:
        status=200
        def __init__(self,p):self.f=p.open('rb');self.headers={'Content-Length':str(p.stat().st_size)}
        def __enter__(self):return self
        def __exit__(self,*a):self.f.close()
        def read1(self,n):return self.f.read(n)
    def open_fixture(req,timeout):
        assert req.get_method()=='GET'
        record('GET')
        return Response(base/Path(urlsplit(req.full_url).path).name)
    streaming.create_urllib_context=lambda url:(ssl.create_default_context(),None)
    streaming.build_opener=lambda *a,**kw:SimpleNamespace(open=open_fixture)
"""
    if retry:
        extra = extra.replace(
            "        return Response(base/Path(urlsplit(req.full_url).path).name)",
            """        marker=base/'failed-once'
        if not marker.exists():
            marker.write_text('synthetic');raise HTTPError(req.full_url,503,'SYNTHETIC_RETRY_MARKER',{},None)
        return Response(base/Path(urlsplit(req.full_url).path).name)""",
        )
        extra += """
    from urllib.error import HTTPError
    from datetime import datetime, timedelta
    from src.modules.daily_tender_run.soap_discovery import retry_journal
    from src.modules.daily_tender_run.soap_discovery.failure import FailureHold
    real_failure=retry_journal.failure_record
    # Age the whole synthetic observation consistently with its failure receipt.
    # Direct retry tests still cover the actual 60s admission gate.
    def aged_failure(path,expected,exc,now,number):
        shift=timedelta(seconds=61)
        if exc.access_failure is not None:
            obs=dict(exc.access_failure)
            for field in ('observed_at_utc','retry_not_before_utc'):
                if obs[field] is not None:
                    obs[field]=(datetime.fromisoformat(obs[field])-shift).isoformat()
            exc=FailureHold(exc.code,access_failure=obs)
        return real_failure(path,expected,exc,now-shift,number)
    retry_journal.failure_record=aged_failure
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
        "1",
    )
    if retry:
        r, pid = invoke(*args)
        c = r["cells"][0]
        assert (
            c["pending"] == 2
            and c["retry_ready"] == 1
            and c["retry_reasons"] == {"DOWNLOAD_HTTP_TRANSIENT": 1}
        )
        assert [x["kind"] for x in calls()] == ["settings", "POST", "GET"]
        assert all(x["parent"] == pid for x in calls())
    r, pid = invoke(*args)
    c = r["cells"][0]
    assert (
        c["status"] == "PENDING"
        and c["documents"] == 1
        and c["rejected_members"] == 1
        and c["pending"] == 1
    )
    expected = ["settings", "POST", "GET"] + (["settings", "GET"] if retry else [])
    assert [x["kind"] for x in calls()] == expected
    assert all(
        x["parent"] == pid and x["pid"] != pid
        for x in (calls()[-2:] if retry else calls())
    )
    r, pid = invoke(*args)
    c = r["cells"][0]
    assert (
        c["status"] == "REVIEW"
        and c["documents"] == 2
        and c["rejected_members"] == 1
        and c["pending"] == 0
    )
    before = witness(q)
    prior = calls()
    assert [x["kind"] for x in prior] == expected + ["settings", "GET"]
    assert all(x["parent"] == pid and x["pid"] != pid for x in prior[-2:])
    r, _ = invoke(*args)
    assert r["cycle"] is None and calls() == prior and witness(q) == before
    out = keys / "screen"
    r, _ = invoke("--screen-output", str(out), "--profile", "arvectum-it")
    assert (
        r["status"] == "PARTIAL_OR_REVIEW"
        and r["profiles"]["arvectum-it"]["screened"] == 2
        and r["rejected_members"] == 1
    )
    assert (
        calls() == prior
        and witness(q) == before
        and MARKER not in (out / "screened.jsonl").read_text()
    )
