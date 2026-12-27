"""Synthetic isolation of known legacy Deal and event paths after migration129."""

from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from src.modules.deal_registry.models import Deal
from src.modules.deal_registry.schemas import UpdateDealRequest
from src.modules.deal_registry.service import get_deal, list_deals, update_deal
from src.modules.event_log.models import EventRecord
from src.modules.event_log.service import list_events
from src.modules.owner_manual_register.legacy_scope import (
    require_reported_number_reconciliation,
)
from src.modules.owner_manual_register.models import (
    OwnerContractHandoff,
    OwnerManualTender,
    OwnerManualTenderEvent,
)
from src.modules.owner_manual_register.schemas import Command
from src.modules.owner_manual_register.service import (
    OwnerPrincipal,
    apply_owner_command,
    list_owner_tenders,
)
from src.modules.status_engine.models import DealStatusHistory
from src.shared.db.base import Base
from src.shared.errors import NotFoundError, ValidationError


def test_owner_deals_excluded_and_legacy_unchanged():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    tables = (
        Deal,
        DealStatusHistory,
        EventRecord,
        OwnerManualTender,
        OwnerManualTenderEvent,
        OwnerContractHandoff,
    )
    Base.metadata.create_all(engine, tables=[m.__table__ for m in tables])
    with Session(engine) as session:
        owner = OwnerPrincipal("arvectum", "actor", "owner")
        with session.begin():
            session.add(
                Deal(
                    deal_id="DL-2026-000001",
                    title="Legacy",
                    initial_source_type="manual_entry",
                    direction_type="OTHER",
                    domain_type="other",
                    current_status="NEW",
                )
            )
            for org in (owner, OwnerPrincipal("sionika", "actor2", "owner")):
                row = apply_owner_command(
                    session,
                    org,
                    Command.model_validate(
                        {
                            "operation": "CREATE",
                            "expected_revision": 0,
                            "idempotency_key": "x",
                            "create": {
                                "title": "Private",
                                "facts": {
                                    "identity": {"manual_id": "private"},
                                    "law": "UNKNOWN",
                                    "reported_procedure_id": "unverified",
                                },
                            },
                        }
                    ),
                    clock=datetime(2026, 12, 27, tzinfo=UTC),
                )
                if org == owner:
                    private_id = row["deal_id"]
        with session.begin():
            assert [d.deal_id for d in list_deals(session)] == ["DL-2026-000001"]
            assert [r["deal_id"] for r in list_owner_tenders(session, owner)] == [
                private_id
            ]
            assert list_events(session) == []
            with pytest.raises(NotFoundError):
                get_deal(session, private_id)
            with pytest.raises(NotFoundError):
                update_deal(session, private_id, UpdateDealRequest(title="Bad bypass"))
            with pytest.raises(ValidationError, match="reconciliation"):
                require_reported_number_reconciliation(session, "unverified")
            require_reported_number_reconciliation(session, "irrelevant")
    engine.dispose()
