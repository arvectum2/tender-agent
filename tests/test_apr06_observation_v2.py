"""Synthetic evidence contracts, never real human approval."""

import copy

import pytest
from test_apr06_commercial_acceptance import (
    approved,
    observation,
    policy,
    verified_corpus,
)

from src.modules.commercial_acceptance.acceptance import (
    AcceptanceError,
    freeze_manifest,
    score,
    sha256,
)


def corpus():
    m = verified_corpus()
    m["schema_version"] = "apr06-corpus-v2"
    for c in m["cases"]:
        c["verification"].update(notice_revision="1", source_receipt_sha256="a" * 64)
    return freeze_manifest(m, frozen_at="2026-10-09T10:00:00+03:00")


def bound(m, c):
    o = observation(c)
    o["schema_version"] = "apr06-observation-v2"
    o["source_manifest_sha256"] = sha256(m)
    o["case_sha256"] = sha256(c)
    receipt = {
        "schema_version": "apr06-run-receipt-v2",
        "run_id": o["run_id"],
        "reg_number": c["reg_number"],
        "frozen_corpus_sha256": sha256(m),
        "case_sha256": sha256(c),
        "analysis_evidence_ref": o["analysis_evidence_ref"],
        "analysis_sha256": "b" * 64,
    }
    o["run_receipt"] = receipt
    o["run_receipt_sha256"] = sha256(receipt)
    return o


def inputs():
    m = corpus()
    return m, {c["reg_number"]: bound(m, c) for c in m["cases"]}


def test_sparse_comparisons_visible():
    m, obs = inputs()
    for o in list(obs.values())[1:]:
        o["suggested_decision"] = "DEFER"
    r = score(m, obs, approved(policy()))
    assert r["metric_denominators"]["false_go_no_go"] == 1
    assert r["decision_coverage"]["binary_comparable"] == 1
    assert r["decision_coverage"]["model"]["DEFER"] == 27
    assert r["metrics"]["false_go_no_go"] == 0
    assert r["commercial_release_authorized"] is False


def test_old_manifest_observation_rejected():
    m, obs = inputs()
    modified = copy.deepcopy(m)
    del modified["freeze"]
    modified["cases"][0]["verification"]["document_sha256"] = ["f" * 64]
    new = freeze_manifest(modified, frozen_at="2026-10-09T10:00:00+03:00")
    r = score(new, obs, approved(policy()))
    assert r["eligible_count"] == 0
    assert r["status"] == "INSUFFICIENT_REVIEW_EVIDENCE"


def test_v1_not_current():
    m = freeze_manifest(verified_corpus(), frozen_at="2026-10-09T10:00:00+03:00")
    with pytest.raises(AcceptanceError, match="current"):
        score(m, {c["reg_number"]: observation(c) for c in m["cases"]}, policy())


@pytest.mark.parametrize(
    "field,value",
    [
        ("notice_revision", "2"),
        ("source_receipt_sha256", "c" * 64),
        ("notice_sha256", "d" * 64),
        ("document_sha256", ["e" * 64]),
    ],
)
def test_refrozen_source_drift_rejects_old_receipts(field, value):
    m, obs = inputs()
    new = copy.deepcopy(m)
    del new["freeze"]
    new["cases"][0]["verification"][field] = value
    new = freeze_manifest(new, frozen_at="2026-10-09T10:00:00+03:00")
    assert score(new, obs, policy())["eligible_count"] == 0


@pytest.mark.parametrize(
    "field,value",
    [
        ("run_id", "other"),
        ("reg_number", "other"),
        ("frozen_corpus_sha256", "a" * 64),
        ("case_sha256", "a" * 64),
        ("analysis_evidence_ref", "other"),
        ("analysis_sha256", "bad"),
        ("schema_version", "apr06-run-receipt-v1"),
    ],
)
def test_mismatched_run_receipt_even_with_recomputed_digest(field, value):
    m, obs = inputs()
    o = next(iter(obs.values()))
    o["run_receipt"][field] = value
    o["run_receipt_sha256"] = sha256(o["run_receipt"])
    r = score(m, obs, policy())
    assert r["eligible_count"] == 27
    assert r["status"] == "INSUFFICIENT_REVIEW_EVIDENCE"


@pytest.mark.parametrize(
    "field",
    ["run_receipt", "run_receipt_sha256", "case_sha256", "source_manifest_sha256"],
)
def test_missing_binding_blocks(field):
    m, obs = inputs()
    del next(iter(obs.values()))[field]
    assert score(m, obs, policy())["eligible_count"] == 27


def test_changed_receipt_hash_and_relabelled_observation_denied():
    m, obs = inputs()
    o = next(iter(obs.values()))
    o["run_receipt"]["analysis_sha256"] = "e" * 64
    assert score(m, obs, policy())["eligible_count"] == 27
    o["run_receipt_sha256"] = sha256(o["run_receipt"])
    o["run_id"] = "other"
    assert score(m, obs, policy())["eligible_count"] == 27


def test_freeze_identity_includes_time():
    m, obs = inputs()
    m["freeze"]["frozen_at"] = "2026-10-09T10:01:00+03:00"
    assert score(m, obs, policy())["eligible_count"] == 0


def test_mixed_v1_v2_cannot_count_v1():
    m, obs = inputs()
    c = m["cases"][0]
    obs[c["reg_number"]] = observation(c)
    r = score(m, obs, policy())
    assert r["current_metrics_eligible_count"] == 27
    assert r["status"] == "INSUFFICIENT_REVIEW_EVIDENCE"
    with pytest.raises(AcceptanceError, match="historical"):
        score(m, obs, policy(), historical=True)


def test_duplicate_current_run_excludes_both():
    m, obs = inputs()
    a, b = list(obs.values())[:2]
    b["run_id"] = a["run_id"]
    b["run_receipt"]["run_id"] = a["run_id"]
    b["run_receipt_sha256"] = sha256(b["run_receipt"])
    r = score(m, obs, policy())
    assert r["eligible_count"] == 26
    assert (
        sum(x["reason"] == "duplicate_tender_run" for x in r["unreviewed_or_invalid"])
        == 2
    )


def test_all_denominators_and_no_comparable():
    m, obs = inputs()
    for o in obs.values():
        o["suggested_decision"] = "UNKNOWN"
    r = score(m, obs, approved(policy()))
    assert r["metric_denominators"] == {
        "time_to_decision_minutes_p90": 28,
        "manual_correction_rate": 280,
        "citation_coverage": 28,
        "unknown_rate": 140,
        "missed_blockers": 0,
        "false_go_no_go": 0,
        "application_package_rework": 28,
    }
    assert r["metrics"]["false_go_no_go"] is None
    assert r["threshold_checks"]["false_go_no_go"] is None
    assert r["decision_coverage"]["model"]["UNKNOWN"] == 28
    assert r["decision_coverage"]["binary_comparable_rate_reviewed"] == 0
    assert r["status"] == "INSUFFICIENT_REVIEW_EVIDENCE"


def test_current_confirmed_blocker_and_false_decision_not_hidden():
    m, obs = inputs()
    o = next(iter(obs.values()))
    o["suggested_decision"] = "GO"
    o["human_confirmed_blockers"] = ["test"]
    o["confirmed_defects"] = [
        {"defect_id": "false_decision", "source_ref": "test-only", "summary": "test"},
        {
            "defect_id": "missed_blocker:test",
            "source_ref": "test-only",
            "summary": "test",
        },
    ]
    r = score(m, obs, approved(policy()))
    assert r["status"] == "FAILED_ACCEPTANCE"
    assert r["metric_numerators"]["false_go_no_go"] == 1
    assert r["metric_denominators"]["false_go_no_go"] == 28
    assert r["metric_numerators"]["missed_blockers"] == 1
    assert r["metric_denominators"]["missed_blockers"] == 1


def test_perfect_self_attested_v2_still_not_release():
    m, obs = inputs()
    r = score(m, obs, approved(policy()))
    assert r["status"] == "PENDING_EXTERNAL_SOURCE_AND_OWNER_ATTESTATION"
    assert r["commercial_release_authorized"] is False
    assert r["owner_approval_authenticated"] is False
    assert r["independent_official_eis_provenance_verified"] is False
    assert r["run_artifact_bytes_verified"] is False


@pytest.mark.parametrize(
    "field,value",
    [
        ("notice_revision", None),
        ("notice_revision", "0"),
        ("notice_revision", 1),
        ("source_receipt_sha256", None),
        ("document_sha256", ["a" * 64, "a" * 64]),
    ],
)
def test_v2_requires_versioned_source_bundle(field, value):
    m = copy.deepcopy(corpus())
    del m["freeze"]
    m["cases"][0]["verification"][field] = value
    with pytest.raises(AcceptanceError):
        freeze_manifest(m, frozen_at="2026-10-09T10:00:00+03:00")


def test_duplicate_json_key_and_nonfinite_rejected(tmp_path):
    from src.modules.commercial_acceptance.acceptance import load_json

    p = tmp_path / "input.json"
    for raw in ('{"x":1,"x":2}', '{"x":NaN}'):
        p.write_text(raw)
        with pytest.raises(AcceptanceError):
            load_json(p)


def test_current_cli_and_archival_cli_separation(tmp_path):
    import json

    from src.modules.commercial_acceptance.acceptance import main

    m, obs = inputs()
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps(m))
    thresholds = tmp_path / "thresholds.json"
    thresholds.write_text(json.dumps(approved(policy())))
    reviews = tmp_path / "reviews"
    reviews.mkdir()
    for reg, item in obs.items():
        (reviews / (reg + ".json")).write_text(json.dumps(item))
    output = tmp_path / "report.json"
    args = [
        "--manifest",
        str(manifest),
        "--thresholds",
        str(thresholds),
        "--observations",
        str(reviews),
        "--output",
        str(output),
    ]
    assert main(["archive-score", *args]) == 2
    assert not output.exists()
    assert main(["score", *args]) == 2
    original = output.read_bytes()
    result = json.loads(original)
    assert result["status"] == "PENDING_EXTERNAL_SOURCE_AND_OWNER_ATTESTATION"
    assert result["current_metrics_eligible_count"] == 28
    assert main(["score", *args]) == 2
    assert output.read_bytes() == original
    legacy = freeze_manifest(verified_corpus(), frozen_at="2026-10-09T10:00:00+03:00")
    manifest.write_text(json.dumps(legacy))
    output = tmp_path / "legacy-current.json"
    args[-1] = str(output)
    assert main(["score", *args]) == 2
    assert not output.exists()


@pytest.mark.parametrize(
    "field", ["notice_sha256", "source_receipt_sha256", "document_sha256"]
)
def test_noncanonical_hash_in_v2_corpus_denied(field):
    m = corpus()
    del m["freeze"]
    v = m["cases"][0]["verification"]
    v[field] = [" " + v[field][0]] if field == "document_sha256" else " " + v[field]
    with pytest.raises(AcceptanceError, match="canonical"):
        freeze_manifest(m, frozen_at="2026-10-09T10:00:00+03:00")


def test_noncanonical_analysis_hash_and_malformed_decision_denied():
    m, obs = inputs()
    o = next(iter(obs.values()))
    o["run_receipt"]["analysis_sha256"] = " " + "b" * 64
    o["run_receipt_sha256"] = sha256(o["run_receipt"])
    assert score(m, obs, policy())["eligible_count"] == 27
    m, obs = inputs()
    next(iter(obs.values()))["suggested_decision"] = []
    assert score(m, obs, policy())["eligible_count"] == 27


def test_nonfinite_canonical_json_denied():
    with pytest.raises(AcceptanceError, match="canonical"):
        sha256({"untrusted": float("inf")})
