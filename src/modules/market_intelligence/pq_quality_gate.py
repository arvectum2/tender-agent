"""Source-accountable S10 quality gate for a partial Power Quality market study.

A passing consistency audit describes supplied partial artifacts only; it grants no publication authority.
It is never evidence of exhaustive market discovery or signed contract prices.
"""
from __future__ import annotations

import argparse
import json
import re
from datetime import date
from pathlib import Path


def _month_inventory(coverage: dict) -> list[dict]:
    rows = coverage["period_search_coverage"]
    if not isinstance(rows, list) or not 1 <= len(rows) <= 60:
        raise ValueError("Invalid month inventory")
    months = []
    for row in rows:
        if not isinstance(row, dict):
            raise TypeError("Invalid month row")
        month = row.get("month")
        if not isinstance(month, str) or re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", month) is None:
            raise ValueError("Invalid month identity")
        parsed = date.fromisoformat(month + "-01")
        months.append(parsed.year * 12 + parsed.month)
        if row.get("coverage_state") not in (
            "query_scoped_first_page_only", "not_demonstrated",
        ):
            raise ValueError("Unverified month coverage state")
        if ("source_queries_with_verified_month_bounds" in row
                or row["coverage_state"] == "query_scoped_first_page_only"):
            n = row.get("source_queries_with_verified_month_bounds")
            if type(n) is not int or n < 0 or (
                (n > 0) != (row["coverage_state"] == "query_scoped_first_page_only")
            ):
                raise ValueError("Invalid month query evidence count")
    if months != list(range(months[0], months[-1] + 1)):
        raise ValueError("Invalid month inventory order, gap or duplicate")
    if "study_start" in coverage or "study_end" in coverage:
        try:
            start = date.fromisoformat(coverage["study_start"])
            end = date.fromisoformat(coverage["study_end"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("Invalid study dates") from exc
        if start > end or months[0] != start.year * 12 + start.month or months[-1] != end.year * 12 + end.month:
            raise ValueError("Month inventory does not cover declared study")
    return rows


def audit(*, coverage: dict, projects: dict, market: dict,
          data_platform: dict | None = None) -> dict:
    project_schema = projects.get("schema_version")
    if (coverage.get("schema_version") != "pq-discovery-coverage/1"
            or project_schema not in ("pq-reviewed-project-links-audit/1", "pq-reviewed-project-links-audit/2")
            or market.get("schema_version") != "pq-verified-partial-market/1"):
        raise ValueError("Unrecognized source-based MI report artifacts")
    # Preserve the historical arithmetic-only v1 contract; v2 cannot claim
    # independent source authentication or mix legacy authority-shaped keys.
    receipt_only = project_schema == "pq-reviewed-project-links-audit/2"
    groups_key = "candidate_need_groups_after_only_proven_reissue_merges"
    edges_key = "source_verified_relation_edges"
    if receipt_only:
        if (projects.get("evidence_boundary") != "supplied_review_receipt_consistency_only"
                or projects.get("original_bytes_independently_verified") is not False
                or projects.get("project_identity_independently_verified") is not False
                or groups_key in projects or edges_key in projects):
            raise ValueError("Invalid receipt-only project linkage evidence boundary")
        groups_key = "candidate_need_groups_after_receipt_consistent_reissue_merges"
        edges_key = "receipt_consistent_relation_edges"
    observed = coverage["candidate_denominator"]
    kinds = coverage["source_category_counts"]
    states = coverage["source_state_counts"]
    etp_native = coverage["primary_original_source_types"]

    def count(value: object) -> int:
        if type(value) is not int or value < 0:
            raise ValueError("Invalid nonnegative integer evidence count")
        return value

    for group in (kinds, states, etp_native):
        if not isinstance(group, dict):
            raise TypeError("Invalid evidence count mapping")
        for value in group.values():
            count(value)
    for artifact, fields in (
        (coverage, (
            "candidate_denominator", "numbered_223_candidate_lot_rows",
            "distinct_223_notice_numbers", "additional_lot_rows_sharing_223_notice",
            "commercial_or_nonstandard_candidate_rows",
            "unique_notice_or_etp_numbers_with_primary_original",
            "candidate_rows_with_primary_original",
            "candidate_rows_without_verified_primary_original",
        )),
        (projects, (
            "candidate_rows", groups_key, edges_key, "same_lot_reissue_links",
            "shared_parent_program_edges_no_contract_merge",
        )),
        (market, (
            "v29_candidate_leads", "source_number_223_leads",
            "source_223_lot_candidate_rows", "non_223_or_nonstandard_leads",
            "primary_eis_cases_with_files", "primary_etp_cases_verified",
            "primary_b2b_center_cases_verified", "verified_signed_contract_suppliers",
            "commission_facts_verified", "public_223_contract_register_lots",
        )),
    ):
        for field in fields:
            count(artifact[field])
    for field in (
        "primary_rad_223_cases_without_eis_originals",
        "primary_223_cases_with_originals_from_any_source",
    ):
        if field in market:
            count(market[field])
    # Current producer preserves the legacy residual for old consumers.
    # Historical extended artifacts instead used that field for other rows.
    if "non_223_or_nonstandard_candidate_rows" in market:
        other_rows = count(market["non_223_or_nonstandard_candidate_rows"])
        extra_lots = count(market["source_223_extra_lot_rows_sharing_notice"])
        if (
            extra_lots != market["source_223_lot_candidate_rows"] - market["source_number_223_leads"]
            or market["non_223_or_nonstandard_leads"] != other_rows + extra_lots
        ):
            raise ValueError("Inconsistent legacy residual and explicit lot counts")
    else:
        other_rows = market["non_223_or_nonstandard_leads"]
    period_rows = _month_inventory(coverage)
    unique_primary = coverage["unique_notice_or_etp_numbers_with_primary_original"]
    verified_rows = coverage["candidate_rows_with_primary_original"]
    groups = projects[groups_key]
    merges = projects["same_lot_reissue_links"]
    checks = [
        {
            "id": "candidate_partitions",
            "passed": (
                observed == sum(kinds.values()) == sum(states.values()) == market["v29_candidate_leads"]
                and kinds.get("223fz", 0) == coverage["numbered_223_candidate_lot_rows"]
                and kinds.get("commercial_or_unresolved", 0) + kinds.get("44fz_candidate_unverified", 0)
                == coverage["commercial_or_nonstandard_candidate_rows"]
            ),
            "expected": observed,
        },
        {
            "id": "distinct_223_notices_vs_lot_rows",
            "passed": (
                coverage["numbered_223_candidate_lot_rows"] ==
                coverage["distinct_223_notice_numbers"] +
                coverage["additional_lot_rows_sharing_223_notice"]
                and coverage["distinct_223_notice_numbers"] ==
                market["source_number_223_leads"]
                and coverage["numbered_223_candidate_lot_rows"] ==
                market["source_223_lot_candidate_rows"]
            ),
        },
        {
            "id": "true_non_223_candidate_rows",
            "passed": (
                coverage["commercial_or_nonstandard_candidate_rows"] ==
                other_rows ==
                observed - coverage["numbered_223_candidate_lot_rows"]
            ),
        },
        {
            "id": "distinct_primary_source_procedures",
            "passed": (
                unique_primary <= verified_rows <= observed
                and etp_native["original_commercial_etp_unique_cards"] + etp_native["original_b2b_center_unique_cards"] <= other_rows
                and etp_native["official_223_unique_notices_with_files"] <= states.get("original_eis_documents_verified", 0)
                and etp_native.get("native_rad_223_unique_notice_originals_without_eis_duplicates", 0) <= states.get("original_native_rad_223_etp_sha_verified", 0)
                and etp_native["original_commercial_etp_unique_cards"] <= states.get("original_commercial_card_html_sha_verified", 0)
                and etp_native["original_b2b_center_unique_cards"] <= states.get("original_commercial_b2b_html_sha_verified", 0)
                and states.get("original_eis_documents_verified", 0) +
                states.get("original_native_rad_223_etp_sha_verified", 0) <= coverage["numbered_223_candidate_lot_rows"]
                and states.get("original_commercial_card_html_sha_verified", 0) +
                states.get("original_commercial_b2b_html_sha_verified", 0) <= other_rows
                and all(
                    (etp_native.get(unique, 0) == 0) == (states.get(verified, 0) == 0)
                    for unique, verified in (
                        ("official_223_unique_notices_with_files", "original_eis_documents_verified"),
                        ("native_rad_223_unique_notice_originals_without_eis_duplicates", "original_native_rad_223_etp_sha_verified"),
                        ("original_commercial_etp_unique_cards", "original_commercial_card_html_sha_verified"),
                        ("original_b2b_center_unique_cards", "original_commercial_b2b_html_sha_verified"),
                    )
                )
                and unique_primary == sum(etp_native.values())
                and etp_native["official_223_unique_notices_with_files"] +
                etp_native.get("native_rad_223_unique_notice_originals_without_eis_duplicates", 0)
                <= coverage["distinct_223_notice_numbers"]
                and unique_primary ==
                etp_native["official_223_unique_notices_with_files"] +
                etp_native.get("native_rad_223_unique_notice_originals_without_eis_duplicates", 0) +
                etp_native["original_commercial_etp_unique_cards"] +
                etp_native["original_b2b_center_unique_cards"]
                and etp_native["official_223_unique_notices_with_files"] ==
                market["primary_eis_cases_with_files"]
                and etp_native.get("native_rad_223_unique_notice_originals_without_eis_duplicates", 0) ==
                market.get("primary_rad_223_cases_without_eis_originals", 0)
                and etp_native["official_223_unique_notices_with_files"] +
                etp_native.get("native_rad_223_unique_notice_originals_without_eis_duplicates", 0) ==
                market.get("primary_223_cases_with_originals_from_any_source", market["primary_eis_cases_with_files"])
                and etp_native["original_commercial_etp_unique_cards"] ==
                market["primary_etp_cases_verified"]
                and etp_native["original_b2b_center_unique_cards"] ==
                market["primary_b2b_center_cases_verified"]
            ),
        },
        {
            "id": "per_row_primary_source_coverage",
            "passed": (
                coverage["candidate_rows_with_primary_original"] +
                coverage["candidate_rows_without_verified_primary_original"] == observed
                and coverage["candidate_rows_with_primary_original"] ==
                sum(states.get(name, 0) for name in (
                    "original_eis_documents_verified",
                    "original_commercial_card_html_sha_verified",
                    "original_commercial_b2b_html_sha_verified",
                    "original_native_rad_223_etp_sha_verified"))
            ),
        },
        {
            "id": "project_linkage_is_reviewed_and_only_explicit_reissues_merge",
            "passed": (
                projects["candidate_rows"] == observed
                and (1 if observed else 0) <= groups <= observed
                # For a partition with n-g merges of distinct vertices, a single
                # largest connected component maximizes possible distinct edges.
                and observed - groups <= merges <= (observed - groups) * (observed - groups + 1) // 2
                and projects["shared_parent_program_edges_no_contract_merge"] <= observed * (observed - 1) // 2
                and (groups == observed if merges == 0 else groups < observed)
                and projects[edges_key] <= observed * (observed - 1)
                and projects["national_unique_project_count"] is None
                and projects["verified_equipment_market_value_rub"] is None
                and projects["same_lot_reissue_links"] +
                projects["shared_parent_program_edges_no_contract_merge"] ==
                projects[edges_key]
                and all(row.get("collapse_lots") is False for row in
                        projects["same_notice_distinct_lot_groups"])
            ),
        },
        {
            "id": "no_unverified_contract_or_tam_inference",
            "passed": (
                market["pq_equipment_market_value_rub"] is None
                and market["verified_signed_contract_suppliers"] == 0
                and market["sample_is_commission_bid_prices_not_signed_contracts"] is True
                and market["completeness"] == "partial_do_not_extrapolate"
            ),
        },
        {
            "id": "no_false_negative_on_unavailable_eis_files",
            "passed": (
                (sorted(market["primary_eis_no_document_cases"]) ==
                 sorted(coverage["eis_public_notice_ids_without_eis_originals"])
                 if "eis_public_notice_ids_without_eis_originals" in coverage
                 else len(market["primary_eis_no_document_cases"]) ==
                 states.get("official_notice_receipt_without_files", 0))
                and all(row["zero_procurements_claimed"] is False for row in
                        period_rows)
            ),
        },
    ]
    wrong = [row["id"] for row in checks if not row["passed"]]
    if wrong:
        raise ValueError("Source integrity/consistency gate failed: " + ", ".join(wrong))
    months_unknown = len(period_rows)
    missing_source = coverage["candidate_rows_without_verified_primary_original"]
    no_documents = market["primary_eis_no_document_cases"]
    if data_platform is not None and not isinstance(data_platform, dict):
        raise ValueError("Invalid Data Platform receipt")
    dp = data_platform or {}
    dp_status = dp.get("status") if data_platform is not None else "not_reported"
    pending = dp.get("pending")
    dp_pending = pending if type(pending) is int and pending >= 0 else None
    preserved = dp.get("original_shas_preserved")
    dp_preserved = preserved if type(preserved) is bool else None
    # This is an assessment of a supplied artifact, not independent proof
    # of extraction, original bytes, or runtime admission.
    source_count = dp.get("source_count")
    processed_count = dp.get("processed_count")
    dp_counts_consistent = (
        type(source_count) is int and source_count >= 0
        and type(processed_count) is int and 0 <= processed_count <= source_count
        and dp_pending is not None and processed_count + dp_pending == source_count
    )
    dp_complete = (
        dp_status == "complete" and dp_counts_consistent
        and source_count > 0 and dp_pending == 0 and dp_preserved is True
    )
    return {
        "schema_version": "pq-s10-quality-gate/1",
        "status": "partial_source_consistent_market_incomplete",
        "data_platform_extraction_status": dp_status,
        "data_platform_extraction_complete": dp_complete,
        "data_platform_receipt_counts_consistent": dp_counts_consistent,
        "data_platform_independently_verified": False,
        "study_period_bounds_declared": "study_start" in coverage and "study_end" in coverage,
        "data_platform_pending_source_files": dp_pending,
        "data_platform_source_bytes_preserved": dp_preserved,
        "source_arithmetic_consistency_passed": True,
        "full_market_acceptance_passed": False,
        **({
            "project_linkage_evidence_boundary": "supplied_review_receipt_consistency_only",
            "project_linkage_independently_verified": False,
        } if receipt_only else {}),
        "source_consistency_checks": checks,
        "observed_candidate_rows": observed,
        "unique_primary_source_procedures": coverage[
            "unique_notice_or_etp_numbers_with_primary_original"],
        "source_missing_candidate_rows": missing_source,
        "months_without_exhaustive_source_discovery_proof": months_unknown,
        "eis_cases_without_downloaded_originals": no_documents,
        "source_verified_commission_decisions": market["commission_facts_verified"],
        "public_223_contract_register_entries": market["public_223_contract_register_lots"],
        "verified_signed_contract_suppliers": 0,
        "market_volume_rub": None,
        "pending_gates": [
            "documented calendar-bound EIS and native ETP searches, not just number-based discovery",
            "primary original outcome/protocol sources for still-unverified commercial candidates",
            "signed supplier evidence where accessible; contract register price alone insufficient",
            "line-item PQ equipment price allocations for large EPC programs",
            "independent QA review of duplicate asset/project and legal rights restrictions",
            *(
                ["Data Platform SDK extraction blocked or unfinished; source SHA retained without promoting text"]
                if not dp_complete else []
            ),
        ],
    }


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--coverage", type=Path, required=True)
    p.add_argument("--projects", type=Path, required=True)
    p.add_argument("--market", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    result = audit(
        coverage=json.loads(args.coverage.read_text(encoding="utf-8")),
        projects=json.loads(args.projects.read_text(encoding="utf-8")),
        market=json.loads(args.market.read_text(encoding="utf-8")))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2),
                           encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "source_consistency_checks"},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
