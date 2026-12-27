"""Native actual pilot CLI, queue runner and worker with socket-denied HTTP fixtures."""

import json
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta

import pytest

from scripts.run_soap_full_queue_pilot import cell_action
from src.modules.daily_tender_run.soap_discovery.full_queue import FullQueue
from src.modules.daily_tender_run.soap_discovery.resumable import ident, js, put
from src.modules.daily_tender_run.soap_discovery.soap_catalog import SliceKey
from src.modules.daily_tender_run.soap_discovery.soap_projection import digest

from .test_admission_cli_chain import HOOK, SOURCE, write_fixture_hook
from .test_runner import gov
from .test_soap_projection import archive, xml44

PILOT = SOURCE / "scripts/run_soap_full_queue_pilot.py"
STREAMING_HTTP = """
    from src.modules.daily_tender_run.soap_discovery import streaming
    from urllib.parse import urlsplit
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


def test_stop_on_uncertainty_and_no_hidden_relist():
    base = {
        "status": "PENDING",
        "listed": 4,
        "distinct": 4,
        "verified": 2,
        "pending": 2,
    }
    assert (
        cell_action(base, already_started=True, total_cap=4)
        == "CONTINUE_SAVED_ARCHIVES"
    )
    for field, value in (
        ("expired_links", 1),
        ("generation_count", 1),
        ("refresh_ready", True),
        ("retry_waiting", 1),
        ("retry_ready", 1),
        ("retry_reasons", {"HTTP": 1}),
        ("local_pending", 1),
        ("pending", 1),
    ):
        assert (
            cell_action(base | {field: value}, already_started=True, total_cap=4)
            == "STOP_REVIEW"
        )
    assert (
        cell_action({"status": "MISSING"}, already_started=True, total_cap=4)
        == "STOP_PREVIOUS_ATTEMPT"
    )
    assert (
        cell_action(base, already_started=False, total_cap=4) == "STOP_FOREIGN_ATTEMPT"
    )


@pytest.mark.parametrize("cap", [4, 6])
def test_one_listing_no_retry_complete_or_hold_without_truncation(tmp_path, cap):
    base = tmp_path.resolve()
    store, keys, hooks, home = (
        base / d for d in ("source-store", "keys", "hooks", "home")
    )
    for d in (store, keys, hooks, home, store / "scratch"):
        d.mkdir(mode=0o700)
    q = FullQueue.create(store / "store")
    for file in (store / "cycle.lock", store / "pilot.lock"):
        put(file, b"")
    key_file = keys / "key"
    put(key_file, b"t" * 32)
    governor = base / "governor"
    day = datetime.now(UTC).date() - timedelta(days=2)
    k = SliceKey("PRIZ", "78", day)
    plan = js(
        {
            "schema": 2,
            "first_day": day.isoformat(),
            "last_day": day.isoformat(),
            "regions": ["78"],
            "document_types": [k.document_type],
        }
    )
    put(store / "plan.json", plan)
    secret = "SYNTHETIC_PILOT_NEVER_LOG"
    urls = [f"https://int.zakupki.gov.ru/{i}.zip?token={secret}" for i in range(5)]
    ran = []
    for i in range(5):
        member = xml44().replace(b"0123456789012345678", f"{i:019d}".encode())
        put(hooks / f"{i}.zip", archive([("fixture.xml", member)]))
    put(
        hooks / "response.xml",
        (
            "<Envelope><Body><getDocsByOrgRegionResponse>"
            + "".join(f"<archiveUrl>{u}</archiveUrl>" for u in urls)
            + "</getDocsByOrgRegionResponse></Body></Envelope>"
        ).encode(),
    )
    write_fixture_hook(
        hooks,
        HOOK.replace(
            "except BaseException:\n", STREAMING_HTTP + "except BaseException:\n", 1
        ),
    )
    # Keep real worker and parent admission; permit the added exact CLI as parent.
    startup = hooks / "sitecustomize.py"
    startup.write_text(
        startup.read_text().replace(
            "not in (", f"not in ({str(PILOT.resolve())!r}, ", 1
        )
    )
    e = {
        "PATH": os.defpath,
        "HOME": str(home),
        "PYTHONPATH": os.pathsep.join((str(hooks), str(SOURCE))),
        "PYTHONNOUSERSITE": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "SOAP_TEST_ROOT": str(store),
        "SOAP_TEST_DAY": day.isoformat(),
    }

    def invoke(collect=False):
        args = [
            sys.executable,
            "-B",
            str(PILOT),
            "--store-root",
            str(store),
            "--plan-sha256",
            digest(plan),
            "--queue-key-file",
            str(key_file),
            "--governor",
            str(governor),
            "--exact-cell",
            ident(k),
            "--total-get-cap",
            str(cap),
        ]
        if collect:
            args += ["--collect"]
        result = subprocess.run(
            args,
            env=e,
            cwd=base,
            capture_output=True,
            text=True,
            timeout=40,
            check=False,
        )
        assert not result.stderr and result.returncode in (0, 20), (
            result.returncode,
            result.stderr,
            result.stdout,
        )
        return json.loads(result.stdout)

    def calls():
        p = hooks / "calls.jsonl"
        return (
            [
                v["kind"]
                for v in map(json.loads, p.read_text().splitlines())
                if v["kind"] != "settings"
            ]
            if p.exists()
            else []
        )

    put(governor, gov(checked_at_utc=datetime.now(UTC).isoformat()))
    assert invoke()["action"] == "START_FIRST_LISTING" and not calls()
    first = invoke(True)
    ran.append(first)
    marker = store / "pilot-start.json"
    assert (
        first["state"]["listed"] == 5
        and first["state"]["verified"] == 2
        and marker.is_file()
    )
    assert calls() == ["POST", "GET", "GET"]
    if cap == 4:
        assert first["action"] == "STOP_TOTAL_GET_CAP"
        assert invoke(True)["action"] == "STOP_TOTAL_GET_CAP"
        assert calls() == ["POST", "GET", "GET"]
        assert (
            q.status(k)["pending"] == 3
            and len(list(q.iter_documents(k, allow_partial=True))) == 2
        )
    else:
        assert (
            first["action"] == "CONTINUE_SAVED_ARCHIVES"
            and first["state"]["pending"] == 3
        )
        second = invoke(True)
        assert second["state"]["verified"] == 4 and second["state"]["pending"] == 1
        assert calls() == ["POST", "GET", "GET", "GET", "GET"]
        final = invoke(True)
        assert final["action"] == "COMPLETE" and final["state"]["verified"] == 5
        assert invoke(True)["action"] == "COMPLETE"
        assert calls() == ["POST", *["GET"] * 5]
        assert len(list(q.iter_documents(k))) == 5
    assert all(
        secret.encode() not in p.read_bytes() for p in store.rglob("*") if p.is_file()
    )


def test_state_interposition_rejected_under_actual_queue_lock(tmp_path, monkeypatch):
    from scripts.run_soap_full_queue_pilot import run
    from src.modules.daily_tender_run.soap_discovery import queue_runner

    d = tmp_path.resolve()
    root = d / "root"
    root.mkdir(mode=0o700)
    (root / "scratch").mkdir(mode=0o700)
    FullQueue.create(root / "store")
    for n in ("pilot.lock", "cycle.lock"):
        put(root / n, b"")
    private = d / "keys"
    private.mkdir(mode=0o700)
    key_path = private / "key"
    put(key_path, b"x" * 32)
    governor = d / "governor"
    put(governor, gov(checked_at_utc=datetime.now(UTC).isoformat()))
    day = queue_runner.closed_day(datetime.now(UTC))
    key = SliceKey("PRIZ", "78", day)
    plan = js(
        {
            "schema": 2,
            "regions": ["78"],
            "first_day": day.isoformat(),
            "last_day": day.isoformat(),
            "document_types": [key.document_type],
        }
    )
    put(root / "plan.json", plan)

    original = queue_runner.inspect

    def changed(root, pin, queue, now):
        result, eligible = original(root, pin, queue, now)
        result["cells"][0].update(
            status="PENDING", listed=5, verified=2, pending=3, distinct=5
        )
        return result, eligible

    def execute(root, pin, **kwargs):
        if kwargs.get("collect"):
            monkeypatch.setattr(queue_runner, "inspect", changed)
        return queue_runner.tick(root, pin, **kwargs)

    def forbidden(*args, **kwargs):
        raise AssertionError("worker dispatch forbidden after source changed")

    monkeypatch.setattr(queue_runner, "supervise_progress", forbidden)
    monkeypatch.setattr(queue_runner, "queue_disk_admitted", lambda path: True)
    monkeypatch.setattr(
        "scripts.run_soap_full_queue_pilot.queue_disk_admitted", lambda path: True
    )
    result = run(
        root,
        digest(plan),
        exact_cell=ident(key),
        key_file=key_path,
        governor=governor,
        total_cap=2,
        collect=True,
        execute=execute,
    )
    assert result["action"] == "STOP_STATE_CHANGED"
    assert result["cycle"]["reason"] == "CALLER_STATE_CHANGED"
    assert not (root / "pilot-start.json").exists()
