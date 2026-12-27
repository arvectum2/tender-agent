"""Documented TA-014 discovery seed tests; never admit source or runtime."""

import ast
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILE = ROOT / "specs/014-sionika-electrical-procurement/discovery-profile.v1.json"


def load():
    return json.loads(FILE.read_text())


def test_candidate_cannot_admit_provider_or_inherit_it_policy():
    p = load()
    policy = p["owner_policy"]
    assert p["schema"] == "tender.sionika-electrical-discovery-profile-candidate/1"
    assert p["profile_id"] == "sionika-electrical"
    assert p["deployment_state"] == "SOURCE_ONLY_NOT_ADMITTED"
    assert p["purpose"] == "BUYER_ELECTRICAL_EQUIPMENT_DISCOVERY_ONLY"
    assert policy == {
        "equipment_supply_direction": True,
        "maximum_tender_price_rub": None,
        "competency_state": "OWNER_CONFIRMATION_REQUIRED",
        "qualification_state": "UNVERIFIED",
        "additional_paid_budget_rub": 0,
        "external_source_collection_enabled": False,
        "automatic_bid_enabled": False,
        "model_execution_enabled": False,
        "inherit_arvectum_it_policy": False,
    }
    assert {s["id"] for s in p["source_candidates"]} == {
        "S01",
        "S02",
        "S03",
        "S04",
        "S05",
        "S06",
        "S07",
    }
    assert all(
        s["admission"] == "NOT_ADMITTED_BY_THIS_PROFILE" for s in p["source_candidates"]
    )
    assert p["quality_boundary"]["runtime_effect"] == "NONE"


def test_ta_regexes_match_unmodified_existing_research_source():
    p = load()
    entry = p["keyword_evidence"][0]
    assert entry["source"]["symbol"] == "MATCHES"
    tree = ast.parse((ROOT / entry["source"]["path"]).read_text())
    node = next(
        n.value
        for n in tree.body
        if isinstance(n, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id == "MATCHES" for t in n.targets)
    )
    expected = [
        (
            ast.literal_eval(r.elts[0]),
            ast.literal_eval(r.elts[1]),
            ast.literal_eval(r.elts[2].args[0]),
        )
        for r in node.elts
    ]
    got = [(r["name"], r["legacy_relevance_score"], r["regex"]) for r in entry["rules"]]
    assert got == expected


def test_all_seed_regexes_compile_no_invented_code_mapping():
    p = load()
    assert [len(e["rules"]) for e in p["keyword_evidence"]] == [5, 2, 10]
    for e in p["keyword_evidence"]:
        for r in e["rules"]:
            assert r["regex_flags"] == ["IGNORECASE"]
            re.compile(r["regex"], re.IGNORECASE)
        assert len({r["name"] for r in e["rules"]}) == len(e["rules"])
    q = p["published_code_policy"]
    assert q["accepted_mapping"] == []
    assert q["mapping_status"] == "NO_APPROVED_OWNER_CODE_CATALOG"
    assert q["missing_code_requires_keyword_or_position_review"] is True
    assert q["internal_article_equivalence_requires_proof"] is True
    assert p["published_category_hints"]["category_only_requires_review"] is True


def test_title_cues_are_review_only_not_hard_exclusions():
    p = load()
    q = p["title_context_policy"]
    assert q["work_marker_alone_is_not_hard_exclusion"] is True
    assert q["mixed_scope_requires_positions_review"] is True
    assert q["accessory_scope_requires_review"] is True
    assert q["market_research_is_not_bid"] is True
    assert q["no_price_or_capability_inferred"] is True
    assert p["contextual_pq_seed"]["use"] == "OPT_IN_RESEARCH_ONLY_NOT_OWNER_PORTFOLIO"
    assert {"SVG", "PQ", "SVC"} <= set(
        p["contextual_pq_seed"]["ambiguous_aliases_require_context"]
    )
    # Explicitly no runtime profile/config entry.
    assert not (ROOT / "config/daily_tender_profiles/sionika-electrical.json").exists()
