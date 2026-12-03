import hashlib

import pytest

from src.tender_research.providers import public_223_archive_review as review
from src.tender_research.providers.public_223fz_search import Public223FzSearchProvider
from src.tender_research.providers.ri223_rar_members import Ri223RarMember

NUMBER = "12345678901"
PAGE = "https://zakupki.gov.ru/epz/order/notice/notice223/documents.html?purchaseNoticeNumber=" + NUMBER + "&noticeGuid=aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
FILE = "https://zakupki.gov.ru/223/filestore/public/1.0/download/fz223/file.html?uid=" + "a" * 32
RAW = b"7z\xbc\xaf\x27\x1cfixture"
SHA = hashlib.sha256(RAW).hexdigest()
MEMBERS = (Ri223RarMember("x/a.docx", "a.docx", b"first"), Ri223RarMember("y/b.pdf", "b.pdf", b"second"))


@pytest.fixture
def detail(monkeypatch):
    provider = Public223FzSearchProvider()
    monkeypatch.setattr(provider, "_fetch_page", lambda *_, **kw: {"status": "success", "html": f'<section><div class="data-block__title">Номер закупки</div><div class="data-block__value">{NUMBER}</div><div class="data-block__title">GUID извещения</div><div class="data-block__value">aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee</div><a href="{FILE}">sample.7z</a></section>'})
    monkeypatch.setattr(review, "fetch_review_archive", lambda *a, **k: RAW)
    monkeypatch.setattr(review, "inspect_public_223_7z_members", lambda p: MEMBERS)
    return provider.fetch_detail(card_url=PAGE, registry_number=NUMBER)


def test_bound_manifest_stable_and_complete(detail):
    manifest, members = review.capture_review_inventory(detail, FILE, expected_archive_sha256=SHA)
    assert manifest["member_count"] == 2 and manifest["member_bytes"] == 11
    assert manifest["archive_sha256"] == SHA
    assert manifest["index_authorized"] is False and manifest["active_revision_verified"] is False
    assert review.capture_review_inventory(detail, FILE, expected_archive_sha256=SHA)[0] == manifest
    review.verify_review_inventory(manifest, members[::-1], expected_manifest_sha256=manifest["manifest_sha256"])


@pytest.mark.parametrize("change", ["number", "page", "html", "link", "ambiguous", "marker", "digest"])
def test_source_or_digest_mismatch_fails_closed(detail, monkeypatch, change):
    digest = SHA
    if change == "number":
        detail.registry_number = "12345678902"
    elif change == "page":
        detail.card_url = "https://evil.example/"
    elif change == "html":
        detail.common_info_html = NUMBER
    elif change == "link":
        detail.document_links[0].file_name = "other.7z"
    elif change == "ambiguous":
        detail.raw["revision_status"] = "ambiguous"
    elif change == "marker":
        detail.document_links[0].raw["revision_review_required"] = False
    else:
        digest = "0" * 64
    monkeypatch.setattr(review, "inspect_public_223_7z_members", lambda *_: pytest.fail("must not inspect"))
    with pytest.raises(ValueError):
        review.capture_review_inventory(detail, FILE, expected_archive_sha256=digest)


@pytest.mark.parametrize("change", ["missing", "extra", "bytes", "path", "filename", "permission"])
def test_tampered_inventory_rejected(detail, change):
    manifest, members = review.capture_review_inventory(detail, FILE, expected_archive_sha256=SHA)
    pinned = manifest["manifest_sha256"]
    if change == "missing":
        members = members[:1]
    elif change == "extra":
        members += (members[0],)
    elif change == "bytes":
        members = (Ri223RarMember("x/a.docx", "a.docx", b"altered"), members[1])
    elif change == "path":
        members = (Ri223RarMember("z/a.docx", "a.docx", b"first"), members[1])
    elif change == "filename":
        members = (Ri223RarMember("x/a.docx", "other.docx", b"first"), members[1])
    else:
        manifest["index_authorized"] = True
    with pytest.raises(ValueError):
        review.verify_review_inventory(manifest, members, expected_manifest_sha256=pinned)


def test_registration_plan_stable_and_review_only(detail):
    manifest, members = review.capture_review_inventory(detail, FILE, expected_archive_sha256=SHA)
    pinned = manifest["manifest_sha256"]
    rows = review.build_review_registration_plan(manifest, members, expected_manifest_sha256=pinned)
    assert rows == review.build_review_registration_plan(manifest, members[::-1], expected_manifest_sha256=pinned)
    assert len({x["review_member_id"] for x in rows}) == 2
    assert len({x["parent_review_id"] for x in rows}) == 1
    assert all(x["archive_sha256"] == SHA and x["manifest_sha256"] == pinned for x in rows)
    assert all(x["status"] == "NEEDS_REVIEW" and x["index_authorized"] is False for x in rows)
    with pytest.raises(ValueError):
        review.build_review_registration_plan(manifest, members[:1], expected_manifest_sha256=pinned)


@pytest.fixture
def registration(detail, session, tmp_path, monkeypatch):
    from src.tender_research import archive_review_store
    monkeypatch.setattr(archive_review_store, "check_ingestion_allowed", lambda: None)
    from src.tender_research.config import TenderResearchConfig
    from src.tender_research.pipeline import TenderResearchPipeline
    from src.tender_research.repository import TenderRepository

    repo = TenderRepository(session)
    pipe = TenderResearchPipeline(session, config=TenderResearchConfig(data_dir=str(tmp_path)))
    tender = repo.upsert_tender({"source": "eis", "external_id": NUMBER, "registry_number": NUMBER,
                                 "title": "Synthetic notice", "law_type": "223fz"})
    parent = repo.upsert_document({**pipe._public_documents_to_rows(detail)[0], "tender_id": tender.id})
    pipe._save_public_detail_artifacts(tender, detail)
    session.commit()
    return pipe, repo, tender, parent, hashlib.sha256(detail.common_info_html.encode()).hexdigest()


def _register(registration, **overrides):
    pipe, _, tender, parent, digest = registration
    args = {"tender_id": tender.id, "parent_document_id": parent.id,
            "expected_page_sha256": digest, "expected_archive_sha256": SHA}
    return pipe.register_public_223_archive_review(**{**args, **overrides})


def test_pipeline_registers_review_artifact_not_searchable_documents(registration):
    import json
    from pathlib import Path

    from sqlalchemy import select

    from src.tender_research.models import ProcurementRawArtifact

    _, repo, tender, parent, _ = registration
    before = repo.count_documents()
    first = _register(registration)
    again = _register(registration)
    assert first == again
    assert first["status"] == "NEEDS_REVIEW" and first["index_authorized"] is False
    assert first["member_count"] == 2 and repo.count_artifacts() == 2
    assert repo.count_documents() == before == 1 and not repo.list_document_chunks(parent.id)
    assert parent.download_status == "pending" and parent.text_extraction_status == "pending"
    stored = repo._session.scalars(select(ProcurementRawArtifact).where(ProcurementRawArtifact.id == first["artifact_id"])).one()
    data = Path(stored.local_path).read_bytes()
    assert hashlib.sha256(data).hexdigest() == stored.sha256 == first["sha256"]
    payload = json.loads(data)
    assert payload["tender_id"] == tender.id and payload["parent_document_id"] == parent.id
    assert all(x["index_authorized"] is False for x in payload["members"])


@pytest.mark.parametrize("change", ["wrong_tender", "wrong_parent", "wrong_page_digest", "wrong_archive_digest", "page_tamper", "parent_marker", "parent_hash"])
def test_registration_refuses_unbound_parent_or_source(registration, change, monkeypatch):
    from pathlib import Path

    from sqlalchemy import select

    from src.tender_research.models import ProcurementRawArtifact

    _, repo, _, parent, _ = registration
    overrides = {}
    if change == "wrong_tender":
        overrides["tender_id"] = "not-found"
    elif change == "wrong_parent":
        overrides["parent_document_id"] = "not-found"
    elif change == "wrong_page_digest":
        overrides["expected_page_sha256"] = "0" * 64
    elif change == "wrong_archive_digest":
        overrides["expected_archive_sha256"] = "0" * 64
    elif change == "page_tamper":
        page = repo._session.scalars(select(ProcurementRawArtifact)).one()
        Path(page.local_path).write_text("changed", encoding="utf-8")
    elif change == "parent_marker":
        parent.raw_meta = {**parent.raw_meta, "raw": {"revision_review_required": False}}
    else:
        parent.sha256 = "0" * 64
    repo._session.flush()
    monkeypatch.setattr(review, "inspect_public_223_7z_members", lambda *_: pytest.fail("must not inspect"))
    with pytest.raises(ValueError):
        _register(registration, **overrides)
    assert repo.count_artifacts() == 1 and repo.count_documents() == 1


def test_registration_refuses_modified_existing_artifact(registration):
    from pathlib import Path

    from sqlalchemy import select

    from src.tender_research.models import ProcurementRawArtifact

    _, repo, _, _, _ = registration
    first = _register(registration)
    artifact = repo._session.scalars(select(ProcurementRawArtifact).where(ProcurementRawArtifact.id == first["artifact_id"])).one()
    path = Path(artifact.local_path)
    path.write_bytes(b"tampered")
    with pytest.raises(ValueError, match="changed"):
        _register(registration)
    assert path.read_bytes() == b"tampered" and repo.count_artifacts() == 2


def test_review_registration_respects_storage_protection(registration, monkeypatch):
    from src.shared.storage.gate import IngestionBlockedError, IngestionBlockedReason
    from src.tender_research import archive_review_store

    _, repo, _, _, _ = registration
    def blocked():
        raise IngestionBlockedError(IngestionBlockedReason.STORAGE_STATE_UNKNOWN)
    monkeypatch.setattr(archive_review_store, "check_ingestion_allowed", blocked)
    monkeypatch.setattr(review, "fetch_review_archive", lambda *a, **k: pytest.fail("must not download"))
    with pytest.raises(IngestionBlockedError):
        _register(registration)
    assert repo.count_artifacts() == 1 and repo.count_documents() == 1


def test_archive_review_reparses_conflicting_name_before_download(detail, monkeypatch):
    detail.common_info_html += f'<a href="{FILE}">different.pdf</a>'
    monkeypatch.setattr(review, 'fetch_review_archive', lambda *a, **k: pytest.fail('conflicting inventory must not download'))
    with pytest.raises(ValueError, match='not bound'):
        review.capture_review_inventory(detail, FILE, expected_archive_sha256=SHA)


def test_archive_review_reparses_aliased_conflicting_name_before_download(detail, monkeypatch):
    alias = FILE.replace('zakupki.gov.ru', 'zakupki.gov.ru:443')
    detail.common_info_html += f'<a href="{alias}">different.pdf</a>'
    monkeypatch.setattr(review, 'fetch_review_archive', lambda *a, **k: pytest.fail('conflicting inventory must not download'))
    with pytest.raises(ValueError, match='not bound'):
        review.capture_review_inventory(detail, FILE, expected_archive_sha256=SHA)


def test_archive_review_refuses_number_only_in_comment_before_download(detail, monkeypatch):
    detail.common_info_html = '<!-- '+detail.common_info_html+' --><a href="'+FILE+'">sample.7z</a>'
    monkeypatch.setattr(review, 'fetch_review_archive', lambda *a, **k: pytest.fail('weak page identity must not download'))
    with pytest.raises(ValueError, match='Unbound'):
        review.capture_review_inventory(detail, FILE, expected_archive_sha256=SHA)


def test_new_notice_observation_preserves_old_html_bytes(registration, detail):
    from pathlib import Path

    from sqlalchemy import select

    from src.tender_research.models import ProcurementRawArtifact
    pipe, repo, tender, _, _ = registration
    first = repo._session.scalars(select(ProcurementRawArtifact)).one()
    old_bytes = Path(first.local_path).read_bytes()
    detail.common_info_html += '<div>new observation</div>'
    pipe._save_public_detail_artifacts(tender, detail)
    pages = repo._session.scalars(select(ProcurementRawArtifact)).all()
    assert len(pages) == 2 and len({p.local_path for p in pages}) == 2
    assert Path(first.local_path).read_bytes() == old_bytes
    assert all(hashlib.sha256(Path(p.local_path).read_bytes()).hexdigest() == p.sha256 for p in pages)


def test_guid_change_does_not_rebind_original(registration, detail):
    pipe, repo, tender, parent, _ = registration
    parent.sha256 = SHA
    parent.download_status = 'downloaded'
    parent.text_extraction_status = 'extracted'
    repo._session.flush()
    old_meta = dict(parent.raw_meta)
    detail.card_url = detail.source_url = PAGE.replace('aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee','11111111-2222-3333-4444-555555555555')
    detail.common_info_html = detail.common_info_html.replace('aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee','11111111-2222-3333-4444-555555555555')
    row = {**pipe._public_documents_to_rows(detail)[0], 'tender_id':tender.id}
    second = repo.upsert_document(row)
    assert second.id != parent.id
    assert parent.raw_meta == old_meta and parent.sha256 == SHA
    assert parent.download_status == 'downloaded' and parent.text_extraction_status == 'extracted'


def test_same_bound_metadata_observation_preserves_processing_state(registration, detail):
    pipe, repo, tender, parent, _ = registration
    parent.sha256 = SHA
    parent.download_status = 'downloaded'
    parent.text_extraction_status = 'extracted'
    repo._session.flush()
    second = repo.upsert_document({**pipe._public_documents_to_rows(detail)[0], 'tender_id':tender.id})
    assert second.id == parent.id and second.download_status == 'downloaded' and second.text_extraction_status == 'extracted'


def test_page_digest_collision_across_notice_scopes_refuses_rebinding(registration, detail):
    from pathlib import Path

    from sqlalchemy import select

    from src.tender_research.models import ProcurementRawArtifact
    pipe, repo, tender, _, _ = registration
    page = repo._session.scalars(select(ProcurementRawArtifact)).one()
    old = Path(page.local_path).read_bytes()
    detail.card_url = detail.source_url = PAGE.replace('aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee','11111111-2222-3333-4444-555555555555')
    with pytest.raises(ValueError, match='provenance conflict'):
        pipe._save_public_detail_artifacts(tender, detail)
    assert repo.count_artifacts() == 1 and page.raw_meta['card_url'] == PAGE
    assert Path(page.local_path).read_bytes() == old


def test_retained_page_tampering_is_never_repaired_by_overwrite(registration, detail):
    from pathlib import Path

    from sqlalchemy import select

    from src.tender_research.models import ProcurementRawArtifact
    pipe, repo, tender, _, _ = registration
    page = repo._session.scalars(select(ProcurementRawArtifact)).one()
    path = Path(page.local_path)
    path.write_bytes(b'tampered')
    with pytest.raises(ValueError, match='evidence changed'):
        pipe._save_public_detail_artifacts(tender, detail)
    assert path.read_bytes() == b'tampered'


def test_archive_parent_cannot_be_rebound_to_new_page_observation(registration, detail, monkeypatch):
    pipe, _, tender, _, _ = registration
    detail.common_info_html += '<div>other observation</div>'
    pipe._save_public_detail_artifacts(tender, detail)
    monkeypatch.setattr(review, 'fetch_review_archive', lambda *a, **k: pytest.fail('must not download'))
    with pytest.raises(ValueError, match='differs from registered provenance'):
        _register(registration, expected_page_sha256=hashlib.sha256(detail.common_info_html.encode()).hexdigest())


def test_same_original_sha_across_guid_scopes_refuses_merge(registration, detail):
    from src.tender_research.errors import DocumentIdentityConflictError
    pipe, repo, tender, parent, _ = registration
    parent.sha256 = SHA
    repo._session.flush()
    detail.card_url = detail.source_url = PAGE.replace('aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee','11111111-2222-3333-4444-555555555555')
    detail.common_info_html = detail.common_info_html.replace('aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee','11111111-2222-3333-4444-555555555555')
    row = {**pipe._public_documents_to_rows(detail)[0], 'tender_id': tender.id, 'sha256': SHA}
    with pytest.raises(DocumentIdentityConflictError, match='revision provenance'):
        repo.upsert_document(row)
    assert repo.count_documents() == 1 and parent.raw_meta['card_url'] == PAGE


def test_same_sha_cannot_rebind_page_provenance(registration, detail):
    from src.tender_research.errors import DocumentIdentityConflictError

    pipe, repo, tender, parent, _ = registration
    parent.sha256 = SHA
    repo._session.flush()
    old_meta = dict(parent.raw_meta)
    detail.common_info_html += '<div>new observation</div>'
    row = {**pipe._public_documents_to_rows(detail)[0], 'tender_id': tender.id, 'sha256': SHA}
    with pytest.raises(DocumentIdentityConflictError, match='provenance'):
        repo.upsert_document(row)
    assert parent.raw_meta == old_meta


def test_same_sha_different_file_identity_in_same_guid_cannot_merge(registration, detail):
    from src.tender_research.errors import DocumentIdentityConflictError

    pipe, repo, tender, parent, _ = registration
    parent.sha256 = SHA
    repo._session.flush()
    row = {**pipe._public_documents_to_rows(detail)[0], 'tender_id': tender.id, 'sha256': SHA}
    row['source_document_id'] += '-different'
    with pytest.raises(DocumentIdentityConflictError, match='provenance'):
        repo.upsert_document(row)
    assert repo.count_documents() == 1


def _reconcile(registration, first, **overrides):
    from src.tender_research.archive_review_store import reconcile_public_archive_review

    pipe, repo, tender, parent, digest = registration
    args = {'tender_id':tender.id, 'parent_document_id':parent.id,
            'expected_page_sha256':digest, 'expected_archive_sha256':SHA,
            'expected_review_sha256':first['sha256']}
    return reconcile_public_archive_review(repo, pipe._config.data_dir, **{**args, **overrides})


def test_reconcile_exact_receipt_without_network_extraction_or_ingestion(registration, monkeypatch):
    from src.tender_research import archive_review_store

    first = _register(registration)
    _, repo, _, parent, _ = registration
    forbidden = lambda *a, **kw: pytest.fail('local reconciliation cannot perform mutation or retrieval')
    monkeypatch.setattr(review, 'fetch_review_archive', forbidden)
    monkeypatch.setattr(review, 'inspect_public_223_7z_members', forbidden)
    monkeypatch.setattr(archive_review_store, 'check_ingestion_allowed', forbidden)
    monkeypatch.setattr(repo, 'upsert_artifact', forbidden)
    monkeypatch.setattr(repo._session, 'commit', forbidden)
    reconciled = _reconcile(registration, first)
    assert reconciled['artifact_id'] == first['artifact_id']
    assert reconciled['receipt_reconciled'] is True
    assert reconciled['original_bytes_reverified'] is False and reconciled['member_bytes_reverified'] is False
    assert reconciled['active_revision_verified'] is False and reconciled['index_authorized'] is False
    assert repo.count_artifacts() == 2 and repo.count_documents() == 1 and parent.download_status == 'pending'


@pytest.mark.parametrize('change', ['receipt','page','archive','parent','review'])
def test_local_reconciliation_rejects_mismatched_evidence(registration, monkeypatch, change):
    from pathlib import Path

    from sqlalchemy import select

    from src.tender_research.models import ProcurementRawArtifact

    first = _register(registration)
    _, repo, _, _, _ = registration
    overrides = {}
    if change == 'receipt':
        artifact = repo._session.scalars(select(ProcurementRawArtifact).where(ProcurementRawArtifact.id == first['artifact_id'])).one()
        Path(artifact.local_path).write_bytes(b'changed')
    elif change == 'page':
        overrides['expected_page_sha256'] = '0'*64
    elif change == 'archive':
        overrides['expected_archive_sha256'] = '0'*64
    elif change == 'parent':
        overrides['parent_document_id'] = 'missing'
    else:
        overrides['expected_review_sha256'] = '0'*64
    monkeypatch.setattr(review,'fetch_review_archive', lambda *a, **kw: pytest.fail('must not download'))
    with pytest.raises(ValueError):
        _reconcile(registration, first, **overrides)


def test_local_reconciliation_refuses_dirty_session(registration):
    first = _register(registration)
    _, repo, _, parent, _ = registration
    parent.download_status = 'failed'
    with pytest.raises(ValueError, match='clean caller session'):
        _reconcile(registration, first)
    repo._session.rollback()
