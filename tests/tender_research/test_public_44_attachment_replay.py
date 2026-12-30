"""Exercise the stock repository/downloader with two synthetic EIS editions."""
import hashlib
import io
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.tender_research import document_store
from src.tender_research.errors import DocumentIdentityConflictError
from src.tender_research.repository import TenderRepository

REG = "0000000000000000001"
CARD = f"https://zakupki.gov.ru/epz/order/notice/zk20/view/common-info.html?regNumber={REG}"
URL = "https://zakupki.gov.ru/44fz/filestore/public/1.0/download/priz/file.html?uid="
CONTENTS = (b"%PDF-1.7\nfirst retained edition\n", b"%PDF-1.7\nsecond retained edition\n")


def evidence(tid, number, uid):
    return {
        "tender_id": tid, "source_document_id": uid, "file_name": "same-display.pdf",
        "file_url": URL + uid, "content_type": "application/pdf", "download_status": "pending",
        "text_extraction_status": "pending",
        "raw_meta": {
            "source": "external_public_44fz_detail",
            "card_url": CARD, "raw": {
                "revision": number, "revision_active": True,
                "revision_publication_timestamp": f"0{number}.11.2026 09:00 (МСК)",
                "revision_source_url": CARD + f"&versionNumber={number}",
            },
        },
    }


def test_exact_observation_replay_does_not_reset_original_or_extraction(session):
    repo = TenderRepository(session)
    tender = repo.upsert_tender({"source": "eis", "external_id": REG, "title": "Test", "law_type": "44fz"})
    data = evidence(tender.id, 1, "uid-1")
    doc = repo.upsert_document(data)
    doc.sha256, doc.size_bytes, doc.local_path = "1" * 64, 99, "/fixture/original.pdf"
    doc.download_status, doc.text_extraction_status = "downloaded", "extracted"
    doc.extracted_text_path, doc.extracted_text_chars = "/fixture/text.txt", 12
    doc.raw_meta = {**doc.raw_meta, "data_platform_processing": {"ocr_review": {"requires_review": False}}}
    session.flush()

    replay = repo.upsert_document(data)
    assert replay.id == doc.id
    assert replay.download_status == "downloaded" and replay.text_extraction_status == "extracted"
    assert replay.sha256 == "1" * 64 and replay.raw_meta.get("data_platform_processing")
    with pytest.raises(DocumentIdentityConflictError, match="edition or identity changed"):
        repo.upsert_document(evidence(tender.id, 2, "uid-1"))
    assert repo.count_documents() == 1 and doc.raw_meta["raw"]["revision"] == 1


def test_distinct_versions_same_named_originals_persist_without_replacement(session, tmp_path, monkeypatch):
    repo = TenderRepository(session)
    tender = repo.upsert_tender({"source": "eis", "external_id": REG, "title": "Test", "law_type": "44fz"})
    one = repo.upsert_document(evidence(tender.id, 1, "uid-1"))
    two = repo.upsert_document(evidence(tender.id, 2, "uid-2"))
    cfg = SimpleNamespace(data_dir=str(tmp_path), document_download_max_size_mb=1)
    calls = []

    class Response(io.BytesIO):
        status = 200
        def __init__(self, content):
            super().__init__(content)
            self.headers = {"Content-Type": "application/pdf"}

    def open_doc(request, **_):
        calls.append(request.full_url)
        return Response(CONTENTS[0 if request.full_url.endswith("uid-1") else 1])

    monkeypatch.setattr(document_store, "_build_url_opener", lambda *_: SimpleNamespace(open=open_doc))
    assert document_store.download_tender_documents(repo, tender, cfg) == {"downloaded": 2, "failed": 0}
    assert sorted(calls) == [URL + "uid-1", URL + "uid-2"]
    assert one.local_path != two.local_path
    for row, original in zip((one, two), CONTENTS, strict=True):
        assert Path(row.local_path).read_bytes() == original
        assert hashlib.sha256(original).hexdigest() == row.sha256
    calls.clear()
    assert document_store.download_tender_documents(repo, tender, cfg) == {"downloaded": 2, "failed": 0}
    assert calls == []


@pytest.mark.parametrize("second_uid", ["uid-1", "uid-2"])
def test_same_bytes_different_edition_cannot_overwrite_prior_even_with_sha(session, second_uid):
    repo = TenderRepository(session)
    tender = repo.upsert_tender({"source":"eis","external_id": REG,"title":"Test","law_type":"44fz"})
    data = evidence(tender.id, 1, "uid-1")
    stored = repo.upsert_document({**data, "sha256":"1"*64, "download_status":"downloaded"})
    with pytest.raises(DocumentIdentityConflictError, match="edition or identity changed"):
        repo.upsert_document({**evidence(tender.id, 2, second_uid), "sha256":"1"*64,
                              "download_status":"downloaded"})
    assert repo.count_documents() == 1
    assert stored.raw_meta["raw"]["revision"] == 1
    assert stored.source_document_id == "uid-1" and stored.sha256 == "1"*64
    assert stored.download_status == "downloaded"
