"""Bound slow serial embedding work without changing document provenance."""
import json
from unittest.mock import Mock

import pytest

from scripts.research import process_sibur_document_batch as m


@pytest.mark.parametrize("chunks,seconds", [(1,180),(11,180),(24,282),(36,378),(65,610),(120,1050)])
def test_timeout_scales_with_preflight_chunks(chunks,seconds):
    assert m.adaptive_index_timeout(chunks)==seconds


@pytest.mark.parametrize("chunks", [0,121,-1,True,None])
def test_reject_invalid_chunk_count(chunks):
    with pytest.raises(ValueError):
        m.adaptive_index_timeout(chunks)


def receipt(h,count,collection=m.COLLECTION):
    return {"source_sha256":h,"extraction_max_chars":2000000,"result":{
        "collection_id":collection,"canonical_uri":"content-sha256://"+h,
        "extraction_status":"extracted","chunks":[{}]*count,"text":"source"}}


def test_adaptive_batch_is_priority_preserving_and_bounded(tmp_path,monkeypatch):
    hashes=[f"{i:064x}" for i in range(8)]
    counts=[1,2,65,3,49,10,10,50]
    monkeypatch.setattr(m,"load_extraction_receipts",lambda _:dict(zip(hashes,[receipt(h,n) for h,n in zip(hashes,counts)])))
    rows=[{"sha256":h} for h in hashes]
    selected=m.bounded_adaptive_index_batch(tmp_path,rows)
    assert 1<=len(selected)<=5
    assert [v["sha256"] for v in selected]==hashes[:len(selected)]
    assert sum(v["expected_chunks"] for v in selected)<=120
    assert sum(v["adaptive_timeout_seconds"]+10 for v in selected)<=1750
    assert m.bounded_adaptive_index_batch(tmp_path,[])==[]


def test_large_singleton_fits_and_small_docs_are_not_starved(tmp_path,monkeypatch):
    h="a"*64
    monkeypatch.setattr(m,"load_extraction_receipts",lambda _:{h:receipt(h,120)})
    assert m.bounded_adaptive_index_batch(tmp_path,[{"sha256":h}])==[{"sha256":h,"adaptive_timeout_seconds":1050,"expected_chunks":120}]


def test_wrong_extraction_provenance_stops_before_ingest(tmp_path,monkeypatch):
    h="a"*64
    monkeypatch.setattr(m,"load_extraction_receipts",lambda _:{h:receipt(h,65,"wrong")})
    with pytest.raises(ValueError,match="verified adaptive"):
        m.bounded_adaptive_index_batch(tmp_path,[{"sha256":h}])


def test_operate_uses_adaptive_timeout_and_preserves_original_identity(tmp_path,monkeypatch):
    h="a"*64
    row={"sha256":h,"file":h+".pdf","expected_chunks":65,"adaptive_timeout_seconds":610}
    monkeypatch.setenv("TA_BATCH_REQUEST_TIMEOUT","180")
    monkeypatch.setattr(m,"verified_bytes",lambda f,sha:b"original bytes")
    result={"source_sha256":h,"result":{"collection_id":m.COLLECTION,"extraction_status":"extracted","canonical_uri":"content-sha256://"+h,"resource_id":"resource","document_id":"document","chunks":65,"embeddings":65}}
    proc=Mock(return_value=Mock(stdout=json.dumps(result).encode()))
    monkeypatch.setattr(m.subprocess,"run",proc)
    assert m.operate(tmp_path,row,"index")== (h[:12],"extracted",65)
    assert proc.call_args.args[0][-1]=="610"
    assert proc.call_args.kwargs["timeout"]==620
    assert proc.call_args.kwargs["input"]==b"original bytes"
    assert json.loads((tmp_path/("persistent-pilot-"+h[:12]+".json")).read_text())==result


def test_forged_timeout_rejected_before_transport(tmp_path,monkeypatch):
    h="a"*64
    row={"sha256":h,"file":h+".pdf","expected_chunks":65,"adaptive_timeout_seconds":5000}
    monkeypatch.setattr(m,"verified_bytes",lambda f,sha:b"from source")
    proc=Mock()
    monkeypatch.setattr(m.subprocess,"run",proc)
    assert m.operate(tmp_path,row,"index")== (h[:12],"review","ValueError")
    proc.assert_not_called()


def test_reuses_existing_validated_preflight_receipts(tmp_path,monkeypatch):
    from tests.test_sibur_queue_ready_receipts import add_reconciled_fixture

    add_reconciled_fixture(tmp_path)
    h="a"*64
    monkeypatch.setattr(m,"load_extraction_receipts",Mock(side_effect=AssertionError("unnecessary repeat scan")))
    receipts={h:receipt(h,36)}
    rows={h:{"sha256":h,"bytes":1,"references":[]}}
    selected=m.select_batch(tmp_path,rows,set(),"index",10,100,extraction_receipts=receipts)
    assert m.bounded_adaptive_index_batch(tmp_path,selected,receipts)[0]["expected_chunks"]==36
