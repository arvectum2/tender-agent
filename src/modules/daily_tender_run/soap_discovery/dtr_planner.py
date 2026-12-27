"""Plan the remaining closed-day SOAP coverage for the two DTR profiles.

The stock collector still owns admission, transport and retries. This module
does not call it, publish to DTR, or infer geographic market coverage.
"""
from __future__ import annotations

import re
from datetime import UTC, timedelta
from zoneinfo import ZoneInfo

from src.modules.daily_tender_run.profiles import load_daily_tender_profile
from src.modules.daily_tender_run.soap_discovery.resumable import ident
from src.modules.daily_tender_run.soap_discovery.soap_catalog import SliceKey
from src.modules.daily_tender_run.soap_discovery.soap_projection import COMPETITIVE44

DEFINITIONS = (
    ("arvectum-it", "44fz", "PRIZ", COMPETITIVE44),
    ("arvectum-it-223", "223fz", "RI223", ("purchaseNotice",)),
)
RECEIPT_SHA = re.compile("[0-9a-f]{64}")


def recovery_plan(plan, view, *, now):
    """Map actual verified receipts to the closed part of each profile window."""
    if (
        now.utcoffset() is None
        or view.get("schema") != "tender.dtr-soap-scope/1"
        or view.get("plan_sha256") != plan.sha256
        or view.get("current_market_complete") is not False
    ):
        raise ValueError("scope_identity")
    closed_through = min(now.astimezone(UTC).date(), now.astimezone(ZoneInfo("Europe/Moscow")).date()) - timedelta(days=1)
    plan_cells = plan.keys()
    planned = {ident(key): key for key in plan_cells}
    observed = view["profiles"]
    rows = {row["profile_id"]: row for row in observed}
    if len(observed) != len(DEFINITIONS) or set(rows) != {row[0] for row in DEFINITIONS}:
        raise ValueError("profile_identity")
    result = []
    for profile_id, law, subsystem, documents in DEFINITIONS:
        profile = load_daily_tender_profile(profile_id)
        row = rows[profile_id]
        if profile.law != law or row.get("law") != law:
            raise ValueError("profile_law")
        dates = tuple(
            closed_through - timedelta(days=offset)
            for offset in reversed(range(profile.lookback_days))
        )
        required = tuple(
            SliceKey(subsystem, region, day, typ)
            for day in dates for region in plan.regions for typ in documents
        )
        verified = set()
        for witness in row["verified_cells"]:
            name = witness["slice"]
            if (
                name in verified or name not in planned or planned[name].law != law
                or planned[name].day > closed_through
                or not RECEIPT_SHA.fullmatch(witness["receipt_sha256"])
            ):
                raise ValueError("receipt_scope")
            verified.add(name)
        missing = [
            {
                "slice": ident(key), "region": key.region, "day": key.day.isoformat(),
                "document_type": key.document_type,
                "plan_state": (
                    "RECEIPT_PENDING_OR_REVIEW"
                    if ident(key) in planned else "OUTSIDE_APPROVED_PLAN"
                ),
            }
            for key in required if ident(key) not in verified
        ]
        result.append({
            "profile_id": profile_id,
            "law": law,
            "regions": list(plan.regions),
            "window_start": dates[0].isoformat() if dates else None,
            "window_end": dates[-1].isoformat() if dates else None,
            "expected_cells_in_planned_regions": len(required),
            "verified_cells_in_closed_window": len(required) - len(missing),
            "missing": missing,
            "state": (
                "NO_CLOSED_WINDOW"
                if not required else "EVIDENCE_GAPS" if missing else
                "CLOSED_CONFIGURED_SCOPE_VERIFIED"
                if row["state"] == "OBSERVED_SCOPE_ONLY" else "REVIEW_REQUIRED"
            ),
            "cancellation_scope_verified": False,
            "current_market_complete": False,
        })
    return {
        "schema": "tender.dtr-soap-recovery-plan/1",
        "plan_sha256": plan.sha256,
        "closed_through": closed_through.isoformat(),
        "same_day_coverage_verified": False,
        "current_market_complete": False,
        "product_cutover_approved": False,
        "profiles": result,
    }
