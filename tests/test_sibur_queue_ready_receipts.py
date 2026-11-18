"""Queue reads skip irrelevant originals without changing full-audit semantics."""
import json
from pathlib import Path
import pytest
from scripts.research import process_sibur_document_batch as batch


def write_receipt(path, h, value="text", cap=2000000):
    data={"source_sha256":h,"extraction_max_chars":cap,"result":{
        "collection_id":batch.COLLECTION,"canonical_uri":"content-sha256://"+h,
        "extraction_status":"extracted","text":value,"chunks":[{"text":value}]}}
    path.write_text(json.dumps(data))
    return data


def test_queue_scope_matches_full_audit(tmp_path, monkeypatch):
    a,b,c = ["a"*64,"b"*64,"c"*64]
    old=tmp_path/(a+".pdf.dp-result.json")
    unrelated=tmp_path/(c+".docx.dp-result.json")
    chosen=tmp_path/(b+".pdf.dp-result.json")
    write_receipt(old,a)
    write_receipt(unrelated,c)
    expected=write_receipt(chosen,b)
    alias=tmp_path/"historical-sample.pdf.dp-result.json"
    write_receipt(alias,b)
    full=batch.load_extraction_receipts(tmp_path)
    assert set(full)=={a,b,c}
    base=Path.read_text
    opened=[]
    def tracked(p,*args,**kwargs):
        opened.append(p.name)
        return base(p,*args,**kwargs)
    monkeypatch.setattr(Path,"read_text",tracked)
    assert batch.load_extraction_receipts(tmp_path,queue_indexed={a},queue_candidates={b})=={b:expected}
    assert old.name not in opened and unrelated.name not in opened
    assert chosen.name in opened and alias.name in opened


def test_pending_duplicate_mismatch_still_fails(tmp_path):
    h="a"*64
    write_receipt(tmp_path/(h+".pdf.dp-result.json"),h)
    write_receipt(tmp_path/"alias.pdf.dp-result.json",h,"different")
    with pytest.raises(ValueError,match="duplicate extraction"):
        batch.load_extraction_receipts(tmp_path,queue_indexed=set(),queue_candidates={h})


def test_canonical_identity_verified_for_active_queue(tmp_path):
    h="a"*64
    write_receipt(tmp_path/(h+".pdf.dp-result.json"),"b"*64)
    with pytest.raises(ValueError,match="identity mismatch"):
        batch.load_extraction_receipts(tmp_path,queue_indexed=set(),queue_candidates={h})


def test_full_preflight_replaces_selected_preview(tmp_path):
    a,b = "a"*64,"b"*64
    write_receipt(tmp_path/(a+".pdf.dp-result.json"),a,cap=200000)
    write_receipt(tmp_path/(b+".pdf.dp-result.json"),b,cap=200000)
    full=write_receipt(tmp_path/("full-preflight-"+a+".json"),a,"full")
    write_receipt(tmp_path/("full-preflight-"+b+".json"),b,"other")
    assert batch.load_extraction_receipts(tmp_path,queue_indexed={b},queue_candidates={a})=={a:full}
    assert set(batch.load_extraction_receipts(tmp_path))=={a,b}


def test_queue_requires_verified_index_identity_input(tmp_path):
    with pytest.raises(ValueError):
        batch.load_extraction_receipts(tmp_path,queue_candidates={"a"*64})


def test_reuse_index_does_not_change_selection(tmp_path):
    a,b,c="a"*64,"b"*64,"c"*64
    for h in (a,b,c):
        write_receipt(tmp_path/(h+".pdf.dp-result.json"),h)
    (tmp_path/"persistent-pilot-a.json").write_text(json.dumps({"source_sha256":a}))
    rows={h:{"sha256":h,"bytes":1,"references":[]} for h in (a,b,c)}
    full=batch.load_extraction_receipts(tmp_path)
    indexed=batch.known_indexed_sources(tmp_path)
    filtered=batch.load_extraction_receipts(tmp_path,queue_indexed=indexed,queue_candidates=rows)
    assert batch.select_batch(tmp_path,rows,set(),"index",5,100,extraction_receipts=full)==batch.select_batch(tmp_path,rows,set(),"index",5,100,extraction_receipts=filtered,indexed_sources=indexed)
