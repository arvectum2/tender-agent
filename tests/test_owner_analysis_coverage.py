from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from src.modules.owner_manual_register.analysis_catalog import load_catalog_version
from src.modules.owner_manual_register.analysis_coverage import (
    Coverage,
    ReviewTarget,
    TrustedReview,
    project_review,
)
from src.modules.owner_manual_register.analysis_schemas import EvidenceRef, FactValue
from src.modules.owner_manual_register.chat_service import _sha
from src.modules.owner_manual_register.service import OwnerPrincipal

CATALOG = load_catalog_version("1.2.0")
NOW = datetime(2026, 1, 2, tzinfo=UTC)
OWNER = OwnerPrincipal("arvectum", "fixture-owner", "owner")
REF = EvidenceRef(
    kind="SOURCE_DOCUMENT",
    ref_id="line:fixture",
    artifact_sha256="a" * 64,
    locator="p:1",
    source_revision="b" * 64,
    observed_at_utc=NOW.isoformat(),
)


def target(fact):
    return ReviewTarget(
        organization_id="arvectum",
        actor_id="fixture-owner",
        deal_id="DL-M-fixture",
        catalog_sha256=CATALOG.sha256,
        field_id="domain.required",
        item_id=None,
        registry_revision=1,
        analysis_revision=9,
        field_updated_revision=0,
        fact_sha256=_sha(fact.model_dump(mode="json")),
    )


def proof(fact, state="REVIEWED_NOT_FOUND", **kwargs):
    return TrustedReview(
        target=target(fact),
        coverage=Coverage(
            state=state,
            source_revision="b" * 64,
            reviewed_at_utc=NOW.isoformat(),
            evidence_refs=[REF],
            scope="QUALIFIED_DOCUMENT_PACKET",
            condition_summary="Условие есть, точное значение не задано."
            if state == "QUALIFIED_CONDITION_FOUND"
            else None,
        ),
        reviewed_at=NOW,
        receipt_sha256="d" * 64,
        field_search_plan_sha256="e" * 64,
        packet_inventory_complete=True,
        all_originals_complete=True,
        required_packet_complete=True,
        extraction_complete_for_search=True,
        field_search_completed=True,
        **kwargs,
    )


def project(fact, review=None, **changes):
    return project_review(
        **{
            "owner": OWNER,
            "target": target(fact),
            "fact": fact,
            "catalog": CATALOG,
            "trusted_review": review,
            "now": NOW,
            "verify_receipt": lambda r: True,
            "qualify_refs": lambda *args: True,
            **changes,
        }
    )


def test_missing_history_not_never_reviewed_or_not_found():
    c, p = project(FactValue(state="UNKNOWN"))
    assert c.state == "UNRECORDED" and p.state == "UNRECORDED"
    fact = FactValue(state="KNOWN", value=False)
    c, p = project(fact)
    assert (
        c.state == "UNRECORDED"
        and fact.value is False
        and p.legal_current_status == "UNVERIFIED"
    )


def test_recorded_not_reviewed_separate():
    f = FactValue(state="UNKNOWN")
    r = TrustedReview(target(f), Coverage(state="NOT_REVIEWED"), NOW, "a" * 64)
    assert project(f, r)[0].state == "NOT_REVIEWED"


@pytest.mark.parametrize(
    "flag",
    [
        "packet_inventory_complete",
        "all_originals_complete",
        "required_packet_complete",
        "extraction_complete_for_search",
        "field_search_completed",
    ],
)
def test_negative_requires_complete_field_search(flag):
    f = FactValue(state="UNKNOWN")
    r = proof(f)
    assert project(f, r)[0].state == "REVIEWED_NOT_FOUND"
    with pytest.raises(PermissionError):
        project(f, replace(r, **{flag: False}))


@pytest.mark.parametrize(
    "fact",
    [
        FactValue(state="KNOWN", value=False),
        FactValue(state="KNOWN", value=0),
        FactValue(state="NOT_APPLICABLE"),
        FactValue(state="CONFLICT"),
    ],
)
def test_negative_never_overloads_semantic_state(fact):
    with pytest.raises((PermissionError, ValueError)):
        project(fact, proof(fact))


def test_direct_statement_not_legal_current_or_owner_review():
    f = FactValue(state="KNOWN", value=False)
    r = proof(
        f,
        "REVIEWED_FOUND",
        provenance="DIRECT_DOCUMENT_STATEMENT",
        mapping_or_rule_sha256="f" * 64,
    )
    c, p = project(f, r)
    assert c.state == "REVIEWED_FOUND" and p.state == "DIRECT_DOCUMENT_STATEMENT"
    assert p.source_traceability == "BOUND" and p.legal_current_status == "UNVERIFIED"
    assert p.owner_review == "UNRECORDED" and f.value is False
    with pytest.raises(PermissionError):
        project(f, replace(r, mapping_or_rule_sha256=None))
    c, p = project(
        f,
        replace(
            r, provenance="SOURCE_LINKED_UNCLASSIFIED", mapping_or_rule_sha256=None
        ),
    )
    assert p.state == "SOURCE_LINKED_UNCLASSIFIED"


def test_derived_needs_rule_and_parents():
    f = FactValue(state="KNOWN", value=False)
    r = proof(
        f,
        "REVIEWED_FOUND",
        provenance="ANALYTIC_DERIVATION",
        mapping_or_rule_sha256="f" * 64,
        qualified_parent_assertion_ids=("a1", "a2"),
    )
    assert project(f, r)[1].state == "ANALYTIC_DERIVATION"
    with pytest.raises(PermissionError):
        project(f, replace(r, qualified_parent_assertion_ids=("a1", "a1")))


def test_exact_targets_receipt_evidence_and_clock():
    f = FactValue(state="UNKNOWN")
    r = proof(f)
    for changes in (
        {"owner": OwnerPrincipal("sionika", "fixture-owner", "owner")},
        {"target": target(f).model_copy(update={"item_id": "foreign"})},
        {"target": target(f).model_copy(update={"analysis_revision": 10})},
        {"verify_receipt": lambda _r: False},
        {"qualify_refs": lambda *_: False},
        {"now": NOW - timedelta(seconds=1)},
    ):
        with pytest.raises(PermissionError):
            project(f, r, **changes)


def test_explicit_not_applicable_is_found_not_negative():
    f = FactValue(state="NOT_APPLICABLE")
    r = proof(
        f,
        "REVIEWED_FOUND",
        provenance="DIRECT_DOCUMENT_STATEMENT",
        mapping_or_rule_sha256="f" * 64,
    )
    c, p = project(f, r)
    assert c.state == "REVIEWED_FOUND" and p.state == "DIRECT_DOCUMENT_STATEMENT"
    with pytest.raises(PermissionError):
        project(f, replace(r, provenance="SOURCE_LINKED_UNCLASSIFIED"))


def test_explicit_condition_found_without_scalar():
    f = FactValue(state="UNKNOWN")
    r = proof(
        f,
        "QUALIFIED_CONDITION_FOUND",
        provenance="SOURCE_LINKED_UNCLASSIFIED",
        mapping_or_rule_sha256="f" * 64,
    )
    c, p = project(f, r)
    assert c.state == "QUALIFIED_CONDITION_FOUND" and f.state == "UNKNOWN"
    assert p.state == "SOURCE_LINKED_UNCLASSIFIED"
    with pytest.raises(PermissionError):
        project(f, replace(r, mapping_or_rule_sha256=None))
    with pytest.raises(PermissionError):
        project(f, replace(r, field_search_completed=False))


def test_exact_source_line_traceability_not_interpretation():
    from src.modules.owner_manual_register.analysis_coverage import (
        exact_line_ref_verifier,
    )

    key = ("doc", "p:1", "f" * 64)
    rev = "b" * 64
    row = {
        "kind": "SOURCE_DOCUMENT",
        "artifact_sha256": "a" * 64,
        "locator": "p:1",
        "source_revision": rev,
        "observed_at_utc": NOW.isoformat(),
    }
    ref = EvidenceRef.model_validate({**row, "ref_id": "line:" + _sha([rev, *key])})
    verify = exact_line_ref_verifier({key: row}, rev)
    assert verify((ref,))
    assert not verify((ref.model_copy(update={"artifact_sha256": "d" * 64}),))
    assert not verify((ref.model_copy(update={"ref_id": "line:other"}),))
    assert not verify(())


def test_condition_summary_is_plain_separate_metadata():
    f = FactValue(state="UNKNOWN")
    r = proof(
        f,
        "QUALIFIED_CONDITION_FOUND",
        provenance="SOURCE_LINKED_UNCLASSIFIED",
        mapping_or_rule_sha256="f" * 64,
    )
    c, _ = project(f, r)
    assert c.condition_summary == "Условие есть, точное значение не задано."
    assert f.state == "UNKNOWN" and f.value is None
    for invalid in (
        None,
        "<script>",
        "https://example.invalid/",
        "два\nабзаца",
        "x" * 513,
    ):
        with pytest.raises(ValueError):
            Coverage.model_validate(
                {**c.model_dump(mode="json"), "condition_summary": invalid}
            )
    with pytest.raises(ValueError):
        Coverage(state="UNRECORDED", condition_summary="ложная отметка")
