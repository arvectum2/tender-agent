from copy import deepcopy
from dataclasses import replace

import pytest

from src.modules.owner_manual_register.analysis_service import _effective, _field_view
from src.modules.owner_manual_register.analysis_source_preflight import (
    source_scoped_preflight,
)
from src.modules.owner_manual_register.append_schemas import AppendAnalysisRequest
from src.modules.owner_manual_register.archive_catalog_readiness import (
    archive_catalog_readiness,
)
from src.modules.owner_manual_register.chat_interpretation import (
    _sha,
    prepare_interpretation,
)
from tests.soap_discovery.test_soap_projection import xml44, xml223
from tests.test_owner_archive_catalog_readiness import AT, CATALOG, control


class Resolver:
    """Local synthetic source-evidence index, no DB, no mutation authority."""

    def __init__(self, arch):
        self.arch = arch
        self.index = {}
        facts = archive_catalog_readiness(arch, catalog=CATALOG, checked_at=AT)
        for f in facts["fields"].values():
            for e in f["source_excerpts"]:
                self.index[("notice-xml", e["locator"], e["text_sha256"])] = {
                    "kind": "SOURCE_RECORD",
                    "artifact_sha256": arch.xml_sha256,
                    "locator": e["locator"],
                    "source_revision": arch.xml_sha256,
                    "observed_at_utc": AT.isoformat(),
                }
        self.index[("3", "word/document.xml:paragraph[81]", "f" * 64)] = {
            "kind": "SOURCE_DOCUMENT",
            "artifact_sha256": "e" * 64,
            "locator": "word/document.xml:paragraph[81]",
            "source_revision": arch.xml_sha256,
            "observed_at_utc": AT.isoformat(),
        }

    def qualify_lines(self, law, procedure, revision, now):
        assert revision == self.arch.xml_sha256 and procedure == self.arch.procedure_id
        return self.index


def direct_candidate(fid, fact, refs):
    return {
        "field_id": fid,
        "fact": fact,
        "evidence": [
            {"document_id": doc, "locator": loc, "text_sha256": sha}
            for doc, loc, sha in refs
        ],
        "note": "fixture interpretation",
    }


def fixture(arch=None, candidate=None):
    arch = arch or control(xml44())
    law = "44" if arch.law == "44fz" else "223"
    resolver = Resolver(arch)
    tender = {
        "organization_id": "arvectum",
        "deal_id": "DL-M-TEST",
        "revision": 1,
        "archived": False,
        "source": "OWNER_REPORTED",
        "law": law,
        "identity": {
            "manual_id": "chat-manual",
            "lot_confirmed": False,
            "native_id": None,
            "authority_id": None,
            "namespace": None,
            "lot_id": None,
        },
        "reported_procedure_id": arch.procedure_id,
        "reported_lot": None,
        "nmc_kopecks": None,
    }
    snap = {
        "deal_id": "DL-M-TEST",
        "registry_revision": 1,
        "analysis_revision": 2,
        "catalog_version": CATALOG.version,
        "catalog_sha256": CATALOG.sha256,
        "fields": [
            _field_view(spec) for spec in CATALOG.fields.values() if spec.group is None
        ],
    }
    c = candidate or direct_candidate(
        "sla.coverage_24x7",
        {"state": "KNOWN", "value": True},
        [("3", "word/document.xml:paragraph[81]", "f" * 64)],
    )
    req = AppendAnalysisRequest(
        correlation_id="t",
        deal_id="DL-M-TEST",
        expected_registry_revision=1,
        expected_revision=2,
        idempotency_key="test",
        interpretation={
            "law": law,
            "procedure_id": arch.procedure_id,
            "source_revision": arch.xml_sha256,
            "candidates": [c],
        },
    )
    return {
        "request": req,
        "tender": tender,
        "snapshot": snap,
        "catalog": CATALOG,
        "source_documents": resolver,
        "archive": arch,
        "now": AT,
    }


def row(f, field):
    return next(r for r in f["snapshot"]["fields"] if r["field_id"] == field)


def test_qualified_never_stored_preimage_not_authority():
    f = fixture()
    original = deepcopy(f["snapshot"])
    out = source_scoped_preflight(**f)
    assert out["state"] == "READBACK_CANDIDATE_ONLY"
    assert out["candidates"][0]["state"] == "UNSTORED_IN_READBACK"
    assert out["preimage"]["fields"][0]["readback"] == row(f, "sla.coverage_24x7")
    assert out["preimage_sha256"] == _sha(out["preimage"])
    assert f["snapshot"] == original
    assert not out["write_authorized"] and not out["mutation_performed"]
    assert (
        not out["complete_server_history_verified"]
        and not out["semantic_analysis_verified"]
    )


def test_wrong_reference_fails_before_preflight_candidate():
    f = fixture()
    f["source_documents"].index = {}
    with pytest.raises(PermissionError):
        source_scoped_preflight(**f)


def test_stale_revision_and_cross_procedure_fail_closed():
    f = fixture()
    for key, value in [("expected_revision", 1), ("expected_registry_revision", 2)]:
        with pytest.raises(ValueError):
            source_scoped_preflight(
                **{**f, "request": f["request"].model_copy(update={key: value})}
            )
    with pytest.raises(ValueError):
        source_scoped_preflight(
            **{
                **f,
                "archive": replace(f["archive"], procedure_id="1111111111111111111"),
            }
        )


def test_existing_exact_replay_and_conflict():
    f = fixture()
    r = row(f, "sla.coverage_24x7")
    prepared, _ = prepare_interpretation(
        interpretation=f["request"].interpretation,
        catalog=CATALOG,
        source_documents=f["source_documents"],
        organization_id="arvectum",
        deal_id="DL-M-TEST",
        actor_id="fixture",
        now=AT,
    )
    r["updated_revision"] = 1
    r["extracted"] = prepared["extraction_candidates"][0]["assertions"]
    r["effective"] = _effective(
        CATALOG.lookup(r["field_id"], None), r["extracted"], None
    )
    assert (
        source_scoped_preflight(**f)["candidates"][0]["state"]
        == "SEMANTICALLY_IDENTICAL_IN_READBACK"
    )
    r["extracted"][0]["value"] = False
    r["effective"] = _effective(
        CATALOG.lookup(r["field_id"], None), r["extracted"], None
    )
    out = source_scoped_preflight(**f)
    assert out["state"] == "HOLD"
    assert (
        out["candidates"][0]["state"] == "STORED_OCCURRENCE_REQUIRES_PROTECTED_REVIEW"
    )


def test_forged_zero_target_readback_held():
    f = fixture()
    row(f, "sla.coverage_24x7")["effective"]["state"] = "NOT_APPLICABLE"
    out = source_scoped_preflight(**f)
    assert out["state"] == "HOLD"
    assert out["candidates"][0]["state"] == "MALFORMED_TARGET_READBACK"


def test_known_wrong_nmc_held_not_replaced():
    f = fixture()
    f["tender"]["nmc_kopecks"] = 999
    r = row(f, "economics.nmc")
    r["effective"].update(state="KNOWN", value={"minor": 999, "currency": "RUB"})
    out = source_scoped_preflight(**f)
    assert out["state"] == "HOLD"
    assert "EXISTING_NMC_CONFLICT_WITH_ARCHIVE" in out["card_archive_findings"]


def date_fixture(arch, value, *, wrong=False):
    resolver = Resolver(arch)
    refs = [
        k
        for k in resolver.index
        if ("endDT" in k[1] or "submissionCloseDateTime" in k[1])
    ]
    assert len(refs) == 1
    if wrong:
        refs = [("3", "word/document.xml:paragraph[81]", "f" * 64)]
    return fixture(
        arch,
        direct_candidate(
            "procedure.deadline_at", {"state": "KNOWN", "value": value}, refs
        ),
    )


def test_candidate_date_exact_notice_witness_and_value():
    f = date_fixture(control(xml44()), "2026-12-20T05:30:00Z")
    assert source_scoped_preflight(**f)["state"] == "READBACK_CANDIDATE_ONLY"
    f = date_fixture(control(xml44()), "2026-12-20T06:30:00Z")
    assert (
        "CANDIDATE_DATE_DISAGREES_WITH_ARCHIVE"
        in source_scoped_preflight(**f)["candidates"][0]["holds"]
    )
    f = date_fixture(control(xml44()), "2026-12-20T05:30:00Z", wrong=True)
    assert (
        "EXACT_NOTICE_DATE_WITNESS_REQUIRED"
        in source_scoped_preflight(**f)["candidates"][0]["holds"]
    )


def test_223_naive_source_date_not_promoted_from_model_offset():
    f = date_fixture(control(xml223(), "223fz"), "2026-12-20T10:30:00Z")
    assert (
        "EXPLICIT_TIMEZONE_REQUIRED"
        in source_scoped_preflight(**f)["candidates"][0]["holds"]
    )


def test_archive_lot_identity_and_missing_scalar_held():
    f = fixture()
    f["tender"]["identity"]["lot_confirmed"] = True
    with pytest.raises(ValueError):
        source_scoped_preflight(**f)
    f = fixture()
    f["snapshot"]["fields"].remove(row(f, "sla.coverage_24x7"))
    out = source_scoped_preflight(**f)
    assert (
        out["state"] == "HOLD"
        and "SCALAR_NOT_RETURNED" in out["candidates"][0]["holds"]
    )


def test_223_multi_lot_disallows_procedure_only_analysis_preflight():
    out = source_scoped_preflight(**fixture(control(xml223(True), "223fz")))
    assert out["state"] == "HOLD"
    assert "LOT_SPECIFIC_SOURCE_BINDING_REQUIRED" in out["card_archive_findings"]


def test_even_same_locator_with_different_digest_is_not_exact_date_witness():
    f = date_fixture(control(xml44()), "2026-12-20T05:30:00Z")
    candidate = f["request"].interpretation.candidates[0]
    ref = candidate.evidence[0]
    key = (ref.document_id, ref.locator, ref.text_sha256)
    f["source_documents"].index[(ref.document_id, ref.locator, "a" * 64)] = f[
        "source_documents"
    ].index[key]
    # Even if an unsafe upstream witness index misqualified a different digest,
    # bound XML exact leaf hash controls the preflight date interpretation.
    ref.text_sha256 = "a" * 64
    out = source_scoped_preflight(**f)
    assert "EXACT_NOTICE_DATE_WITNESS_REQUIRED" in out["candidates"][0]["holds"]


@pytest.mark.parametrize("key", ["reported_lot", "nmc_kopecks"])
def test_missing_typed_registry_scope_fields_hold(key):
    f = fixture()
    del f["tender"][key]
    with pytest.raises(ValueError, match="target scope mismatch"):
        source_scoped_preflight(**f)


@pytest.mark.parametrize(
    "key", ["lot_id", "native_id", "authority_id", "namespace", "lot_confirmed"]
)
def test_missing_canonical_identity_scope_not_equivalent_to_null(key):
    f = fixture()
    del f["tender"]["identity"][key]
    with pytest.raises(ValueError, match="target scope mismatch"):
        source_scoped_preflight(**f)


def test_explicit_null_lot_projection_required_not_empty_string():
    f = fixture()
    f["tender"]["reported_lot"] = ""
    with pytest.raises(ValueError, match="target scope mismatch"):
        source_scoped_preflight(**f)
