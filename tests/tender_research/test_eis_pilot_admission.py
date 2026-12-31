"""One synthetic authorized EIS archived case, actual auth/repository/source reader."""

import hashlib
import json
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from catalog_service_fixture import (
    ALPHA_TOKEN,
    BETA_TOKEN,
    PUBLIC,
    CatalogServiceFixture,
)
from fastapi import HTTPException
from sqlalchemy import event
from sqlalchemy.orm import Session
from test_owner_chat_source import make_doc

from src.modules.owner_manual_register.chat_source import HeldCasePins
from src.modules.saas_foundation.service import now_utc, require_tenant
from src.tender_research.admitted_catalog_service import query_admitted_catalog
from src.tender_research.catalog_query import CatalogQuery, build_catalog_page
from src.tender_research.eis_pilot_admission import (
    RECEIPT_FILE,
    SCHEMA,
    EisPilotPins,
    EisPublicSingletonResolver,
    projection_sha256,
)
from src.tender_research.models import ProcurementTender
from src.tender_research.repository import TenderRepository
from tests.soap_discovery.test_soap_projection import xml44

NUMBER = "0123456789012345678"


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def write(path, raw):
    path.write_bytes(raw)
    path.chmod(0o600)
    return sha(raw)


def write_json(path, obj):
    return write(path, json.dumps(obj, ensure_ascii=False).encode())


def read(path):
    return json.loads(path.read_bytes())


class Cases(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name).resolve()
        self.source = root / "source"
        self.source.mkdir(mode=0o700)
        self.grant = root / "grant"
        self.grant.mkdir(mode=0o700)
        make_doc(self.source)
        sourcehash = write(self.source / "official-notice.xml", xml44())
        i = self.source / "SOURCE-INVENTORY.private.json"
        inv = read(i)
        inv.update(number=NUMBER, notice_sha256=sourcehash)
        for a in inv["advertised_attachments"]:
            a["source_notice_sha256"] = sourcehash
        invhash = write_json(i, inv)
        b = self.source / "BINARY-RESULT.private.json"
        binary = read(b)
        binary.update(number=NUMBER, notice_sha256=sourcehash, inventory_sha256=invhash)
        for a in binary["documents"]:
            a["source_notice_sha256"] = sourcehash
        binhash = write_json(b, binary)
        e = self.source / "LOCAL-EXTRACTED.private.json"
        ext = read(e)
        ext.update(number=NUMBER, source_manifest_sha256=binhash)
        exthash = write_json(e, ext)
        self.held = HeldCasePins(self.source, invhash, binhash, exthash)
        self.fixture = CatalogServiceFixture()
        self.addCleanup(self.fixture.close)
        with Session(self.fixture.engine) as session:
            row = session.get(ProcurementTender, PUBLIC)
            row.external_id = row.registry_number = NUMBER
            row.title = "Разработка сайта"
            row.customer_name = None
            row.nmck_amount = 125.50
            row.application_deadline = None
            row.content_hash = "c" * 64
            session.commit()
            principal = require_tenant(session, ALPHA_TOKEN)
            p = TenderRepository(session).search_admitted_tenders(
                (PUBLIC,), CatalogQuery()
            )
            self.witness = p.rows[0]
        now = now_utc()
        self.receipt = {
            "schema": SCHEMA,
            "state": "ADMITTED",
            "purpose": "PUBLIC_EIS_ARCHIVED_METADATA_ONLY",
            "tenant_id": principal.tenant_id,
            "customer_id": principal.customer_id,
            "member_id": principal.member_id,
            "approved_at": (now - timedelta(minutes=1)).isoformat(),
            "expires_at": (now + timedelta(minutes=10)).isoformat(),
            "owner_decision_sha256": "1" * 64,
            "independent_review_sha256": "2" * 64,
            "source_admission_sha256": "3" * 64,
            "procedure_id": NUMBER,
            "notice_version": 1,
            "notice_sha256": sourcehash,
            "inventory_sha256": invhash,
            "binary_sha256": binhash,
            "extract_sha256": exthash,
            "canonical_uuid": PUBLIC,
            "canonical_content_sha256": "c" * 64,
            "canonical_projection_sha256": projection_sha256(self.witness),
        }
        self.resolver = self.new_resolver()
        self.sql = []
        event.listen(
            self.fixture.engine,
            "before_cursor_execute",
            lambda conn, cursor, statement, *a: self.sql.append(statement),
        )

    def new_resolver(self, **changes):
        exact = write_json(self.grant / RECEIPT_FILE, dict(self.receipt, **changes))
        return EisPublicSingletonResolver(EisPilotPins(self.grant, exact, self.held))

    def query(self, resolver=None, token=ALPHA_TOKEN, q=None):
        with Session(self.fixture.engine) as session:
            return query_admitted_catalog(
                session, token, q or CatalogQuery(), resolver or self.resolver
            )

    def fails(self, status, fn):
        with self.assertRaises(HTTPException) as e:
            fn()
        self.assertEqual(e.exception.status_code, status)

    def test_exact_source_and_canonical_id(self):
        page = self.query()
        self.assertEqual(page.rows, (self.witness,))
        self.assertEqual(
            (
                page.scope_count,
                page.read_count,
                page.matched_count,
                page.market_coverage,
            ),
            (1, 1, 1, "UNKNOWN"),
        )
        self.assertEqual(self.query(q=CatalogQuery(laws=["223fz"])).matched_count, 0)
        self.assertTrue(all(s.lstrip().startswith("SELECT") for s in self.sql))
        self.assertTrue(
            all(
                "WHERE procurement_tenders.id" in s
                for s in self.sql
                if "FROM procurement_tenders" in s
            )
        )

    def test_foreign_tenant_denied_before_source_or_row(self):
        self.fails(403, lambda: self.query(token=BETA_TOKEN))
        self.assertFalse(any("FROM procurement_tenders" in s for s in self.sql))

    def test_grant_requires_exact_bytes_expiry_and_source_pins(self):
        for changes in (
            {"state": "REVOKED"},
            {"expires_at": datetime(2020, 1, 1, tzinfo=UTC).isoformat()},
            {"source_admission_sha256": "wrong"},
            {"notice_version": 2},
            {"notice_sha256": "f" * 64},
            {"inventory_sha256": "f" * 64},
            {"canonical_content_sha256": "e" * 64},
            {"canonical_projection_sha256": "e" * 64},
            {"canonical_uuid": "00000000-0000-0000-0000-000000000999"},
        ):
            with self.subTest(changes=changes):
                resolver = self.new_resolver(**changes)
                self.fails(503, lambda resolver=resolver: self.query(resolver))
        resolver = self.new_resolver()
        write(self.grant / RECEIPT_FILE, b"{}")
        self.fails(503, lambda resolver=resolver: self.query(resolver))

    def test_original_absent_changed_or_wrong_scope(self):
        (self.source / "official-notice.xml").unlink()
        self.fails(503, lambda: self.query())

    def test_canonical_metadata_drift_even_same_content_hash(self):
        with Session(self.fixture.engine) as session:
            session.get(ProcurementTender, PUBLIC).title = "changed"
            session.commit()
        self.fails(503, lambda: self.query())

    def test_mid_read_inconsistent_page_denied(self):
        original = TenderRepository.search_admitted_tenders
        calls = 0

        def changed(repo, ids, q):
            nonlocal calls
            calls += 1
            p = original(repo, ids, q)
            if calls == 2:
                row = p.rows[0].model_copy(update={"title": "unreviewed"})
                return build_catalog_page([row], ids, q)
            return p

        with patch.object(TenderRepository, "search_admitted_tenders", changed):
            self.fails(409, lambda: self.query())

    def test_grant_revoked_while_resolving(self):
        original = TenderRepository.search_admitted_tenders

        def changed(repo, ids, q):
            p = original(repo, ids, q)
            (self.grant / RECEIPT_FILE).unlink()
            return p

        with patch.object(TenderRepository, "search_admitted_tenders", changed):
            self.fails(503, lambda: self.query())
