"""Read bounded approved scope and source evidence without extending either."""

import argparse
import json
import os
import sys
from datetime import UTC, date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.ops.review_dtr_shadow_recovery import review
from scripts.run_dtr_soap_shadow import DOCS, END, END_UTC, MAX_TICKS, REGIONS, START
from src.modules.daily_tender_run.soap_discovery.nsi_availability import (
    read_availability,
)
from src.modules.daily_tender_run.soap_discovery.regional_scope_registry import (
    Lane,
    make_plan,
)
from src.modules.daily_tender_run.soap_discovery.resumable import (
    CollectionHold,
    ident,
    read,
)
from src.modules.daily_tender_run.soap_discovery.soap_catalog import (
    SliceKey,
    unique_object,
)
from src.modules.daily_tender_run.soap_discovery.soap_projection import digest

HISTORICAL = "bb9423bfb8a77b96d29f341770b08edb0a5c29fa4f264bddf80e5cceea10857b"
DESCRIPTOR = "755b973953cb48517b2f32a082af37455ee6ab2dc5dc50fce46d994aa82a08f5"
DESCRIPTOR_NAME = "nsiAllList_all_20261226020138_0.xml.zip"


def inspect(policy, pin, historical, descriptor, *, now):
    report = review(policy, pin, now=now)
    roster = read(historical, 64 * 1024)
    nsizip = read(descriptor, 4 * 1024 * 1024)
    if digest(roster) != HISTORICAL or digest(nsizip) != DESCRIPTOR:
        raise CollectionHold("inventory_pin")
    historical_roster = json.loads(roster, object_pairs_hook=unique_object)
    codes = tuple(historical_roster["codes"])
    nsi = read_availability(nsizip, DESCRIPTOR_NAME)
    if (
        len(codes) != historical_roster["count"]
        or nsi["regional_catalog_verified"] is not False
        or nsi["law_223_catalog_verified"] is not False
        or nsi["automatic_request_allowed"] is not False
    ):
        raise CollectionHold("inventory_semantics")
    lanes = []
    docs = {"44fz": tuple(DOCS[:3]), "223fz": (DOCS[3],)}
    for law, types in docs.items():
        lanes.append(
            Lane(law, REGIONS, types, "EXACT_FINITE_POLICY", pin, START, END, END_UTC)
        )
        lanes.append(Lane(law, (), types, "OFFICIAL_DESCRIPTOR_ONLY", DESCRIPTOR))
    lanes.append(
        Lane("44fz", codes, docs["44fz"], "HISTORICAL_MEASUREMENT", HISTORICAL)
    )
    states = {}
    for c in report["by_region_type_day"]:
        k = SliceKey(
            "PRIZ" if c["law"] == "44fz" else "RI223",
            c["region"],
            date.fromisoformat(c["day"]),
            c["document_type"],
        )
        if ident(k) in states or len(c["states"]) != 1:
            raise CollectionHold("receipt_state_conflict")
        states[ident(k)] = next(iter(c["states"]))
    interlock = (
        os.path.lexists(policy.parent / "STOP")
        or os.path.lexists(policy.parent / "HOLD")
        or report["last_attempt_status"] != "PASS"
    )
    output = make_plan(
        lanes=tuple(lanes),
        receipt_states=states,
        now=now,
        interlock=interlock,
        tick_ceiling=MAX_TICKS,
        archive_reserve=16,
    )
    row = nsi["rows"]["nsiCustomerRegions"]
    output.update(
        {
            "retained_receipt_sha256": report["producer_report_sha256"],
            "official_nsi_descriptor_count": nsi["descriptor_count"],
            "official_regional_delivery_flags": {
                key: row[key]
                for key in (
                    "isAvailableForServices",
                    "dsAllUnloading",
                    "dsIncUnloading",
                    "as2Unloading",
                )
            },
            "provider_calls": 0,
            "service_or_queue_writes": 0,
        }
    )
    return output


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--policy", type=Path, required=True)
    ap.add_argument("--policy-sha256", required=True)
    ap.add_argument("--historical-roster", type=Path, required=True)
    ap.add_argument("--official-descriptor-archive", type=Path, required=True)
    a = ap.parse_args()
    try:
        result = inspect(
            a.policy,
            a.policy_sha256,
            a.historical_roster,
            a.official_descriptor_archive,
            now=datetime.now(UTC),
        )
    except (CollectionHold, OSError, ValueError, TypeError, KeyError, OverflowError):
        result = {"status": "REVIEW_INCOMPLETE", "current_market_complete": False}
    print(json.dumps(result, sort_keys=True))
    return 20 if result.get("status") == "REVIEW_INCOMPLETE" else 0


if __name__ == "__main__":
    raise SystemExit(main())
