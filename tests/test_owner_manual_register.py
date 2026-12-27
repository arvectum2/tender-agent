from datetime import UTC, datetime
from uuid import UUID, uuid5

import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.orm import Session

from src.modules.deal_registry.models import Deal
from src.modules.event_log.models import EventRecord
from src.modules.owner_manual_register.models import (
    OwnerContractHandoff,
    OwnerManualTender,
    OwnerManualTenderEvent,
)
from src.modules.owner_manual_register.schemas import Command
from src.modules.owner_manual_register.service import (
    OwnerPrincipal,
    RegisterConflict,
    apply_owner_command,
    list_owner_tenders,
)
from src.modules.status_engine.models import DealStatusHistory
from src.shared.db.base import Base

NOW = datetime(2026, 12, 27, 12, tzinfo=UTC)
OWNER = OwnerPrincipal("arvectum", "actor-test", "owner")
OTHER = OwnerPrincipal("sionika", "actor-test", "owner")


@pytest.fixture
def db():
    engine = create_engine("sqlite+pysqlite:///:memory:")

    @event.listens_for(engine, "connect")
    def foreign_keys(connection, _):
        connection.execute("PRAGMA foreign_keys=ON")

    models = (
        Deal,
        DealStatusHistory,
        EventRecord,
        OwnerManualTender,
        OwnerManualTenderEvent,
        OwnerContractHandoff,
    )
    Base.metadata.create_all(engine, tables=[x.__table__ for x in models])
    with Session(engine) as s:
        yield s
    engine.dispose()


def create(key="one", manual="m1", **overrides):
    facts = {
        "identity": {"manual_id": manual},
        "law": "44",
        "service_kind": "WEB_MAINTENANCE",
    }
    facts.update(overrides)
    return Command.model_validate(
        {
            "operation": "CREATE",
            "expected_revision": 0,
            "idempotency_key": key,
            "create": {
                "title": "Fixture tender",
                "customer_name": "Fixture buyer",
                "facts": facts,
            },
        }
    )


def cmd(row, operation, key, **payload):
    return Command.model_validate(
        {
            "operation": operation,
            "deal_id": row["deal_id"],
            "expected_revision": row["revision"],
            "idempotency_key": key,
            **payload,
        }
    )


def apply(db, command, principal=OWNER):
    with db.begin():
        return apply_owner_command(db, principal, command, clock=NOW)


def count(db, model):
    with db.begin():
        return db.scalar(select(func.count()).select_from(model))


def won(db):
    first = apply(db, create())
    sub = apply(
        db, cmd(first, "RECORD_SUBMITTED", "s", submit={"offer_kopecks": 123456})
    )
    return apply(
        db,
        cmd(
            sub,
            "RECORD_OUTCOME",
            "w",
            outcome={"owner_outcome": "WON", "award_kopecks": 123000},
        ),
    )


def test_end_to_end_and_exact_idempotency(db):
    first = apply(db, create())
    assert first == apply(db, create())
    assert first["revision"] == 1 and first["native_workflow_status"] == "NEW"
    changed = apply(
        db,
        cmd(
            first,
            "EDIT",
            "e",
            edit={
                "title": "Revised",
                "customer_name": None,
                "complaint_status": "OWNER_REPORTED_ACCEPTED",
            },
        ),
    )
    assert changed["title"] == "Revised" and changed["customer_name"] is None
    assert changed["owner_outcome"] == "PENDING"
    with pytest.raises(RegisterConflict, match="idempotency"):
        apply(db, create(manual="other"))
    with pytest.raises(RegisterConflict, match="stale"):
        apply(db, cmd(first, "EDIT", "stale", edit={"title": "Stale"}))
    assert count(db, Deal) == 1 and count(db, OwnerManualTenderEvent) == 2
    with db.begin():
        assert db.get(OwnerManualTender, first["deal_id"]).revision == 2
        assert db.scalar(select(Deal.title)) == "Revised"


def test_win_durable_contract_intent_no_native_outcome(db):
    result = won(db)
    assert result["owner_outcome"] == "WON" and result["submitted"]
    assert result["submitted_at_utc"] is None and result["outcome_at_utc"] is None
    assert result["offer_kopecks"] == 123456 and result["award_kopecks"] == 123000
    assert result["native_workflow_status"] == "NEW"
    expected = str(
        uuid5(
            UUID("6d89beab-eac1-4f00-9de9-95a069f3124f"),
            '["arvectum","' + result["deal_id"] + '"]',
        )
    )
    assert (
        len(result["handoffs"]) == 1
        and result["handoffs"][0]["contract_id"] == expected
    )
    with db.begin():
        handoff = db.scalar(select(OwnerContractHandoff))
        assert (
            handoff.state == "PENDING" and handoff.payload["amount_kopecks"] == 123000
        )
        assert handoff.payload["source"] == "OWNER_REPORTED"
        assert handoff.owner_outcome_revision == 3
    exact = Command.model_validate(
        {
            "operation": "RECORD_OUTCOME",
            "deal_id": result["deal_id"],
            "expected_revision": 2,
            "idempotency_key": "w",
            "outcome": {"owner_outcome": "WON", "award_kopecks": 123000},
        }
    )
    assert apply(db, exact) == result
    assert count(db, OwnerContractHandoff) == 1


def test_pending_correction_and_archive(db):
    result = won(db)
    with pytest.raises(RegisterConflict, match="reason"):
        apply(db, cmd(result, "RECORD_OUTCOME", "x", outcome={"owner_outcome": "LOST"}))
    corrected = apply(
        db,
        cmd(
            result,
            "RECORD_OUTCOME",
            "x",
            outcome={"owner_outcome": "LOST"},
            correction_reason="Owner corrected",
        ),
    )
    assert corrected["handoffs"][0]["state"] == "REVOKED"
    archived = apply(db, cmd(corrected, "ARCHIVE", "archive"))
    with db.begin():
        assert not list_owner_tenders(db, OWNER)
        assert list_owner_tenders(db, OWNER, include_archived=True)[0]["archived"]
    rest = apply(db, cmd(archived, "RESTORE", "restore"))
    assert not rest["archived"] and count(db, Deal) == 1
    assert count(db, OwnerManualTenderEvent) == 6


def test_acknowledged_correction_only_review(db):
    result = won(db)
    with db.begin():
        db.scalar(select(OwnerContractHandoff)).state = "ACKNOWLEDGED"
    corrected = apply(
        db,
        cmd(
            result,
            "RECORD_OUTCOME",
            "correct",
            outcome={"owner_outcome": "LOST"},
            correction_reason="Correction",
        ),
    )
    assert [r["state"] for r in corrected["handoffs"]] == ["REVIEW_REQUIRED", "PENDING"]
    assert corrected["handoffs"][1]["event_kind"] == "AWM_OUTCOME_CORRECTION"
    assert (
        corrected["handoffs"][1]["contract_id"]
        == corrected["handoffs"][0]["contract_id"]
    )


def test_non_awm_and_historical_wins_not_dispatched(db):
    old = apply(db, create(submitted=True, owner_outcome="WON", award_kopecks=123))
    assert not old["handoffs"]
    fresh = apply(
        db, create(key="two", manual="two", service_kind="OTHER", submitted=True)
    )
    other = apply(
        db, cmd(fresh, "RECORD_OUTCOME", "wo2", outcome={"owner_outcome": "WON"})
    )
    assert not other["handoffs"]
    sionika = apply(db, create(), OTHER)
    sub = apply(db, cmd(sionika, "RECORD_SUBMITTED", "s", submit={}), OTHER)
    assert not apply(
        db, cmd(sub, "RECORD_OUTCOME", "w", outcome={"owner_outcome": "WON"}), OTHER
    )["handoffs"]


def test_org_and_legacy_isolation(db):
    a = apply(db, create())
    with pytest.raises(LookupError):
        apply(db, cmd(a, "ARCHIVE", "foreign"), OTHER)
    with pytest.raises(PermissionError):
        apply(db, create(key="bad"), OwnerPrincipal("arvectum", "actor", "viewer"))
    with db.begin():
        assert list_owner_tenders(db, OTHER) == []
    with pytest.raises(RegisterConflict, match="identity"):
        apply(db, create(key="other"))
    b = apply(db, create(), OTHER)
    assert a["deal_id"] != b["deal_id"]


@pytest.mark.parametrize("bad", [True, 100.5, "100", 0, -1])
def test_bad_money(bad):
    with pytest.raises(ValidationError):
        create(nmc_kopecks=bad)


def test_rollback_after_bad_outcome(db):
    first = apply(db, create())
    with pytest.raises(ValidationError):
        apply(
            db, cmd(first, "RECORD_OUTCOME", "early", outcome={"owner_outcome": "WON"})
        )
    assert count(db, OwnerManualTenderEvent) == 1
    with db.begin():
        assert db.get(OwnerManualTender, first["deal_id"]).revision == 1
