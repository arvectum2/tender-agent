from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

from src.modules.deal_registry.models import Deal
from src.modules.event_log.models import EventRecord
from src.modules.owner_manual_register import chat_service as cs
from src.modules.owner_manual_register.analysis_models import (
    OwnerTenderAnalysis,
    OwnerTenderAnalysisEvent,
    OwnerTenderAnalysisField,
)
from src.modules.owner_manual_register.analysis_service import (
    ExtractionPrincipal,
    derivation_parent_admission_digest,
)
from src.modules.owner_manual_register.chat_schemas import tool_catalog
from src.modules.owner_manual_register.models import (
    OwnerContractHandoff,
    OwnerManualTender,
    OwnerManualTenderEvent,
)
from src.modules.owner_manual_register.schemas import Command
from src.modules.owner_manual_register.service import (
    OwnerPrincipal,
    apply_owner_command,
)
from src.modules.status_engine.models import DealStatusHistory
from src.shared.db.base import Base

NOW = datetime(2026, 12, 28, 9, tzinfo=UTC)
CAT = Path("specs/015-granular-procurement-card/field-catalog.v1.json").read_bytes()
READ = cs.VerifiedTransportPrincipal("fixture-subject", frozenset({"arc:read"}))
WRITE = cs.VerifiedTransportPrincipal("fixture-subject", frozenset({"arc:write"}))


@pytest.fixture
def fixture():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    models = (
        Deal,
        DealStatusHistory,
        EventRecord,
        OwnerManualTender,
        OwnerManualTenderEvent,
        OwnerContractHandoff,
        OwnerTenderAnalysis,
        OwnerTenderAnalysisField,
        OwnerTenderAnalysisEvent,
    )
    Base.metadata.create_all(engine, tables=[x.__table__ for x in models])
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    svc = cs.ChatTenderService(
        binding=cs.OwnerBinding("fixture-subject", "arvectum", "owner-fixture"),
        session_factory=sessions,
        catalog_raw=CAT,
        clock=lambda: NOW,
        authorize_write=lambda p, op, digest, grant: grant == (p.subject, op, digest),
    )
    yield svc, sessions
    engine.dispose()


def call(svc, op, request, *, grant=True, principal=None):
    p = principal or (WRITE if op in cs.WRITES else READ)
    return svc.invoke(
        operation=op,
        request=request,
        principal=p,
        approval=(p.subject, op, cs._sha(request)) if grant else None,
    )


def create_request(key="create", number="12345", title="Поддержка сайта"):
    return {
        "correlation_id": "trace",
        "idempotency_key": key,
        "title": title,
        "customer_name": "Заказчик",
        "facts": {
            "law": "44",
            "reported_procedure_id": number,
            "nmc_kopecks": 6000000,
            "service_kind": "WEB_MAINTENANCE",
        },
    }


def create(svc):
    output = call(svc, "tender_create", create_request())
    assert output["state"] == "COMMITTED_READBACK_PASS", output
    return output["data"]["tender"]


def update(svc, d, revision, key, op, **payload):
    return call(
        svc,
        "tender_update",
        {
            "correlation_id": "trace",
            "command": {
                "deal_id": d,
                "expected_revision": revision,
                "idempotency_key": key,
                "operation": op,
                **payload,
            },
        },
    )


def count(sessions, model):
    with sessions() as session:
        return session.scalar(select(func.count()).select_from(model))


def test_create_replay_and_ambiguous_duplicate(fixture):
    svc, sessions = fixture
    r = create(svc)
    result = call(svc, "tender_create", create_request())
    assert result["state"] == "COMMITTED_READBACK_PASS"
    assert result["data"]["replayed"] is True and result["data"]["tender"] == r
    duplicate = call(svc, "tender_create", create_request("another"))
    assert duplicate["state"] == "DUPLICATE_REVIEW"
    assert duplicate["data"]["candidates"][0]["deal_id"] == r["deal_id"]
    changed = create_request()
    changed["title"] = "Other"
    assert call(svc, "tender_create", changed)["state"] == "CONFLICT"
    assert count(sessions, Deal) == count(sessions, OwnerManualTenderEvent) == 1
    assert r["identity"]["native_id"] is None and r["reported_procedure_id"] == "12345"


def test_actual_read_search_and_tenant_scope(fixture):
    svc, sessions = fixture
    r = create(svc)
    d = r["deal_id"]
    with sessions() as s, s.begin():
        other = apply_owner_command(
            s,
            OwnerPrincipal("sionika", "other", "owner"),
            Command.model_validate(
                {
                    "operation": "CREATE",
                    "expected_revision": 0,
                    "idempotency_key": "other",
                    "create": {
                        "title": "Foreign fixture",
                        "facts": {"identity": {"manual_id": "other"}, "law": "44"},
                    },
                }
            ),
            clock=NOW,
        )
    search = call(svc, "tender_search", {"correlation_id": "t", "query": "ПОДДЕРЖКА"})
    assert search["state"] == "READBACK_PASS" and search["data"]["matched_count"] == 1
    assert search["data"]["rows"][0]["deal_id"] == d
    assert (
        call(svc, "tender_search", {"correlation_id": "t", "procedure_id": "12345"})[
            "data"
        ]["matched_count"]
        == 1
    )
    assert (
        call(svc, "tender_get", {"correlation_id": "t", "deal_id": other["deal_id"]})[
            "state"
        ]
        == "NOT_FOUND"
    )
    assert (
        call(svc, "tender_list", {"correlation_id": "t"})["data"]["matched_count"] == 1
    )
    assert (
        call(svc, "tender_get", {"correlation_id": "t", "deal_id": d})["data"]["tender"]
        == r
    )


def test_lifecycle_and_audit_no_handoff(fixture):
    svc, sessions = fixture
    d = create(svc)["deal_id"]
    assert update(svc, d, 1, "edit", "EDIT", edit={"nmc_kopecks": 6500000})["data"][
        "changed_fields"
    ] == ["nmc_kopecks"]
    assert (
        update(svc, d, 1, "stale", "EDIT", edit={"notes": "stale"})["state"]
        == "CONFLICT"
    )
    assert (
        update(
            svc,
            d,
            2,
            "submit",
            "RECORD_SUBMITTED",
            submit={"submitted_date": "2026-12-27", "offer_kopecks": 3000000},
        )["state"]
        == "COMMITTED_READBACK_PASS"
    )
    win = update(
        svc,
        d,
        3,
        "win",
        "RECORD_OUTCOME",
        outcome={"owner_outcome": "WON", "award_kopecks": 3000000},
    )
    assert win["data"]["tender"]["owner_outcome"] == "WON"
    assert count(sessions, OwnerContractHandoff) == 0
    assert (
        call(
            svc,
            "tender_archive",
            {
                "correlation_id": "a",
                "deal_id": d,
                "expected_revision": 4,
                "idempotency_key": "a",
                "correction_reason": "owner archive",
            },
        )["state"]
        == "COMMITTED_READBACK_PASS"
    )
    assert (
        call(svc, "tender_list", {"correlation_id": "t"})["data"]["matched_count"] == 0
    )
    assert (
        call(svc, "tender_list", {"correlation_id": "t", "include_archived": True})[
            "data"
        ]["matched_count"]
        == 1
    )
    assert (
        call(
            svc,
            "tender_restore",
            {
                "correlation_id": "r",
                "deal_id": d,
                "expected_revision": 5,
                "idempotency_key": "r",
                "correction_reason": "owner restored",
            },
        )["state"]
        == "COMMITTED_READBACK_PASS"
    )
    hist = call(svc, "tender_history", {"correlation_id": "t", "deal_id": d})
    assert [x["revision"] for x in hist["data"]["registry"]] == [6, 5, 4, 3, 2, 1]
    assert count(sessions, Deal) == 1


def test_denials_no_fake_source_or_prepare(fixture):
    svc, sessions = fixture
    req = create_request()
    assert call(svc, "tender_create", req, grant=False)["state"] == "DENIED"
    assert call(svc, "tender_create", req, principal=READ)["state"] == "DENIED"
    assert (
        call(svc, "tender_list", {"correlation_id": "x", "organization_id": "sionika"})[
            "state"
        ]
        == "INVALID_REQUEST"
    )
    req["facts"]["identity"] = {
        "authority_id": "eis",
        "namespace": "44-notice",
        "native_id": "12345",
        "lot_confirmed": True,
    }
    assert call(svc, "tender_create", req)["state"] == "DENIED"
    assert count(sessions, Deal) == 0
    d = create(svc)["deal_id"]
    assert (
        update(svc, d, 1, "prepare", "REQUEST_AWM_PREPARE")["state"]
        == "INVALID_REQUEST"
    )
    assert count(sessions, OwnerContractHandoff) == 0
    assert len(tool_catalog()) == 13


def analysis_command(
    d, key, revision=0, field="domain.required", value=False, item=None
):
    return {
        "correlation_id": "analyse",
        "expected_registry_revision": 1,
        "command": {
            "deal_id": d,
            "expected_revision": revision,
            "idempotency_key": key,
            "operation": "SET_OVERRIDE",
            "field_id": field,
            "item_id": item,
            "fact": {"state": "KNOWN", "value": value},
            "reason": "Owner fixture fact",
        },
    }


def test_analysis_all_catalog_fields_and_filter(fixture):
    svc, sessions = fixture
    d = create(svc)["deal_id"]
    v = call(svc, "tender_analysis_get", {"correlation_id": "t", "deal_id": d})
    assert v["state"] == "READBACK_PASS" and len(v["data"]["catalog"]["fields"]) == 145
    assert v["data"]["analysis"]["analysis_revision"] == 0
    request = analysis_command(d, "domain")
    result = call(svc, "tender_analysis_update", request)
    assert result["state"] == "COMMITTED_READBACK_PASS", result
    fields = result["data"]["analysis"]["fields"]
    field = next(f for f in fields if f["field_id"] == "domain.required")
    assert (
        field["effective"]["state"] == "KNOWN" and field["effective"]["value"] is False
    )
    repeat = call(svc, "tender_analysis_update", request)
    assert repeat["data"]["replayed"] and repeat["data"]["committed_revision"] == 1
    filtered = call(
        svc,
        "tender_search",
        {
            "correlation_id": "t",
            "analysis_filter": {
                "criteria": [
                    {"field_id": "domain.required", "operator": "EQ", "value": False}
                ]
            },
        },
    )
    assert (
        filtered["data"]["matched_count"] == 1
        and filtered["data"]["rows"][0]["deal_id"] == d
    )
    stale = analysis_command(d, "stale", value=True)
    assert call(svc, "tender_analysis_update", stale)["state"] == "CONFLICT"
    assert count(sessions, OwnerTenderAnalysisEvent) == 1
    invalid = analysis_command(
        d, "bad", revision=1, field="decision.owner_outcome", value="WON"
    )
    assert call(svc, "tender_analysis_update", invalid)["state"] == "DENIED"


def test_qualified_prefill_atomic_and_override_preserved(fixture):
    svc, sessions = fixture
    d = create(svc)["deal_id"]
    assert (
        call(svc, "tender_analysis_update", analysis_command(d, "domain"))["state"]
        == "COMMITTED_READBACK_PASS"
    )
    ref = "a" * 64
    obs = "2026-12-28T08:00:00Z"
    a = {
        "assertion_id": "fixture-assertion",
        "origin": "INFERRED",
        "state": "KNOWN",
        "value": True,
        "verification": "UNVERIFIED",
        "source_revision": ref,
        "observed_at_utc": obs,
        "evidence_refs": [
            {
                "kind": "DERIVATION",
                "ref_id": "fixture-derivation",
                "observed_at_utc": obs,
                "derivation_rule": "fixture-rule",
                "parent_assertion_ids": ["fixture-parent"],
            }
        ],
    }
    prepared = {
        "catalog_sha256": svc.catalog.sha256,
        "catalog_version": svc.catalog.version,
        "source_revision": ref,
        "extraction_candidates": [
            {"field_id": "domain.required", "item_id": None, "assertions": [a]}
        ],
    }
    pin = derivation_parent_admission_digest(
        organization_id="arvectum",
        deal_id=d,
        field_id="domain.required",
        item_id=None,
        child_assertion_id="fixture-assertion",
        parent_assertion_id="fixture-parent",
    )
    principal = ExtractionPrincipal(
        "arvectum",
        "fixture-extractor",
        admitted_derivation_parent_pins=frozenset({pin}),
    )
    src = cs._sha(prepared)
    request = {
        "correlation_id": "p",
        "deal_id": d,
        "expected_revision": 1,
        "expected_registry_revision": 1,
        "prepared_evidence_ref": src,
        "idempotency_key": cs.prefill_idempotency_key(d, src, 1, 1),
    }
    assert call(svc, "tender_analysis_prefill", request)["state"] == "DENIED"
    svc.resolve_prefill = lambda *_: cs.QualifiedPrefill(
        "arvectum", d, prepared, principal
    )
    r = call(svc, "tender_analysis_prefill", request)
    assert r["state"] == "COMMITTED_READBACK_PASS", r
    field = next(
        f for f in r["data"]["analysis"]["fields"] if f["field_id"] == "domain.required"
    )
    assert (
        field["effective"]["origin"] == "OWNER" and field["effective"]["value"] is False
    )
    assert field["extracted"][0]["origin"] == "INFERRED"
    assert call(svc, "tender_analysis_prefill", request)["data"]["replayed"] is True
    altered = deepcopy(request)
    altered["prepared_evidence_ref"] = "b" * 64
    assert call(svc, "tender_analysis_prefill", altered)["state"] == "INVALID_REQUEST"
    assert count(sessions, OwnerTenderAnalysisEvent) == 2


def test_commit_readback_uncertainty_not_retried(fixture, monkeypatch):
    svc, sessions = fixture

    def unavailable(*_):
        raise RuntimeError("synthetic secret")

    monkeypatch.setattr(cs, "_readback", unavailable)
    result = call(svc, "tender_create", create_request())
    assert result[
        "state"
    ] == "HOLD_RECONCILE_NO_REPLAY" and "synthetic secret" not in str(result)
    assert count(sessions, Deal) == 1


def test_semantic_invalid_retains_safe_correlation(fixture):
    svc, _ = fixture
    req = create_request()
    req["expected_revision"] = 1
    r = call(svc, "tender_create", req)
    assert r["state"] == "INVALID_REQUEST" and r["correlation_id"] == "trace"
    req["correlation_id"] = "unsafe\n"
    assert call(svc, "tender_create", req)["correlation_id"] is None


def test_existing_domain_surface_uses_same_number_guard(fixture):
    svc, sessions = fixture
    r = create(svc)
    # An ordinary AMC/domain create cannot register the same reported number
    # under a different manually chosen key.
    from src.modules.owner_manual_register.service import RegisterConflict

    with pytest.raises(RegisterConflict), sessions() as session, session.begin():
        apply_owner_command(
            session,
            OwnerPrincipal("arvectum", "owner-fixture", "owner"),
            Command.model_validate(
                {
                    "operation": "CREATE",
                    "expected_revision": 0,
                    "idempotency_key": "other-surface",
                    "create": {
                        "title": "Different title",
                        "facts": {
                            "identity": {"manual_id": "other"},
                            "law": "44",
                            "reported_procedure_id": r["reported_procedure_id"],
                        },
                    },
                }
            ),
            clock=NOW,
        )
    assert count(sessions, Deal) == 1


def test_replay_even_after_canonical_update_and_proof_unavailable(fixture):
    svc, sessions = fixture
    req = create_request()
    req["facts"]["identity"] = {
        "authority_id": "eis",
        "namespace": "44-notice",
        "native_id": "12345",
        "lot_confirmed": True,
    }
    svc.authorize_source_identity = lambda *_: True
    first = call(svc, "tender_create", req)
    assert first["state"] == "COMMITTED_READBACK_PASS"
    d = first["data"]["deal_id"]
    svc.authorize_source_identity = None
    assert call(svc, "tender_create", req)["data"]["replayed"] is True
    analysis_req = analysis_command(d, "override")
    assert (
        call(svc, "tender_analysis_update", analysis_req)["state"]
        == "COMMITTED_READBACK_PASS"
    )
    assert (
        update(svc, d, 1, "edit", "EDIT", edit={"notes": "changed"})["state"]
        == "COMMITTED_READBACK_PASS"
    )
    replay = call(svc, "tender_analysis_update", analysis_req)
    assert replay["state"] == "COMMITTED_READBACK_PASS" and replay["data"]["replayed"]
    assert replay["data"]["analysis"]["registry_revision"] == 2
    different = deepcopy(analysis_req)
    different["expected_registry_revision"] = 2
    assert call(svc, "tender_analysis_update", different)["state"] == "CONFLICT"
    assert count(sessions, OwnerTenderAnalysisEvent) == 1


def test_search_distinguishes_pending_submission_and_full_sort(fixture):
    svc, _ = fixture
    d = create(svc)["deal_id"]
    second = create_request("second", "23456", "Другой")
    second["facts"]["nmc_kopecks"] = 1000000
    s = call(svc, "tender_create", second)["data"]["deal_id"]
    assert (
        update(svc, d, 1, "submitted", "RECORD_SUBMITTED", submit={})["state"]
        == "COMMITTED_READBACK_PASS"
    )
    response = call(
        svc,
        "tender_search",
        {"correlation_id": "t", "submitted": True, "owner_outcome": "PENDING"},
    )
    assert [x["deal_id"] for x in response["data"]["rows"]] == [d]
    listing = {"correlation_id": "t", "sort_by": "nmc_kopecks", "limit": 1}
    page = call(svc, "tender_list", listing)["data"]
    assert [x["deal_id"] for x in page["rows"]] == [s]
    listing["after_deal_id"] = page["next_after_deal_id"]
    assert [
        x["deal_id"] for x in call(svc, "tender_list", listing)["data"]["rows"]
    ] == [d]


class _QualifiedTestLines:
    def qualify_lines(self, law, proc, revision, now):
        assert (law, proc, revision) == ("44", "12345", "a" * 64)
        return {
            ("doc1", "p:1", "b" * 64): {
                "kind": "SOURCE_DOCUMENT",
                "artifact_sha256": "c" * 64,
                "locator": "p:1",
                "source_revision": revision,
                "observed_at_utc": "2026-12-28T08:00:00Z",
            },
            ("doc1", "p:2", "d" * 64): {
                "kind": "SOURCE_DOCUMENT",
                "artifact_sha256": "c" * 64,
                "locator": "p:2",
                "source_revision": revision,
                "observed_at_utc": "2026-12-28T08:00:00Z",
            },
        }


def _interpretation(deal_id, expected=0):
    return {
        "correlation_id": "interpretation",
        "deal_id": deal_id,
        "expected_revision": expected,
        "expected_registry_revision": 1,
        "idempotency_key": "interpreted-once",
        "interpretation": {
            "law": "44",
            "procedure_id": "12345",
            "source_revision": "a" * 64,
            "evidence_table": {
                "x": {"document_id": "doc1", "locator": "p:1", "text_sha256": "b" * 64},
                "y": {"document_id": "doc1", "locator": "p:2", "text_sha256": "d" * 64},
            },
            "candidates": [
                {
                    "field_id": "domain.required",
                    "fact": {"state": "KNOWN", "value": False},
                    "evidence_ids": ["x"],
                    "note": "Independent synthetic inference",
                },
                {
                    "field_id": "requirement_item.description",
                    "fact": {"state": "KNOWN", "value": "Fixture requirement"},
                    "evidence_ids": ["y"],
                    "occurrence_evidence_id": "y",
                    "note": "Synthetic source occurrence",
                },
                {
                    "field_id": "requirement_item.kind",
                    "fact": {"state": "KNOWN", "value": "TECHNICAL"},
                    "evidence_ids": ["y"],
                    "occurrence_evidence_id": "y",
                    "note": "Independent classification",
                },
            ],
        },
    }


def test_structured_interpretation_exact_source_atomic_and_replay(fixture):
    svc, sessions = fixture
    d = create(svc)["deal_id"]
    svc.source_documents = _QualifiedTestLines()
    assert (
        call(svc, "tender_analysis_update", analysis_command(d, "domain", value=True))[
            "state"
        ]
        == "COMMITTED_READBACK_PASS"
    )
    req = _interpretation(d, expected=1)
    r = call(svc, "tender_analysis_prefill", req)
    assert r["state"] == "COMMITTED_READBACK_PASS", r
    assert r["data"]["committed_revision"] == 4 and len(r["data"]["event_ids"]) == 3
    fields = r["data"]["analysis"]["fields"]
    domain = next(f for f in fields if f["field_id"] == "domain.required")
    assert (
        domain["effective"]["origin"] == "OWNER"
        and domain["effective"]["value"] is True
    )
    assert (
        domain["extracted"][0]["origin"] == "INFERRED"
        and domain["extracted"][0]["verification"] == "UNVERIFIED"
    )
    assert domain["extracted"][0]["evidence_refs"][0]["artifact_sha256"] == "c" * 64
    items = [
        f
        for f in fields
        if f["field_id"].startswith("requirement_item.") and f["extracted"]
    ]
    assert (
        len(items) == 2
        and items[0]["item_id"] == items[1]["item_id"]
        and items[0]["item_id"].startswith("src:")
    )
    assert (
        update(svc, d, 1, "owner-edit", "EDIT", edit={"notes": "owner updated"})[
            "state"
        ]
        == "COMMITTED_READBACK_PASS"
    )
    svc.source_documents = None
    replay = call(svc, "tender_analysis_prefill", req)
    assert (
        replay["state"] == "COMMITTED_READBACK_PASS"
        and replay["data"]["event_ids"] == r["data"]["event_ids"]
    )
    assert (
        replay["data"]["replayed"] is True
        and replay["data"]["analysis"]["registry_revision"] == 2
    )
    altered = deepcopy(req)
    altered["interpretation"]["candidates"][0]["fact"]["value"] = True
    assert call(svc, "tender_analysis_prefill", altered)["state"] == "CONFLICT"
    assert count(sessions, OwnerTenderAnalysisEvent) == 4


def test_structured_interpretation_bad_evidence_and_fake_grant_fail_closed(fixture):
    svc, sessions = fixture
    d = create(svc)["deal_id"]
    svc.source_documents = _QualifiedTestLines()
    req = _interpretation(d)
    bad = deepcopy(req)
    bad["interpretation"]["evidence_table"]["y"]["text_sha256"] = "f" * 64
    assert call(svc, "tender_analysis_prefill", bad)["state"] == "DENIED"
    wrong = deepcopy(req)
    wrong["interpretation"]["procedure_id"] = "different"
    assert call(svc, "tender_analysis_prefill", wrong)["state"] == "DENIED"
    fake = deepcopy(req)
    fake["interpretation"]["candidates"][0]["verification"] = "VERIFIED"
    assert call(svc, "tender_analysis_prefill", fake)["state"] == "INVALID_REQUEST"
    canonical = deepcopy(req)
    canonical["interpretation"]["candidates"][0]["field_id"] = "decision.owner_outcome"
    canonical["interpretation"]["candidates"][0]["fact"]["value"] = "WON"
    assert call(svc, "tender_analysis_prefill", canonical)["state"] == "DENIED"
    assert (
        count(sessions, OwnerTenderAnalysisEvent) == 0
        and count(sessions, OwnerContractHandoff) == 0
    )


def test_procedure_only_interpretation_cannot_claim_native_lot_or_other_org(fixture):
    svc, sessions = fixture
    req = create_request()
    req["facts"]["identity"] = {
        "authority_id": "eis",
        "namespace": "44-notice",
        "native_id": "12345",
        "lot_id": "specific-lot",
        "lot_confirmed": True,
    }
    svc.authorize_source_identity = lambda *_: True
    r = call(svc, "tender_create", req)
    assert r["state"] == "COMMITTED_READBACK_PASS"
    svc.source_documents = _QualifiedTestLines()
    assert (
        call(svc, "tender_analysis_prefill", _interpretation(r["data"]["deal_id"]))[
            "state"
        ]
        == "DENIED"
    )
    other = cs.ChatTenderService(
        binding=cs.OwnerBinding("fixture-subject", "sionika", "other"),
        session_factory=sessions,
        catalog_raw=CAT,
        clock=lambda: NOW,
        authorize_write=svc.authorize_write,
        source_documents=_QualifiedTestLines(),
    )
    d = create(other)["deal_id"]
    assert (
        call(other, "tender_analysis_prefill", _interpretation(d))["state"] == "DENIED"
    )
    assert count(sessions, OwnerTenderAnalysisEvent) == 0


def test_reported_manual_lot_not_admitted_for_procedure_wide_interpretation(fixture):
    svc, sessions = fixture
    req = create_request()
    req["facts"]["reported_lot"] = "owner-reported lot"
    r = call(svc, "tender_create", req)
    assert r["state"] == "COMMITTED_READBACK_PASS"
    svc.source_documents = _QualifiedTestLines()
    assert (
        call(svc, "tender_analysis_prefill", _interpretation(r["data"]["deal_id"]))[
            "state"
        ]
        == "DENIED"
    )
    assert count(sessions, OwnerTenderAnalysisEvent) == 0
