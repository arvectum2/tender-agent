from datetime import UTC, date, datetime
from types import SimpleNamespace

import pytest

from scripts import run_soap_discovery_preview as cli
from src.modules.daily_tender_run.soap_discovery import dtr_planner
from src.modules.daily_tender_run.soap_discovery.backlog import PilotPlan
from src.modules.daily_tender_run.soap_discovery.resumable import ident

NOW = datetime(2026, 12, 27, 9, tzinfo=UTC)
DAY = date(2026, 12, 26)
PIN = "a" * 64


def preview(plan, *, state="OBSERVED_SCOPE_ONLY"):
    plan_cells = plan.keys()
    return {
        "schema": "tender.dtr-soap-scope/1", "plan_sha256": PIN,
        "current_market_complete": False,
        "profiles": [
            {"profile_id": f"arvectum-it{suffix}", "law": law, "state": state,
             "verified_cells": [{"slice": ident(k), "receipt_sha256": "b" * 64}
                                for k in plan_cells if k.law == law]}
            for law, suffix in (("44fz", ""), ("223fz", "-223"))
        ],
    }


def test_two_verified_cells_leave_configured_gaps():
    plan = PilotPlan(PIN, DAY, DAY, ("77",), ("epNotificationEF2020","purchaseNotice"))
    report = dtr_planner.recovery_plan(plan, preview(plan), now=NOW)
    a, b = report["profiles"]
    assert (a["expected_cells_in_planned_regions"], a["verified_cells_in_closed_window"]) == (6, 1)
    assert (b["expected_cells_in_planned_regions"], b["verified_cells_in_closed_window"]) == (2, 1)
    assert a["state"] == b["state"] == "EVIDENCE_GAPS"
    assert all(m["plan_state"] == "OUTSIDE_APPROVED_PLAN" for p in (a, b) for m in p["missing"])
    assert report["closed_through"] == "2026-12-26"
    assert report["current_market_complete"] is report["product_cutover_approved"] is False


def test_in_plan_cell_without_receipt_is_not_a_new_scope():
    plan = PilotPlan(PIN, DAY, DAY, ("77",), ("epNotificationEF2020","purchaseNotice"))
    view = preview(plan)
    view["profiles"][1]["verified_cells"] = []
    b = dtr_planner.recovery_plan(plan, view, now=NOW)["profiles"][1]
    assert b["verified_cells_in_closed_window"] == 0
    assert {m["plan_state"] for m in b["missing"]} == {"RECEIPT_PENDING_OR_REVIEW","OUTSIDE_APPROVED_PLAN"}


def test_complete_configured_window_not_market_and_conflict_stays_review():
    plan = PilotPlan(PIN,date(2026,12,25),DAY,("77",),("epNotificationEF2020","epNotificationEZK2020","epNotificationEOK2020","purchaseNotice"))
    report = dtr_planner.recovery_plan(plan, preview(plan), now=NOW)
    assert all(p["state"]=="CLOSED_CONFIGURED_SCOPE_VERIFIED" and p["current_market_complete"] is False for p in report["profiles"])
    review = dtr_planner.recovery_plan(plan, preview(plan,state="INCOMPLETE_SCOPE"), now=NOW)
    assert all(p["state"]=="REVIEW_REQUIRED" and not p["missing"] for p in review["profiles"])
    assert not review["product_cutover_approved"]


def test_cross_law_or_future_claim_rejected():
    plan=PilotPlan(PIN,DAY,DAY,("77",),("epNotificationEF2020","purchaseNotice"))
    view=preview(plan)
    view["profiles"][0]["verified_cells"] = view["profiles"][1]["verified_cells"]
    with pytest.raises(ValueError,match="receipt_scope"):
        dtr_planner.recovery_plan(plan,view,now=NOW)
    future=date(2026,12,27)
    plan=PilotPlan(PIN,future,future,("77",),("purchaseNotice",))
    with pytest.raises(ValueError,match="receipt_scope"):
        dtr_planner.recovery_plan(plan,preview(plan),now=NOW)


def test_zero_lookback_does_not_mean_same_day_complete(monkeypatch):
    plan = PilotPlan(PIN,DAY,DAY,("77",),("epNotificationEF2020","purchaseNotice"))
    monkeypatch.setattr(dtr_planner,"load_daily_tender_profile",lambda key:SimpleNamespace(law="223fz" if key.endswith("-223") else "44fz",lookback_days=0))
    x=dtr_planner.recovery_plan(plan,preview(plan),now=NOW)
    assert all(r["state"]=="NO_CLOSED_WINDOW" and r["window_start"] is None for r in x["profiles"])
    assert x["same_day_coverage_verified"] is False


def test_recovery_view_cannot_start_collection(tmp_path):
    with pytest.raises(SystemExit) as e:
        cli.main(["--store-root",str(tmp_path),"--dtr-plan","--collect","--plan-sha256",PIN])
    assert e.value.code==2


def test_main_projects_recovery_plan_without_calling_collection(tmp_path, monkeypatch, capsys):
    plan = PilotPlan(PIN,DAY,DAY,("77",),("epNotificationEF2020","purchaseNotice"))
    monkeypatch.setattr(cli,"load_plan",lambda root,pin:plan)
    monkeypatch.setattr(cli,"screen_pinned_plan",lambda root,pin,now:preview(plan)|{"status":"OBSERVED_PROFILE_SCOPE"})
    assert cli.main(["--store-root",str(tmp_path),"--plan-sha256",PIN,"--screen-plan","--dtr-plan"])==0
    assert '"schema":"tender.dtr-soap-recovery-plan/1"' in capsys.readouterr().out
