"""Phase2 typed owner-reported ranking facts, not an official outcome executor."""

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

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

NOW = datetime(2026, 12, 28, 9, tzinfo=UTC)
OWNER = OwnerPrincipal("arvectum", "owner-fixture", "owner")
RANK = {
    "stage": "PUBLISHED_RANKING",
    "reference": "Owner-attested published protocol A",
    "reported_source_revision": "protocol-a",
    "result_date": "2026-12-20",
}
PRICE = {
    "stage": "PUBLISHED_WINNER_RESULT",
    "reference": "Owner-attested published result B",
    "reported_source_revision": "protocol-b",
    "result_date": "2026-12-21",
}


@pytest.fixture
def sessions():
    e = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(
        e,
        tables=[
            m.__table__
            for m in (
                Deal,
                DealStatusHistory,
                EventRecord,
                OwnerManualTender,
                OwnerManualTenderEvent,
                OwnerContractHandoff,
            )
        ],
    )
    yield sessionmaker(e, expire_on_commit=False)
    e.dispose()


def command(**raw):
    import json

    return Command.model_validate_json(json.dumps(raw))


def apply(sessions, **raw):
    c = command(**raw)
    with sessions() as s, s.begin():
        return apply_owner_command(s, OWNER, c, clock=NOW)


def create(sessions):
    return apply(
        sessions,
        operation="CREATE",
        expected_revision=0,
        idempotency_key="create",
        create={
            "title": "Fixture",
            "facts": {
                "identity": {"manual_id": "fixture"},
                "law": "44",
                "service_kind": "WEB_MAINTENANCE",
            },
        },
    )


def update(sessions, row, op, key, **payload):
    return apply(
        sessions,
        operation=op,
        deal_id=row["deal_id"],
        expected_revision=row["revision"],
        idempotency_key=key,
        **payload,
    )


def submitted(sessions):
    r = create(sessions)
    return update(
        sessions,
        r,
        "RECORD_SUBMITTED",
        "submit",
        submit={"submitted_date": "2026-12-15", "offer_kopecks": 3000000},
    )


def count(sessions, model):
    with sessions() as s:
        return s.scalar(select(func.count()).select_from(model))


def test_exact_ranking_and_competitor_price_independent_of_outcome(sessions):
    r = submitted(sessions)
    r = update(
        sessions,
        r,
        "RECORD_OUTCOME",
        "second",
        outcome={"owner_outcome": "SECOND_PLACE"},
    )
    assert (
        r["owner_place"] is None
        and r["competitor_winner_kopecks"] is None
        and r["award_kopecks"] is None
    )
    r = update(
        sessions,
        r,
        "RECORD_RANKING",
        "rank",
        correction_reason="owner attested published result",
        ranking={
            "owner_place": 2,
            "owner_place_evidence": RANK,
            "competitor_winner_kopecks": 1800000,
            "competitor_winner_evidence": PRICE,
        },
    )
    assert r["owner_place"] == 2 and r["competitor_winner_kopecks"] == 1800000
    assert r["award_kopecks"] is None and r["offer_kopecks"] == 3000000
    r = update(
        sessions,
        r,
        "RECORD_OUTCOME",
        "cancel",
        correction_reason="later cancellation",
        outcome={"owner_outcome": "CANCELLED"},
    )
    assert r["owner_place"] == 2 and r["competitor_winner_kopecks"] == 1800000
    assert r["owner_place_evidence"]["reported_source_revision"] == "protocol-a"
    assert count(sessions, OwnerContractHandoff) == 0


def test_rank_one_not_win_and_later_rejection_preserves_evidence(sessions):
    r = submitted(sessions)
    r = update(
        sessions,
        r,
        "RECORD_RANKING",
        "rank-one",
        correction_reason="published ranking",
        ranking={"owner_place": 1, "owner_place_evidence": RANK},
    )
    assert r["owner_outcome"] == "PENDING" and r["award_kopecks"] is None
    r = update(
        sessions, r, "RECORD_OUTCOME", "rejected", outcome={"owner_outcome": "REJECTED"}
    )
    assert (
        r["owner_place"] == 1
        and r["owner_outcome"] == "REJECTED"
        and r["award_kopecks"] is None
    )


def test_nested_outcome_and_ranking_single_event_own_award_only(sessions):
    r = submitted(sessions)
    r = update(
        sessions,
        r,
        "RECORD_OUTCOME",
        "win",
        correction_reason="owner reports result and prior published ranking",
        outcome={
            "owner_outcome": "WON",
            "award_kopecks": 2900000,
            "ranking": {
                "owner_place": 1,
                "owner_place_evidence": RANK,
                "competitor_winner_kopecks": 2500000,
                "competitor_winner_evidence": PRICE,
            },
        },
    )
    assert (
        r["revision"] == 3
        and r["award_kopecks"] == 2900000
        and r["competitor_winner_kopecks"] == 2500000
    )
    assert (
        count(sessions, OwnerManualTenderEvent) == 3
        and count(sessions, OwnerContractHandoff) == 0
    )
    r = update(sessions, r, "REQUEST_AWM_PREPARE", "prepare")
    with sessions() as s:
        h = s.scalar(select(OwnerContractHandoff))
        assert h.payload["amount_kopecks"] == 2900000
    r = update(
        sessions,
        r,
        "RECORD_RANKING",
        "competitor-correction",
        correction_reason="separate historical competitor fact",
        ranking={
            "competitor_winner_kopecks": 2400000,
            "competitor_winner_evidence": PRICE,
        },
    )
    with sessions() as s:
        h = s.scalar(select(OwnerContractHandoff))
        assert h.state == "PENDING" and h.payload["amount_kopecks"] == 2900000
    assert r["award_kopecks"] == 2900000 and count(sessions, OwnerContractHandoff) == 1


def test_explicit_clear_preserves_old_audit_and_idempotency(sessions):
    r = submitted(sessions)
    raw = {
        "operation": "RECORD_RANKING",
        "deal_id": r["deal_id"],
        "expected_revision": r["revision"],
        "idempotency_key": "ranking",
        "correction_reason": "rank reference",
        "ranking": {"owner_place": 2, "owner_place_evidence": RANK},
    }
    first = apply(sessions, **raw)
    cleared = update(
        sessions,
        first,
        "RECORD_RANKING",
        "clear",
        correction_reason="retract mistaken ranking",
        ranking={"owner_place": None},
    )
    assert cleared["owner_place"] is None and cleared["owner_place_evidence"] is None
    assert apply(sessions, **raw) == first
    changed = {**raw, "ranking": {"owner_place": 3, "owner_place_evidence": RANK}}
    with pytest.raises(RegisterConflict):
        apply(sessions, **changed)
    with sessions() as s:
        r = s.get(OwnerManualTender, first["deal_id"])
        assert r.revision == 4 and r.facts["owner_place"] is None
        old = s.scalar(
            select(OwnerManualTenderEvent).where(
                OwnerManualTenderEvent.idempotency_key == "ranking"
            )
        )
        assert old.result["owner_place"] == 2


def test_guard_source_stage_precision_and_no_fake_rank(sessions):
    r = create(sessions)
    with pytest.raises(ValidationError):
        update(
            sessions,
            r,
            "RECORD_RANKING",
            "not-submitted",
            correction_reason="no submission",
            ranking={"owner_place": 2, "owner_place_evidence": RANK},
        )
    r = update(
        sessions,
        r,
        "RECORD_SUBMITTED",
        "submit",
        submit={"submitted_date": "2026-12-15"},
    )
    for ranking in (
        {"owner_place": 2},
        {"owner_place": True, "owner_place_evidence": RANK},
        {
            "owner_place": 2,
            "owner_place_evidence": {**RANK, "stage": "PUBLISHED_WINNER_RESULT"},
        },
        {
            "owner_place": 2,
            "owner_place_evidence": {**RANK, "result_date": "2026-12-14"},
        },
        {"competitor_winner_kopecks": 1800000},
        {"competitor_winner_kopecks": 1800000, "competitor_winner_evidence": RANK},
        {"competitor_winner_kopecks": 1800000.5, "competitor_winner_evidence": PRICE},
    ):
        with pytest.raises(ValidationError):
            update(
                sessions,
                r,
                "RECORD_RANKING",
                "bad",
                correction_reason="fixture",
                ranking=ranking,
            )
    with pytest.raises(RegisterConflict):
        update(
            sessions,
            r,
            "RECORD_RANKING",
            "future",
            correction_reason="fixture",
            ranking={
                "owner_place": 2,
                "owner_place_evidence": {**RANK, "result_date": "2027-01-01"},
            },
        )
    with pytest.raises(ValidationError):
        update(
            sessions,
            r,
            "RECORD_RANKING",
            "no-reason",
            ranking={"owner_place": 2, "owner_place_evidence": RANK},
        )
    assert count(sessions, OwnerManualTenderEvent) == 2


@pytest.mark.parametrize(
    ("submission", "result"),
    [
        (
            {"submitted_date": "2026-12-15"},
            {"result_at_utc": "2026-12-01T00:00:00Z"},
        ),
        (
            {"submitted_at_utc": "2026-12-15T09:00:00Z"},
            {"result_date": "2026-12-01"},
        ),
        (
            {"submitted_date": "2026-12-15"},
            {"result_at_utc": "2026-12-14T09:59:59.999999Z"},
        ),
        (
            {"submitted_at_utc": "2026-12-16T14:00:00Z"},
            {"result_date": "2026-12-15"},
        ),
    ],
)
def test_mixed_precision_proven_ranking_contradiction(sessions, submission, result):
    r = update(
        sessions,
        create(sessions),
        "RECORD_SUBMITTED",
        "submit",
        submit=submission,
    )
    with pytest.raises(ValidationError, match="ranking before submission"):
        update(
            sessions,
            r,
            "RECORD_RANKING",
            "rank",
            correction_reason="fixture",
            ranking={
                "owner_place": 2,
                "owner_place_evidence": {**RANK, "result_date": None, **result},
            },
        )
    assert count(sessions, OwnerManualTenderEvent) == 2


@pytest.mark.parametrize(
    ("submission", "result"),
    [
        (
            {"submitted_date": "2026-12-15"},
            {"result_at_utc": "2026-12-14T10:00:00Z"},
        ),
        (
            {"submitted_at_utc": "2026-12-16T13:59:59.999999Z"},
            {"result_date": "2026-12-15"},
        ),
    ],
)
def test_mixed_precision_ambiguous_rank_chronology_preserved(
    sessions, submission, result
):
    r = update(
        sessions,
        create(sessions),
        "RECORD_SUBMITTED",
        "submit",
        submit=submission,
    )
    r = update(
        sessions,
        r,
        "RECORD_RANKING",
        "rank",
        correction_reason="fixture",
        ranking={
            "owner_place": 2,
            "owner_place_evidence": {**RANK, "result_date": None, **result},
        },
    )
    assert r["owner_place"] == 2
    evidence = r["owner_place_evidence"]
    assert (evidence["result_at_utc"] is None) == ("result_date" in result)
    assert (evidence["result_date"] is None) == ("result_at_utc" in result)
    assert count(sessions, OwnerManualTenderEvent) == 3


def test_legacy_missing_keys_unknown_read_without_write(sessions):
    r = create(sessions)
    with sessions() as s, s.begin():
        row = s.get(OwnerManualTender, r["deal_id"])
        row.facts = {
            k: v
            for k, v in row.facts.items()
            if k
            not in {
                "owner_place",
                "owner_place_evidence",
                "competitor_winner_kopecks",
                "competitor_winner_evidence",
            }
        }
        before = dict(row.facts)
    with sessions() as s, s.begin():
        view = list_owner_tenders(s, OWNER)[0]
        assert view["owner_place"] is None and view["competitor_winner_kopecks"] is None
        assert s.get(OwnerManualTender, r["deal_id"]).facts == before
    assert count(sessions, OwnerManualTenderEvent) == 1


def test_chat_phase2_rank_filter_and_typed_update(sessions):
    from pathlib import Path

    from src.modules.owner_manual_register.chat_service import (
        ChatTenderService,
        OwnerBinding,
        VerifiedTransportPrincipal,
        _sha,
    )

    row = submitted(sessions)
    svc = ChatTenderService(
        binding=OwnerBinding("fixture", "arvectum", "owner-fixture"),
        session_factory=sessions,
        catalog_raw=Path(
            "specs/015-granular-procurement-card/field-catalog.v1.json"
        ).read_bytes(),
        clock=lambda: NOW,
        authorize_write=lambda p, op, digest, grant: grant == (p.subject, op, digest),
    )
    p = VerifiedTransportPrincipal("fixture", frozenset({"arc:write"}))
    req = {
        "correlation_id": "r",
        "command": {
            "operation": "RECORD_RANKING",
            "deal_id": row["deal_id"],
            "expected_revision": 2,
            "idempotency_key": "chat-ranking",
            "correction_reason": "owner exact reported ranking",
            "ranking": {
                "owner_place": 2,
                "owner_place_evidence": RANK,
                "competitor_winner_kopecks": 1800000,
                "competitor_winner_evidence": PRICE,
            },
        },
    }
    result = svc.invoke(
        operation="tender_update",
        request=req,
        principal=p,
        approval=(p.subject, "tender_update", _sha(req)),
    )
    assert (
        result["state"] == "COMMITTED_READBACK_PASS"
        and result["data"]["tender"]["owner_place"] == 2
    )
    search = svc.invoke(
        operation="tender_search",
        principal=VerifiedTransportPrincipal("fixture", frozenset({"arc:read"})),
        request={
            "correlation_id": "s",
            "owner_place": 2,
            "competitor_winner_kopecks": 1800000,
            "sort_by": "owner_place",
        },
    )
    assert search["state"] == "READBACK_PASS" and search["data"]["matched_count"] == 1
    assert search["data"]["rows"][0]["award_kopecks"] is None
