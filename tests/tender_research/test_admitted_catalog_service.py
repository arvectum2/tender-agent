"""Actual auth + SQL composition on the isolated synthetic fixture only."""

from __future__ import annotations

import unittest
from dataclasses import replace

from catalog_service_fixture import (
    ALPHA,
    ALPHA_ONLY,
    ALPHA_TOKEN,
    BETA_ONLY,
    BETA_TOKEN,
    PUBLIC,
    UNADMITTED,
    CatalogServiceFixture,
)
from fastapi import HTTPException
from sqlalchemy import event, select
from sqlalchemy.orm import Session

from src.modules.saas_foundation.models import SaasAccessToken, SaasLegalAcceptance
from src.modules.saas_foundation.service import digest, now_utc
from src.tender_research.admitted_catalog_service import query_admitted_catalog
from src.tender_research.catalog_query import CatalogQuery
from src.tender_research.models import ProcurementTender


class Resolver:
    def __init__(self, parent, mutate):
        self.parent = parent
        self.mutate = mutate
        self.calls = 0

    def resolve(self, session, principal):
        self.calls += 1
        real = self.parent.resolve(session, principal)
        return self.mutate(self.calls, real, session)


class Cases(unittest.TestCase):
    def setUp(self):
        self.f = CatalogServiceFixture()
        self.addCleanup(self.f.close)
        self.sql = []
        event.listen(self.f.engine, "before_cursor_execute", self.capture)

    def capture(self, conn, cursor, statement, params, context, executemany):
        self.sql.append(statement)

    def error(self, status, callback):
        with self.assertRaises(HTTPException) as err:
            callback()
        self.assertEqual(err.exception.status_code, status)

    def query(self, resolver, token=ALPHA_TOKEN, query=None):
        with Session(self.f.engine) as session:
            return query_admitted_catalog(
                session, token, query or CatalogQuery(), resolver
            )

    def test_real_authenticated_disjoint_scope_and_wire(self):
        first = self.f.wire(ALPHA_TOKEN, {})
        second = self.f.wire(BETA_TOKEN, {})
        self.assertEqual({r["id"] for r in first["rows"]}, {PUBLIC, ALPHA_ONLY})
        self.assertEqual({r["id"] for r in second["rows"]}, {PUBLIC, BETA_ONLY})
        self.assertEqual(
            (first["scope_count"], first["read_count"], first["missing_count"]),
            (3, 2, 1),
        )
        self.assertEqual(
            (second["scope_count"], second["read_count"], second["missing_count"]),
            (2, 2, 0),
        )
        self.assertEqual(first["market_coverage"], "UNKNOWN")
        self.assertEqual(second["market_coverage"], "UNKNOWN")
        self.assertNotIn(UNADMITTED, repr(first) + repr(second))
        self.assertNotIn(BETA_ONLY, repr(first))
        self.assertNotIn(ALPHA_ONLY, repr(second))
        self.assertNotIn("not_returned", repr(first) + repr(second))
        self.assertNotIn(ALPHA_TOKEN, repr(first))
        self.assertNotIn(BETA_TOKEN, repr(second))
        self.assertEqual(self.f.resolver.calls, 4)
        self.assertTrue(all(stmt.lstrip().startswith("SELECT") for stmt in self.sql))
        self.assertEqual(sum("FROM procurement_tenders" in s for s in self.sql), 2)

    def test_same_public_identity_and_different_filter(self):
        first = self.f.wire(ALPHA_TOKEN, {"laws": ["44fz"], "regions": ["Регион А"]})
        second = self.f.wire(BETA_TOKEN, {"price_from": "36000", "currency": "RUB"})
        self.assertEqual([r["id"] for r in first["rows"]], [PUBLIC])
        self.assertEqual([r["id"] for r in second["rows"]], [PUBLIC])
        self.assertEqual(first["matched_count"], 1)
        self.assertEqual(first["facets"]["law"], {"44fz": 1})

    def test_denied_missing_or_invalid_resolver_no_catalog_sql(self):
        self.error(
            401, lambda: self.query(self.f.resolver, token="saas_INVALID_SYNTHETIC")
        )
        self.assertEqual(self.f.resolver.calls, 0)
        self.error(503, lambda: self.query(None))
        for mutation in (
            lambda i, s, session: None,
            lambda i, s, session: replace(
                s, principal=replace(s.principal, tenant_id="foreign")
            ),
            lambda i, s, session: replace(s, source_grant_envelope_sha256="bad"),
            lambda i, s, session: replace(s, admitted_tender_ids=("invalid",)),
            lambda i, s, session: replace(s, admitted_tender_ids=(PUBLIC, PUBLIC)),
        ):
            self.error(403, lambda mutation=mutation: self.query(Resolver(self.f.resolver, mutation)))
        self.assertFalse(any("FROM procurement_tenders" in s for s in self.sql))

    def test_scope_revocation_or_drift_disallows_return(self):
        for mutation, status in [
            (lambda i, s, session: None if i == 2 else s, 403),
            (
                lambda i, s, session: (
                    replace(s, source_grant_envelope_sha256="b" * 64) if i == 2 else s
                ),
                409,
            ),
            (
                lambda i, s, session: (
                    replace(s, admitted_tender_ids=(PUBLIC,)) if i == 2 else s
                ),
                409,
            ),
            (
                lambda i, s, session: (
                    replace(s, principal=replace(s.principal, member_id="foreign"))
                    if i == 2
                    else s
                ),
                403,
            ),
        ]:
            r = Resolver(self.f.resolver, mutation)
            self.error(status, lambda r=r: self.query(r))
            self.assertEqual(r.calls, 2)

    def test_existing_real_token_revocation_and_legal_gate(self):
        with Session(self.f.engine) as session:
            stored = session.scalar(
                select(SaasAccessToken).where(
                    SaasAccessToken.token_sha256 == digest(ALPHA_TOKEN)
                )
            )
            stored.revoked_at = now_utc()
            session.commit()
        self.sql.clear()
        self.error(401, lambda: self.query(self.f.resolver))
        self.assertEqual(self.f.resolver.calls, 0)
        with Session(self.f.engine) as session:
            legal = session.scalar(
                select(SaasLegalAcceptance).where(
                    SaasLegalAcceptance.tenant_id != ALPHA
                )
            )
            session.delete(legal)
            session.commit()
        self.sql.clear()
        self.error(428, lambda: self.query(self.f.resolver, token=BETA_TOKEN))
        self.assertEqual(self.f.resolver.calls, 0)
        self.assertFalse(any("FROM procurement_tenders" in s for s in self.sql))

    def test_empty_explicit_not_denied_and_no_catalog_read(self):
        self.f.resolver.rosters[ALPHA] = ()
        page = self.query(self.f.resolver)
        self.assertEqual(page.scope_count, 0)
        self.assertEqual(page.matched_count, 0)
        self.assertEqual(page.market_coverage, "UNKNOWN")
        self.assertFalse(any("FROM procurement_tenders" in s for s in self.sql))

    def test_dirty_session_rejected_before_any_sql(self):
        with Session(self.f.engine) as session:
            session.add(
                ProcurementTender(
                    source="fixture", external_id="pending", title="pending"
                )
            )
            self.error(
                409,
                lambda: query_admitted_catalog(
                    session, ALPHA_TOKEN, CatalogQuery(), self.f.resolver
                ),
            )
            self.assertEqual(len(session.new), 1)
        self.assertEqual(self.sql, [])

    def test_unavailable_resolver_error_is_sanitized(self):
        def fail(*args):
            raise RuntimeError("synthetic private details")
        with self.assertRaises(HTTPException) as err:
            self.query(Resolver(self.f.resolver, fail))
        self.assertEqual(err.exception.status_code, 503)
        self.assertNotIn("private details", str(err.exception))
        self.assertFalse(any("FROM procurement_tenders" in s for s in self.sql))

    def test_client_cannot_choose_scope(self):
        from pydantic import ValidationError

        for key, value in (
            ("tenant_id", "fixture-beta"),
            ("admitted_tender_ids", [BETA_ONLY]),
            ("resolver", "foreign"),
        ):
            with self.assertRaises(ValidationError):
                self.f.wire(ALPHA_TOKEN, {key: value})
        self.assertEqual(self.sql, [])


if __name__ == "__main__":
    unittest.main()
