"""Synthetic existing-registry D01 lookup; no source requests or production data."""

import hashlib
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from src.modules.tender_operator_agent_demo import workspace_original_reuse as reuse
from src.tender_research.models import (
    ProcurementRawArtifact,
    ProcurementTender,
    ProcurementTenderDocument,
)
from src.tender_research.repository import TenderRepository

NUMBER = "0123456789012345678"
CARD = f"https://zakupki.gov.ru/epz/order/notice/ea20/view/common-info.html?regNumber={NUMBER}"
REV = f"https://zakupki.gov.ru/epz/order/notice/printForm/viewByVersionNumber.html?regNumber={NUMBER}&versionNumber=1&qualifier=regNumberAndVersion"
FILE = (
    "https://zakupki.gov.ru/44fz/filestore/public/1.0/download/priz/file.html?uid=DOC-1"
)
STAMP = "15.09.2026 10:00 (МСК)"
BODY = b"%PDF-1.5\nsynthetic document"
PAGE = f'''<div class="notice-documents">
<a href="{REV}">print</a><div class="docName">Извещение в ред. 1</div>
<div><div class="section__attrib">Размещено</div><div class="section__value">{STAMP}</div></div>
<div><div class="section__attrib">Редакция</div><div class="section__value">Действующая</div></div>
<div class="attachment row"><div class="col"><a href="{FILE}" title="original.pdf">original.pdf</a></div></div></div>'''.encode()


def sha(data):
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def db(tmp_path, monkeypatch):
    root = tmp_path.resolve()
    engine = create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    for model in (ProcurementTender, ProcurementTenderDocument, ProcurementRawArtifact):
        model.__table__.create(engine)
    path = root / "original.pdf"
    path.write_bytes(BODY)
    page = root / "page.html"
    page.write_bytes(PAGE)
    with Session(engine) as s:
        t = ProcurementTender(
            source="eis",
            external_id="synthetic-1",
            law_type="44fz",
            registry_number=NUMBER,
            title="synthetic",
        )
        s.add(t)
        s.flush()
        meta = {
            "source": "external_public_44fz_detail",
            "card_url": CARD,
            "revision": 1,
            "revision_publication_timestamp": STAMP,
            "revision_source_url": REV,
            "documents_html_sha256": sha(PAGE),
            "raw": {"uid": "DOC-1"},
        }
        d = ProcurementTenderDocument(
            tender_id=t.id,
            source_document_id="DOC-1",
            file_name="original.pdf",
            file_url=FILE,
            local_path=str(path),
            size_bytes=len(BODY),
            sha256=sha(BODY),
            content_type="application/pdf",
            download_status="downloaded",
            raw_meta=meta,
        )
        d.document_identity_hash, d.document_identity_source = TenderRepository(
            s
        )._compute_identity_hash(
            t.id, {"source_document_id": "DOC-1", "raw_meta": meta}
        )
        a = ProcurementRawArtifact(
            tender_id=t.id,
            source="external_public_44fz",
            artifact_type="public_detail_documents",
            local_path=str(page),
            sha256=sha(PAGE),
            size_bytes=len(PAGE),
            raw_meta={"registry_number": NUMBER, "card_url": CARD, "source_url": CARD},
        )
        s.add_all([d, a])
        s.flush()
        ids = (t.id, d.id, a.id)
        edition = reuse._edition(d, NUMBER)
        s.commit()

    @contextmanager
    def reader():
        with Session(engine, autoflush=False) as s:
            yield s
            assert not s.new and not s.dirty and not s.deleted
            s.rollback()

    monkeypatch.setattr(reuse, "read_session", reader)
    monkeypatch.setattr(
        reuse, "get_settings", lambda: SimpleNamespace(arvectum_data_dir=str(root))
    )
    yield SimpleNamespace(
        engine=engine, ids=ids, path=path, page=page, edition=edition, root=root
    )
    engine.dispose()


def lookup(db, **changes):
    args = {
        "source": "eis",
        "law": "44fz",
        "registry_number": NUMBER,
        "document_id": "DOC-1",
        "edition_sha256": db.edition,
    }
    args.update(changes)
    return reuse.lookup_originals(**args)


def test_exact_historical_and_no_live_promotion(db):
    r = lookup(db)
    assert r["status"] == "VERIFIED_HISTORICAL_ORIGINAL", r
    assert (
        r["sha256"] == sha(BODY)
        and r["reuse_for_requested_edition"]
        and r["bytes_verified"]
    )
    assert r["current_edition_confirmed"] is False and r["absence_proven"] is False
    assert str(db.root) not in str(r) and CARD not in str(r)
    assert lookup(db, edition_sha256=None)["reuse_for_requested_edition"] is False
    assert lookup(db, edition_sha256="0" * 64)["status"] == "EDITION_UNCONFIRMED"
    assert lookup(db, document_id="MISSING")["status"] == "MISSING_LOCAL"


@pytest.mark.parametrize(
    "change",
    [
        "file",
        "size",
        "hash",
        "symlink",
        "hardlink",
        "outside",
        "html",
        "missing_page",
        "bad_page",
        "identity",
        "wrong_link",
        "unknown_edition",
    ],
)
def test_invalid_evidence_never_reuses(db, change, tmp_path):
    with Session(db.engine) as s:
        d = s.get(ProcurementTenderDocument, db.ids[1])
        a = s.get(ProcurementRawArtifact, db.ids[2])
        edition = db.edition
        if change == "file":
            db.path.write_bytes(BODY + b"changed")
        elif change == "size":
            d.size_bytes += 1
        elif change == "hash":
            d.sha256 = "0" * 64
        elif change == "symlink":
            db.path.rename(db.root / "target")
            db.path.symlink_to(db.root / "target")
        elif change == "hardlink":
            (db.root / "hard").hardlink_to(db.path)
        elif change == "outside":
            d.local_path = str(tmp_path.parent / "not-in-store.pdf")
        elif change == "html":
            data = b"<html>blocked</html>"
            db.path.write_bytes(data)
            d.sha256 = sha(data)
            d.size_bytes = len(data)
        elif change == "missing_page":
            s.delete(a)
        elif change == "bad_page":
            db.page.write_bytes(PAGE + b"changed")
        elif change == "identity":
            d.document_identity_hash = "0" * 64
        elif change == "wrong_link":
            d.file_url = FILE.replace("DOC-1", "OTHER")
        elif change == "unknown_edition":
            d.raw_meta = {"source": "external_public_44fz_detail"}
            edition = None
        s.commit()
    r = lookup(db, edition_sha256=edition)
    assert r["status"] in ("INTEGRITY_REVIEW", "EDITION_UNCONFIRMED"), r
    assert (
        r["reuse_for_requested_edition"] is False
        and r["current_edition_confirmed"] is False
    )


def test_exact_scope_and_duplicate_identity(db):
    with Session(db.engine) as s:
        s.add(
            ProcurementTender(
                source="other",
                external_id="other",
                law_type="44fz",
                registry_number=NUMBER,
                title="other",
            )
        )
        s.commit()
    assert lookup(db)["status"] == "VERIFIED_HISTORICAL_ORIGINAL"
    with Session(db.engine) as s:
        s.add(
            ProcurementTender(
                source="eis",
                external_id="duplicate",
                law_type="44fz",
                registry_number=NUMBER,
                title="duplicate",
            )
        )
        s.commit()
    assert lookup(db)["status"] == "AMBIGUOUS_IDENTITY"


def test_local_inventory_no_200_cutoff(db):
    with Session(db.engine) as s:
        s.add_all(
            [
                ProcurementTenderDocument(
                    tender_id=db.ids[0],
                    source_document_id=f"NEW-{i}",
                    file_name=f"{i}.pdf",
                )
                for i in range(205)
            ]
        )
        s.commit()
    seen = []
    for offset in range(0, 250, 50):
        result = lookup(
            db, document_id=None, edition_sha256=None, limit=50, offset=offset
        )
        seen.extend(x["row_id"] for x in result["items"])
        assert (
            result["has_more"] == (offset < 200)
            and result["current_edition_confirmed"] is False
        )
    assert len(set(seen)) == len(seen) == 206


def test_unbound_duplicate_document_is_ambiguous(db):
    with Session(db.engine) as s:
        s.add(
            ProcurementTenderDocument(
                tender_id=db.ids[0],
                source_document_id="DOC-1",
                file_name="duplicate.pdf",
            )
        )
        s.commit()
    assert lookup(db)["status"] == "AMBIGUOUS_IDENTITY"


def test_public_223_guid_is_not_confirmed_edition(db):
    with Session(db.engine) as s:
        t = ProcurementTender(
            source="eis",
            external_id="synthetic-223",
            law_type="223fz",
            registry_number="32500001234",
            title="synthetic",
        )
        s.add(t)
        s.flush()
        s.add(
            ProcurementTenderDocument(
                tender_id=t.id,
                source_document_id="D223",
                file_name="original.pdf",
                local_path=str(db.path),
                sha256=sha(BODY),
                size_bytes=len(BODY),
                download_status="downloaded",
                raw_meta={
                    "revision": "public_guid_unverified",
                    "active_revision_verified": False,
                },
            )
        )
        s.commit()
    r = lookup(
        db,
        law="223fz",
        registry_number="32500001234",
        document_id="D223",
        edition_sha256=None,
    )
    assert (
        r["status"] == "EDITION_UNCONFIRMED"
        and r["current_edition_confirmed"] is False
        and r["reuse_for_requested_edition"] is False
    )


@pytest.mark.parametrize(
    "kwargs",
    [
        {"source": "other"},
        {"law": "wrong"},
        {"registry_number": "bad"},
        {"document_id": "https://example.invalid/"},
        {"document_id": None},
        {"edition_sha256": "bad"},
        {"limit": 51},
        {"offset": -1},
    ],
)
def test_invalid_scope_never_opens_db(db, monkeypatch, kwargs):
    def fail():
        pytest.fail("invalid input must not reach DB")

    monkeypatch.setattr(reuse, "read_session", fail)
    with pytest.raises(ValueError):
        lookup(db, **kwargs)


def test_private_route_and_public_child_fail_closed(db, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from src.modules.tender_operator_agent_demo import router as operator_router
    from src.shared.api.middleware import TenderPilotBasicAuthMiddleware
    from src.shared.config.settings import Settings

    path = "/api/demo/tender-agent/workspace/registry/verified-originals"
    protected = ("/pilot/tender-agent", "/api/demo/tender-agent")
    auth = ("fixture-user", "fixture-secret-12345")
    params = {
        "source": "eis",
        "law": "44fz",
        "registry_number": NUMBER,
        "document_id": "DOC-1",
        "edition_sha256": db.edition,
    }
    for public in (("/health",), ("/health", path)):
        monkeypatch.setattr(
            operator_router,
            "get_settings",
            lambda public=public: Settings(
                pilot_auth_enabled=True,
                pilot_auth_username=auth[0],
                pilot_auth_password=auth[1],
                pilot_auth_protected_prefixes=",".join(protected),
                pilot_auth_public_paths=",".join(public),
            ),
        )
        app = FastAPI()
        app.include_router(operator_router.router)
        app.add_middleware(
            TenderPilotBasicAuthMiddleware,
            username=auth[0],
            password=auth[1],
            protected=protected,
            public=public,
        )
        with TestClient(app) as client:
            assert client.get(path, params=params).status_code == (
                503 if path in public else 401
            )
            r = client.get(path, params=params, auth=auth)
            if path in public:
                assert r.status_code == 503
            else:
                assert (
                    r.status_code == 200
                    and r.json()["status"] == "VERIFIED_HISTORICAL_ORIGINAL"
                )
                assert r.headers["cache-control"] == "no-store"
                download_params = {
                    **params,
                    "download": "true",
                    "expected_sha256": sha(BODY),
                }
                assert client.get(path, params=download_params).status_code == 401
                verified = client.get(path, params=download_params, auth=auth)
                assert verified.status_code == 200 and verified.content == BODY
                assert verified.headers["x-original-sha256"] == sha(BODY)
                assert verified.headers["x-original-freshness"] == "historical"
                assert verified.headers["cache-control"] == "no-store"
                assert (
                    client.get(
                        path,
                        params={**download_params, "expected_sha256": "0" * 64},
                        auth=auth,
                    ).status_code
                    == 409
                )
                assert (
                    client.get(
                        path, params={**params, "download": "true"}, auth=auth
                    ).status_code
                    == 400
                )
                assert (
                    client.get(
                        path, params={**params, "registry_number": "bad"}, auth=auth
                    ).status_code
                    == 400
                )


def test_delivery_requires_exact_edition_and_hash(db):
    with pytest.raises(ValueError):
        lookup(db, deliver=True)
    with pytest.raises(ValueError):
        lookup(db, deliver=True, expected_sha256=sha(BODY), edition_sha256=None)
    assert (
        lookup(db, deliver=True, expected_sha256="0" * 64)["status"]
        == "INTEGRITY_REVIEW"
    )
    result = lookup(db, deliver=True, expected_sha256=sha(BODY))
    assert (
        result["_snapshot"] == BODY
        and result["status"] == "VERIFIED_HISTORICAL_ORIGINAL"
    )
    db.path.write_bytes(BODY + b"tampered")
    assert result["_snapshot"] == BODY
    assert "_snapshot" not in lookup(db, deliver=True, expected_sha256=sha(BODY))
