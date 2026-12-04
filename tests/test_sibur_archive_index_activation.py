import pytest

from scripts.research.link_sibur_archive_index import COLLECTION, attach


def test_attach_preserves_capture_and_refuses_replacement():
    sha='a'*64;c={'url':'https://www.sibur.ru/1'};actual={'capture_receipts':[c,{'url':'more'}],'dp_index':None,'other':1};dp={'collection_id':COLLECTION,'canonical_uri':'content-sha256://'+sha,'extraction_status':'extracted','chunks':2,'embeddings':2,'resource_id':'r','document_id':'d'}
    out=attach(actual,[c],dp,sha);assert out=={**actual,'dp_index':dp};assert attach(out,[c],dp,sha)==out
    with pytest.raises(ValueError,match='capture mismatch'):attach(actual,[{'url':'wrong'}],dp,sha)
    with pytest.raises(ValueError,match='invalid DP'):attach(actual,[c],{**dp,'embeddings':1},sha)
    with pytest.raises(ValueError,match='identity differs'):attach(out,[c],{**dp,'document_id':'other'},sha)


def test_adaptive_budget_preserves_priority_and_bounds_chunks(tmp_path):
    from tests.test_sibur_queue_ready_receipts import add_reconciled_fixture

    add_reconciled_fixture(tmp_path)
    import json

    from scripts.research.archive_index_batch import ARCHIVE_INDEX_CHUNK_BUDGET
    from scripts.research.process_sibur_document_batch import select_batch
    rows={}
    # Priority first even when a later nonpriority item is smaller.
    for i,(count,priority) in enumerate([(90,True),(95,True),(40,False),(50,False)]):
        sha=f"{i:064x}"
        rows[sha]={"sha256":sha,"bytes":1,"references":[{"external_id":"P" if priority else "N"}]}
        (tmp_path/(sha+".dp-result.json")).write_text(json.dumps({"source_sha256":sha,"result":{"extraction_status":"extracted","chunks":[{}]*count}}))
    chosen=select_batch(tmp_path,rows,{"P"},"index",10,100,total_chunk_budget=ARCHIVE_INDEX_CHUNK_BUDGET)
    assert [r["sha256"] for r in chosen]==[f"{0:064x}",f"{1:064x}"]
    assert len(select_batch(tmp_path,rows,{"P"},"index",10,100))==4
    with pytest.raises(ValueError,match="budget"):
        select_batch(tmp_path,rows,{"P"},"index",10,100,total_chunk_budget=99)


def test_selective_stage_checks_selected_bytes_before_use(tmp_path):
    import hashlib
    import io
    import json
    import zipfile

    from scripts.research.archive_index_batch import bridge_rows, stage, stage_selected
    src=tmp_path/"sibur-archive-discovery/categories/documents";src.mkdir(parents=True)
    dst=tmp_path/"documents";dst.mkdir()
    b=tmp_path/"sibur-sales-map-20261115";b.mkdir()
    ready=[]
    for n in (1,2):
        buf=io.BytesIO()
        with zipfile.ZipFile(buf,"w") as z:z.writestr("word/document.xml",str(n))
        raw=buf.getvalue();sha=hashlib.sha256(raw).hexdigest();name=sha+".docx"
        (src/name).write_bytes(raw)
        ready.append({"sha256":sha,"file":name,"size_bytes":len(raw),"p0_scope":True,"committed_captures":[{"reference":{"external_id":str(n)}}]})
    raw=json.dumps({"schema":"sibur_archive_index_bridge_v1","ready":ready}).encode()
    (b/"archive-index-bridge-v1.json").write_bytes(raw)
    digest=hashlib.sha256(raw).hexdigest()
    rows,priority=bridge_rows(tmp_path,digest)
    assert len(rows)==2 and priority=={"1","2"}
    first,second=list(rows.values())
    stage_selected(tmp_path,[first])
    assert (dst/first["file"]).exists() and not (dst/second["file"]).exists()
    (src/second["file"]).write_bytes(b"corrupt")
    # Unrelated damage cannot enter a selected batch, and the full audit still detects it.
    stage_selected(tmp_path,[first])
    with pytest.raises(ValueError,match="hash mismatch"):stage_selected(tmp_path,[second])
    with pytest.raises(ValueError,match="hash mismatch"):stage(tmp_path,digest)
    (dst/first["file"]).write_bytes(b"corrupt")
    with pytest.raises(ValueError,match="hash mismatch"):stage_selected(tmp_path,[first])
    with pytest.raises(ValueError,match="digest mismatch"):bridge_rows(tmp_path,"0"*64)


def test_archive_extraction_two_workers_and_stop_next_wave(tmp_path, monkeypatch):
    import threading

    from scripts.research import archive_index_batch as m
    gate=tmp_path/"gate.json";gate.write_text("{}")
    monkeypatch.setattr(m,"require_prewrite",lambda _:None)
    barrier=threading.Barrier(2,timeout=2)
    calls=[]
    def work(dst,row,mode):
        calls.append(row["file"])
        barrier.wait()
        return row["file"],"review" if row["file"]=="a.xlsx" else "extracted",1
    monkeypatch.setattr(m,"operate",work)
    rows=[{"file":x} for x in ("a.xlsx","b.docx","c.xlsx")]
    with pytest.raises(SystemExit) as exc:
        m.execute_selected(tmp_path,rows,"extract",gate)
    assert exc.value.code==2 and set(calls)=={"a.xlsx","b.docx"}


@pytest.mark.parametrize("mode,files",[
    ("index",["a.xlsx","b.docx"]),
    ("extract",["a.xlsx","b.pdf"]),
])
def test_archive_pdf_and_index_remain_serial(tmp_path, monkeypatch, mode, files):
    import threading

    from scripts.research import archive_index_batch as m
    gate=tmp_path/"gate.json";gate.write_text("{}")
    caller=threading.get_ident();events=[]
    monkeypatch.setattr(m,"require_prewrite",lambda _:events.append("gate"))
    def work(dst,row,kind):
        assert threading.get_ident()==caller
        events.append(row["file"])
        return row["file"],"extracted",1
    monkeypatch.setattr(m,"operate",work)
    m.execute_selected(tmp_path,[{"file":f} for f in files],mode,gate)
    assert events==["gate",files[0],"gate",files[1]]


def test_heavy_fallback_singleton_only_after_normal_drains(tmp_path):
    from tests.test_sibur_queue_ready_receipts import add_reconciled_fixture

    add_reconciled_fixture(tmp_path)
    import json

    from scripts.research.process_sibur_document_batch import select_batch
    from tests.test_sibur_dp_receipt_contract import receipt
    rows={}
    for i,(count,p0,chars,status) in enumerate([
        (9,False,20,"extracted"),(119,True,200,"extracted"),
        (105,False,200,"extracted"),(121,True,200,"extracted"),
        (110,True,200000,"extracted"),(108,True,200,"unsupported")
    ]):
        sha=f"{i:012x}"+"0"*52
        rows[sha]={"sha256":sha,"bytes":1,"references":[{"external_id":"P" if p0 else "N"}]}
        (tmp_path/(sha+".dp-result.json")).write_text(json.dumps({"source_sha256":sha,"result":{"text":"x"*chars,"extraction_status":status,"chunks":[{}]*count}}))
    def choose():
        return select_batch(tmp_path,rows,{"P"},"index",10,100,total_chunk_budget=200,heavy_fallback_max=120)
    assert choose()==[rows["0"*64]]
    for i,n in [(0,119),(1,105)]:
        h=f"{i:012x}"+"0"*52
        (tmp_path/("persistent-pilot-"+h[:12]+".json")).write_text(json.dumps({"source_sha256":h,"result":receipt(h)}))
        chosen=choose()
        assert len(chosen)==1 and chosen[0]["heavy_singleton_chunks"]==n
        assert chosen[0]["sha256"]==f"{i+1:012x}"+"0"*52
    h=f"{2:012x}"+"0"*52
    (tmp_path/("persistent-pilot-"+h[:12]+".json")).write_text(json.dumps({"source_sha256":h,"result":receipt(h)}))
    assert choose()==[]
    with pytest.raises(ValueError,match="fallback"):
        select_batch(tmp_path,rows,{"P"},"index",10,100,total_chunk_budget=200,heavy_fallback_max=201)


def test_direct_queue_skips_durable_file_review_without_touching_bridge(tmp_path):
    import json

    from scripts.research.archive_index_batch import active_bridge_rows
    src = tmp_path / "sibur-archive-expansion-v86"
    src.mkdir()
    ledger = src / "member-index-queue-reviews-v1.json"
    a,b = "a"*64,"b"*64
    rows = {a: {"sha256":a}, b:{"sha256":b}}
    assert active_bridge_rows(tmp_path,rows) == rows
    ledger.write_text(json.dumps({"schema":"sibur_member_queue_structural_reviews_v1","rows":{a:{"sha256":a,"reason":"auto_deferred_file_processing_failure"}}}))
    assert active_bridge_rows(tmp_path,rows) == {b:rows[b]}
    assert set(rows) == {a,b}
    ledger.write_text(json.dumps({"schema":"sibur_member_queue_structural_reviews_v1","rows":{a:{"sha256":b}}}))
    with pytest.raises(ValueError, match="identity mismatch"):
        active_bridge_rows(tmp_path,rows)
