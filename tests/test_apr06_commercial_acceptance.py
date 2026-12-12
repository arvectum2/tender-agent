"""APR-06 commercial acceptance must never fabricate a completed benchmark."""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from src.modules.commercial_acceptance.acceptance import (
    AcceptanceError,
    _new_file,
    freeze_manifest,
    main,
    thresholds_valid,
    validate_manifest,
)
from src.modules.commercial_acceptance.acceptance import (
    score as score_current,
)

ROOT = Path(__file__).resolve().parents[1]
POOL = ROOT / "docs/acceptance/apr06_candidate_pool_2026-10-09.json"
THRESHOLDS = ROOT / "docs/acceptance/apr06_thresholds_proposed.json"


def score(manifest, observations, thresholds):
    result = score_current(manifest, observations, thresholds, historical=True)
    assert result["status"] == "HISTORICAL_V1_UNATTESTED"
    assert result["current_metrics_eligible_count"] == 0
    return result


def candidate_pool() -> dict:
    return json.loads(POOL.read_text(encoding="utf-8"))


def policy() -> dict:
    return json.loads(THRESHOLDS.read_text(encoding="utf-8"))


def verified_corpus() -> dict:
    manifest = candidate_pool()
    for idx, c in enumerate(manifest["cases"]):
        c["verification"] = {
            "state": "eis_verified",
            "eis_source_url": "https://zakupki.gov.ru/epz/order/extendedsearch/results.html",
            "notice_sha256": f"{idx + 1:064x}",
            "document_sha256": [f"{idx + 100:064x}"],
            "verified_at": "2026-10-09T09:00:00+03:00",
        }
    return manifest


def frozen_corpus() -> dict:
    return freeze_manifest(verified_corpus(), frozen_at="2026-10-09T10:00:00+03:00")


def observation(case: dict) -> dict:
    return {
        "schema_version": "apr06-observation-v1",
        "reg_number": case["reg_number"], "law": case["law"],
        "source_manifest_sha256": case["verification"]["notice_sha256"],
        "workflow_status": "completed_with_human_review",
        "run_id": "test-run-" + case["reg_number"],
        "started_at": "2026-10-09T10:00:00+03:00",
        "operator_review": {
            "reviewer_id": "synthetic-test-reviewer",
            "evidence_ref": "test-only:human-review-" + case["reg_number"],
            "decision": "NO_GO",
            "decided_at": "2026-10-09T10:20:00+03:00",
        },
        "suggested_decision": "NO_GO",
        "analysis_evidence_ref": "test-only:analysis-" + case["reg_number"],
        "claims": [{"claim_id": "claim-1", "citation_verified": True, "source_ref": "test-only:doc"}],
        "reviewed_fields": 10, "corrected_fields": 0,
        "required_facts": 5, "unsupported_facts": 0,
        "human_confirmed_blockers": [], "reported_blockers": [],
        "application_package": {"reviewed": True, "required_rework": False},
        "confirmed_defects": [],
    }


def observations(manifest: dict) -> dict[str, dict]:
    return {x["reg_number"]: observation(x) for x in manifest["cases"]}


def approved(policy_data: dict) -> dict:
    policy_data = copy.deepcopy(policy_data)
    policy_data["approval"] = {
        "state": "approved", "approver": "SYNTHETIC UNIT TEST ONLY",
        "approved_at": "2026-10-09T11:00:00+03:00",
        "decision_reference": "test-only:owner-signoff",
    }
    return policy_data


def test_candidates_are_real_registry_shaped_diverse_but_not_frozen():
    manifest = candidate_pool()
    assert validate_manifest(manifest) == {
        "count": 28, "laws": {"44fz": 20, "223fz": 8}, "verified": 0,
    }
    assert "freeze" not in manifest
    with pytest.raises(AcceptanceError, match="not verified"):
        freeze_manifest(manifest, frozen_at="2026-10-09T09:00:00+03:00")
    with pytest.raises(AcceptanceError, match="not verified"):
        validate_manifest(manifest, require_frozen=True)


def test_verified_manifest_is_digest_locked_after_freeze():
    manifest = frozen_corpus()
    assert validate_manifest(manifest, require_frozen=True)["verified"] == 28
    tampered = copy.deepcopy(manifest)
    tampered["cases"][0]["subject"] = "silently altered after freeze"
    with pytest.raises(AcceptanceError, match="digest"):
        validate_manifest(tampered, require_frozen=True)
    with pytest.raises(AcceptanceError, match="re-freeze"):
        freeze_manifest(manifest, frozen_at="2026-10-09T12:00:00+03:00")


def test_duplicate_or_wrong_law_fails():
    manifest = candidate_pool()
    manifest["cases"][0]["reg_number"] = manifest["cases"][1]["reg_number"]
    with pytest.raises(AcceptanceError, match="duplicate"):
        validate_manifest(manifest)
    manifest = candidate_pool()
    manifest["cases"][0]["law"] = "223fz"
    with pytest.raises(AcceptanceError, match="invalid EIS"):
        validate_manifest(manifest)


def test_corpus_needs_real_provenance_and_hashes():
    manifest = candidate_pool()
    manifest["cases"][0]["listing_source_url"] = "http://unsafe.example/tender"
    with pytest.raises(AcceptanceError, match="HTTPS"):
        validate_manifest(manifest)
    manifest = verified_corpus()
    manifest["cases"][0]["verification"]["document_sha256"] = []
    with pytest.raises(AcceptanceError, match="hashed documents"):
        validate_manifest(manifest)
    manifest = verified_corpus()
    manifest["cases"][0]["verification"]["eis_source_url"] = "https://zakupki.kontur.ru/"
    with pytest.raises(AcceptanceError, match="official EIS"):
        validate_manifest(manifest)


def test_policy_requires_all_seven_metrics_and_explicit_real_approval():
    p = policy()
    assert set(thresholds_valid(p)) == {
        "time_to_decision_minutes_p90", "manual_correction_rate",
        "citation_coverage", "unknown_rate", "missed_blockers",
        "false_go_no_go", "application_package_rework",
    }
    p["approval"]["state"] = "approved"
    with pytest.raises(AcceptanceError, match="approver"):
        thresholds_valid(p)
    p = policy()
    p["limits"]["citation_coverage"] = 1.01
    with pytest.raises(AcceptanceError, match="Rates"):
        thresholds_valid(p)


def test_complete_synthetic_unit_test_is_always_pending_owner_if_proposed():
    manifest = frozen_corpus()
    out = score(manifest, observations(manifest), policy())
    assert out["historical_calculation_status"] == "PENDING_OWNER_THRESHOLD_APPROVAL"
    assert out["eligible_count"] == out["corpus_size"] == 28
    assert out["operator_verified_cases"] == 28
    assert out["metrics"]["citation_coverage"] == 1.0
    assert out["metrics"]["time_to_decision_minutes_p90"] == 20
    assert out["regressions_total"] == 0


def test_self_attested_owner_policy_never_yields_commercial_acceptance():
    manifest = frozen_corpus()
    out = score(manifest, observations(manifest), approved(policy()))
    assert out["historical_calculation_status"] == "PENDING_EXTERNAL_SOURCE_AND_OWNER_ATTESTATION"
    assert all(out["threshold_checks"].values())
    assert out["owner_approval_authenticated"] is False
    assert out["independent_official_eis_provenance_verified"] is False
    assert out["commercial_release_authorized"] is False
    assert out["no_automatic_bid_or_payment"] is True


def test_missing_observation_must_not_be_counted_as_success():
    manifest = frozen_corpus()
    obs = observations(manifest)
    del obs[manifest["cases"][0]["reg_number"]]
    out = score(manifest, obs, approved(policy()))
    assert out["historical_calculation_status"] == "INSUFFICIENT_REVIEW_EVIDENCE"
    assert out["eligible_count"] == 27
    assert len(out["unreviewed_or_invalid"]) == 1


def test_fake_review_ambiguous_time_or_missing_citation_fails_closed():
    manifest = frozen_corpus()
    obs = observations(manifest)
    reg = manifest["cases"][0]["reg_number"]
    obs[reg]["operator_review"]["reviewer_id"] = ""
    assert score(manifest, obs, approved(policy()))["historical_calculation_status"] == "INSUFFICIENT_REVIEW_EVIDENCE"
    obs[reg] = observation(manifest["cases"][0])
    obs[reg]["operator_review"]["decided_at"] = obs[reg]["started_at"]
    assert score(manifest, obs, approved(policy()))["eligible_count"] == 27
    obs[reg] = observation(manifest["cases"][0])
    obs[reg]["claims"] = []
    assert score(manifest, obs, approved(policy()))["eligible_count"] == 27


def test_human_confirmed_missed_blocker_requires_a_regression_record():
    manifest = frozen_corpus()
    reg = manifest["cases"][0]["reg_number"]
    obs = observations(manifest)
    obs[reg]["human_confirmed_blockers"] = ["fatal_license"]
    missing = score(manifest, obs, approved(policy()))
    assert missing["historical_calculation_status"] == "INSUFFICIENT_REVIEW_EVIDENCE"
    obs[reg]["confirmed_defects"] = [{
        "defect_id": "missed_blocker:fatal_license",
        "source_ref": "test-only:confirmed-requirement",
        "summary": "Test-only missed license blocker",
    }]
    failed = score(manifest, obs, approved(policy()))
    assert failed["historical_calculation_status"] == "FAILED_ACCEPTANCE"
    assert failed["metrics"]["missed_blockers"] == 1
    assert failed["regressions_total"] == 1


def test_cross_corpus_run_id_and_source_snapshot_mismatch_fail_closed():
    manifest = frozen_corpus()
    obs = observations(manifest)
    a, b = manifest["cases"][:2]
    obs[a["reg_number"]]["source_manifest_sha256"] = b["verification"]["notice_sha256"]
    assert score(manifest, obs, approved(policy()))["eligible_count"] == 27
    obs[a["reg_number"]] = observation(a)
    obs[b["reg_number"]]["run_id"] = obs[a["reg_number"]]["run_id"]
    result = score(manifest, obs, approved(policy()))
    assert result["historical_calculation_status"] == "INSUFFICIENT_REVIEW_EVIDENCE"
    assert result["eligible_count"] == 27


def test_unknown_metrics_do_not_pass_when_no_packages_reviewed():
    manifest = frozen_corpus()
    obs = observations(manifest)
    for x in obs.values():
        x["application_package"] = {"reviewed": False, "required_rework": False}
    report = score(manifest, obs, approved(policy()))
    assert report["metrics"]["application_package_rework"] is None
    assert report["historical_calculation_status"] == "INSUFFICIENT_REVIEW_EVIDENCE"


def test_no_overwrite_acceptance_artifacts(tmp_path: Path):
    target = tmp_path / "frozen.json"
    _new_file(target, {"first": True})
    original = target.read_bytes()
    with pytest.raises(AcceptanceError, match="already exists"):
        _new_file(target, {"first": False})
    assert target.read_bytes() == original


def test_candidate_cli_validate_not_freeze(tmp_path: Path, capsys):
    assert main(["validate", "--manifest", str(POOL)]) == 0
    output = tmp_path / "freeze.json"
    assert main(["freeze", "--manifest", str(POOL), "--output", str(output),
                 "--frozen-at", "2026-10-09T11:00:00+03:00"]) == 2
    assert not output.exists()
    result = capsys.readouterr().out
    assert "not verified" in result


def test_manifest_missing_case_fails_20_threshold():
    manifest = candidate_pool()
    manifest["cases"] = manifest["cases"][:19]
    with pytest.raises(AcceptanceError, match="20-30"):
        validate_manifest(manifest)

def test_false_go_no_go_and_corrections_must_be_regressions():
    manifest = frozen_corpus()
    obs = observations(manifest)
    reg = manifest["cases"][0]["reg_number"]
    obs[reg]["suggested_decision"] = "GO"
    obs[reg]["operator_review"]["decision"] = "NO_GO"
    assert score(manifest, obs, approved(policy()))["historical_calculation_status"] == "INSUFFICIENT_REVIEW_EVIDENCE"
    obs[reg]["confirmed_defects"] = [{
        "defect_id": "false_decision",
        "source_ref": "test-only:counterevidence",
        "summary": "Dangerous false-positive GO",
    }]
    report = score(manifest, obs, approved(policy()))
    assert report["historical_calculation_status"] == "FAILED_ACCEPTANCE"
    assert report["metrics"]["false_go_no_go"] > 0
    obs[reg]["suggested_decision"] = "NO_GO"
    obs[reg]["operator_review"]["decision"] = "NO_GO"
    obs[reg]["corrected_fields"] = 1
    obs[reg]["confirmed_defects"] = []
    assert score(manifest, obs, approved(policy()))["historical_calculation_status"] == "INSUFFICIENT_REVIEW_EVIDENCE"


def test_one_unreviewed_application_package_blocks_full_corpus_acceptance():
    """The rework-rate denominator cannot silently omit a partial case."""
    manifest = frozen_corpus()
    obs = observations(manifest)
    reg = manifest["cases"][0]["reg_number"]
    obs[reg]["application_package"] = {
        "reviewed": False, "required_rework": False,
    }
    result = score(manifest, obs, approved(policy()))
    assert result["historical_calculation_status"] == "INSUFFICIENT_REVIEW_EVIDENCE"
    assert result["eligible_count"] == 27
    assert any(
        x["reg_number"] == reg and "package" in x["reason"]
        for x in result["unreviewed_or_invalid"]
    )


def test_duplicate_citation_claim_id_fails_closed():
    """Do not let repeated quoted evidence inflate citation coverage."""
    manifest = frozen_corpus()
    obs = observations(manifest)
    reg = manifest["cases"][0]["reg_number"]
    obs[reg]["claims"] = [
        {"claim_id": "same-claim", "citation_verified": False},
        {"claim_id": "same-claim", "citation_verified": True,
         "source_ref": "test-only:source-1"},
        {"claim_id": "same-claim", "citation_verified": True,
         "source_ref": "test-only:source-1"},
    ]
    result = score(manifest, obs, approved(policy()))
    assert result["historical_calculation_status"] == "INSUFFICIENT_REVIEW_EVIDENCE"
    assert result["eligible_count"] == 27
    assert any(
        "duplicate report claim" in x["reason"]
        for x in result["unreviewed_or_invalid"]
    )


def test_distinct_citation_claim_ids_are_allowed_but_bad_metric_fails():
    manifest = frozen_corpus()
    obs = observations(manifest)
    reg = manifest["cases"][0]["reg_number"]
    obs[reg]["claims"] = [
        {"claim_id": f"uncited-{i}", "citation_verified": False}
        for i in range(25)
    ] + [
        {"claim_id": "fact-2", "citation_verified": True,
         "source_ref": "test-only:source-2"},
    ]
    result = score(manifest, obs, approved(policy()))
    assert result["historical_calculation_status"] == "FAILED_ACCEPTANCE"
    assert 0 < result["metrics"]["citation_coverage"] < 1


def test_unreviewed_package_with_rework_flag_is_not_a_review():
    manifest = frozen_corpus()
    obs = observations(manifest)
    reg = manifest["cases"][0]["reg_number"]
    obs[reg]["application_package"] = {
        "reviewed": False, "required_rework": True,
    }
    result = score(manifest, obs, approved(policy()))
    assert result["historical_calculation_status"] == "INSUFFICIENT_REVIEW_EVIDENCE"
    assert result["eligible_count"] == 27


def test_cli_cannot_exit_success_on_invented_approved_review(tmp_path):
    """Synthetic signatures and checksums may exercise metrics but not commercial GO."""
    manifest = frozen_corpus()
    manifest_path = tmp_path / "frozen.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    threshold_path = tmp_path / "thresholds.json"
    threshold_path.write_text(json.dumps(approved(policy())), encoding="utf-8")
    review_dir = tmp_path / "observations"
    review_dir.mkdir()
    for reg, item in observations(manifest).items():
        (review_dir / f"{reg}.json").write_text(json.dumps(item), encoding="utf-8")
    output = tmp_path / "score.json"
    assert main(["archive-score", "--manifest", str(manifest_path),
                 "--thresholds", str(threshold_path),
                 "--observations", str(review_dir), "--output", str(output)]) == 2
    summary = json.loads(output.read_text(encoding="utf-8"))
    assert summary["historical_calculation_status"] == "PENDING_EXTERNAL_SOURCE_AND_OWNER_ATTESTATION"
    assert summary["thresholds_approved"] is True
    assert summary["commercial_release_authorized"] is False


def test_deferred_human_decisions_never_dilute_false_decisive_rate():
    manifest = frozen_corpus()
    obs = observations(manifest)
    for row in obs.values():
        row['operator_review']['decision'] = 'DEFER'
    report = score(manifest, obs, approved(policy()))
    assert report['metrics']['false_go_no_go'] is None
    assert report['threshold_checks']['false_go_no_go'] is None
    assert report['historical_calculation_status'] == 'INSUFFICIENT_REVIEW_EVIDENCE'
    first = next(iter(obs.values()))
    first['operator_review']['decision'] = 'GO'
    first['confirmed_defects'] = [{'defect_id': 'false_decision', 'source_ref': 'test-only:source',
                                  'summary': 'Test-only false NO_GO'}]
    report = score(manifest, obs, approved(policy()))
    assert report['metrics']['false_go_no_go'] == 1.0
    assert report['historical_calculation_status'] == 'FAILED_ACCEPTANCE'


def test_empty_review_has_no_measured_commercial_kpi():
    result = score(frozen_corpus(), {}, approved(policy()))
    assert all(value is None for value in result['metrics'].values())
    assert all(value is None for value in result['threshold_checks'].values())
    assert result['historical_calculation_status'] == 'INSUFFICIENT_REVIEW_EVIDENCE'
