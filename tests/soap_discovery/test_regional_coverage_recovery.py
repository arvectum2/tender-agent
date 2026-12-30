from datetime import UTC, date, datetime, timedelta

import pytest

from src.modules.daily_tender_run.soap_discovery.backlog import TYPES, PilotPlan
from src.modules.daily_tender_run.soap_discovery.regional_coverage import (
    capacity_floor,
    project,
)
from src.modules.daily_tender_run.soap_discovery.resumable import ident
from src.modules.daily_tender_run.soap_discovery.soap_catalog import SliceKey

START = date(2026, 12, 27)
OBS = datetime(2026, 12, 29, 3, 9, tzinfo=UTC)
PLAN = PilotPlan(
    "a" * 64, START, date(2026, 12, 28), ("77", "78"), tuple(t for _, t in TYPES)
)
HISTORY = (SliceKey("PRIZ", "77", START - timedelta(days=1)),)
NOW = OBS + timedelta(days=1)


def report(rows, *, now=NOW, observed_at=OBS, plan=PLAN):
    return project(
        plan=plan,
        approved_tail=date(2026, 12, 29),
        history=HISTORY,
        cells=rows,
        now=now,
        observed_at=observed_at,
        tick_ceiling=48,
    )


def test_visible_gap_counts_include_approved_closed_unrolled_day():
    rows = [{"slice": ident(k), "status": "VERIFIED"} for k in (*HISTORY, *PLAN.keys())]
    result = report(rows)
    assert result["observation_age_seconds"] == 86400
    assert (
        result["current_market_complete"]
        is result["nationwide_region_roster_verified"]
        is False
    )
    p223, p44 = result["profiles"]
    assert p44["states"] == {"APPROVED_NOT_ROLLED": 6, "VERIFIED": 13}
    assert p223["states"] == {"APPROVED_NOT_ROLLED": 2, "VERIFIED": 4}
    assert p44["oldest_unverified_closed"] == "2026-12-29"
    assert result["capacity"]["new_listing_cells_per_closed_day"] == 8


def test_open_day_is_not_missing_and_missing_proof_is_null():
    result = report([], now=OBS)
    assert result["profiles"][1]["states"] == {
        "NOT_DUE": 6,
        "NO_CLOSED_OBSERVATION": 13,
    }


def test_stock_timeout_remains_distinct_from_absence_or_source_complete():
    row = {
        "slice": ident(PLAN.keys()[0]),
        "status": "PENDING",
        "retry_reasons": {"DOWNLOAD_TIMEOUT": 1},
    }
    result = report([row])
    assert result["profiles"][1]["states"]["PENDING_TIMEOUT_REVIEW"] == 1
    assert result["profiles"][1]["verified"] == 0
    assert result["current_market_complete"] is False


def test_duplicate_foreign_future_or_contradictory_evidence_fails_closed():
    base = {"slice": ident(PLAN.keys()[0]), "status": "VERIFIED"}
    for bad in (
        [base, base],
        [dict(base, slice="PRIZ-2026-12-28-42")],
        [dict(base, pending=1)],
    ):
        with pytest.raises(ValueError):
            report(bad)
    observed_at = datetime(2026, 12, 27, 23, tzinfo=UTC)
    with pytest.raises(ValueError, match="future_cell_evidence"):
        report([base], observed_at=observed_at)


def test_capacity_is_law_specific_and_does_not_authorize_expansion():
    p = capacity_floor({"44fz": 99, "223fz": 99}, tick_ceiling=48)
    assert p["new_listing_cells_per_closed_day"] == 396
    assert p["minimum_ticks_shortfall_per_day"] == 348
    assert p["minimum_days_for_one_closed_day_of_listings"] == 9
    p = capacity_floor({"44fz": 3, "223fz": 2}, tick_ceiling=48)
    assert p["new_listing_cells_per_closed_day"] == 11
    with pytest.raises(ValueError):
        capacity_floor({"44fz": 3, "223fz": -1}, tick_ceiling=48)
