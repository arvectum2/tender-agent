import hashlib
from dataclasses import replace

import pytest

from src.modules.owner_manual_register.analysis_coverage import project_review
from src.modules.owner_manual_register.analysis_schemas import FactValue
from src.modules.owner_manual_register.chat_service import _json_bytes
from src.modules.owner_manual_register.positive_review_custody import (
    PositiveReviewRecord,
    PositiveReviewResolver,
)
from src.modules.owner_manual_register.service import OwnerPrincipal
from tests.test_owner_analysis_coverage import CATALOG, NOW, OWNER, target
from tests.test_owner_chat_service import fixture as chat_fixture  # noqa: F401
from tests.test_owner_coverage_stream import stream as coverage_fixture  # noqa: F401

KEY = ("doc", "p:1", "f" * 64)
REV = "b" * 64
INDEX = {
    KEY: {
        "kind": "SOURCE_DOCUMENT",
        "artifact_sha256": "a" * 64,
        "locator": "p:1",
        "source_revision": REV,
        "observed_at_utc": NOW.isoformat(),
    }
}


def record(fact, state):
    return PositiveReviewRecord(
        schema="ta.owner-positive-review/1",
        target=target(fact),
        law="44",
        procedure_id="1" * 19,
        source_revision=REV,
        source_admission_sha256="a" * 64,
        field_review_plan_sha256="b" * 64,
        mapping_review_sha256="c" * 64,
        independent_acceptance_sha256="d" * 64,
        owner_authorization_sha256="e" * 64,
        state=state,
        fact=fact,
        reviewed_at_utc=NOW.isoformat(),
        source_refs=[{"document_id": KEY[0], "locator": KEY[1], "text_sha256": KEY[2]}],
        condition_summary="Условие указано, значение не установлено."
        if state == "QUALIFIED_CONDITION_FOUND"
        else None,
    )


def custody(tmp_path, r):
    root = tmp_path.resolve()
    root.chmod(0o700)
    raw = _json_bytes(r.model_dump(mode="json", by_alias=True)) + b"\n"
    digest = hashlib.sha256(raw).hexdigest()
    f = root / (digest + ".json")
    f.write_bytes(raw)
    f.chmod(0o600)
    flags = {"admit": True, "current": True}
    resolver = PositiveReviewResolver(
        OWNER,
        root,
        (digest,),
        lambda owner, item, pin, now: flags["admit"] and item == r and pin == digest,
        lambda owner, t, rev, now: INDEX if rev == REV else {},
        lambda *args: flags["current"],
        lambda: NOW,
    )
    return resolver, digest, flags, f


@pytest.mark.parametrize(
    "fact,state,provenance",
    [
        (
            FactValue(state="KNOWN", value=False),
            "REVIEWED_FOUND",
            "DIRECT_DOCUMENT_STATEMENT",
        ),
        (
            FactValue(state="NOT_APPLICABLE"),
            "REVIEWED_FOUND",
            "DIRECT_DOCUMENT_STATEMENT",
        ),
        (
            FactValue(state="UNKNOWN"),
            "QUALIFIED_CONDITION_FOUND",
            "SOURCE_LINKED_UNCLASSIFIED",
        ),
    ],
)
def test_positive_exact_receipt_no_promotion(tmp_path, fact, state, provenance):
    r = record(fact, state)
    resolver, digest, *_ = custody(tmp_path, r)
    proof = resolver.resolve_review(OWNER, r.target, digest, NOW)
    assert resolver.verify_receipt(proof)
    assert (
        proof.packet_inventory_complete is False
        and proof.required_packet_complete is False
    )
    c, p = project_review(
        owner=OWNER,
        target=r.target,
        fact=fact,
        catalog=CATALOG,
        trusted_review=proof,
        now=NOW,
        verify_receipt=resolver.verify_receipt,
        qualify_refs=resolver.qualify_refs,
    )
    assert (
        c.state == state
        and p.state == provenance
        and p.legal_current_status == "UNVERIFIED"
    )
    assert c.condition_summary == r.condition_summary
    assert p.owner_review == "UNRECORDED"


def test_revocation_tamper_no_mint(tmp_path):
    r = record(FactValue(state="KNOWN", value=False), "REVIEWED_FOUND")
    resolver, digest, flags, path = custody(tmp_path, r)
    flags["admit"] = False
    with pytest.raises(PermissionError):
        resolver.resolve_review(OWNER, r.target, digest, NOW)
    flags["admit"] = True
    flags["current"] = False
    with pytest.raises(PermissionError):
        resolver.resolve_review(OWNER, r.target, digest, NOW)
    flags["current"] = True
    for owner, t, pin in (
        (OwnerPrincipal("sionika", "fixture-owner", "owner"), r.target, digest),
        (OWNER, r.target.model_copy(update={"analysis_revision": 10}), digest),
        (OWNER, r.target, "f" * 64),
    ):
        with pytest.raises(PermissionError):
            resolver.resolve_review(owner, t, pin, NOW)
    path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises((PermissionError, ValueError)):
        resolver.resolve_review(OWNER, r.target, digest, NOW)


def test_unadmitted_line_and_negative_scope(tmp_path):
    r = record(FactValue(state="UNKNOWN"), "QUALIFIED_CONDITION_FOUND")
    resolver, digest, *_ = custody(tmp_path, r)
    resolver = replace(resolver, source_index=lambda *_: {})
    with pytest.raises(PermissionError):
        resolver.resolve_review(OWNER, r.target, digest, NOW)
    for updates in (
        {"state": "REVIEWED_NOT_FOUND"},
        {"fact": {"state": "KNOWN", "value": False}},
    ):
        with pytest.raises(ValueError):
            PositiveReviewRecord.model_validate(
                {**r.model_dump(mode="json", by_alias=True), **updates}
            )


def test_positive_custody_to_real_coverage_stream(request, tmp_path):
    from src.modules.owner_manual_register import analysis_service as analysis
    from src.modules.owner_manual_register.coverage_service import (
        CoverageCommand,
        _field_target,
        apply_coverage_review,
        get_analysis_with_coverage,
    )

    stream = request.getfixturevalue("coverage_fixture")
    base, sessions, deal, *_ = stream
    # Existing fixture has an authenticated owner actor (distinct from pure tests).
    owner = OwnerPrincipal("arvectum", "owner-fixture", "owner")
    with sessions() as se:
        snap = analysis.get_analysis(se, owner, deal, catalog=base.catalog)
        t, f = _field_target(
            owner,
            snap,
            next(x for x in snap["fields"] if x["field_id"] == "domain.required"),
        )
    draft = record(f, "QUALIFIED_CONDITION_FOUND")
    r = PositiveReviewRecord.model_validate(
        {
            **draft.model_dump(mode="json", by_alias=True),
            "target": t.model_dump(mode="json"),
        }
    )
    root = tmp_path.resolve()
    root.chmod(0o700)
    raw = _json_bytes(r.model_dump(mode="json", by_alias=True)) + b"\n"
    digest = hashlib.sha256(raw).hexdigest()
    path = root / (digest + ".json")
    path.write_bytes(raw)
    path.chmod(0o600)
    active = {"grant": True}
    resolver = PositiveReviewResolver(
        owner,
        root,
        (digest,),
        lambda *_: active["grant"],
        lambda *args: INDEX,
        lambda *_: True,
        lambda: NOW,
    )
    args = {
        "catalog": base.catalog,
        "now": NOW,
        "resolve_review": resolver.resolve_review,
        "verify_receipt": resolver.verify_receipt,
        "qualify_refs": resolver.qualify_refs,
        "source_current": resolver.source_current,
    }
    cmd = CoverageCommand(
        target=t,
        expected_coverage_revision=0,
        idempotency_key="positive-review",
        review_receipt_sha256=digest,
    )
    with sessions.begin() as se:
        result = apply_coverage_review(
            se, owner, cmd, authorize_review=lambda *_: True, **args
        )
    assert result["current_coverage_revision"] == 1
    with sessions() as se:
        snap = get_analysis_with_coverage(se, owner, deal, **args)
    field = next(x for x in snap["fields"] if x["field_id"] == "domain.required")
    assert field["coverage"]["state"] == "QUALIFIED_CONDITION_FOUND"
    assert field["coverage"]["condition_summary"] == r.condition_summary
    assert field["effective"]["state"] == "UNKNOWN" and snap["analysis_revision"] == 0
    active["grant"] = False
    with sessions() as se:
        snap = get_analysis_with_coverage(se, owner, deal, **args)
    assert (
        next(x for x in snap["fields"] if x["field_id"] == "domain.required")[
            "coverage"
        ]["state"]
        == "UNRECORDED"
    )
