from datetime import UTC, date, datetime

import pytest

from src.modules.daily_tender_run.soap_discovery.regional_scope_registry import (
    Lane,
    make_plan,
)
from src.modules.daily_tender_run.soap_discovery.resumable import ident

NOW = datetime(2026, 12, 29, 12, tzinfo=UTC)
PIN = "a" * 64
DAY1 = date(2026, 12, 27)
DAY2 = date(2026, 12, 28)
EXPIRY = datetime(2026, 12, 31, tzinfo=UTC)


def finite(law, regions):
    return Lane(
        law,
        regions,
        (("epNotificationEF2020",) if law == "44fz" else ("purchaseNotice",)),
        "EXACT_FINITE_POLICY",
        PIN,
        DAY1,
        DAY2,
        EXPIRY,
    )


def run(lanes, states=None, *, now=NOW, hold=False, budget=5, reserve=1):
    return make_plan(
        lanes=lanes,
        receipt_states=states or {},
        now=now,
        interlock=hold,
        tick_ceiling=budget,
        archive_reserve=reserve,
    )


def test_historical_roster_and_official_flags_cannot_create_permits():
    a = Lane(
        "44fz",
        tuple(f"{code:02d}" for code in range(1, 100)),
        ("epNotificationEF2020",),
        "HISTORICAL_MEASUREMENT",
        PIN,
    )
    b = Lane("223fz", (), ("purchaseNotice",), "OFFICIAL_DESCRIPTOR_ONLY", PIN)
    result = run((a, b))
    assert result["candidate_review_queue"] == []
    assert result["registry"][0]["selectors"][0] == "01"
    assert result["registry"][1]["selectors"] == []
    assert result["nationwide_region_roster_verified"] is False
    with pytest.raises(ValueError, match="unconfirmed_policy_clock"):
        Lane(
            "44fz", ("77",), a.document_types, a.evidence_kind, PIN, DAY1, DAY2, EXPIRY
        )


def test_precise_finite_budget_fresh_first_and_law_balance():
    a = finite("44fz", ("77", "78"))
    b = finite("223fz", ("77", "78"))
    flags = {ident(k): "MISSING" for d in (a, b) for k in d.covered_keys()}
    r = run((a, b), flags, budget=4, reserve=1)
    assert r["any_dispatch_authorized"] is False
    assert r["candidate_cells_not_in_preview_budget"] == 5
    queue = r["candidate_review_queue"]
    assert [x["law"] for x in queue] == ["44fz", "223fz", "44fz"]
    assert {x["day"] for x in queue} == {DAY2.isoformat()}
    assert {x["region"] for x in queue} == {"77", "78"}


def test_do_not_relist_verified_unknown_timeout_or_unrolled():
    a = finite("44fz", ("77", "78", "42"))
    keys = [ident(k) for k in a.covered_keys()]
    flags = {
        keys[0]: "VERIFIED",
        keys[1]: "NO_CLOSED_OBSERVATION",
        keys[2]: "PENDING_TIMEOUT_REVIEW",
        keys[3]: "APPROVED_NOT_ROLLED",
        keys[4]: "MISSING",
    }
    r = run((a,), flags)
    assert [x["slice"] for x in r["candidate_review_queue"]] == [keys[4]]
    assert r["coverage_counts"] == {
        "VERIFIED_PRESERVE": 1,
        "PRIOR_ATTEMPT_RECONCILE": 3,
        "PLAN_ROLL_AND_RECONCILE_REQUIRED": 1,
        "CANDIDATE_FOR_REVIEW": 1,
    }


def test_hold_and_expiry_dominate_no_duplicate_or_future_receipt():
    a = finite("44fz", ("77",))
    k = ident(a.covered_keys()[0])
    flags = {k: "MISSING"}
    assert run((a,), flags, hold=True)["coverage_counts"] == {"ACTIVE_INTERLOCK": 2}
    expired = run((a,), flags, now=EXPIRY)
    assert expired["coverage_counts"] == {"FINITE_SCOPE_EXPIRED": 2}
    assert expired["candidate_review_queue"] == []
    with pytest.raises(ValueError, match="overlapping_finite_scope"):
        run((a, a), flags)
    with pytest.raises(ValueError, match="future_evidence"):
        run((a,), {k: "VERIFIED"}, now=datetime(2026, 12, 27, 22, tzinfo=UTC))


def test_cross_law_document_and_unknown_clock_fail_closed():
    with pytest.raises(ValueError, match="invalid_scope"):
        Lane(
            "223fz",
            ("77",),
            ("epNotificationEF2020",),
            "EXACT_FINITE_POLICY",
            PIN,
            DAY1,
            DAY2,
            EXPIRY,
        )
    with pytest.raises(ValueError, match="finite_clock"):
        Lane(
            "223fz",
            ("77",),
            ("purchaseNotice",),
            "EXACT_FINITE_POLICY",
            PIN,
            DAY1,
            DAY2,
            EXPIRY.replace(tzinfo=None),
        )
