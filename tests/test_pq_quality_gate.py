
import pytest

from src.modules.market_intelligence.pq_quality_gate import audit


def _sources():
    c = {
        "schema_version": "pq-discovery-coverage/1",
        "candidate_denominator": 5,
        "source_category_counts": {"223fz": 3, "commercial_or_unresolved": 2},
        "numbered_223_candidate_lot_rows": 3,
        "distinct_223_notice_numbers": 2,
        "additional_lot_rows_sharing_223_notice": 1,
        "commercial_or_nonstandard_candidate_rows": 2,
        "primary_original_source_types": {
            "official_223_unique_notices_with_files": 1,
            "original_commercial_etp_unique_cards": 1,
            "original_b2b_center_unique_cards": 1,
        },
        "unique_notice_or_etp_numbers_with_primary_original": 3,
        "candidate_rows_with_primary_original": 4,
        "candidate_rows_without_verified_primary_original": 1,
        "source_state_counts": {
            "original_eis_documents_verified": 2,
            "original_commercial_card_html_sha_verified": 1,
            "original_commercial_b2b_html_sha_verified": 1,
            "official_notice_receipt_without_files": 1,
        },
        "period_search_coverage": [
            {"month": "2026-10", "coverage_state": "not_demonstrated",
             "zero_procurements_claimed": False}
        ],
    }
    p = {
        "schema_version": "pq-reviewed-project-links-audit/1",
        "candidate_rows": 5,
        "candidate_need_groups_after_only_proven_reissue_merges": 4,
        "source_verified_relation_edges": 2,
        "same_lot_reissue_links": 1,
        "shared_parent_program_edges_no_contract_merge": 1,
        "same_notice_distinct_lot_groups": [{
            "registry_number": "32616474682", "collapse_lots": False}],
        "national_unique_project_count": None,
        "verified_equipment_market_value_rub": None,
    }
    m = {
        "schema_version": "pq-verified-partial-market/1",
        "v29_candidate_leads": 5,
        "source_number_223_leads": 2,
        "source_223_lot_candidate_rows": 3,
        "non_223_or_nonstandard_leads": 2,
        "primary_eis_cases_with_files": 1,
        "primary_etp_cases_verified": 1,
        "primary_b2b_center_cases_verified": 1,
        "pq_equipment_market_value_rub": None,
        "verified_signed_contract_suppliers": 0,
        "sample_is_commission_bid_prices_not_signed_contracts": True,
        "completeness": "partial_do_not_extrapolate",
        "primary_eis_no_document_cases": ["32616400421"],
        "commission_facts_verified": 2,
        "public_223_contract_register_lots": 1,
    }
    return c, p, m


def test_partial_quality_passes_arithmetic_without_claiming_full_market():
    c, p, m = _sources()
    result = audit(coverage=c, projects=p, market=m)
    assert result["source_arithmetic_consistency_passed"] is True
    assert result["full_market_acceptance_passed"] is False
    assert result["source_missing_candidate_rows"] == 1
    assert result["months_without_exhaustive_source_discovery_proof"] == 1
    assert result["market_volume_rub"] is None
    assert all(x["passed"] for x in result["source_consistency_checks"])


def test_false_commercial_count_is_detected():
    c, p, m = _sources()
    m["non_223_or_nonstandard_leads"] = 3
    with pytest.raises(ValueError, match="true_non_223_candidate_rows"):
        audit(coverage=c, projects=p, market=m)


def test_adjacent_epc_total_cannot_be_promoted_to_market_value():
    c, p, m = _sources()
    m["pq_equipment_market_value_rub"] = "1517360443.50"
    with pytest.raises(ValueError, match="no_unverified_contract_or_tam_inference"):
        audit(coverage=c, projects=p, market=m)


def test_month_without_search_cannot_be_treated_as_zero_procurements():
    c, p, m = _sources()
    c["period_search_coverage"][0]["zero_procurements_claimed"] = True
    with pytest.raises(ValueError, match="no_false_negative"):
        audit(coverage=c, projects=p, market=m)



def test_source_consistency_does_not_hide_blocked_data_platform_extraction():
    c, p, m = _sources()
    blocked = {"status": "blocked_missing_data_platform_api_key",
               "source_count": 262, "processed_count": 247,
               "pending": 15, "files_inspected": 0,
               "original_shas_preserved": True}
    result = audit(coverage=c, projects=p, market=m,
                   data_platform=blocked)
    assert result["source_arithmetic_consistency_passed"] is True
    assert result["data_platform_extraction_complete"] is False
    assert result["data_platform_extraction_status"] == "blocked_missing_data_platform_api_key"
    assert result["data_platform_pending_source_files"] == 15
    assert any("Data Platform SDK" in item for item in result["pending_gates"])
    complete = audit(coverage=c, projects=p, market=m,
                     data_platform={"status": "complete", "pending": 0,
                                    "source_count": 262, "processed_count": 262,
                                    "original_shas_preserved": True})
    assert complete["data_platform_extraction_complete"] is True
    assert complete["full_market_acceptance_passed"] is False
    assert complete["data_platform_independently_verified"] is False


@pytest.mark.parametrize("dp", [
    None,
    {"status": "complete", "pending": 0},
    {"status": "complete", "pending": False, "original_shas_preserved": True},
    {"status": "complete", "pending": 0, "original_shas_preserved": "false"},
    {"status": "complete", "pending": 0, "original_shas_preserved": False},
])
def test_unknown_or_invalid_dp_evidence_never_promotes_extraction(dp):
    c, p, m = _sources()
    result = audit(coverage=c, projects=p, market=m, data_platform=dp)
    assert result["data_platform_extraction_complete"] is False
    assert result["full_market_acceptance_passed"] is False


def test_missing_dp_sha_evidence_is_unknown():
    c, p, m = _sources()
    result = audit(coverage=c, projects=p, market=m)
    assert result["data_platform_source_bytes_preserved"] is None


def test_negative_and_boolean_counts_are_not_valid_arithmetic_evidence():
    c, p, m = _sources()
    c["source_category_counts"] = {"223fz": 6, "commercial_or_unresolved": -1}
    with pytest.raises(ValueError):
        audit(coverage=c, projects=p, market=m)
    c, p, m = _sources()
    c["primary_original_source_types"]["original_b2b_center_unique_cards"] = True
    with pytest.raises(ValueError):
        audit(coverage=c, projects=p, market=m)


def test_explicit_lot_partition_retains_legacy_residual_without_miscounting():
    c, p, m = _sources()
    m.update(non_223_or_nonstandard_leads=3,
             non_223_or_nonstandard_candidate_rows=2,
             source_223_extra_lot_rows_sharing_notice=1)
    assert audit(coverage=c, projects=p, market=m)["source_arithmetic_consistency_passed"]
    m["source_223_extra_lot_rows_sharing_notice"] = 2
    with pytest.raises(ValueError, match="legacy residual"):
        audit(coverage=c, projects=p, market=m)

@pytest.mark.parametrize("variant,reason", [
    ("excess_states","candidate_partitions"),
    ("missing_states","candidate_partitions"),
    ("empty_months","month inventory"),
    ("duplicate_month","month inventory"),
    ("gap_month","month inventory"),
    ("invalid_month","month identity"),
    ("false_exhaustive","Unverified month"),
    ("truncated_study","declared study"),
    ("zero_groups","project_linkage"),
    ("too_few_groups","project_linkage"),
    ("no_merge_but_reduced","project_linkage"),
    ("unbound_primary","distinct_primary_source"),
])
def test_reject_inconsistent_offline_artifacts(variant,reason):
    c,p,m=_sources()
    if variant=="excess_states":
        c["source_state_counts"]["unknown"]=99
    elif variant=="missing_states":
        c["source_state_counts"].pop("official_notice_receipt_without_files")
    elif variant=="empty_months":
        c["period_search_coverage"]=[]
    elif variant=="duplicate_month":
        c["period_search_coverage"]*=2
    elif variant=="gap_month":
        c["period_search_coverage"].append(c["period_search_coverage"][0]|{"month":"2026-12"})
    elif variant=="invalid_month":
        c["period_search_coverage"][0]["month"]="2026-13"
    elif variant=="false_exhaustive":
        c["period_search_coverage"][0]["coverage_state"]="verified_exhaustive_period_search"
    elif variant=="truncated_study":
        c.update(study_start="2026-09-01",study_end="2026-10-31")
    elif variant=="zero_groups":
        p["candidate_need_groups_after_only_proven_reissue_merges"]=0
    elif variant=="too_few_groups":
        p["candidate_need_groups_after_only_proven_reissue_merges"]=2
    elif variant=="no_merge_but_reduced":
        p.update(same_lot_reissue_links=0,source_verified_relation_edges=1)
    elif variant=="unbound_primary":
        c.update(unique_notice_or_etp_numbers_with_primary_original=103)
        c["primary_original_source_types"]["official_223_unique_notices_with_files"]=101
        m["primary_eis_cases_with_files"]=101
    with pytest.raises(ValueError,match=reason):
        audit(coverage=c,projects=p,market=m)


@pytest.mark.parametrize("counts", [
    {}, {"source_count":5,"processed_count":0},
    {"source_count":True,"processed_count":True},
    {"source_count":5,"processed_count":5.0},
    {"source_count":0,"processed_count":0},
    {"source_count":5,"processed_count":6},
])
def test_complete_dp_requires_consistent_positive_counts(counts):
    c,p,m=_sources()
    dp={"status":"complete","pending":0,"original_shas_preserved":True}|counts
    result=audit(coverage=c,projects=p,market=m,data_platform=dp)
    assert not result["data_platform_extraction_complete"]
    assert not result["data_platform_independently_verified"]
    assert not result["full_market_acceptance_passed"]


def test_declared_study_inventory_and_partial_dp_preserved():
    c,p,m=_sources()
    c.update(study_start="2026-10-01",study_end="2026-11-30")
    c["period_search_coverage"].append({"month":"2026-11","coverage_state":"query_scoped_first_page_only",
        "source_queries_with_verified_month_bounds":2,"zero_procurements_claimed":False})
    r=audit(coverage=c,projects=p,market=m,data_platform={"status":"partial","pending":1,
        "source_count":3,"processed_count":2,"original_shas_preserved":True})
    assert r["study_period_bounds_declared"] and r["months_without_exhaustive_source_discovery_proof"]==2
    assert r["data_platform_receipt_counts_consistent"] and not r["data_platform_extraction_complete"]

@pytest.mark.parametrize("case,reason", [
    ("category_partition", "candidate_partitions"),
    ("commercial_unique_bound", "distinct_primary_source"),
    ("per_source_verified_bound", "distinct_primary_source"),
    ("missing_scoped_query_count", "Invalid month query evidence count"),
    ("impossible_reissue_edges", "project_linkage"),
])
def test_cross_artifact_boundaries(case, reason):
    c, p, m = _sources()
    if case == "category_partition":
        c["source_category_counts"] = {"223fz": 1, "commercial_or_unresolved": 4}
    elif case == "commercial_unique_bound":
        c["primary_original_source_types"].update(
            official_223_unique_notices_with_files=0,
            original_commercial_etp_unique_cards=3,
            original_b2b_center_unique_cards=1,
        )
        c["unique_notice_or_etp_numbers_with_primary_original"] = 4
        m.update(primary_eis_cases_with_files=0, primary_etp_cases_verified=3)
    elif case == "per_source_verified_bound":
        c["source_state_counts"].update(
            original_eis_documents_verified=0,
            original_commercial_card_html_sha_verified=3,
        )
    elif case == "missing_scoped_query_count":
        c["period_search_coverage"][0]["coverage_state"] = "query_scoped_first_page_only"
    else:
        p.update(same_lot_reissue_links=10, shared_parent_program_edges_no_contract_merge=0,
                 source_verified_relation_edges=10)
    with pytest.raises(ValueError, match=reason):
        audit(coverage=c, projects=p, market=m)


def test_valid_cyclic_reissue_counts_remain_possible():
    c, p, m = _sources()
    p.update(candidate_need_groups_after_only_proven_reissue_merges=3,
             same_lot_reissue_links=3, source_verified_relation_edges=4)
    assert audit(coverage=c, projects=p, market=m)["source_arithmetic_consistency_passed"]

@pytest.mark.parametrize("variant", ["commercial_rows", "223_rows", "eis_zero_unique", "etp_zero_unique", "b2b_zero_unique", "rad_zero_unique"])
def test_verified_primary_partition_bounds(variant):
    c, p, m = _sources()
    if variant == "commercial_rows":
        c["source_state_counts"].update(original_eis_documents_verified=1, original_commercial_card_html_sha_verified=2)
    elif variant == "223_rows":
        c["source_state_counts"].update(original_eis_documents_verified=4,
            original_commercial_card_html_sha_verified=0, original_commercial_b2b_html_sha_verified=0)
        c["primary_original_source_types"].update(original_commercial_etp_unique_cards=0, original_b2b_center_unique_cards=0)
        c["unique_notice_or_etp_numbers_with_primary_original"] = 1
        m.update(primary_etp_cases_verified=0, primary_b2b_center_cases_verified=0)
    elif variant == "rad_zero_unique":
        c["source_state_counts"].update(original_eis_documents_verified=1, original_native_rad_223_etp_sha_verified=1)
    else:
        unique, market_key = {
            "eis_zero_unique": ("official_223_unique_notices_with_files", "primary_eis_cases_with_files"),
            "etp_zero_unique": ("original_commercial_etp_unique_cards", "primary_etp_cases_verified"),
            "b2b_zero_unique": ("original_b2b_center_unique_cards", "primary_b2b_center_cases_verified"),
        }[variant]
        c["primary_original_source_types"][unique] = 0
        c["unique_notice_or_etp_numbers_with_primary_original"] -= 1
        m[market_key] = 0
    with pytest.raises(ValueError, match="distinct_primary_source_procedures"):
        audit(coverage=c, projects=p, market=m)


def test_verified_primary_partition_valid_rad_and_duplicate_eis_lots():
    c, p, m = _sources()
    c["source_state_counts"]["official_notice_receipt_without_files"] = 0
    c["source_state_counts"]["original_native_rad_223_etp_sha_verified"] = 1
    c["primary_original_source_types"]["native_rad_223_unique_notice_originals_without_eis_duplicates"] = 1
    c["unique_notice_or_etp_numbers_with_primary_original"] = 4
    c["candidate_rows_with_primary_original"] = 5
    c["candidate_rows_without_verified_primary_original"] = 0
    m.update(primary_rad_223_cases_without_eis_originals=1, primary_223_cases_with_originals_from_any_source=2)
    m["primary_eis_no_document_cases"] = []
    assert audit(coverage=c, projects=p, market=m)["source_arithmetic_consistency_passed"]


def _receipt_only_projects(p):
    p = p.copy()
    p["schema_version"] = "pq-reviewed-project-links-audit/2"
    p["receipt_consistent_relation_edges"] = p.pop("source_verified_relation_edges")
    p["candidate_need_groups_after_receipt_consistent_reissue_merges"] = p.pop(
        "candidate_need_groups_after_only_proven_reissue_merges"
    )
    p["evidence_boundary"] = "supplied_review_receipt_consistency_only"
    p["original_bytes_independently_verified"] = False
    p["project_identity_independently_verified"] = False
    return p


def test_receipt_only_quality_gate_preserves_boundary():
    c, p, m = _sources()
    result = audit(coverage=c, projects=_receipt_only_projects(p), market=m)
    assert result["source_arithmetic_consistency_passed"] is True
    assert result["full_market_acceptance_passed"] is False
    assert result["project_linkage_evidence_boundary"] == "supplied_review_receipt_consistency_only"
    assert result["project_linkage_independently_verified"] is False
    assert result["market_volume_rub"] is None


@pytest.mark.parametrize("key,value", [
    ("evidence_boundary", "verified"),
    ("original_bytes_independently_verified", True),
    ("original_bytes_independently_verified", 0),
    ("project_identity_independently_verified", True),
    ("project_identity_independently_verified", None),
    ("source_verified_relation_edges", 2),
    ("candidate_need_groups_after_only_proven_reissue_merges", 4),
])
def test_receipt_only_quality_gate_rejects_authority_or_mixed_schema(key, value):
    c, p, m = _sources()
    p = _receipt_only_projects(p)
    p[key] = value
    with pytest.raises(ValueError, match="receipt-only project linkage"):
        audit(coverage=c, projects=p, market=m)


def test_receipt_only_quality_gate_rejects_inconsistent_counts():
    c, p, m = _sources()
    p = _receipt_only_projects(p)
    p["receipt_consistent_relation_edges"] = 3
    with pytest.raises(ValueError, match="project_linkage"):
        audit(coverage=c, projects=p, market=m)
