"""Synthetic test-only server boundary; never a production authority."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from src.modules.customer_registry.models import CustomerProfile
from src.modules.saas_foundation.models import (
    SaasAccessToken,
    SaasLegalAcceptance,
    SaasMember,
    SaasTenant,
)
from src.modules.saas_foundation.service import (
    PRIVACY_VERSION,
    TERMS_VERSION,
    digest,
    now_utc,
)
from src.shared.db.base import Base
from src.tender_research.admitted_catalog_service import (
    AdmittedCatalogScope,
    query_admitted_catalog,
)
from src.tender_research.catalog_query import CatalogQuery
from src.tender_research.models import ProcurementTender

PUBLIC, ALPHA_ONLY, BETA_ONLY, UNADMITTED, MISSING = (
    str(UUID(int=n)) for n in range(101, 106)
)
# These strings are exclusively synthetic test credentials.
ALPHA_TOKEN = "saas_SYNTHETIC_CATALOG_ALPHA_NOT_SECRET"
BETA_TOKEN = "saas_SYNTHETIC_CATALOG_BETA_NOT_SECRET"
ALPHA = "fixture-alpha"
BETA = "fixture-beta"


class SyntheticScopeResolver:
    """Fixed in-memory synthetic source grant, not a real resolver."""

    def __init__(self):
        self.rosters = {ALPHA: (PUBLIC, ALPHA_ONLY, MISSING), BETA: (PUBLIC, BETA_ONLY)}
        self.calls = 0

    def resolve(self, session, principal):
        self.calls += 1
        roster = self.rosters.get(principal.tenant_id)
        if roster is None:
            return None
        witness = json.dumps(
            {
                "synthetic_only": True,
                "tenant": principal.tenant_id,
                "customer": principal.customer_id,
                "member": principal.member_id,
                "ids": roster,
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
        return AdmittedCatalogScope(
            principal, roster, hashlib.sha256(witness).hexdigest()
        )


class CatalogServiceFixture:
    """Actual SQLAlchemy repository and existing SaaS bearer auth, synthetic data."""

    def __init__(self):
        self.engine = create_engine("sqlite+pysqlite:///:memory:")
        event.listen(self.engine, "connect", self._foreign_keys)
        Base.metadata.create_all(
            self.engine,
            tables=[
                m.__table__
                for m in (
                    CustomerProfile,
                    SaasTenant,
                    SaasMember,
                    SaasAccessToken,
                    SaasLegalAcceptance,
                    ProcurementTender,
                )
            ],
        )
        self.resolver = SyntheticScopeResolver()
        with Session(self.engine) as session:
            for tenant, token, role in (
                (ALPHA, ALPHA_TOKEN, "owner"),
                (BETA, BETA_TOKEN, "viewer"),
            ):
                customer = CustomerProfile(
                    customer_id=tenant + "-customer",
                    legal_name=tenant,
                    customer_status="active",
                )
                session.add(customer)
                session.flush()
                session.add(
                    SaasTenant(
                        tenant_id=tenant,
                        customer_id=customer.customer_id,
                        trial_ends_at=now_utc() + timedelta(days=1),
                    )
                )
                session.flush()
                member = SaasMember(tenant_id=tenant, display_name=tenant, role=role)
                session.add(member)
                session.flush()
                session.add_all(
                    [
                        SaasAccessToken(
                            tenant_id=tenant,
                            member_id=member.id,
                            token_sha256=digest(token),
                            expires_at=now_utc() + timedelta(days=1),
                        ),
                        SaasLegalAcceptance(
                            tenant_id=tenant,
                            member_id=member.id,
                            terms_version=TERMS_VERSION,
                            privacy_version=PRIVACY_VERSION,
                        ),
                    ]
                )
                session.flush()
            for ident, label, source, law, region, price in [
                (PUBLIC, "Общая закупка", "eis", "44fz", "Регион А", 36000.25),
                (
                    ALPHA_ONLY,
                    "Закупка Alpha",
                    "commercial",
                    "commercial",
                    "Регион Б",
                    72000,
                ),
                (BETA_ONLY, "Закупка Beta", "restricted", "223fz", "Регион В", 15000),
                (UNADMITTED, "Не допущено", "eis", "44fz", "Регион Г", 80000),
            ]:
                session.add(
                    ProcurementTender(
                        id=ident,
                        source=source,
                        external_id="fixture-" + ident,
                        title=label,
                        law_type=law,
                        region=region,
                        customer_name=label,
                        nmck_amount=price,
                        currency="RUB",
                        application_deadline=datetime(2027, 1, 15, tzinfo=UTC),
                        raw_payload={"fixture_only": True, "not_returned": "internal"},
                    )
                )
            session.commit()

    @staticmethod
    def _foreign_keys(connection, _):
        connection.execute("PRAGMA foreign_keys = ON")

    def wire(self, token: str | None, payload: dict) -> dict:
        with Session(self.engine) as session:
            page = query_admitted_catalog(
                session, token, CatalogQuery.model_validate(payload), self.resolver
            )
            return page.model_dump(mode="json")

    def close(self):
        self.engine.dispose()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()
