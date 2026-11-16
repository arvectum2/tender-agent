import pytest
from scripts.research.link_sibur_archive_index import attach,COLLECTION

def test_attach_preserves_capture_and_refuses_replacement():
    sha='a'*64;c={'url':'https://www.sibur.ru/1'};actual={'capture_receipts':[c,{'url':'more'}],'dp_index':None,'other':1};dp={'collection_id':COLLECTION,'canonical_uri':'content-sha256://'+sha,'extraction_status':'extracted','chunks':2,'embeddings':2}
    out=attach(actual,[c],dp,sha);assert out=={**actual,'dp_index':dp};assert attach(out,[c],dp,sha)==out
    with pytest.raises(ValueError,match='capture mismatch'):attach(actual,[{'url':'wrong'}],dp,sha)
    with pytest.raises(ValueError,match='invalid DP'):attach(actual,[c],{**dp,'embeddings':1},sha)
    with pytest.raises(ValueError,match='identity differs'):attach(out,[c],{**dp,'document_id':'other'},sha)


def test_adaptive_budget_preserves_priority_and_bounds_chunks(tmp_path):
    import json
    from scripts.research.process_sibur_document_batch import select_batch
    from scripts.research.archive_index_batch import ARCHIVE_INDEX_CHUNK_BUDGET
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
