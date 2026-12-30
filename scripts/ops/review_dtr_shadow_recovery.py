"""Read the exact retained shadow receipt with no provider calls or writes."""

import argparse
import json
import sys
from datetime import UTC, date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.run_dtr_soap_shadow import (
    DOCS,
    END,
    END_UTC,
    MAX_TICKS,
    REGIONS,
    START,
    TERMINAL,
    journal_complete,
)
from src.modules.daily_tender_run.soap_discovery.backlog import load_plan
from src.modules.daily_tender_run.soap_discovery.regional_coverage import (
    parse_utc,
    project,
)
from src.modules.daily_tender_run.soap_discovery.resumable import CollectionHold, read
from src.modules.daily_tender_run.soap_discovery.soap_catalog import (
    SliceKey,
    unique_object,
)
from src.modules.daily_tender_run.soap_discovery.soap_projection import digest

ATTEMPT_ONLY = {
    "STOPPED_OWNER_OR_REVIEW",
    "PILOT_EXPIRED",
    "HOLD_INPUT_OR_EVIDENCE",
    "HOLD_PREVIOUS_INCOMPLETE_TICK",
    "HOLD_CLOCK_OR_RECEIPT",
}


def review(policy, pin, *, now):
    def load(raw):
        return json.loads(raw, object_pairs_hook=unique_object)

    source = read(policy, 65536)
    if digest(source) != pin:
        raise CollectionHold("policy_pin")
    p = load(source)
    home = policy.parent
    reports = Path(p["reports_root"])
    latest_path = home / "latest.json"
    attempt_path = home / "attempt-status.json"
    cached = read(latest_path, 65536)
    latest = load(cached)
    t = parse_utc(latest["tick_at_utc"])
    entry = (
        home
        / "journal"
        / ("tick-" + t.isoformat(timespec="microseconds").replace(":", ""))
    )
    if (
        latest.get("current_market_complete") is not False
        or cached != read(entry / "result.json", 65536)
        or not journal_complete(entry, reports, now=now)
    ):
        raise CollectionHold("report_custody")
    plan = load_plan(Path(p["queue_root"]), latest["plan_sha256"], full=True)
    if (
        plan.first_day != START
        or plan.last_day > END
        or plan.regions != REGIONS
        or set(plan.document_types) != set(DOCS)
        or latest["daily_tick_cap"] != MAX_TICKS
        or latest["scope"]["last_allowed_day"] != END.isoformat()
        or latest["scope"]["vendor_cutoff_utc"] != END_UTC.isoformat()
    ):
        raise CollectionHold("scope_mismatch")
    report_raw = read(Path(latest["report_dir"]) / "REPORT.json", 4 * 1024 * 1024)
    if digest(report_raw) != latest["report_sha256"]:
        raise CollectionHold("report_pin")
    report = load(report_raw)
    if report["current_market_complete"] is not False:
        raise CollectionHold("market_claim")
    history = tuple(
        SliceKey(
            x["subsystem"],
            x["region"],
            date.fromisoformat(x["day"]),
            x["document_type"],
        )
        for x in p["history"]
    )
    attempt_raw = read(attempt_path, 65536)
    attempt = load(attempt_raw)
    if (
        attempt["schema"] != "tender.dtr-soap-shadow-attempt/1"
        or attempt["status"] not in TERMINAL | ATTEMPT_ONLY
        or attempt.get("current_market_complete") is not False
        or not parse_utc(latest["observed_at_utc"])
        <= parse_utc(attempt["observed_at_utc"])
        <= now
    ):
        raise CollectionHold("attempt_identity")
    result = project(
        plan=plan,
        approved_tail=END,
        history=history,
        cells=report["cells"],
        now=now,
        observed_at=parse_utc(latest["observed_at_utc"]),
        tick_ceiling=MAX_TICKS,
    )
    result.update(
        {
            "last_attempt_status": attempt["status"],
            "last_attempt_utc": attempt["observed_at_utc"],
            "retained_publication_status": latest["status"],
            "producer_report_sha256": latest["report_sha256"],
            "approved_vendor_cutoff_passed": now >= END_UTC,
            "provider_calls": 0,
            "service_or_queue_writes": 0,
        }
    )
    if (
        cached != read(latest_path, 65536)
        or source != read(policy, 65536)
        or attempt_raw != read(attempt_path, 65536)
    ):
        raise CollectionHold("readback_changed")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--policy", type=Path, required=True)
    parser.add_argument("--policy-sha256", required=True)
    a = parser.parse_args()
    try:
        result = review(a.policy, a.policy_sha256, now=datetime.now(UTC))
    except (CollectionHold, OSError, ValueError, TypeError, KeyError, OverflowError):
        result = {"status": "REVIEW_INCOMPLETE", "current_market_complete": False}
    print(json.dumps(result, sort_keys=True))
    return 20 if result.get("status") == "REVIEW_INCOMPLETE" else 0


if __name__ == "__main__":
    raise SystemExit(main())
