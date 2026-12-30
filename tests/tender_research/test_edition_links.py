"""Synthetic retained evidence; no network or real database."""
import json
from dataclasses import replace

import pytest
from sqlalchemy import select

from src.tender_research.edition_links import (
    HeldEditionReceipt,
    edition_inventory,
    qualify_reuse,
    record_reuse,
    sha,
)
from src.tender_research.models import ProcurementDocumentEditionLink
from src.tender_research.repository import TenderRepository
from src.tender_research.retained_public_page import PUBLIC_44_SOURCE, store_public_page

REG = "0123456789012345678"
CARD = f"https://zakupki.gov.ru/epz/order/notice/ea20/view/common-info.html?regNumber={REG}"
PAGE = CARD.replace("common-info", "documents")
BYTES = b"%PDF-1.7\nsynthetic original"


def evidence(version, content=BYTES, **changes):
    from tests.tender_research.test_public_detail_documents import _revision_block

    page = _revision_block(version=version, state="Действующая", published=f"0{version}.11.2026 11:00",
                           attachments=[("same.pdf", "UID-FIXTURE")]).encode()
    pin = sha(page)
    _, items, key, manifest = edition_inventory(registry=REG, page_url=PAGE, page_bytes=page, page_sha256=pin)
    receipt = {
        "schema": "ta.eis-attachment-observation/1", "registry": REG, "source_page_sha256": pin,
        "edition_key": key, "manifest_sha256": manifest, "uid":"UID-FIXTURE",
        "final_url":items["uid-fixture"]["url"], "status":200, "sha256":sha(content),
        "size":len(content), "observed_at":f"2026-11-0{version}T11:10:00+03:00", "direct_no_redirect":True,
    }
    raw = json.dumps(receipt | changes).encode()
    return HeldEditionReceipt(REG, PAGE, page, pin, raw, sha(raw), content)


def setup(session, tmp_path):
    repo = TenderRepository(session)
    tender = repo.upsert_tender({"source":"eis", "external_id": REG, "registry_number":REG,
                                 "title":"Fixture", "law_type":"44fz"})
    earlier = tmp_path / "tenders/eis" / REG / "documents/original" / "original.pdf"
    earlier.parent.mkdir(parents=True)
    earlier.write_bytes(BYTES)
    doc = repo.upsert_document({"tender_id":tender.id,"source_document_id":"UID-FIXTURE","file_name":"same.pdf",
                                "local_path":str(earlier),"size_bytes":len(BYTES),"sha256":sha(BYTES),
                                "download_status":"downloaded","raw_meta":{"untouched":"historical"}})
    return repo, tender, doc


def store_page(repo, tender, tmp_path, e):
    return store_public_page(repo, tmp_path, tmp_path/"tenders/eis"/REG/"raw", tender_id=tender.id,
                             artifact_type="public_detail_documents", data=e.page_bytes,
                             source=PUBLIC_44_SOURCE,
                             raw_meta={"registry_number":REG, "card_url":CARD, "source_url":PAGE})


def test_two_editions_share_one_original_and_preserve_first_receipt(session, tmp_path):
    repo,tender,doc = setup(session,tmp_path)
    observations = [evidence(1), evidence(2)]
    for e in observations:
        store_page(repo,tender,tmp_path,e)
        record_reuse(session,tender,e,source_root=tmp_path,maximum_original_bytes=10000)
    replay = record_reuse(session,tender,evidence(1, observed_at="2026-11-06T10:00:00+03:00"),
                          source_root=tmp_path,maximum_original_bytes=10000)
    rows = session.scalars(select(ProcurementDocumentEditionLink)).all()
    assert len(rows)==2 and repo.count_documents()==1
    assert len({row.edition_key for row in rows})==2
    assert all(row.original_sha256==doc.sha256 for row in rows)
    assert replay.receipt_sha256==observations[0].held_receipt_sha256
    assert sha(replay.observation["receipt_utf8"].encode())==replay.receipt_sha256
    assert doc.raw_meta=={"untouched":"historical"}


@pytest.mark.parametrize("changes",[
    {"status":403},{"uid":"different"},{"direct_no_redirect":False},
    {"sha256":"a"*64},{"size":0},{"observed_at":"2026-11-01T10:00:00"},{"observed_at":"2020-01-01T00:00:00+00:00"},
    {"edition_key":"b"*64},{"manifest_sha256":"c"*64},{"source_page_sha256":"d"*64},
])
def test_invalid_or_crossed_receipt_holds(changes):
    with pytest.raises(ValueError):
        qualify_reuse(evidence=evidence(1, **changes), tender_id="t", maximum_original_bytes=10000)


def test_reject_tampered_original_or_missing_page(session,tmp_path):
    repo,tender,_doc = setup(session,tmp_path)
    e = evidence(1)
    with pytest.raises(ValueError,match="page not admitted"):
        record_reuse(session,tender,e,source_root=tmp_path,maximum_original_bytes=10000)
    store_page(repo,tender,tmp_path,e)
    (tmp_path/"tenders/eis"/REG/"documents/original/original.pdf").write_bytes(b"changed")
    with pytest.raises(ValueError,match="original unavailable"):
        record_reuse(session,tender,e,source_root=tmp_path,maximum_original_bytes=10000)
    with pytest.raises(ValueError):
        qualify_reuse(evidence=replace(e,attachment_bytes=b"tampered"),tender_id="t",maximum_original_bytes=10000)
    assert session.scalars(select(ProcurementDocumentEditionLink)).all()==[]


def test_upgrade_preserves_existing_composite_unique_and_restricts_cross_tender():
    import importlib
    import io

    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from sqlalchemy import (
        Column,
        Integer,
        MetaData,
        String,
        Table,
        UniqueConstraint,
        create_engine,
        inspect,
        text,
    )
    from sqlalchemy.exc import IntegrityError

    migration = importlib.import_module("migrations.versions.134_document_edition_links")
    output = io.StringIO()
    settings = MigrationContext.configure(dialect_name="postgresql",opts={"as_sql":True,"output_buffer":output})
    with Operations.context(settings):
        migration.upgrade()
    sql = output.getvalue()
    assert "FOREIGN KEY(tender_id, original_sha256) REFERENCES procurement_tender_documents (tender_id, sha256) ON DELETE RESTRICT ON UPDATE RESTRICT" in sql
    assert "DROP" not in sql and "ALTER TABLE" not in sql
    engine = create_engine("sqlite+pysqlite:///:memory:")
    with engine.connect() as conn:
        conn.execute(text("PRAGMA foreign_keys=ON"))
        metadata = MetaData()
        Table("procurement_tender_documents",metadata,Column("id",String(36),primary_key=True),
              Column("tender_id",String(36)),Column("sha256",String(64)),UniqueConstraint("tender_id","sha256"))
        Table("procurement_raw_artifacts",metadata,Column("sha256",String(64),primary_key=True),
              Column("size_bytes",Integer))
        metadata.create_all(conn)
        conn.execute(text("INSERT INTO procurement_tender_documents VALUES ('id-1','t1','digest')"))
        conn.execute(text("INSERT INTO procurement_raw_artifacts VALUES ('page',10)"))
        with Operations.context(MigrationContext.configure(conn)):
            migration.upgrade()
            with pytest.raises(RuntimeError, match="online PostgreSQL"):
                migration.downgrade()
        assert "procurement_document_edition_links" in inspect(conn).get_table_names()
        params = {"id": "link-1","tender": "different-tender","edition": "edition","attachment": "uid","sha": "digest",
                      "page": "page","receipt": "receipt","manifest": "manifest","obs": "{}","at": "2026-11-01T00:00:00"}
        statement = text("INSERT INTO procurement_document_edition_links VALUES (:id,:tender,:edition,:attachment,"
                         ":sha,10,:page,:receipt,:manifest,:obs,:at)")
        with pytest.raises(IntegrityError):
            conn.execute(statement,params)
        conn.execute(statement,params|{"tender":"t1"})
        with pytest.raises(IntegrityError):
            conn.execute(text("DELETE FROM procurement_tender_documents WHERE id='id-1'"))
        assert conn.execute(text("SELECT COUNT(*) FROM procurement_tender_documents")).scalar_one()==1
        assert conn.execute(text("SELECT COUNT(*) FROM procurement_document_edition_links")).scalar_one()==1
