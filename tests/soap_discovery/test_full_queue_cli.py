"""Stock CLI and real worker, source/settings isolated and synthetic."""

import json
import os
import subprocess
import sys
import zipfile
from datetime import UTC, datetime, timedelta

from src.modules.daily_tender_run.soap_discovery.full_queue import FullQueue
from src.modules.daily_tender_run.soap_discovery.resumable import js, put
from src.modules.daily_tender_run.soap_discovery.soap_catalog import SliceKey
from src.modules.daily_tender_run.soap_discovery.soap_projection import digest

from .test_admission_cli_chain import (
    FIXTURE_SETUP,
    HOOK,
    SCRIPT,
    SOURCE,
    write_fixture_hook,
)
from .test_runner import gov
from .test_soap_projection import archive, xml44


def test_actual_stock_batches_without_scope_cap(tmp_path):
    base = tmp_path.resolve()
    root = base / "root"
    root.mkdir(mode=0o700)
    (root / "scratch").mkdir(mode=0o700)
    q = FullQueue.create(root / "store")
    put(root / "cycle.lock", b"")
    keys = base / "keys"
    keys.mkdir(mode=0o700)
    key_file = keys / "queue-key"
    put(key_file, b"Q" * 32)
    now = datetime.now(UTC)
    day = now.date() - timedelta(days=1)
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
    put(g, gov(checked_at_utc=now.isoformat()))
    hook = base / "hooks"
    hook.mkdir(mode=0o700)
    secret = "SYNTHETIC_FULL_QUEUE_SECRET"
    urls = [f"https://int.zakupki.gov.ru/{i}.zip?token={secret}" for i in range(18)]
    for i in range(18):
        put(
            hook / f"{i}.zip",
            archive(
                [
                    (
                        f"n-{j}.xml",
                        xml44().replace(
                            b"0123456789012345678", f"{i * 120 + j:019d}".encode()
                        ),
                    )
                    for j in range(120)
                ]
            ),
        )
    put(
        hook / "response.xml",
        (
            "<Envelope><Body><getDocsByOrgRegionResponse>"
            + "".join(f"<archiveUrl>{u}</archiveUrl>" for u in urls)
            + "<!--"
            + "x" * (6 * 1024 * 1024)
            + "-->"
            + "</getDocsByOrgRegionResponse></Body></Envelope>"
        ).encode(),
    )
    # A real disk-streamed response above the old 8 MiB cap. No random data.
    big = hook / "0.zip"
    with zipfile.ZipFile(big, "w", compression=zipfile.ZIP_STORED) as z:
        for j in range(120):
            raw = xml44().replace(b"0123456789012345678", f"{j:019d}".encode())
            padding = 5 * 1024 * 1024 if j == 0 else 80000
            z.writestr(f"n-{j}.xml", raw + b"<!--" + b"x" * padding + b"-->")
    assert big.stat().st_size > 8 * 1024 * 1024
    extra = """
    from src.modules.daily_tender_run.soap_discovery import streaming
    from urllib.parse import urlsplit
    import ssl
    class Response:
        status=200
        def __init__(self,p):
            self.f=p.open('rb');self.headers={'Content-Length':str(p.stat().st_size)}
        def __enter__(self):return self
        def __exit__(self,*a):self.f.close()
        def read1(self,n):
            assert 0<n<=streaming.CHUNK
            return self.f.read(n)
    def open_fixture(req,timeout):
        assert req.get_method()=='GET'
        record('GET')
        return Response(base/Path(urlsplit(req.full_url).path).name)
    streaming.create_urllib_context=lambda url:(ssl.create_default_context(),None)
    streaming.build_opener=lambda *a,**kw:SimpleNamespace(open=open_fixture)
"""
    h = HOOK.replace("except BaseException:\n", extra + "except BaseException:\n", 1)
    assert h != HOOK
    write_fixture_hook(hook, h)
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

    def invoke(collect=True, screen=None):
        args = [
            sys.executable,
            "-B",
            str(SCRIPT),
            "--full-queue",
            "--store-root",
            str(root),
            "--plan-sha256",
            pin,
            "--governor",
            str(g),
            "--queue-key-file",
            str(key_file),
            "--archive-batch",
            "2",
        ]
        if screen is not None:
            i = args.index("--queue-key-file")
            del args[i : i + 2]
            args.extend(["--screen-output", str(screen), "--profile", "arvectum-it"])
        if collect:
            args.append("--collect")
        p = subprocess.Popen(
            args,
            cwd=base,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        out, err = p.communicate(timeout=40)
        assert not err and p.returncode in (0, 20), (p.returncode, err, out)
        return p.returncode, json.loads(out), p.pid

    def calls():
        p = hook / "calls.jsonl"
        return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []

    g.write_bytes(gov(mode="hold", checked_at_utc=datetime.now(UTC).isoformat()))
    code, r, _pid = invoke()
    assert code == 20 and r["cycle"]["status"] == "PAUSED" and calls() == []
    # Q01: settings failure is safely classified before any source/intent.
    original = (hook / FIXTURE_SETUP).read_bytes()
    altered = original.replace(
        b"        return settings.ZakupkiSoapSettings(",
        b"        raise RuntimeError('SYNTHETIC_Q01_PRIVATE_MARKER')\n        return settings.ZakupkiSoapSettings(",
        1,
    )
    assert altered != original
    (hook / FIXTURE_SETUP).write_bytes(altered)
    g.write_bytes(gov(checked_at_utc=datetime.now(UTC).isoformat()))
    code, r, _pid = invoke()
    assert (
        code == 20
        and r["cycle"]["reason"] == "SETTINGS_REJECTED"
        and r["cells"][0]["status"] == "MISSING"
    )
    assert [x["kind"] for x in calls()] == ["settings"] and not list(
        q.store.cells.iterdir()
    )
    assert "SYNTHETIC_Q01_PRIVATE_MARKER" not in json.dumps(r)
    (hook / FIXTURE_SETUP).write_bytes(original)
    for i in range(9):
        g.write_bytes(gov(checked_at_utc=datetime.now(UTC).isoformat()))
        prior = len(calls())
        code, r, pid = invoke()
        c = r["cells"][0]
        assert (
            c["listed"] == 18
            and c["verified"] == 2 * (i + 1)
            and c["pending"] == 18 - 2 * (i + 1)
        ), r
        assert code == (0 if i == 8 else 20)
        current = calls()[prior:]
        assert [x["kind"] for x in current] == (
            ["settings", "POST", "GET", "GET"] if i == 0 else ["settings", "GET", "GET"]
        )
        assert all(x["parent"] == pid and x["pid"] != pid for x in current)
    assert (
        q.status(k)["documents"] == 2160 and sum(1 for _ in q.iter_documents(k)) == 2160
    )
    before = {
        str(p.relative_to(root)): digest(p.read_bytes())
        for p in root.rglob("*")
        if p.is_file()
    }
    prior = calls()
    for collect in (False, True):
        code, r, _pid = invoke(collect)
        assert code == 0 and r["cycle"] is None and calls() == prior
    assert (
        sum(c["kind"] == "POST" for c in prior) == 1
        and sum(c["kind"] == "GET" for c in prior) == 18
    )
    out = keys / "screened"
    code, r, _pid = invoke(False, screen=out)
    assert (
        code == 0
        and r["documents"] == r["selected"] == 2160
        and r["profiles"]["arvectum-it"]["screened"] == 2160
    )
    assert (
        calls() == prior
        and len((out / "screened.jsonl").read_text().splitlines()) == 2160
    )
    assert before == {
        str(p.relative_to(root)): digest(p.read_bytes())
        for p in root.rglob("*")
        if p.is_file()
    }
    assert all(
        secret.encode() not in p.read_bytes() and b"Q" * 32 not in p.read_bytes()
        for p in root.rglob("*")
        if p.is_file()
    )

    # S01: a verified receipt requires its transfer journal, even after commit.
    from src.modules.daily_tender_run.soap_discovery.resumable import ident

    transfer = q.store.cells / ident(k) / "archive-00000001.transfer.json"
    original = transfer.read_bytes()
    transfer.unlink()
    code, r, _pid = invoke(False)
    assert code == 20 and r["cells"][0]["status"] == "REVIEW" and calls() == prior
    code, r, _pid = invoke()
    assert code == 20 and r["cycle"] is None and calls() == prior
    put(transfer, original)
    changed = json.loads(original)
    changed["archive_sha256"] = "0" * 64
    transfer.write_bytes(js(changed))
    code, r, _pid = invoke(False)
    assert code == 20 and r["cells"][0]["status"] == "REVIEW" and calls() == prior
    transfer.write_bytes(original)
    code, r, _pid = invoke(False)
    assert code == 0 and r["cells"][0]["status"] == "VERIFIED" and calls() == prior
