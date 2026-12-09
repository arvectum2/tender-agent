"""Finite pinned pilot queue; store receipts remain the only progress authority.
No rollover deletion, automatic plan extension, stale retry or network on import.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, date, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from src.modules.daily_tender_run.soap_discovery.resumable import (
    CollectionHold,
    Store,
    directory,
    ident,
    read,
)
from src.modules.daily_tender_run.soap_discovery.runner import (
    classify,
    cycle_lock,
    run_cycle,
)
from src.modules.daily_tender_run.soap_discovery.soap_catalog import (
    SliceKey,
    unique_object,
)
from src.modules.daily_tender_run.soap_discovery.soap_projection import (
    COMPETITIVE44,
    digest,
)

TYPES = tuple(("PRIZ", t) for t in COMPETITIVE44) + (("RI223", "purchaseNotice"),)
AGE = timedelta(days=2)
PLAN_FIELDS = {"schema", "first_day", "last_day", "regions", "document_types"}


@dataclass(frozen=True)
class PilotPlan:
    sha256: str
    first_day: date
    last_day: date
    regions: tuple[str, ...]
    document_types: tuple[str, ...]

    def keys(self):
        return tuple(
            SliceKey(sub, region, self.first_day + timedelta(days=i), typ)
            for i in range((self.last_day - self.first_day).days + 1)
            for region in self.regions
            for sub, typ in TYPES
            if typ in self.document_types
        )


def load_plan(root: Path, expected_sha: str, *, full=False):
    directory(root)
    raw = read(root / "plan.json", 16384)
    if digest(raw) != expected_sha:
        raise CollectionHold("plan_identity")
    d = json.loads(raw, object_pairs_hook=unique_object)
    if (
        not isinstance(d, dict)
        or set(d) != PLAN_FIELDS
        or type(d["schema"]) is not int
        or d["schema"] != (2 if full else 1)
    ):
        raise ValueError("plan_schema")
    first, last = date.fromisoformat(d["first_day"]), date.fromisoformat(d["last_day"])
    if (
        first.isoformat() != d["first_day"]
        or last.isoformat() != d["last_day"]
        or last < first
        or (not full and (last - first).days >= 7)
    ):
        raise ValueError("plan_window")
    regions, types = d["regions"], d["document_types"]
    if (
        type(regions) is not list
        or not regions
        or (not full and len(regions) > 2)
        or len(set(regions)) != len(regions)
        or any(type(r) is not str for r in regions)
    ):
        raise ValueError("plan_regions")
    if (
        type(types) is not list
        or not types
        or len(set(types)) != len(types)
        or not set(types) <= {t for _, t in TYPES}
    ):
        raise ValueError("plan_types")
    plan = PilotPlan(expected_sha, first, last, tuple(regions), tuple(types))
    plan.keys()
    return plan


def inspect(root, expected_sha, *, now):
    root = Path(root)
    directory(root)
    if now.utcoffset() is None:
        raise ValueError("clock")
    store = Store(root / "store")
    latest = min(
        now.astimezone(UTC).date(), now.astimezone(ZoneInfo("Europe/Moscow")).date()
    ) - timedelta(days=1)
    with cycle_lock(root):
        plan = load_plan(root, expected_sha)
        keys = plan.keys()
        due = tuple(k for k in keys if k.day <= latest)
        future = tuple(k for k in keys if k.day > latest)
        verified, review, missing = classify(store, due, now, AGE)
        # A backwards clock or a prematurely acquired future slice must not
        # silently remove it from review. This is a cooperative store check.
        v2, r2, _m2 = classify(store, future, now, AGE)
        clock_conflicts = tuple(k for k in future if k in v2 or k in r2)
        if clock_conflicts:
            review.extend(clock_conflicts)
        future = tuple(k for k in future if k not in clock_conflicts)
    ended = latest > plan.last_day
    # Keep every planned cell visible, including unresolved ones after rollover.
    candidates = () if ended or clock_conflicts else tuple(missing)
    status = (
        "HOLD"
        if review or missing or clock_conflicts
        else "OBSERVED_SLICES_VERIFIED"
        if not future
        else "WAITING_CLOSED_DAY"
    )
    result = {
        "status": status,
        "window_ended": ended,
        "plan_sha256": plan.sha256,
        "first_day": plan.first_day.isoformat(),
        "last_day": plan.last_day.isoformat(),
        "closed_through": latest.isoformat(),
        "verified": [ident(k) for k in verified],
        "review": [ident(k) for k in review],
        "missing": [ident(k) for k in missing],
        "not_due": [ident(k) for k in future],
        "next": [ident(k) for k in candidates[:2]],
        "current_market_complete": False,
    }
    return result, candidates


def tick(
    root,
    expected_sha,
    *,
    clock,
    governor=None,
    governor_path=None,
    budget=1,
    collect=False,
    cycle=run_cycle,
):
    if type(collect) is not bool or type(budget) is not int or not 1 <= budget <= 2:
        raise ValueError("tick_policy")
    before, eligible = inspect(root, expected_sha, now=clock())
    outcome = None
    if collect and governor is None:
        raise ValueError("governor_required")
    if not collect or not eligible:
        before["cycle"] = None
        return before
    if collect and eligible:
        # run_cycle revalidates exact store state under its own lock; no
        # destructive updates and no replay if another cooperative tick won.
        # Recheck plan bytes immediately before admission.
        def admitted_governor():
            plan = load_plan(Path(root), expected_sha)
            now = clock()
            if (
                now.utcoffset() is None
                or min(
                    now.astimezone(UTC).date(),
                    now.astimezone(ZoneInfo("Europe/Moscow")).date(),
                )
                - timedelta(days=1)
                > plan.last_day
            ):
                raise CollectionHold("plan_window_ended")
            return governor()

        outcome = cycle(
            root,
            eligible[:budget],
            clock=clock,
            governor=admitted_governor,
            budget=budget,
            **(
                {"plan_sha": expected_sha, "governor_path": governor_path}
                if governor_path is not None
                else {}
            ),
        )
    after, _ = inspect(root, expected_sha, now=clock())
    after["cycle"] = outcome
    if outcome is not None and outcome["status"] != "VERIFIED_SLICES":
        after["status"] = "HOLD"
    return after
