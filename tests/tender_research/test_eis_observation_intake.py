"""Synthetic exact-source intake; no external calls or production database."""

from unittest.mock import patch

import test_eis_pilot_admission as pilot
from catalog_service_fixture import ALPHA_TOKEN, BETA_TOKEN, PUBLIC
from sqlalchemy import delete
from sqlalchemy.orm import Session

from src.tender_research.eis_observation_intake import (
    FIELDS,
    PRIOR_CREATE_FILE,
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
        xml = (
            pilot.xml44()
            .replace(
                b"endDT>2026-12-20T10:30:00+05:00",
                b"endDT>2026-12-20T10:30:00",
            )
            .replace(
                b"publishDTInEIS>2026-12-06T10:00:00+03:00",
                b"publishDTInEIS>2026-12-06T10:00:00",
            )
        )
        with patch.object(pilot, "xml44", return_value=xml):
            super().setUp()
        self.sql.clear()
        self.prior_create_sha = None

    def intake(self, create=False, *, token=ALPHA_TOKEN, overrides=None):
        receipt = {k: v for k, v in self.receipt.items() if k in FIELDS}
        receipt.update(schema=SCHEMA, operation="CREATE_ONCE" if create else "LOOKUP")
        receipt["prior_create_grant_sha256"] = None if create else self.prior_create_sha
        receipt.update(overrides or {})
        sha = pilot.write_json(self.grant / RECEIPT_FILE, receipt)
        with Session(self.fixture.engine) as session:
            result = observe_archived_eis_singleton(
                session,
                token,
                EisIntakePins(self.grant, sha, self.held),
                create_once=create,
            )
        if result.state == "CREATED":
            self.prior_create_sha = pilot.write(
                self.grant / PRIOR_CREATE_FILE, (self.grant / RECEIPT_FILE).read_bytes()
            )
        return result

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

    def test_prior_create_pin_exact_and_missing_holds(self):
        self.delete_fixture()
        first = self.intake(True)
        self.assertEqual(self.intake().state, "EXACT_EXISTING")
        self.assertEqual(
            self.intake(overrides={"prior_create_grant_sha256": None}).state,
            "EXISTING_UNVERIFIED",
        )
        self.assertEqual(
            self.intake(overrides={"owner_decision_sha256": "a" * 64}).canonical_uuid,
            first.canonical_uuid,
        )
        (self.grant / PRIOR_CREATE_FILE).unlink()
        self.fails(503, lambda: self.intake())

    def test_publication_and_historical_authority_drift(self):
        from datetime import UTC, datetime

        self.delete_fixture()
        first = self.intake(True)
        with Session(self.fixture.engine) as session:
            row = session.get(ProcurementTender, first.canonical_uuid)
            original = dict(row.raw_payload)
        for field, value in (
            ("owner_decision_sha256", "f" * 64),
            ("independent_review_sha256", "e" * 64),
            ("intake_grant_sha256", "d" * 64),
            ("current_live_status_verified", True),
            ("current_live_status_verified", 0),
            ("current_live_status_verified", "false"),
            ("archived_notice_version", True),
        ):
            with self.subTest(field=field, value=value):
                with Session(self.fixture.engine) as session:
                    row = session.get(ProcurementTender, first.canonical_uuid)
                    row.raw_payload = dict(original, **{field: value})
                    session.commit()
                self.assertNotEqual(self.intake().state, "EXACT_EXISTING")
                self.assertNotEqual(self.intake(True).state, "EXACT_EXISTING")
        with Session(self.fixture.engine) as session:
            row = session.get(ProcurementTender, first.canonical_uuid)
            row.raw_payload = original
            row.publication_date = datetime(1999, 1, 1, tzinfo=UTC)
            session.commit()
        self.assertEqual(self.intake().state, "CONFLICT")

    def test_prior_receipt_wrong_scope_even_repinned(self):
        self.delete_fixture()
        self.intake(True)
        old = pilot.read(self.grant / PRIOR_CREATE_FILE)
        old["member_id"] = "unrelated"
        self.prior_create_sha = pilot.write_json(self.grant / PRIOR_CREATE_FILE, old)
        self.fails(503, lambda: self.intake())

    def test_prior_receipt_edition_strict_type_even_repinned(self):
        self.delete_fixture()
        first = self.intake(True)
        exact = pilot.read(self.grant / PRIOR_CREATE_FILE)
        for fabricated in (True, 1.0, "1"):
            with self.subTest(fabricated=fabricated):
                # Re-pin deliberately malformed history and matching stored grant,
                # so only the exact typed receipt contract can reject it.
                self.prior_create_sha = pilot.write_json(
                    self.grant / PRIOR_CREATE_FILE,
                    dict(exact, notice_version=fabricated),
                )
                with Session(self.fixture.engine) as session:
                    row = session.get(ProcurementTender, first.canonical_uuid)
                    row.raw_payload = dict(
                        row.raw_payload, intake_grant_sha256=self.prior_create_sha
                    )
                    session.commit()
                self.fails(503, lambda: self.intake())
