"""Isolated current chat + append-only catalog + immutable old receipt tests."""

from copy import deepcopy

import pytest
from sqlalchemy import select
from sqlalchemy import update as sa_update

from src.modules.owner_manual_register import chat_service as cs
from src.modules.owner_manual_register.analysis_catalog import CATALOG_V12_PATH
from src.modules.owner_manual_register.analysis_models import (
    OwnerTenderAnalysis,
    OwnerTenderAnalysisEvent,
)
from src.modules.owner_manual_register.analysis_prefill_batch import command_payloads
from src.modules.owner_manual_register.analysis_schemas import AnalysisCommand
from src.modules.owner_manual_register.analysis_service import (
    ExtractionPrincipal,
    apply_analysis_command,
    derivation_parent_admission_digest,
)
from src.modules.owner_manual_register.models import OwnerManualTender
from tests.test_owner_chat_service import (
    NOW,
    _interpretation,
    _QualifiedTestLines,
    analysis_command,
    call,
    count,
    create,
    update,
)
from tests.test_owner_chat_service import fixture as _fixture
from tests.test_owner_rank_result import PRICE, RANK

fixture = _fixture


def switch(svc, sessions):
    with sessions.begin() as s:
        s.execute(
            sa_update(OwnerTenderAnalysis).values(
                catalog_sha256="f170c8005753ee845edc63ae3f0d5212eedcec42be4077d55834f83ef00432a0"
            )
        )
    return cs.ChatTenderService(
        binding=svc.binding,
        session_factory=sessions,
        catalog_raw=CATALOG_V12_PATH.read_bytes(),
        clock=svc.clock,
        authorize_write=svc.authorize_write,
        resolve_prefill=svc.resolve_prefill,
    )


def events(sessions):
    with sessions() as s:
        return [
            (r.event_id, r.request_sha256, deepcopy(r.request), deepcopy(r.result))
            for r in s.scalars(
                select(OwnerTenderAnalysisEvent).order_by(
                    OwnerTenderAnalysisEvent.revision
                )
            )
        ]


def test_direct_and_structured_old_receipts_current_readback(fixture):
    svc, sessions = fixture
    d = create(svc)["deal_id"]
    req = analysis_command(d, "old-owner-override", value=True)
    first = call(svc, "tender_analysis_update", req)
    assert first["state"] == "COMMITTED_READBACK_PASS"
    svc.source_documents = _QualifiedTestLines()
    batch = _interpretation(d, expected=1)
    old_batch = call(svc, "tender_analysis_prefill", batch)
    assert old_batch["state"] == "COMMITTED_READBACK_PASS"
    new = switch(svc, sessions)
    before = events(sessions)
    replay = call(new, "tender_analysis_update", req)
    assert (
        replay["state"] == "COMMITTED_READBACK_PASS"
        and replay["data"]["event_ids"] == first["data"]["event_ids"]
        and replay["data"]["replayed"]
    )
    old = call(new, "tender_analysis_prefill", batch)
    assert (
        old["state"] == "COMMITTED_READBACK_PASS"
        and old["data"]["event_ids"] == old_batch["data"]["event_ids"]
        and old["data"]["replayed"]
    )
    assert (
        len(new.catalog.fields) == 175
        and old["data"]["analysis"]["catalog_version"] == "1.2.0"
    )
    bad = deepcopy(req)
    bad["expected_registry_revision"] = 2
    assert call(new, "tender_analysis_update", bad)["state"] == "CONFLICT"
    altered = deepcopy(batch)
    altered["interpretation"]["candidates"][0]["fact"]["value"] = True
    assert call(new, "tender_analysis_prefill", altered)["state"] == "CONFLICT"
    assert events(sessions) == before


def make_plan(svc, d):
    rev = "a" * 64
    at = "2026-12-28T08:00:00Z"
    rows = []
    parents = set()
    for i, fid in enumerate(("domain.required", "hosting.required")):
        aid = f"fixture-a{i}"
        parent = f"fixture-p{i}"
        a = {
            "assertion_id": aid,
            "origin": "INFERRED",
            "state": "KNOWN",
            "value": True,
            "verification": "UNVERIFIED",
            "source_revision": rev,
            "observed_at_utc": at,
            "evidence_refs": [
                {
                    "kind": "DERIVATION",
                    "ref_id": f"fixture-d{i}",
                    "observed_at_utc": at,
                    "derivation_rule": "fixture",
                    "parent_assertion_ids": [parent],
                }
            ],
        }
        rows.append({"field_id": fid, "item_id": None, "assertions": [a]})
        parents.add(
            derivation_parent_admission_digest(
                organization_id="arvectum",
                deal_id=d,
                field_id=fid,
                item_id=None,
                child_assertion_id=aid,
                parent_assertion_id=parent,
            )
        )
    prepared = {
        "catalog_sha256": svc.catalog.sha256,
        "catalog_version": svc.catalog.version,
        "source_revision": rev,
        "extraction_candidates": rows,
    }
    pin = cs._sha(prepared)
    principal = ExtractionPrincipal(
        "arvectum",
        "fixture-extractor",
        admitted_derivation_parent_pins=frozenset(parents),
    )
    req = {
        "correlation_id": "p",
        "deal_id": d,
        "expected_revision": 1,
        "expected_registry_revision": 1,
        "prepared_evidence_ref": pin,
        "idempotency_key": cs.prefill_idempotency_key(d, pin, 1, 1),
    }
    svc.resolve_prefill = lambda *_: cs.QualifiedPrefill(
        "arvectum", d, prepared, principal
    )
    return prepared, principal, req


@pytest.mark.parametrize("prior_mode", ["all", "one", "none"])
def test_legacy_qualified_plan_only_exact_complete_replay(fixture, prior_mode):
    svc, sessions = fixture
    d = create(svc)["deal_id"]
    owner = analysis_command(d, "owner", value=False)
    assert (
        call(svc, "tender_analysis_update", owner)["state"] == "COMMITTED_READBACK_PASS"
    )
    prepared, principal, req = make_plan(svc, d)
    old = None
    if prior_mode == "all":
        old = call(svc, "tender_analysis_prefill", req)
        assert old["state"] == "COMMITTED_READBACK_PASS"
    elif prior_mode == "one":
        p = command_payloads(
            prepared,
            catalog_raw=svc.catalog_raw,
            organization_id="arvectum",
            deal_id=d,
            batch_id=req["idempotency_key"],
            expected_revision=1,
        )[0]
        with sessions.begin() as s:
            apply_analysis_command(
                s,
                principal,
                AnalysisCommand.model_validate(p),
                catalog=svc.catalog,
                clock=NOW,
            )
    new = switch(svc, sessions)
    before = events(sessions)
    result = call(new, "tender_analysis_prefill", req)
    if prior_mode == "all":
        assert (
            result["state"] == "COMMITTED_READBACK_PASS"
            and result["data"]["event_ids"] == old["data"]["event_ids"]
            and result["data"]["replayed"]
        )
        domain = next(
            f
            for f in result["data"]["analysis"]["fields"]
            if f["field_id"] == "domain.required"
        )
        assert (
            domain["effective"]["origin"] == "OWNER"
            and domain["effective"]["value"] is False
        )
        assert domain["extracted"][0]["verification"] == "UNVERIFIED"
    else:
        assert result["state"] == "CONFLICT"
    assert events(sessions) == before


def test_canonical_rank_price_evidence_precision_and_no_award(fixture):
    svc, sessions = fixture
    d = create(svc)["deal_id"]
    new = switch(svc, sessions)

    def get():
        v = call(new, "tender_analysis_get", {"correlation_id": "read", "deal_id": d})
        assert v["state"] == "READBACK_PASS"
        return {f["field_id"]: f for f in v["data"]["analysis"]["fields"]}

    assert get()["decision.owner_place"]["effective"]["state"] == "UNKNOWN"
    assert (
        update(
            new,
            d,
            1,
            "submit",
            "RECORD_SUBMITTED",
            submit={"submitted_date": "2026-12-15", "offer_kopecks": 3000000},
        )["state"]
        == "COMMITTED_READBACK_PASS"
    )
    assert (
        update(
            new,
            d,
            2,
            "rank",
            "RECORD_RANKING",
            correction_reason="fixture reported ranking",
            ranking={
                "owner_place": 1,
                "owner_place_evidence": RANK,
                "competitor_winner_kopecks": 1800000,
                "competitor_winner_evidence": PRICE,
            },
        )["state"]
        == "COMMITTED_READBACK_PASS"
    )
    f = get()
    rank = f["decision.owner_place"]
    price = f["economics.competitor_winner_price"]
    assert rank["effective"]["value"] == 1 and price["effective"]["value"] == {
        "minor": 1800000,
        "currency": "RUB",
    }
    for r, e in ((rank, RANK), (price, PRICE)):
        assert (
            r["effective"]["origin"] == "OWNER"
            and r["effective"]["verification"] == "UNVERIFIED"
            and r["effective"]["review_required"]
        )
        assert (
            r["effective"]["as_of_utc"] is None
            and r["canonical_evidence"]["result_date"] == e["result_date"]
        )
        assert r["canonical_evidence_state"] == "OWNER_ATTESTED_NOT_VERIFIED"
    assert f["economics.award"]["effective"]["state"] == "UNKNOWN"
    assert f["decision.owner_outcome"]["effective"]["value"] == "PENDING"
    assert count(sessions, OwnerTenderAnalysisEvent) == 0
    # Corrupt synthetic old row only: partial/missing attestation must not be a known value.
    with sessions.begin() as s:
        row = s.scalar(select(OwnerManualTender).where(OwnerManualTender.deal_id == d))
        facts = deepcopy(row.facts)
        facts["owner_place_evidence"] = None
        row.facts = facts
    assert get()["decision.owner_place"]["effective"]["state"] == "UNKNOWN"
    # Mixed precision contradiction in a corrupted synthetic stored rank also
    # remains neutral, without hiding independently attested competitor price.
    with sessions.begin() as s:
        row = s.scalar(select(OwnerManualTender).where(OwnerManualTender.deal_id == d))
        facts = deepcopy(row.facts)
        facts["owner_place_evidence"] = {
            **RANK,
            "result_date": None,
            "result_at_utc": "2026-12-10T00:00:00Z",
        }
        row.facts = facts
    fields = get()
    assert fields["decision.owner_place"]["effective"]["state"] == "UNKNOWN"
    assert fields["economics.competitor_winner_price"]["effective"]["value"] == {
        "minor": 1800000,
        "currency": "RUB",
    }
