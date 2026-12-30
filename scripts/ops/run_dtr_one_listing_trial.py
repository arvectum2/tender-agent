"""Single exact successor trial; dry by default, no scheduler or database writer."""

import argparse
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.run_dtr_soap_shadow import run
from src.modules.daily_tender_run.soap_discovery import finite_successor
from src.modules.daily_tender_run.soap_discovery.generations import GenerationQueue
from src.modules.daily_tender_run.soap_discovery.queue_runner import inspect, tick
from src.modules.daily_tender_run.soap_discovery.resumable import (
    CollectionHold,
    directory,
    ident,
    js,
    put,
    read,
)
from src.modules.daily_tender_run.soap_discovery.runner import (
    governor_limit,
    queue_disk_admitted,
)
from src.modules.daily_tender_run.soap_discovery.soap_projection import digest

FIRST = "PRIZ-2026-12-29-77"
START = datetime(2026, 12, 30, tzinfo=UTC)
DEADLINE = datetime(2026, 12, 31, tzinfo=UTC)


def guarded_tick(plan_pin, worker, clock=lambda: datetime.now(UTC)):
    def invoke(root, pin, **kw):
        if (
            pin != plan_pin
            or kw.get("collect") is not True
            or not 1 <= kw["batch_size"] <= 2
        ):
            raise CollectionHold("trial_dispatch_scope")
        if kw.get("first_timeout") is not None:
            raise CollectionHold("trial_no_replay")
        original = kw["before_dispatch"]

        def exact(fresh, selected):
            return (
                START <= clock() < DEADLINE
                and ident(selected) == FIRST
                and len(fresh["cells"]) == 8
                and all(row["status"] == "MISSING" for row in fresh["cells"])
                and original(fresh, selected)
            )

        kw["before_dispatch"] = exact
        kw["provider_cutoff"] = DEADLINE
        return worker(root, pin, **kw)

    return invoke


def assert_initial_scope(home, root, raw, *, now):
    if not START <= now < DEADLINE:
        raise CollectionHold("trial_window")
    for name in ("ONE-LISTING-CLAIM.json", "latest.json", "STOP", "HOLD"):
        if os.path.lexists(home / name):
            raise CollectionHold("trial_previous_state")
    directory(home / "journal")
    if any((home / "journal").iterdir()):
        raise CollectionHold("trial_prior_intent")
    plan_pin = digest(read(root / "plan.json", 16384))
    state, eligible = inspect(root, plan_pin, GenerationQueue(root / "store"), now)
    if (
        len(state["cells"]) != 8
        or not all(row["status"] == "MISSING" for row in state["cells"])
        or not eligible
        or ident(eligible[0]) != FIRST
    ):
        raise CollectionHold("trial_plan_state")
    p = json.loads(raw)
    if "successor" not in p:
        raise CollectionHold("trial_successor_required")
    finite_successor.preserved(p, home)
    return plan_pin


def execute(
    policy,
    pin,
    *,
    manifest_pin,
    successor_approval=None,
    trial_approval=None,
    collect=False,
    clock=lambda: datetime.now(UTC),
    worker=tick,
):
    raw = read(policy, 65536)
    if digest(raw) != pin:
        raise CollectionHold("trial_policy_pin")
    p = json.loads(raw)
    home, root = policy.parent, Path(p["queue_root"])
    now = clock()
    plan_pin = assert_initial_scope(home, root, raw, now=now)
    candidate = read(home.parent / "MANIFEST.json", 65536)
    if digest(candidate) != manifest_pin:
        raise CollectionHold("trial_candidate_manifest_pin")
    files = json.loads(candidate)["files"]
    if files["home/policy.json"] != pin or files["queues/queue/plan.json"] != plan_pin:
        raise CollectionHold("trial_candidate_manifest_scope")
    if not collect:

        def never(*_a, **_kw):
            raise AssertionError("dry trial cannot dispatch")

        d = run(policy, pin, now=now, executor=never)
        return {
            "schema": "tender.dtr-one-listing-trial-preview/1",
            "source": "EIS_STOCK_READ_ONLY",
            "cell": FIRST,
            "max_listing_posts": 1,
            "max_archive_gets": 2,
            "claim_present": False,
            "provider_calls": 0,
            "db_writes": 0,
            "verified_historical_cells": d["history"]["historical_cells"],
            "policy_sha256": pin,
            "plan_sha256": plan_pin,
            "trial_deadline_utc": DEADLINE.isoformat(),
            "activation_allowed": False,
        }
    finite_successor.admission(p, home, pin, successor_approval)
    permit = read(home / "ONE-LISTING-ADMISSION.json", 4096)
    if trial_approval is None or digest(permit) != trial_approval:
        raise CollectionHold("trial_external_approval_required")
    if json.loads(permit) != {
        "schema": "tender.dtr-one-listing-external-admission/1",
        "policy_sha256": pin,
        "plan_sha256": plan_pin,
        "candidate_manifest_sha256": manifest_pin,
        "scope": FIRST,
        "max_listing_posts": 1,
        "max_archive_gets": 2,
        "deadline_utc": DEADLINE.isoformat(),
        "authority": "EXTERNALLY_REVIEWED_AND_OWNER_APPROVED_EXACT_ONE_LISTING",
    }:
        raise CollectionHold("trial_external_approval_scope")
    if not governor_limit(
        read(Path(p["governor"]), 65536), clock()
    ) or not queue_disk_admitted(root):
        raise CollectionHold("trial_resource_hold")
    now = clock()
    if assert_initial_scope(home, root, raw, now=now) != plan_pin:
        raise CollectionHold("trial_preflight_changed")
    put(
        home / "ONE-LISTING-CLAIM.json",
        js(
            {
                "schema": "tender.dtr-one-listing-claim/1",
                "policy_sha256": pin,
                "plan_sha256": plan_pin,
                "cell": FIRST,
                "approval_sha256": trial_approval,
                "claimed_at_utc": now.isoformat(),
            }
        ),
    )
    # Any uncertain outcome consumes this one-use claim, without an automatic retry.
    result = run(
        policy,
        pin,
        now=now,
        collect=True,
        executor=guarded_tick(plan_pin, worker, clock),
        successor_approval=successor_approval,
    )
    put(home / "ONE-LISTING-TERMINAL.json", js(result))
    return result


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--policy", type=Path, required=True)
    ap.add_argument("--policy-sha256", required=True)
    ap.add_argument("--candidate-manifest-sha256", required=True)
    ap.add_argument("--external-successor-approval-sha256")
    ap.add_argument("--external-trial-approval-sha256")
    ap.add_argument("--execute-owner-approved-once", action="store_true")
    a = ap.parse_args()
    try:
        result = execute(
            a.policy,
            a.policy_sha256,
            manifest_pin=a.candidate_manifest_sha256,
            successor_approval=a.external_successor_approval_sha256,
            trial_approval=a.external_trial_approval_sha256,
            collect=a.execute_owner_approved_once,
        )
    except (CollectionHold, OSError, ValueError, KeyError, TypeError, OverflowError):
        result = {
            "status": "HOLD_TRIAL",
            "provider_calls_unconfirmed": a.execute_owner_approved_once,
            "current_market_complete": False,
        }
    print(json.dumps(result, sort_keys=True))
    return 20 if result.get("status", "").startswith("HOLD") else 0


if __name__ == "__main__":
    raise SystemExit(main())
