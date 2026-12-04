import hashlib
import json
import zipfile
from datetime import UTC, datetime, timedelta

import pytest

from scripts.research.process_sibur_document_batch import (
    require_prewrite,
    select_batch,
    verified_bytes,
)


def test_verify_original_structure_and_sha(tmp_path):
    p = tmp_path / "original.docx"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("word/document.xml", "<document/>")
    assert verified_bytes(p, hashlib.sha256(p.read_bytes()).hexdigest()) == p.read_bytes()
    with pytest.raises(ValueError, match="hash mismatch"):
        verified_bytes(p, "invalid")
    q = tmp_path / "invalid.xlsx"
    q.write_bytes(p.read_bytes())
    with pytest.raises(ValueError, match="OOXML"):
        verified_bytes(q, hashlib.sha256(q.read_bytes()).hexdigest())


def test_batch_keeps_priority_and_resumes(tmp_path):
    from tests.test_sibur_queue_ready_receipts import add_reconciled_fixture

    add_reconciled_fixture(tmp_path)
    from tests.test_sibur_dp_receipt_contract import receipt
    a,b = "a"*64,"b"*64
    rows = {
        a: {"sha256": a, "bytes": 1, "references": [{"external_id": "other"}]},
        b: {"sha256": b, "bytes": 10, "references": [{"external_id": "priority"}]},
    }
    assert [r["sha256"] for r in select_batch(tmp_path, rows, {"priority"}, "extract", 2, 5)] == [b, a]
    (tmp_path / "b.dp-result.json").write_text(json.dumps({
        "source_sha256": b, "result": {"extraction_status": "extracted", "chunks": [1]}}))
    assert [r["sha256"] for r in select_batch(tmp_path, rows, {"priority"}, "extract", 2, 5)] == [a]
    assert [r["sha256"] for r in select_batch(tmp_path, rows, {"priority"}, "index", 2, 5)] == [b]
    (tmp_path / ("persistent-pilot-"+b[:12]+".json")).write_text(json.dumps({"source_sha256": b,"result":receipt(b)}))
    assert not select_batch(tmp_path, rows, {"priority"}, "index", 2, 5)


def test_prewrite_requires_fresh_canonical_gate():
    now = datetime.now(UTC)
    gate = {"verified_at_utc": now.isoformat(), "status": "pass",
            "postgresql_mutated_by_preflight": False,
            "postgresql": {"database": "arvectum_data"}, "backup": {"sha256": "hash"}}
    require_prewrite(gate, now)
    with pytest.raises(ValueError, match="fresh"):
        require_prewrite(gate, now + timedelta(minutes=46))


def test_pdf_capture_signature_and_eof(tmp_path):
    p = tmp_path / "sample.pdf"
    p.write_bytes(b"%PDF-1.7\nbody\n%%EOF")
    assert verified_bytes(p, hashlib.sha256(p.read_bytes()).hexdigest()) == p.read_bytes()
    p.write_bytes(b"%PDF-1.7\ntruncated")
    with pytest.raises(ValueError, match="EOF"):
        verified_bytes(p, hashlib.sha256(p.read_bytes()).hexdigest())


def test_pdf_transport_failure_stops_future_requests(tmp_path, monkeypatch):
    from scripts.research import process_sibur_document_batch as worker

    calls = []

    def fail(directory, row, mode):
        calls.append(row["file"])
        return row["file"], "review", "TimeoutExpired"

    monkeypatch.setattr(worker, "operate", fail)
    with pytest.raises(SystemExit) as exc:
        worker.run_extraction_batch(tmp_path, [{"file": "one.pdf"}, {"file": "two.pdf"}])
    assert exc.value.code == 2
    assert calls == ["one.pdf"]


def test_recovered_server_resource_suppresses_blind_retry(tmp_path):
    from scripts.research.process_sibur_document_batch import (
        COLLECTION,
        known_indexed_sources,
    )
    from tests.test_sibur_queue_ready_receipts import add_reconciled_fixture

    h = add_reconciled_fixture(tmp_path)
    p = tmp_path / "dp-export-reconciliation-20261114.json"
    p.write_text("{}")
    marker = tmp_path / "dp-recovered-server-resource.json"
    record = {
        "source_sha256": h, "collection_id": COLLECTION,
        "verification": "RESOURCE_DOCUMENT_CHUNKS_VERIFIED_EMBEDDINGS_NOT_PER_CHUNK_VERIFIED",
        "export_sha256": hashlib.sha256(p.read_bytes()).hexdigest(),
    }
    marker.write_text(json.dumps(record))
    assert known_indexed_sources(tmp_path) == {h}
    marker.write_text(json.dumps({**record, "source_sha256": "a" * 64}))
    with pytest.raises(ValueError, match="reconciliation"):
        known_indexed_sources(tmp_path)
    marker.write_text(json.dumps(record))
    p.write_text("changed")
    with pytest.raises(ValueError, match="export receipt mismatch"):
        known_indexed_sources(tmp_path)


def test_capped_legacy_preview_requires_full_receipt_before_index(tmp_path):
    from tests.test_sibur_queue_ready_receipts import add_reconciled_fixture

    add_reconciled_fixture(tmp_path)
    from scripts.research import process_sibur_document_batch as m
    sha="a"*64
    rows={sha:{"sha256":sha,"bytes":1,"references":[]}}
    legacy={"source_sha256":sha,"result":{"canonical_uri":"content-sha256://"+sha,"text":"x"*m.LEGACY_PREVIEW_CAP,"extraction_status":"extracted","chunks":[{}]}}
    source=tmp_path/(sha+".xlsx.dp-result.json")
    source.write_text(json.dumps(legacy))
    before=source.read_bytes()
    assert m.select_batch(tmp_path,rows,set(),"index",10,100)==[]
    assert m.select_batch(tmp_path,rows,set(),"extract",10,100)==list(rows.values())
    full={**legacy,"extraction_max_chars":m.INGEST_TEXT_CAP,"result":{**legacy["result"],"text":"x"*(m.LEGACY_PREVIEW_CAP+1),"chunks":[{}]*101}}
    f=tmp_path/("full-preflight-"+sha+".json")
    f.write_text(json.dumps(full))
    assert m.select_batch(tmp_path,rows,set(),"extract",10,100)==[]
    assert m.select_batch(tmp_path,rows,set(),"index",10,100)==[]
    full["result"]["chunks"]=[{}]*99
    f.write_text(json.dumps(full))
    assert m.select_batch(tmp_path,rows,set(),"index",10,100)==list(rows.values())
    assert source.read_bytes()==before
    full["result"]["canonical_uri"]="bad"
    f.write_text(json.dumps(full))
    with pytest.raises(ValueError,match="full preflight"):
        m.load_extraction_receipts(tmp_path)


def test_indexed_capped_preview_not_reextracted(tmp_path):
    from tests.test_sibur_queue_ready_receipts import add_reconciled_fixture

    add_reconciled_fixture(tmp_path)
    from scripts.research import process_sibur_document_batch as m
    sha="a"*64
    (tmp_path/"a.dp-result.json").write_text(json.dumps({"source_sha256":sha,"result":{"text":"x"*m.LEGACY_PREVIEW_CAP,"extraction_status":"extracted","chunks":[{}]}}))
    from tests.test_sibur_dp_receipt_contract import receipt
    (tmp_path/("persistent-pilot-"+sha[:12]+".json")).write_text(json.dumps({"source_sha256":sha,"result":receipt(sha)}))
    assert not m.select_batch(tmp_path,{sha:{"sha256":sha,"bytes":1,"references":[]}},set(),"extract",10,100)


def test_legacy_sample_alias_only_display_name_can_differ(tmp_path):
    from scripts.research import process_sibur_document_batch as m
    sha="a"*64
    def receipt(name, text="same"):
        return {"source_sha256":sha,"result":{"canonical_uri":"content-sha256://"+sha,"title":name,
                   "metadata":{"file_name":name},"text":text,"chunks":[{"text":text}]}}
    original=tmp_path/(sha+".docx.dp-result.json")
    alias=tmp_path/"document-sample.docx.dp-result.json"
    original.write_text(json.dumps(receipt("original")))
    alias.write_text(json.dumps(receipt("sample")))
    assert m.load_extraction_receipts(tmp_path)[sha]["result"]["title"]=="original"
    alias.write_text(json.dumps(receipt("sample","different")))
    with pytest.raises(ValueError,match="duplicate extraction"):
        m.load_extraction_receipts(tmp_path)
