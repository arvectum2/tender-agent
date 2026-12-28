"""Synthetic F25-F30 witnesses; no live requests or DB."""
import hashlib
import json
import sys
from contextlib import nullcontext
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts.research import (
    capture_gpb_geh_pages as capture,
)
from scripts.research import (
    import_gpb_geh_snapshots as source,
)
from scripts.research import (
    ingest_verified_geh_snapshot as fresh,
)
from scripts.research import (
    recover_gpb_missing_notice_day as day,
)
from scripts.research import (
    repair_gpb_date_slices as slices,
)
from scripts.research import (
    run_gpb_archive_import as archive,
)
from scripts.research import (
    triage_gpb_archive_imports as triage,
)
from scripts.research.run_geh_fresh_cycle import URL


def dump(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False))


def page_bytes(page, last):
    return (f'<ul class="paginationSwitcher"><li class="active paginationSwitcher__item">'
            f'<span>{page}</span></li><li><span>{last}</span></li></ul>').encode()


def test_f25_manifest_publication_interruption(tmp_path, monkeypatch):
    base = page_bytes(1, 2)
    page = page_bytes(2, 2)
    (tmp_path / "geh_active_p1.html").write_bytes(base)
    manifest = tmp_path / "gpb-geh-section-receipts.json"
    dump(manifest, [{"name":"geh_active_p1","url":URL,"sha256":hashlib.sha256(base).hexdigest()}])
    class Response:
        status = 200
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def geturl(self): return capture.page_url(URL, 2)
        def read(self, limit): return page
    monkeypatch.setattr(capture, "build_opener", lambda *a: SimpleNamespace(open=lambda *a, **k: Response()))
    monkeypatch.setattr(capture, "parse_list", lambda *a: [{"external_id":"etp:42"}])
    monkeypatch.setattr(capture.time, "sleep", lambda *a: None)
    monkeypatch.setattr(sys, "argv", ["test","--output",str(tmp_path),"--stage","accepting","--start","2","--end","2"])
    original = Path.replace
    def crash(self, target):
        if target == manifest:
            raise OSError("synthetic publication failure")
        return original(self, target)
    monkeypatch.setattr(Path, "replace", crash)
    with pytest.raises(OSError, match="publication"):
        capture.main()
    orphan = tmp_path / "geh_active_p2.html"
    assert orphan.read_bytes() == page and len(json.loads(manifest.read_text())) == 1
    before = orphan.stat().st_ino, orphan.stat().st_mtime_ns
    monkeypatch.setattr(Path, "replace", original)
    capture.main()
    assert len(json.loads(manifest.read_text())) == 2
    assert orphan.read_bytes() == page and before == (orphan.stat().st_ino, orphan.stat().st_mtime_ns)


@pytest.mark.parametrize("total", [0,1])
def test_f26_explicit_bad_small_paginator(monkeypatch, total):
    monkeypatch.setattr(slices, "archive_rows", lambda *a: [{"external_id":"etp:42","deadline_raw":"02.01.2025"}])
    monkeypatch.setattr(slices, "deadline_calendar_date", lambda *a: date(2025,1,2))
    raw = f"{total} предложений ".encode() + page_bytes(2,3)
    with pytest.raises(ValueError, match="pagination"):
        slices.inspect(raw,date(2025,1,1),date(2025,1,31),1)


def test_f27_invalid_fresh_backup_digest(tmp_path, monkeypatch):
    snapshot = tmp_path / "parallel-sources" / "geh-active-refresh-20251201T000000Z"
    snapshot.mkdir(parents=True)
    run = tmp_path / "runner"
    run.mkdir()
    entry = {"observation":{"external_id":"etp:42","content_hash":"synthetic"}}
    dump(snapshot/"capture-status.json",{"expected_pages":1,"verified_pages":1,"complete":True})
    dump(snapshot/"gpb-geh-section-receipts.json",[{"current_page":1,"advertised_last_page":1}])
    (snapshot/"verified-active-plan.json").write_text(json.dumps([entry],ensure_ascii=False,indent=2))
    monkeypatch.setattr(fresh,"ROOT",tmp_path)
    monkeypatch.setattr(fresh,"RUN",run)
    monkeypatch.setattr(fresh,"GPB",Path(__file__).resolve().parents[1])
    monkeypatch.setattr(source,"replay",lambda *a:[entry])
    monkeypatch.setattr(source,"normalize",lambda e:e["observation"])
    monkeypatch.setattr(fresh,"locks",lambda:SimpleNamespace(source_guard=lambda *a:nullcontext(),backup_guard=lambda *a:nullcontext()))
    monkeypatch.setattr(fresh.shutil,"disk_usage",lambda *a:SimpleNamespace(free=20*1024**3))
    from scripts.research import geh_ta_backup
    binding = geh_ta_backup.SourceBinding("42", "1234567890123456789", "a"*64)
    reached=[]
    monkeypatch.setattr(geh_ta_backup,"binding_from_environment",lambda:binding)
    monkeypatch.setattr(geh_ta_backup,"verify_source",lambda b:reached.append(("binding",b)))
    monkeypatch.setattr(fresh,"bound_ids",lambda b:reached.append(("map",b)) or {})
    monkeypatch.setattr(geh_ta_backup,"backup_ta_source",lambda *a:pytest.fail("invalid MI gate reached TA backup"))
    calls=[]
    def cmd(args, **kw):
        if "scripts.market_intelligence.backup_pq_postgres" in args:
            return b'{"sha256":"not-a-digest"}'
        if "scripts.market_intelligence.verify_internal_runtime" in args:
            return b'{"status":"pass","backup":{"sha256":"not-a-digest"},"postgresql_mutated_by_preflight":false}'
        calls.append("import")
        return b'{"inserted":1,"verified":1}'
    monkeypatch.setattr(fresh,"cmd",cmd)
    with pytest.raises(RuntimeError, match="MI gate or fresh backup identity failed"):
        fresh.process(snapshot)
    assert not calls
    assert reached == [("binding",binding),("map",binding)]
    state = json.loads((snapshot/"guarded-ingest"/"state.json").read_text())
    assert state["status"] == "blocked" and state["stage"] == "fresh_MI_backup"
    assert not (snapshot/"guarded-ingest"/"new-only.json").exists()


@pytest.mark.parametrize("lane", ["archive","slice","day"])
@pytest.mark.parametrize("stop_at", ["gate","backup","after_dispatch","none"])
def test_f28_stop_before_new_import(tmp_path, monkeypatch, lane, stop_at):
    root, prior, runtime = (tmp_path/x for x in ("root","prior","runtime"))
    for p in (root,prior,runtime): p.mkdir()
    month="2025-01"
    dump(prior/"state.json",{month:{"status":"verified_complete","source_count":1}})
    payload={"schema":"gpb_deadline_archive_v1","accepted":[{"observation":{"external_id":"etp:42"}}],"review":[],
             "completed_partitions":[{"month":month,"count":1,"first":"2025-01-01","last":"2025-01-31"}]}
    m={"archive":archive,"slice":slices,"day":day}[lane]
    stop=root/"STOP"
    calls=[]
    def command(args,*a,**kw):
        if "scripts.market_intelligence.backup_pq_postgres" in args:
            return json.dumps({"sha256":"a"*64}).encode()
        if "scripts.market_intelligence.verify_internal_runtime" in args:
            if stop_at=="gate": stop.touch()
            return json.dumps({"status":"pass","backup":{"sha256":"a"*64},"postgresql_mutated_by_preflight":False}).encode()
        calls.append("import")
        if stop_at == "after_dispatch":
            stop.touch()
        return b'{"inserted":0,"before":1,"after":1}'
    def backup(*a):
        if stop_at=="backup": stop.touch()
        return {"sha256":"b"*64}
    monkeypatch.setattr(m,"prepare",lambda *a:payload)
    monkeypatch.setattr(m,"command",command)
    monkeypatch.setattr(m,"backup_ta",backup)
    monkeypatch.setattr(m,"db_code",lambda *a:"synthetic")
    monkeypatch.setattr(archive.shutil,"disk_usage",lambda *a:SimpleNamespace(free=20*1024**3))
    monkeypatch.setattr(archive,"source_running",lambda *a:False)
    try:
        if lane=="archive":
            m.execute(prior,runtime,tmp_path,tmp_path,root,{"status":"new","imported_months":[]})
        elif lane=="slice":
            m.run(root,prior,runtime,tmp_path,tmp_path,[month])
        else:
            monkeypatch.setattr(sys,"argv",["test","--root",str(root),"--prior",str(prior),"--runtime",str(runtime),"--repo",str(tmp_path),"--mi",str(tmp_path)])
            m.main()
    except (OSError,ValueError):
        pass
    assert calls == (["import", "import"] if stop_at in {"after_dispatch", "none"} else [])
    state=root/"state.json" if lane=="archive" else root/"import/state.json"
    assert not json.loads(state.read_text()).get("inflight")


@pytest.mark.parametrize("match", [False,True])
def test_f29_archive_partition_identity(tmp_path, monkeypatch, match):
    entry={"observation":{"external_id":"etp:42","title":"УКРМ"}}
    norm={"external_id":"etp:42","content_hash":"hash","raw_payload":{"initial_price_decimal":"1"}}
    monkeypatch.setattr(triage,"normalize",lambda *a:norm)
    part=[{"month":"2025-01"}]
    data={"schema":"gpb_deadline_archive_v1","accepted":[entry],"completed_partitions":part if match else [{"month":"2025-02"}]}
    raw=json.dumps(data).encode()
    sha=hashlib.sha256(raw).hexdigest()
    (tmp_path/(sha+".input.json")).write_bytes(raw)
    dump(tmp_path/(sha+".result.json"),{"source_input_sha256":sha,"result":{"completed_partitions":part},"replay":{"inserted":0}})
    dump(tmp_path/"state.json",{"imported_months":["2025-01"]})
    if match:
        assert triage.build([tmp_path],{"etp:42":"hash"})["candidate_count"]==1
    else:
        with pytest.raises(ValueError,match="partition"):
            triage.build([tmp_path],{"etp:42":"hash"})


@pytest.mark.parametrize("variant", ["dates","state-float","detail-float","valid"])
def test_f30_mos_list_detail_consistency(variant):
    from test_paper_auction_economics import source as auction_source

    from src.modules.paper_trading.auction_economics import verified_bid_trace

    listing, detail = auction_source()
    listing.update(beginDate=detail["startDate"],endDate=detail["endDate"])
    if variant=="dates":
        listing.update(beginDate="14.11.2026 10:00:00",endDate="14.11.2026 12:00:00")
    elif variant=="state-float": listing["stateId"]=19000004.0
    elif variant=="detail-float": detail["state"]["id"]=19000004.0
    if variant=="valid":
        assert verified_bid_trace(listing,detail)["reduction_percent"]=="20.00"
    else:
        with pytest.raises(ValueError):
            verified_bid_trace(listing,detail)



@pytest.mark.parametrize("mode", ["different","symlink"])
def test_f25_orphan_collision_preserved(tmp_path, monkeypatch, mode):
    page = page_bytes(2, 2)
    target = tmp_path / "geh_active_p2.html"
    original = tmp_path / "original.html"
    original.write_bytes(b"other")
    if mode == "symlink":
        target.symlink_to(original)
    else:
        target.write_bytes(b"other")
    class Response:
        status = 200
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def geturl(self): return capture.page_url(URL, 2)
        def read(self, limit): return page
    monkeypatch.setattr(capture, "build_opener", lambda *a: SimpleNamespace(open=lambda *a, **k: Response()))
    monkeypatch.setattr(capture, "parse_list", lambda *a: [{"external_id":"etp:42"}])
    with pytest.raises((ValueError,OSError)):
        capture.capture(tmp_path,URL,2,"geh_active")
    assert target.read_bytes() == original.read_bytes() == b"other"


@pytest.mark.parametrize("total", [0,1])
def test_f26_explicit_valid_small_paginator(monkeypatch, total):
    monkeypatch.setattr(slices, "archive_rows", lambda *a: [{"external_id":"etp:42","deadline_raw":"02.01.2025"}])
    monkeypatch.setattr(slices, "deadline_calendar_date", lambda *a: date(2025,1,2))
    raw = f"{total} предложений ".encode() + page_bytes(1,1)
    scope, rows = slices.inspect(raw,date(2025,1,1),date(2025,1,31),1)
    assert scope["expected_pages"] == 1 and len(rows) == total
