"""Synthetic original-file fixtures: never call EIS, SOAP or a real network."""

import hashlib
import io
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from src.shared.db.base import Base
from src.tender_research import document_store
from src.tender_research.repository import TenderRepository

BODY = b"%PDF-1.7\nsynthetic-original-pdf-bytes\n"
URL = "https://zakupki.gov.ru/public/synthetic.pdf"


def _case(tmp_path, *, state="pending", body=None, pinned=None, file_url=URL, declared=None, raw_meta=None, number="00000000000001", law_type=None, source_document_id="original-1"):
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = Session(engine)
    repo = TenderRepository(session)
    tender = repo.upsert_tender({
        "source": "eis", "external_id": number,
        "registry_number": number, "title": "Synthetic notice", "law_type": law_type,
    })
    local = tmp_path / "stored-original.pdf"
    if body is not None:
        local.write_bytes(body)
    doc = repo.upsert_document({
        "tender_id": tender.id, "source_document_id": source_document_id,
        "file_name": "synthetic.pdf", "file_url": file_url,
        "local_path": str(local) if body is not None or state == "downloaded" else None,
        "download_status": state,
        "sha256": pinned,
        "size_bytes": declared,
        "raw_meta": raw_meta,
    })
    cfg = SimpleNamespace(data_dir=str(tmp_path), document_download_max_size_mb=1)
    return session, repo, tender, doc, cfg, local


def _cache_path(tmp_path: Path):
    return tmp_path / "tenders/eis/00000000000001/documents/original/synthetic.pdf"


def test_unchanged_existing_original_is_verified_without_network(tmp_path, monkeypatch):
    digest = hashlib.sha256(BODY).hexdigest()
    session, repo, tender, doc, cfg, _ = _case(
        tmp_path, state="downloaded", body=BODY, pinned=digest, declared=len(BODY),
    )
    monkeypatch.setattr(document_store, "_build_url_opener", lambda *_: pytest.fail("no network"))
    assert document_store.download_tender_documents(repo, tender, cfg) == {"downloaded": 1, "failed": 0}
    assert doc.download_status == "downloaded"
    session.close()


@pytest.mark.parametrize("problem", ["wrong_hash", "missing_file", "missing_digest", "wrong_length", "symlink"])
def test_previously_downloaded_unverified_original_is_blocked(tmp_path, monkeypatch, problem):
    digest = hashlib.sha256(BODY).hexdigest()
    session, repo, tender, doc, cfg, local = _case(
        tmp_path, state="downloaded", body=BODY,
        pinned=digest if problem != "missing_digest" else None,
        declared=len(BODY) if problem != "wrong_length" else len(BODY) + 1,
    )
    if problem == "wrong_hash":
        local.write_bytes(b"tampered")
    if problem == "missing_file":
        local.unlink()
    if problem == "symlink":
        local.unlink()
        local.symlink_to(tmp_path / "outside.pdf")
    monkeypatch.setattr(document_store, "_build_url_opener", lambda *_: pytest.fail("no network retry"))
    assert document_store.download_tender_documents(repo, tender, cfg) == {"downloaded": 0, "failed": 1}
    assert doc.download_status == "failed"
    assert doc.text_extraction_status == "failed"
    assert doc.error_message.startswith("Original integrity failed:")
    session.close()


def test_reused_cached_file_requires_pinned_exact_digest(tmp_path, monkeypatch):
    path = _cache_path(tmp_path)
    path.parent.mkdir(parents=True)
    path.write_bytes(BODY)
    session, repo, tender, doc, cfg, _ = _case(tmp_path, pinned=None)
    monkeypatch.setattr(document_store, "_build_url_opener", lambda *_: pytest.fail("no network"))
    assert document_store.download_tender_documents(repo, tender, cfg) == {"downloaded": 0, "failed": 1}
    assert doc.error_message.startswith("Original integrity failed:")
    assert path.read_bytes() == BODY
    session.close()

    session, repo, tender, doc, cfg, _ = _case(
        tmp_path, pinned=hashlib.sha256(BODY).hexdigest(), declared=len(BODY),
    )
    assert document_store.download_tender_documents(repo, tender, cfg) == {"downloaded": 1, "failed": 0}
    assert doc.download_status == "downloaded"
    assert doc.sha256 == hashlib.sha256(BODY).hexdigest()
    session.close()


@pytest.mark.parametrize("scenario", ["valid", "pinned_hash_mismatch", "declared_size_mismatch", "empty", "oversized"])
def test_original_download_is_size_bounded_and_not_trusted_until_complete(tmp_path, monkeypatch, scenario):
    payload = BODY
    if scenario == "empty":
        payload = b""
    if scenario == "oversized":
        payload = b"X" * (1024 * 1024 + 1)
    pinned = hashlib.sha256(BODY).hexdigest()
    if scenario == "pinned_hash_mismatch":
        pinned = hashlib.sha256(b"another-original").hexdigest()
    declared = len(BODY) + 1 if scenario == "declared_size_mismatch" else None
    session, repo, tender, doc, cfg, _ = _case(tmp_path, pinned=pinned, declared=declared)

    class LimitedStream(io.BytesIO):
        def read(self, size=-1):
            assert 0 <= size <= 1024 * 1024 + 1
            return super().read(size)

    monkeypatch.setattr(document_store, "_build_url_opener", lambda *_: SimpleNamespace(
        open=lambda *_args, **_kwargs: LimitedStream(payload)))
    summary = document_store.download_tender_documents(repo, tender, cfg)
    local = _cache_path(tmp_path)
    if scenario == "valid":
        assert summary == {"downloaded": 1, "failed": 0}
        assert local.read_bytes() == BODY
        assert doc.local_path == str(local)
        assert doc.sha256 == hashlib.sha256(BODY).hexdigest()
    else:
        assert summary == {"downloaded": 0, "failed": 1}
        assert not local.exists()
        assert doc.download_status in {"failed", "skipped"}
        assert not list(local.parent.glob(".source-*"))
    session.close()


def test_preparation_refuses_stale_chunks_when_original_integrity_failed(monkeypatch):
    from unittest.mock import MagicMock, patch

    from src.tender_research.config import TenderResearchConfig
    from src.tender_research.rag.prepare_service import prepare_tender_for_analysis

    doc = MagicMock(
        download_status="failed", text_extraction_status="failed",
        error_message="Original integrity failed: original SHA-256 mismatch",
    )
    tender = MagicMock(
        id="tender-with-stale-index", source="eis", external_id="00000000000001",
        registry_number="00000000000001", documents=[doc],
    )
    repo = MagicMock()
    repo.get_tender_by_registry_number.return_value = tender
    repo.count_chunks_by_tender.return_value = 10  # Previously indexed but unsafe.
    session = MagicMock()
    with (
        patch("src.tender_research.rag.prepare_service.TenderRepository", return_value=repo),
        patch("src.tender_research.rag.prepare_service.load_config",
              return_value=TenderResearchConfig(rag_retrieval_backend="data_platform")),
        patch("src.tender_research.rag.prepare_service.recover_missing_attachments", return_value=0),
        patch("src.tender_research.rag.prepare_service.download_tender_documents",
              return_value={"downloaded": 0, "failed": 1}),
        patch("src.tender_research.rag.prepare_service.build_data_platform_client") as platform,
    ):
        result = prepare_tender_for_analysis("00000000000001", session=session)
    assert result.status == "failed"
    assert result.ready_for_analysis is False
    assert any("Original document verification failed" in e for e in result.errors)
    assert any(s.name == "verify_originals" and s.status == "failed" for s in result.steps)
    platform.assert_not_called()
    assert session.commit.call_count == 2  # Download state, then explicit refusal.


def test_status_flags_existing_integrity_block_without_querying_data_platform():
    from unittest.mock import MagicMock, patch

    from src.tender_research.config import TenderResearchConfig
    from src.tender_research.rag.prepare_service import check_preparation_status

    bad = MagicMock(
        download_status="failed", error_message="Original integrity failed: original file missing",
    )
    tender = MagicMock(id="old-tender", documents=[bad])
    repo = MagicMock()
    repo.get_tender_by_registry_number.return_value = tender
    repo.count_chunks_by_tender.return_value = 10
    repo.count_extracted_documents_by_tender.return_value = 1
    with (
        patch("src.tender_research.rag.prepare_service.TenderRepository", return_value=repo),
        patch("src.tender_research.rag.prepare_service.load_config",
              return_value=TenderResearchConfig(rag_retrieval_backend="data_platform")),
        patch("src.tender_research.rag.prepare_service.build_tender_collection_id",
              return_value="tender:old-tender:rev"),
        patch("src.tender_research.rag.prepare_service.build_data_platform_client") as platform,
    ):
        status = check_preparation_status("00000000000001", session=MagicMock())
    assert status["ready_for_analysis"] is False
    assert "original_integrity" in status["missing"]
    platform.assert_not_called()


def test_downloaded_original_remains_in_database_when_data_platform_fails(tmp_path, monkeypatch):
    from unittest.mock import patch

    from sqlalchemy import select

    from src.shared.data_platform import DataPlatformError
    from src.tender_research.config import TenderResearchConfig
    from src.tender_research.models import ProcurementTenderDocument
    from src.tender_research.rag.prepare_service import prepare_tender_for_analysis

    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as setup:
        repo = TenderRepository(setup)
        tender = repo.upsert_tender({
            "source": "eis", "external_id": "00000000000001",
            "registry_number": "00000000000001", "title": "Synthetic tender",
            "law_type": "44fz",
        })
        repo.upsert_document({
            "tender_id": tender.id, "source_document_id": "source-file",
            "file_name": "synthetic.pdf", "file_url": URL,
            "download_status": "pending",
        })
        setup.commit()

    monkeypatch.setattr(document_store, "_build_url_opener", lambda *_: SimpleNamespace(
        open=lambda *_args, **_kwargs: io.BytesIO(BODY)))
    config = TenderResearchConfig(data_dir=str(tmp_path), document_download_max_size_mb=1)
    with (
        Session(engine) as process,
        patch("src.tender_research.rag.prepare_service.load_config", return_value=config),
        patch("src.tender_research.rag.prepare_service.recover_missing_attachments", return_value=0),
        patch("src.tender_research.rag.prepare_service.build_data_platform_client",
              side_effect=DataPlatformError("synthetic Data Platform outage")),
    ):
        result = prepare_tender_for_analysis("00000000000001", session=process)
        assert result.ready_for_analysis is False

    # A *new* session sees committed original bytes, even after processing failed.
    with Session(engine) as verify:
        document = verify.scalars(select(ProcurementTenderDocument)).one()
        assert document.download_status == "downloaded"
        assert document.sha256 == hashlib.sha256(BODY).hexdigest()
        assert document.size_bytes == len(BODY)
        assert Path(document.local_path).read_bytes() == BODY


@pytest.mark.parametrize("case", ["tampered_after_preparation", "previous_failure", "pending_source_document", "missing_inventory"])
def test_direct_analysis_refuses_unverified_eis_originals_without_data_platform(
    tmp_path, case,
):
    from unittest.mock import MagicMock, patch

    from src.tender_research.config import TenderResearchConfig
    from src.tender_research.rag.analysis_service import analyze_tender

    file = tmp_path / "original.pdf"
    file.write_bytes(BODY)
    docs = [SimpleNamespace(
        download_status="downloaded", error_message=None, local_path=str(file),
        sha256=hashlib.sha256(BODY).hexdigest(), size_bytes=len(BODY), file_url=URL,
    )]
    if case == "tampered_after_preparation":
        file.write_bytes(b"altered after it was indexed")
    elif case == "previous_failure":
        docs[0].download_status = "failed"
        docs[0].error_message = "Original integrity failed: SHA mismatch"
    elif case == "pending_source_document":
        docs[0].download_status = "pending"
    elif case == "missing_inventory":
        docs = []
    tender = SimpleNamespace(
        id="saved-tender", source="eis", law_type="44fz", documents=docs,
        raw_payload={},
    )
    repo = MagicMock()
    repo.get_tender_by_registry_number.return_value = tender
    repo.count_chunks_by_tender.return_value = 10
    config = TenderResearchConfig(
        rag_retrieval_backend="data_platform", document_download_max_size_mb=1,
    )
    with (
        patch("src.tender_research.rag.analysis_service.TenderRepository", return_value=repo),
        patch("src.tender_research.rag.analysis_service.load_config", return_value=config),
        patch("src.tender_research.rag.analysis_service.build_data_platform_client") as platform,
    ):
        result = analyze_tender(
            "00000000000001", session=MagicMock(), record_history=False,
        )
    assert result.status == "failed"
    assert result.sources_count == 0
    assert result.sections == []
    assert any("original" in reason.lower() or "document" in reason.lower() for reason in result.errors)
    platform.assert_not_called()


def test_direct_analysis_source_gate_accepts_verified_original_bytes(tmp_path):
    from src.tender_research.document_store import source_originals_not_ready

    file = tmp_path / "verified.pdf"
    file.write_bytes(BODY)
    doc = SimpleNamespace(
        download_status="downloaded", error_message=None,
        local_path=str(file), sha256=hashlib.sha256(BODY).hexdigest(),
        size_bytes=len(BODY), file_url=URL,
    )
    tender = SimpleNamespace(source="eis", documents=[doc])
    assert source_originals_not_ready(tender, max_bytes=1024) is None
    file.unlink()
    assert "integrity" in source_originals_not_ready(tender, max_bytes=1024).lower()


_PUBLIC_223_URL = "https://zakupki.gov.ru/223/filestore/public/1.0/download/fz223/file.html?uid=" + "a" * 32


@pytest.mark.parametrize("scenario", ["valid", "html", "wrong_magic", "redirect", "foreign", "empty", "oversized", "unsupported_archive", "retained_missing", "retained_tampered"])
def test_public_223_original_uses_restricted_binary_transport(tmp_path, monkeypatch, scenario):
    url = _PUBLIC_223_URL if scenario != "foreign" else _PUBLIC_223_URL.replace("zakupki.gov.ru", "evil.example")
    from src.tender_research.providers.public_223fz_search import (
        official_223_file_identity,
    )
    from src.tender_research.retained_public_page import store_public_223_page

    number = "12345678901"
    guid = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    page = f"https://zakupki.gov.ru/epz/order/notice/notice223/documents.html?purchaseNoticeNumber={number}&noticeGuid={guid}"
    name = "synthetic.7z" if scenario == "unsupported_archive" else "synthetic.pdf"
    html = (f'<section><div class="data-block__title">Номер закупки</div><div class="data-block__value">{number}</div>'
            f'<div class="data-block__title">GUID извещения</div><div class="data-block__value">{guid}</div>'
            f'<a href="{url}">{name}</a></section>').encode()
    meta = {"source": "external_public_223fz_detail", "raw": {"revision_review_required": True},
            "revision": "public_guid_unverified", "revision_source_url": page, "card_url": page,
            "active_revision_verified": False, "source_page_sha256": hashlib.sha256(html).hexdigest()}
    identity = official_223_file_identity(url)
    session, repo, tender, doc, cfg, _ = _case(tmp_path, file_url=url, raw_meta=meta,
        number=number, law_type="223fz", source_document_id=":".join(identity) if identity else "foreign")
    doc.file_name = name
    if scenario != "retained_missing":
        artifact = store_public_223_page(repo, tmp_path, tmp_path / "raw", tender_id=tender.id,
            artifact_type="public_detail_common_info", data=html,
            raw_meta={"registry_number": number, "card_url": page, "source_url": page})
        if scenario == "retained_tampered":
            Path(artifact.local_path).write_bytes(b"tampered")
    session.flush()
    body = {"html": b"<html>error</html>", "wrong_magic": b"not PDF", "empty": b"", "oversized": b"%PDF-" + b"x" * (1024 * 1024)}.get(scenario, b"%PDF-1.5\nfixture")
    calls = []

    def opener(url, **kwargs):
        calls.append(url)
        assert kwargs == {"follow_redirects": False, "source_direct_connection": True}
        stream = io.BytesIO(body)
        stream.status = 302 if scenario == "redirect" else 200
        stream.headers = {"Content-Type": "text/html" if scenario == "html" else "application/octet-stream"}
        return SimpleNamespace(open=lambda *_args, **_kw: stream)

    monkeypatch.setattr(document_store, "create_urllib_opener", opener)
    monkeypatch.setattr(document_store, "_build_url_opener", lambda *_: pytest.fail("unsafe legacy path"))
    summary = document_store.download_tender_documents(repo, tender, cfg)
    if scenario == "valid":
        assert summary == {"downloaded": 1, "failed": 0}
        assert Path(doc.local_path).read_bytes() == body
        assert doc.sha256 == hashlib.sha256(body).hexdigest()
        assert repo.count_documents() == 1
        assert document_store.source_originals_not_ready(tender, 1024*1024, repo=repo, data_dir=cfg.data_dir) is None
    else:
        assert summary == {"downloaded": 0, "failed": 1}
        assert not _cache_path(tmp_path).exists()
    assert len(calls) == (0 if scenario in {"foreign", "unsupported_archive", "retained_missing", "retained_tampered"} else 1)
    session.close()


def test_7z_explicit_review_transport_does_not_enable_native_ingestion(monkeypatch):
    doc = SimpleNamespace(file_url=_PUBLIC_223_URL, file_name="sample.7z")
    raw = b"7z\xbc\xaf\x27\x1cfixture"
    def opener(*args, **kwargs):
        stream = io.BytesIO(raw)
        stream.status = 200
        stream.headers = {"Content-Type": "application/octet-stream"}
        return SimpleNamespace(open=lambda *a, **k: stream)
    monkeypatch.setattr(document_store, "create_urllib_opener", opener)
    with pytest.raises(ValueError, match="format requires review"):
        document_store._read_public_223_original(doc, 1024)
    assert document_store._read_public_223_original(doc, 1024, archive_review_only=True) == raw


@pytest.mark.parametrize("raw", [{}, {"revision_review_required": True}])
def test_legacy_public_223_document_without_bound_provenance_cannot_download(tmp_path, monkeypatch, raw):
    session, repo, tender, doc, cfg, _ = _case(tmp_path, file_url=_PUBLIC_223_URL)
    doc.raw_meta = {"source": "external_public_223fz_detail", "raw": raw}
    session.flush()
    monkeypatch.setattr(document_store, "create_urllib_opener", lambda *a, **kw: pytest.fail("must not fetch"))
    monkeypatch.setattr(document_store, "_build_url_opener", lambda *a, **kw: pytest.fail("must not fetch legacy"))
    assert document_store.download_tender_documents(repo, tender, cfg) == {"downloaded": 0, "failed": 1}
    assert "provenance requires review" in doc.error_message
    session.close()


def test_public_223_identity_change_does_not_create_second_document(tmp_path, monkeypatch):
    session, repo, tender, doc, cfg, _ = _case(tmp_path, file_url=_PUBLIC_223_URL)
    page = "https://zakupki.gov.ru/epz/order/notice/notice223/documents.html?purchaseNoticeNumber=12345678901&noticeGuid=aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    doc.raw_meta = {"source": "external_public_223fz_detail", "raw": {"revision_review_required": True},
                    "revision": "public_guid_unverified", "revision_source_url": page, "card_url": page,
                    "active_revision_verified": False, "source_page_sha256": "b" * 64}
    session.flush()
    monkeypatch.setattr(document_store, "create_urllib_opener", lambda *a, **k: pytest.fail("identity mismatch must not fetch"))
    assert document_store.download_tender_documents(repo, tender, cfg) == {"downloaded": 0, "failed": 1}
    assert "identity changed" in doc.error_message
    assert repo.count_documents() == 1 and doc.local_path is None
    session.close()


@pytest.mark.parametrize('scenario', ['legacy', 'missing_page', 'tampered_page', 'identity_drift'])
def test_direct_analysis_rejects_public_223_history_without_retained_provenance(tmp_path, monkeypatch, scenario):
    from src.tender_research.config import TenderResearchConfig
    from src.tender_research.providers.public_223fz_search import (
        official_223_file_identity,
    )
    from src.tender_research.rag import analysis_service
    from src.tender_research.retained_public_page import store_public_223_page

    number = '12345678901'
    guid = 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee'
    page = f'https://zakupki.gov.ru/epz/order/notice/notice223/documents.html?purchaseNoticeNumber={number}&noticeGuid={guid}'
    html = (f'<section><div class="data-block__title">Номер закупки</div><div class="data-block__value">{number}</div>'
            f'<div class="data-block__title">GUID извещения</div><div class="data-block__value">{guid}</div>'
            f'<a href="{_PUBLIC_223_URL}">synthetic.pdf</a></section>').encode()
    meta = {'source':'external_public_223fz_detail', 'raw':{'revision_review_required':True},
            'revision':'public_guid_unverified', 'revision_source_url':page, 'card_url':page,
            'active_revision_verified':False, 'source_page_sha256':hashlib.sha256(html).hexdigest()}
    if scenario == 'legacy':
        meta = {'source':'external_public_223fz_detail'}
    session, repo, tender, doc, _, local = _case(tmp_path, state='downloaded', body=BODY,
        pinned=hashlib.sha256(BODY).hexdigest(), declared=len(BODY), file_url=_PUBLIC_223_URL,
        raw_meta=meta, number=number, law_type='223fz', source_document_id=':'.join(official_223_file_identity(_PUBLIC_223_URL)))
    if scenario in {'tampered_page','identity_drift'}:
        artifact = store_public_223_page(repo, tmp_path, tmp_path/'raw', tender_id=tender.id,
            artifact_type='public_detail_common_info', data=html,
            raw_meta={'registry_number':number,'card_url':page,'source_url':page})
        if scenario == 'tampered_page':
            Path(artifact.local_path).write_bytes(b'tampered')
        else:
            doc.document_identity_hash = '0'*64
    session.flush()
    monkeypatch.setattr(analysis_service,'load_config',lambda: TenderResearchConfig(data_dir=str(tmp_path),document_download_max_size_mb=1,rag_retrieval_backend='data_platform'))
    monkeypatch.setattr(analysis_service,'build_data_platform_client',lambda *a: pytest.fail('unverified original must not reach existing index'))
    result = analysis_service.analyze_tender(number, session=session, record_history=False, use_llm=False)
    assert result.status == 'failed' and not result.sections and result.sources_count == 0
    assert any('public 223' in error.lower() for error in result.errors)
    assert doc.download_status == 'downloaded' and local.read_bytes() == BODY and not session.dirty
    session.close()


def test_original_grows_after_stat_is_rejected(tmp_path, monkeypatch):
    import os

    original = tmp_path / "growing.pdf"
    original.write_bytes(b"a")
    doc = SimpleNamespace(sha256=hashlib.sha256(b"ab").hexdigest(),
                          local_path=str(original), size_bytes=1)
    real_open = os.open

    def grow_on_open(path, flags, *args, **kwargs):
        if path == original:
            with original.open("ab") as output:
                output.write(b"b")
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(document_store.os, "open", grow_on_open)
    assert document_store._original_file_problem(doc, 1) is not None


@pytest.mark.parametrize("change", ["grow", "truncate", "replace"])
def test_original_rejects_mutation_during_bounded_read(tmp_path, monkeypatch, change):
    import os

    original = tmp_path / "original.pdf"
    original.write_bytes(b"abc")
    doc = SimpleNamespace(sha256=hashlib.sha256(b"abc").hexdigest(),
                          local_path=str(original), size_bytes=3)
    real_fdopen = os.fdopen
    reads = []

    class Reader:
        def __init__(self, stream):
            self.stream = stream

        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.stream.close()

        def fileno(self):
            return self.stream.fileno()

        def read(self, amount):
            reads.append(amount)
            if len(reads) == 1:
                if change == "grow":
                    with original.open("ab") as output:
                        output.write(b"d" * 100)
                elif change == "truncate":
                    original.write_bytes(b"a")
                else:
                    replacement = original.with_suffix(".new")
                    replacement.write_bytes(b"abc")
                    replacement.replace(original)
            return self.stream.read(amount)

    monkeypatch.setattr(document_store.os, "fdopen", lambda *a, **k: Reader(real_fdopen(*a, **k)))
    assert document_store._original_file_problem(doc, 3) is not None
    assert reads and max(reads) <= 4
