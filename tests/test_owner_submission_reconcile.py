from copy import deepcopy

import pytest

from src.modules.owner_manual_register.chat_service import SCHEMA, _sha
from src.modules.owner_manual_register.submission_reconcile import (
    OwnerSubmissionAttestation,
    ReconciliationHold,
    plan_owner_submission,
    verify_owner_submission,
)


def envelope(op, state="READBACK_PASS", *, correlation_id=None, **data):
    return {
        "schema": SCHEMA,
        "operation": op,
        "state": state,
        "data": data,
        "correlation_id": correlation_id or f"fixture:{op}",
    }


def fixture():
    row = {
        "deal_id": "DL-FIXTURE",
        "organization_id": "test-org",
        "revision": 6,
        "source": "OWNER_REPORTED",
        "law": "44",
        "archived": False,
        "identity": {
            "native_id": None,
            "manual_id": "fixture:test",
            "lot_confirmed": False,
            "lot_id": None,
        },
        "reported_procedure_id": "REF-001",
        "offer_kopecks": None,
        "submitted": False,
        "owner_decision": "UNDECIDED",
        "owner_outcome": "PENDING",
        "handoffs": [],
        "submitted_at_utc": None,
        "submitted_date": None,
    }
    summary = {
        k: v
        for k, v in row.items()
        if k
        not in {"organization_id", "handoffs", "submitted_at_utc", "submitted_date"}
    }
    search = envelope(
        "tender_search",
        scope="OWNER_REGISTER_ONLY",
        matched_count=1,
        next_after_deal_id=None,
        rows=[summary],
    )
    get = envelope("tender_get", tender=row, correlation_id="fixture:preimage")
    a = OwnerSubmissionAttestation(
        organization_id="test-org",
        law="44",
        procedure_id="REF-001",
        deal_id="DL-FIXTURE",
        registry_revision=6,
        evidence_ref="owner-chat:fixture",
        evidence_sha256="f" * 64,
        reason="Explicit owner attestation",
    )
    return search, get, a


def plan(s, g, a):
    return plan_owner_submission(s, g, a, correlation_id="fixture:submit")


def test_exact_locked_command_and_no_invented_or_cleared_fields():
    s, g, a = fixture()
    out = plan(s, g, a)
    assert out == plan(s, g, a)
    assert set(out["command"]) == {
        "operation",
        "expected_revision",
        "idempotency_key",
        "deal_id",
        "correction_reason",
        "evidence_ref",
        "submit",
    }
    assert out["command"]["operation"] == "RECORD_SUBMITTED"
    assert out["command"]["submit"] == {}
    assert out["command"]["expected_revision"] == 6
    assert out["command"]["evidence_ref"] == a.evidence_ref
    assert plan(s, g, a.model_copy(update={"evidence_sha256": "a" * 64})) != out


def test_owner_already_submitted_no_op_and_not_new_revision():
    s, g, a = fixture()
    s["data"]["rows"][0]["submitted"] = True
    g["data"]["tender"]["submitted"] = True
    assert plan(s, g, a) is None


@pytest.mark.parametrize(
    "change",
    [
        lambda s, g: s["data"].update(matched_count=2, rows=s["data"]["rows"] * 2),
        lambda s, g: s["data"].update(next_after_deal_id="DL-OTHER"),
        lambda s, g: s["data"].update(matched_count=True),
        lambda s, g: s["data"].update(scope="ADMITTED_DTR_ONLY"),
        lambda s, g: g["data"]["tender"].update(archived=True),
        lambda s, g: g["data"]["tender"].update(organization_id="foreign"),
        lambda s, g: g["data"]["tender"].update(revision=7),
        lambda s, g: g["data"]["tender"].update(law="223"),
        lambda s, g: g["data"]["tender"].update(offer_kopecks=3),
        lambda s, g: g["data"]["tender"].update(submitted_date="2026-12-01"),
        lambda s, g: g["data"]["tender"].update(handoffs=[{"state": "PENDING"}]),
        lambda s, g: [
            r.update(owner_decision="NO_GO")
            for r in (s["data"]["rows"][0], g["data"]["tender"])
        ],
        lambda s, g: [
            r.update(owner_outcome="WON")
            for r in (s["data"]["rows"][0], g["data"]["tender"])
        ],
        lambda s, g: g["data"]["tender"].update(identity={"native_id": "REF-002"}),
        lambda s, g: [
            r["identity"].update(lot_confirmed=True, lot_id="lot-two")
            for r in (s["data"]["rows"][0], g["data"]["tender"])
        ],
        lambda s, g: g["data"]["tender"].update(reported_lot="lot-two"),
    ],
)
def test_draft_holds_on_incomplete_ambiguous_stale_or_contradictory(change):
    s, g, a = fixture()
    change(s, g)
    with pytest.raises(ReconciliationHold):
        plan(s, g, a)


def committed_fixture():
    search, before, a = fixture()
    draft = plan(search, before, a)
    after_row = dict(before["data"]["tender"], submitted=True, revision=7)
    after = envelope("tender_get", tender=after_row, correlation_id="fixture:after")
    response = envelope(
        "tender_update",
        "COMMITTED_READBACK_PASS",
        correlation_id=draft["correlation_id"],
        preimage_backup={
            "state": "VERIFIED",
            "registry_revision": 6,
            "receipt_id": "verified-receipt",
            "sha256": "1" * 64,
        },
        stream="registry",
        deal_id=a.deal_id,
        change_kind="REPLACE_EXISTING",
        committed_revision_is_current=True,
        before_revision=6,
        after_revision=7,
        committed_revision=7,
        current_revision=7,
        changed_fields=["submitted"],
        event_ids=["exact-event"],
        event_pins=[_sha(after_row)],
        tender=deepcopy(after_row),
    )
    pins = {
        "reviewed_request_sha256": _sha(draft),
        "reviewed_readback_sha256": _sha(before),
        "readback_correlation_id": after["correlation_id"],
    }
    return before, draft, response, after, pins


def test_committed_receipt_verifies_exact_new_row_with_older_recoverable_preimage():
    before, draft, response, after, pins = committed_fixture()
    assert verify_owner_submission(before, draft, response, after, **pins) == 7


@pytest.mark.parametrize(
    "change",
    [
        lambda r, g: r.update(state="APPROVAL_REQUIRED"),
        lambda r, g: r.update(state="HOLD_RECONCILE_NO_REPLAY"),
        lambda r, g: r.update(correlation_id="fixture:wrong"),
        lambda r, g: r["data"].update(
            preimage_backup={"state": "HISTORICAL_UNAVAILABLE"}
        ),
        lambda r, g: r["data"]["preimage_backup"].update(registry_revision=5),
        lambda r, g: r["data"]["preimage_backup"].update(sha256="x" * 64),
        lambda r, g: r["data"].update(changed_fields=["submitted", "owner_decision"]),
        lambda r, g: r["data"].update(event_pins=["c" * 64]),
        lambda r, g: r["data"]["tender"].update(owner_decision="GO"),
        lambda r, g: g["data"]["tender"].update(offer_kopecks=10000),
        lambda r, g: g["data"]["tender"].update(revision=8),
    ],
)
def test_bad_receipts_or_changed_fields_cannot_be_declared_complete(change):
    before, draft, r, after, pins = committed_fixture()
    change(r, after)
    with pytest.raises(ReconciliationHold):
        verify_owner_submission(before, draft, r, after, **pins)


def test_canonical_protected_service_fixture_end_to_end():
    from datetime import UTC, datetime
    from pathlib import Path

    from sqlalchemy import create_engine, func, select
    from sqlalchemy.orm import sessionmaker

    from src.modules.deal_registry.models import Deal
    from src.modules.event_log.models import EventRecord
    from src.modules.owner_manual_register.chat_service import (
        ChatTenderService,
        OwnerBinding,
        VerifiedTransportPrincipal,
    )
    from src.modules.owner_manual_register.models import (
        OwnerContractHandoff,
        OwnerManualTender,
        OwnerManualTenderEvent,
    )
    from src.modules.owner_manual_register.mutation_models import (
        OwnerMutationPreimage,
        OwnerMutationReceipt,
    )
    from src.modules.status_engine.models import DealStatusHistory
    from src.shared.db.base import Base

    engine = create_engine("sqlite+pysqlite:///:memory:")
    try:
        Base.metadata.create_all(
            engine,
            tables=[
                x.__table__
                for x in (
                    Deal,
                    DealStatusHistory,
                    EventRecord,
                    OwnerManualTender,
                    OwnerManualTenderEvent,
                    OwnerContractHandoff,
                    OwnerMutationPreimage,
                    OwnerMutationReceipt,
                )
            ],
        )
        sessions = sessionmaker(bind=engine, expire_on_commit=False)
        principal = VerifiedTransportPrincipal(
            "fixture-subject", frozenset({"arc:read", "arc:write"})
        )
        svc = ChatTenderService(
            binding=OwnerBinding(principal.subject, "test-org", "fixture-owner"),
            session_factory=sessions,
            catalog_raw=Path(
                "specs/015-granular-procurement-card/field-catalog.v1.json"
            ).read_bytes(),
            clock=lambda: datetime(2026, 12, 30, 18, tzinfo=UTC),
            authorize_write=lambda p, op, digest, grant: (
                grant == (p.subject, op, digest)
            ),
            require_preimage_backup=True,
        )

        def do(op, request, approve=False):
            return svc.invoke(
                operation=op,
                request=request,
                principal=principal,
                approval=(principal.subject, op, _sha(request)) if approve else None,
            )

        row = do(
            "tender_create",
            {
                "correlation_id": "fixture:create",
                "idempotency_key": "fixture-create",
                "title": "Fixture search result",
                "facts": {
                    "law": "44",
                    "reported_procedure_id": "REF-001",
                    "offer_kopecks": 120000,
                    "service_kind": "WEB_MAINTENANCE",
                },
            },
            True,
        )["data"]["tender"]
        search = do(
            "tender_search",
            {
                "correlation_id": "fixture:search",
                "procedure_id": "REF-001",
                "include_archived": True,
            },
        )
        get = do(
            "tender_get",
            {"correlation_id": "fixture:before", "deal_id": row["deal_id"]},
        )
        a = fixture()[2].model_copy(
            update={"deal_id": row["deal_id"], "registry_revision": 1}
        )
        draft = plan(search, get, a)
        assert do("tender_update", draft)["state"] == "DENIED"
        with sessions() as session:
            assert (
                session.scalar(select(func.count()).select_from(OwnerMutationPreimage))
                == 0
            )
        committed = do("tender_update", draft, True)
        after = do(
            "tender_get", {"correlation_id": "fixture:after", "deal_id": row["deal_id"]}
        )
        pins = {
            "reviewed_request_sha256": _sha(draft),
            "reviewed_readback_sha256": _sha(get),
            "readback_correlation_id": "fixture:after",
        }
        assert verify_owner_submission(get, draft, committed, after, **pins) == 2
        # Exact transport-approved replay certifies the same original operation.
        replay = do("tender_update", draft, True)
        assert replay["data"]["replayed"] is True
        assert verify_owner_submission(get, draft, replay, after, **pins) == 2
        with sessions() as session:
            assert (
                session.scalar(select(func.count()).select_from(OwnerMutationPreimage))
                == 1
            )
            assert (
                session.scalar(select(func.count()).select_from(OwnerManualTenderEvent))
                == 2
            )
            assert (
                session.scalar(select(func.count()).select_from(OwnerContractHandoff))
                == 0
            )
            backup = session.scalar(select(OwnerMutationPreimage))
            assert backup.snapshot["registry"]["facts"]["submitted"] is False
            assert backup.snapshot["registry"]["facts"]["offer_kopecks"] == 120000
    finally:
        engine.dispose()


@pytest.mark.parametrize(
    "change",
    [
        lambda b, d, a, p: d["command"].update(evidence_ref="owner-chat:swapped"),
        lambda b, d, a, p: d["command"].update(idempotency_key="swapped"),
        lambda b, d, a, p: b.update(correlation_id="fixture:alternate-before"),
        lambda b, d, a, p: a.update(correlation_id=b["correlation_id"]),
        lambda b, d, a, p: (
            a.update(correlation_id=b["correlation_id"]),
            p.update(readback_correlation_id=b["correlation_id"]),
        ),
        lambda b, d, a, p: p.update(reviewed_request_sha256="x" * 64),
    ],
)
def test_held_digest_and_distinct_correlation_prevent_receipt_substitution(change):
    before, draft, response, after, pins = committed_fixture()
    change(before, draft, after, pins)
    with pytest.raises(ReconciliationHold):
        verify_owner_submission(before, draft, response, after, **pins)
