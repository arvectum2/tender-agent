"""Synthetic exact-source intake; no external calls or production database."""

from unittest.mock import patch

import test_eis_pilot_admission as pilot
from catalog_service_fixture import ALPHA_TOKEN, BETA_TOKEN, PUBLIC
from sqlalchemy import delete
from sqlalchemy.orm import Session

from src.tender_research.eis_observation_intake import (
    FIELDS,
    RECEIPT_FILE,
    SCHEMA,
    EisIntakePins,
    observe_archived_eis_singleton,
)
from src.tender_research.models import ProcurementTender
from src.tender_research.repository import TenderRepository


class IntakeTests(pilot.Cases):
    def setUp(self):
        # SQLite must never be mistaken for a timezone-aware PG source.
        # Deliberately unknown source deadline allows this local fixture.
        xml = pilot.xml44().replace(
            b"endDT>2026-12-20T10:30:00+05:00",
            b"endDT>2026-12-20T10:30:00",
        )
        with patch.object(pilot, "xml44", return_value=xml):
            super().setUp()
        self.sql.clear()

    def intake(self, create=False, *, token=ALPHA_TOKEN, overrides=None):
        receipt = {k: v for k, v in self.receipt.items() if k in FIELDS}
        receipt.update(schema=SCHEMA, operation="CREATE_ONCE" if create else "LOOKUP")
        receipt.update(overrides or {})
        sha = pilot.write_json(self.grant / RECEIPT_FILE, receipt)
        with Session(self.fixture.engine) as session:
            return observe_archived_eis_singleton(
                session,
                token,
                EisIntakePins(self.grant, sha, self.held),
                create_once=create,
            )

    def delete_fixture(self):
        with Session(self.fixture.engine) as session:
            session.execute(
                delete(ProcurementTender).where(ProcurementTender.id == PUBLIC)
            )
            session.commit()
        self.sql.clear()

    def test_missing_create_exact_replay(self):
        self.delete_fixture()
        self.assertEqual(self.intake().state, "MISSING")
        first = self.intake(True)
        self.assertEqual(first.state, "CREATED")
        self.assertIsNotNone(first.canonical_uuid)
        self.assertEqual(self.intake().canonical_uuid, first.canonical_uuid)
        self.assertEqual(self.intake(True).state, "EXACT_EXISTING")
        writes = [
            s
            for s in self.sql
            if s.upper().lstrip().startswith(("INSERT", "UPDATE", "DELETE"))
        ]
        self.assertEqual(len(writes), 1)
        self.assertTrue(writes[0].startswith("INSERT INTO procurement_tenders"))
        with Session(self.fixture.engine) as session:
            row = session.get(ProcurementTender, first.canonical_uuid)
            self.assertIsNone(row.purchase_number)
            self.assertIsNone(row.application_deadline)
            self.assertFalse(row.raw_payload["current_live_status_verified"])

    def test_existing_unverified_no_overwrite(self):
        self.assertEqual(self.intake().state, "EXISTING_UNVERIFIED")
        self.assertEqual(self.intake(True).state, "EXISTING_UNVERIFIED")
        self.assertTrue(all(s.startswith("SELECT") for s in self.sql))

    def test_conflict_no_overwrite(self):
        with Session(self.fixture.engine) as session:
            session.get(ProcurementTender, PUBLIC).nmck_amount = 999
            session.commit()
        self.sql.clear()
        self.assertEqual(self.intake(True).state, "CONFLICT")
        self.assertTrue(all(s.startswith("SELECT") for s in self.sql))

    def test_no_permission_or_expired(self):
        self.delete_fixture()
        self.fails(403, lambda: self.intake(True, token=BETA_TOKEN))
        self.fails(503, lambda: self.intake(True, overrides={"operation": "LOOKUP"}))
        self.fails(
            503,
            lambda: self.intake(True, overrides={"expires_at": "2020-01-01T00:00:00Z"}),
        )
        self.assertTrue(all(s.startswith("SELECT") for s in self.sql))

    def test_after_insert_revocation_rolls_back(self):
        self.delete_fixture()
        original = TenderRepository.create_eis_observation_once

        def revoke(repo, fields):
            original(repo, fields)
            (self.grant / RECEIPT_FILE).unlink()

        with patch.object(TenderRepository, "create_eis_observation_once", revoke):
            self.fails(503, lambda: self.intake(True))
        self.assertEqual(self.intake().state, "MISSING")

    def test_known_deadline_not_invented_by_sqlite(self):
        self.delete_fixture()
        # A known timezone-aware value must not silently become unknown.
        from dataclasses import replace
        from datetime import UTC, datetime

        from src.tender_research import eis_observation_intake as module

        verify = module.verify_held_notice

        def known(*a):
            return replace(verify(*a), deadline_utc=datetime(2027, 1, 1, tzinfo=UTC))

        with patch.object(module, "verify_held_notice", known):
            self.fails(503, lambda: self.intake(True))
        self.assertEqual(self.intake().state, "MISSING")

    def test_cross_source_collision_is_hold(self):
        with Session(self.fixture.engine) as session:
            session.add(
                ProcurementTender(
                    source="other",
                    external_id="foreign",
                    registry_number=pilot.NUMBER,
                    title="unrelated",
                )
            )
            session.commit()
        self.sql.clear()
        self.assertEqual(self.intake(True).state, "CONFLICT")
        self.assertTrue(all(s.startswith("SELECT") for s in self.sql))

    def test_unique_collision_has_no_retry_and_rolls_back(self):
        from sqlalchemy.exc import IntegrityError

        self.delete_fixture()
        original = TenderRepository.create_eis_observation_once
        calls = []

        def collision(repo, fields):
            calls.append(1)
            original(repo, fields)
            raise IntegrityError("synthetic", {}, RuntimeError("unique"))

        with patch.object(TenderRepository, "create_eis_observation_once", collision):
            self.fails(409, lambda: self.intake(True))
        self.assertEqual(calls, [1])
        self.assertEqual(self.intake().state, "MISSING")
