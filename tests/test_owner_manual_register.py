from dataclasses import replace
from datetime import UTC, date, datetime
from uuid import UUID, uuid5

import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine, event, func, select
from sqlalchemy import text as sql_text
from sqlalchemy.orm import Session

from src.modules.deal_registry.models import Deal
from src.modules.event_log.models import EventRecord
from src.modules.owner_manual_register.handoff import (
    ContractWriterPrincipal,
    DraftReceipt,
    consume_prepare,
)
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
    list_owner_history,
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
    won_fact = apply(
        db,
        cmd(
            sub,
            "RECORD_OUTCOME",
            "w",
            outcome={"owner_outcome": "WON", "award_kopecks": 123000},
        ),
    )
    assert not won_fact["handoffs"]
    return apply(db, cmd(won_fact, "REQUEST_AWM_PREPARE", "prepare"))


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
        assert handoff.owner_outcome_revision == 4
    exact = Command.model_validate(
        {
            "operation": "REQUEST_AWM_PREPARE",
            "deal_id": result["deal_id"],
            "expected_revision": 3,
            "idempotency_key": "prepare",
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
    assert count(db, OwnerManualTenderEvent) == 7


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


def test_source_identity_law_is_not_duplicate_scope(db):
    ident = {
        "authority_id": "eis",
        "namespace": "44-notice",
        "native_id": "synthetic",
        "lot_confirmed": True,
    }
    apply(db, create(identity=ident))
    with pytest.raises(RegisterConflict, match="identity"):
        apply(db, create(key="second", identity=ident, law="UNKNOWN"))
    assert count(db, Deal) == 1


def test_partial_fact_corrections_keep_precision(db):
    first = apply(db, create())
    first = apply(
        db,
        cmd(
            first,
            "RECORD_SUBMITTED",
            "s",
            submit={"submitted_date": date(2026, 12, 10), "offer_kopecks": 123},
        ),
    )
    row = apply(
        db,
        cmd(
            first,
            "RECORD_SUBMITTED",
            "s2",
            correction_reason="price correction",
            submit={"offer_kopecks": 234},
        ),
    )
    assert row["submitted_date"] == "2026-12-10" and row["offer_kopecks"] == 234
    row = apply(
        db,
        cmd(
            row,
            "RECORD_OUTCOME",
            "w",
            outcome={
                "owner_outcome": "WON",
                "outcome_date": date(2026, 12, 20),
                "award_kopecks": 200,
            },
        ),
    )
    row = apply(
        db,
        cmd(
            row,
            "RECORD_OUTCOME",
            "w2",
            correction_reason="price",
            outcome={"owner_outcome": "WON", "award_kopecks": 210},
        ),
    )
    assert row["outcome_date"] == "2026-12-20"
    assert not row["handoffs"]
    row = apply(
        db,
        cmd(
            row,
            "RECORD_OUTCOME",
            "w3",
            correction_reason="wrong result",
            outcome={"owner_outcome": "PENDING"},
        ),
    )
    assert row["outcome_date"] is None and row["award_kopecks"] is None
    row = apply(
        db,
        cmd(row, "RETRACT_SUBMISSION", "s3", correction_reason="owner fact was wrong"),
    )
    assert not row["submitted"] and row["submitted_date"] is None
    with db.begin():
        history = list_owner_history(db, OWNER, row["deal_id"])
        assert history[0]["operation"] == "RETRACT_SUBMISSION"
        assert history[0]["correction_reason"] == "owner fact was wrong"
        assert "request" not in history[0]


@pytest.mark.parametrize(
    "url",
    [
        "https://example.invalid/card?token=synthetic",
        "https://example.invalid/card#opaque",
        "https://example.invalid/%E2%80%AEcard",
        "https://example.invalid/card?sessionId=synthetic",
        "https://name:password@example.invalid/card",
    ],
)
def test_unsafe_source_locator(url):
    with pytest.raises(ValidationError):
        create(source_url=url)


def test_seed_edit_revokes_and_reissues_then_archive_revokes(db):
    row = won(db)
    old = row["handoffs"][0]
    row = apply(db, cmd(row, "EDIT", "seed", edit={"title": "Corrected"}))
    assert [h["state"] for h in row["handoffs"]] == ["REVOKED"]
    row = apply(db, cmd(row, "REQUEST_AWM_PREPARE", "new-prepare"))
    assert [h["state"] for h in row["handoffs"]] == ["REVOKED", "PENDING"]
    assert row["handoffs"][1]["contract_id"] == old["contract_id"]
    assert row["handoffs"][1]["owner_outcome_revision"] == row["revision"]
    row = apply(db, cmd(row, "ARCHIVE", "arch"))
    assert [h["state"] for h in row["handoffs"]] == ["REVOKED", "REVOKED"]
    row = apply(db, cmd(row, "RESTORE", "restore"))
    assert not row["archived"] and all(h["state"] == "REVOKED" for h in row["handoffs"])


def draft_callback(session, payload, principal, at):
    session.execute(
        sql_text("INSERT INTO synthetic_awm(contract_id) VALUES (:cid)"),
        {"cid": payload["contract_id"]},
    )
    return DraftReceipt(
        **{
            key: payload[key]
            for key in (
                "contract_id",
                "organization_id",
                "deal_id",
                "handoff_event_id",
                "owner_outcome_revision",
            )
        },
        revision=1,
        contract_state="DRAFT",
        business_phase="PREPARATION",
    )


WRITER = ContractWriterPrincipal(
    "arvectum", "fixture-contract-actor", "awm_contract_writer"
)


def test_consumption_exact_ack_and_no_duplicate(db):
    row = won(db)
    key = row["handoffs"][0]["handoff_event_id"]
    with db.begin():
        db.execute(
            sql_text("CREATE TABLE synthetic_awm (contract_id TEXT PRIMARY KEY)")
        )
        receipt = consume_prepare(db, WRITER, key, draft_callback, clock=NOW)
    with db.begin():
        assert consume_prepare(db, WRITER, key, draft_callback, clock=NOW) == receipt
        assert db.scalar(sql_text("SELECT count(*) FROM synthetic_awm")) == 1
        assert db.scalar(select(OwnerContractHandoff)).state == "ACKNOWLEDGED"
        assert (
            list_owner_tenders(db, OWNER)[0]["handoffs"][0]["state"] == "ACKNOWLEDGED"
        )


def test_consumer_invalid_receipt_rollback_and_no_revoked_dispatch(db):
    row = won(db)
    key = row["handoffs"][0]["handoff_event_id"]

    def wrong(session, payload, principal, at):
        return replace(
            draft_callback(session, payload, principal, at), organization_id="foreign"
        )

    with db.begin():
        db.execute(
            sql_text("CREATE TABLE synthetic_awm (contract_id TEXT PRIMARY KEY)")
        )
        with pytest.raises(RegisterConflict, match="identity mismatch"):
            consume_prepare(db, WRITER, key, wrong, clock=NOW)
        assert db.scalar(sql_text("SELECT count(*) FROM synthetic_awm")) == 0
        assert db.scalar(select(OwnerContractHandoff)).state == "PENDING"
    row = apply(
        db,
        cmd(
            row,
            "RECORD_OUTCOME",
            "lose",
            outcome={"owner_outcome": "LOST"},
            correction_reason="owner correction",
        ),
    )
    with db.begin(), pytest.raises(RegisterConflict, match="unavailable"):
        consume_prepare(db, WRITER, key, draft_callback, clock=NOW)
    with db.begin():
        assert db.scalar(sql_text("SELECT count(*) FROM synthetic_awm")) == 0


def test_consumer_reissued_edit_and_no_fake_monitor(db):
    row = won(db)
    row = apply(db, cmd(row, "EDIT", "seed", edit={"customer_name": "Updated"}))
    row = apply(db, cmd(row, "REQUEST_AWM_PREPARE", "new-prepare"))
    with db.begin():
        db.execute(
            sql_text("CREATE TABLE synthetic_awm (contract_id TEXT PRIMARY KEY)")
        )
        receipt = consume_prepare(
            db,
            WRITER,
            row["handoffs"][1]["handoff_event_id"],
            draft_callback,
            clock=NOW,
        )
        assert (
            receipt.business_phase == "PREPARATION"
            and receipt.contract_state == "DRAFT"
        )


@pytest.mark.parametrize("phase", ["SIGNED", "EXECUTION"])
def test_historical_workbook_preserves_independent_contract_fact(db, phase):
    origin = {
        "snapshot_sha256": "a" * 64,
        "sheet_key": "synthetic-sheet",
        "row_number": 4,
    }
    row = apply(
        db,
        create(
            reported_contract_state=phase,
            reported_contract_kopecks=123000,
            legacy_origin=origin,
            reported_etp_url="https://etp.invalid/card",
            reported_eis_url="https://eis.invalid/card?regNumber=synthetic",
        ),
    )
    assert (
        row["reported_contract_state"] == phase
        and row["reported_contract_kopecks"] == 123000
    )
    assert (
        not row["submitted"]
        and row["owner_outcome"] == "PENDING"
        and row["award_kopecks"] is None
    )
    assert not row["handoffs"] and row["legacy_origin"] == origin
    assert row["reported_etp_url"] and row["reported_eis_url"]
    with pytest.raises(RegisterConflict, match="source row"):
        apply(db, create(key="different", manual="different", legacy_origin=origin))
    with pytest.raises(RegisterConflict, match="requires"):
        apply(db, cmd(row, "REQUEST_AWM_PREPARE", "bad-prepare"))


@pytest.mark.parametrize(
    "url",
    [
        "https://@example.invalid/card",
        "https://example.invalid:invalid/card",
        "https://example.invalid:8443/card",
        "https://example.invalid/card?t%256fken=abc",
        "https://example.invalid/%ZZ",
    ],
)
def test_additional_unsafe_locator(url):
    with pytest.raises(ValidationError):
        create(source_url=url)


def test_explicit_prepare_receipt_strict_boolean_and_duplicate(db):
    row = won(db)
    key = row["handoffs"][0]["handoff_event_id"]
    with pytest.raises(RegisterConflict, match="already requested"):
        apply(db, cmd(row, "REQUEST_AWM_PREPARE", "second-prepare"))

    def wrong(session, payload, principal, at):
        return replace(
            draft_callback(session, payload, principal, at), owner_outcome_revision=True
        )

    with db.begin():
        db.execute(
            sql_text("CREATE TABLE synthetic_awm (contract_id TEXT PRIMARY KEY)")
        )
        with pytest.raises(RegisterConflict, match="identity mismatch"):
            consume_prepare(db, WRITER, key, wrong, clock=NOW)
        assert db.scalar(sql_text("SELECT count(*) FROM synthetic_awm")) == 0


def test_create_cannot_request_preparation():
    raw = create(submitted=True, owner_outcome="WON").model_dump()
    raw["create"]["request_awm_prepare"] = True
    with pytest.raises(ValidationError):
        Command.model_validate(raw)
