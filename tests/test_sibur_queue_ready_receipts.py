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


def add_reconciled_fixture(directory):
    """A distinct verified historical source; never treat absence as zero coverage."""
    from hashlib import sha256

    from scripts.research.reconciled_sibur_index import COLLECTION, MANIFEST

    raw = b"synthetic historical source"
    h = sha256(raw).hexdigest()
    original = directory / (h + ".pdf")
    original.write_bytes(raw)
    evidence = directory / "dp-readonly-reconciliation-20261203-0000.json"
    evidence.write_text(json.dumps({
        "collection_id": COLLECTION, "provider": "llama_cpp",
        "model": "Qwen3-Embedding-4B", "dimension": 2560,
        "documents": [{
            "canonical_uri": "content-sha256://" + h, "resource_id": "r",
            "document_id": "d", "extraction_status": "extracted",
            "chunks": 1, "embeddings": 1, "matched_embeddings": 1,
            "matched_chunk_ids": 1, "chunk_ids": ["c"],
        }],
    }))
    (directory / MANIFEST).write_text(json.dumps({
        "schema": "sibur_dp_readonly_reconciliation_v1", "collection_id": COLLECTION,
        "evidence_file": evidence.name, "evidence_sha256": sha256(evidence.read_bytes()).hexdigest(),
        "reconciled_sources": [{"sha256": h, "original_file": original.name}],
    }))
    return h


def test_queue_refuses_missing_historical_manifest(tmp_path):
    with pytest.raises(ValueError, match="missing, linked or oversized"):
        batch.known_indexed_sources(tmp_path)


def test_reuse_index_does_not_change_selection(tmp_path):
    a,b,c="a"*64,"b"*64,"c"*64
    for h in (a,b,c):
        write_receipt(tmp_path/(h+".pdf.dp-result.json"),h)
    from tests.test_sibur_dp_receipt_contract import receipt
    (tmp_path/("persistent-pilot-"+a[:12]+".json")).write_text(json.dumps({"source_sha256":a,"result":receipt(a)}))
    rows={h:{"sha256":h,"bytes":1,"references":[]} for h in (a,b,c)}
    full=batch.load_extraction_receipts(tmp_path)
    recovered=add_reconciled_fixture(tmp_path)
    indexed=batch.known_indexed_sources(tmp_path)
    assert indexed=={a,recovered}
    filtered=batch.load_extraction_receipts(tmp_path,queue_indexed=indexed,queue_candidates=rows)
    assert batch.select_batch(tmp_path,rows,set(),"index",5,100,extraction_receipts=full)==batch.select_batch(tmp_path,rows,set(),"index",5,100,extraction_receipts=filtered,indexed_sources=indexed)


def test_check_only_plan_matches_publish_without_writes(tmp_path, monkeypatch, capsys):
    from hashlib import sha256

    from scripts.research import prepare_sibur_member_queue as queue
    base = tmp_path/'sibur-archive-expansion-v86'
    folder = tmp_path/'sibur-sales-map-20261115'
    base.mkdir(); folder.mkdir()
    priority = folder/'priority.json'; priority.write_text('{"rows": []}')
    registry = base/'member-index-registry-v1.json'; registry.write_text('{"rows": {}}')
    ledger = base/'member-index-queue-reviews-v1.json'; ledger.write_text('{"rows": {}}')
    monkeypatch.setattr(queue,'local_index',lambda _: {})
    monkeypatch.setattr(queue,'load_extraction_receipts',lambda *a,**k: {})
    monkeypatch.setattr(queue,'approved_queue',lambda *a: (priority,'a'*64))
    monkeypatch.setattr(queue.subprocess,'check_output',lambda *a,**k: b'[]')
    monkeypatch.setattr(queue,'build',lambda *a,**kw: {'ready':[{'sha256':'b'*64}], 'review':[{'sha256':'c'*64,'reason':'test'}], 'counts':{'verified_batch':1}})
    before={p:p.read_bytes() for p in tmp_path.rglob('*') if p.is_file()}
    queue.main(['--root',str(tmp_path),'--limit','3','--check-only'])
    captured=capsys.readouterr();result=json.loads(captured.out)
    events=[json.loads(line) for line in captured.err.splitlines()]
    assert [(x['phase'],x['event']) for x in events]==[(phase,event) for phase in ('local_index','registry','preflight_receipts','priorities','db_readonly','build') for event in ('phase_start','phase_end')]
    assert all(x['seconds']>=0 for x in events if x['event']=='phase_end')
    assert result['check_only'] is True and result['file'] is None and result['digest'] is None
    assert result['counts']=={'verified_batch':1} and result['new_review']==1
    assert set(result['phase_seconds'])=={'local_index','registry','preflight_receipts','priorities','db_readonly','build'}
    assert {p:p.read_bytes() for p in tmp_path.rglob('*') if p.is_file()}==before
    queue.main(['--root',str(tmp_path),'--limit','3'])
    captured=capsys.readouterr();published=json.loads(captured.out)
    assert captured.err==''
    assert published['digest']==result['plan_sha256']==sha256((folder/published['file']).read_bytes()).hexdigest()
    assert ledger.read_bytes()!=before[ledger]
