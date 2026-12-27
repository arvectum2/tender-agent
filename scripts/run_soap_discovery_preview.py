#!/usr/bin/env python3
"""Explicit bounded SOAP collection/preview, never starts the production DTR.

Read-only by default. --collect requires --plan-sha256 and permits one bounded pass into an already
initialized private store. No installation, credential loading, or retry.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.modules.daily_tender_run.profiles import load_daily_tender_profile
from src.modules.daily_tender_run.soap_discovery.backlog import load_plan, tick
from src.modules.daily_tender_run.soap_discovery.cancellation import (
    APPLICATION,
    PURCHASE,
)
from src.modules.daily_tender_run.soap_discovery.preview import preview_profiles
from src.modules.daily_tender_run.soap_discovery.resumable import (
    CollectionHold,
    Store,
    directory,
    ident,
    read,
)
from src.modules.daily_tender_run.soap_discovery.runner import cycle_lock
from src.modules.daily_tender_run.soap_discovery.soap_catalog import (
    MAX_ARCHIVES,
    MAX_BATCH_BYTES,
    MAX_SLICES,
    SliceKey,
    build_snapshot,
)
from src.modules.daily_tender_run.soap_discovery.soap_projection import COMPETITIVE44

NOTICE_TYPES = tuple(("PRIZ", t) for t in COMPETITIVE44) + (
    ("RI223", "purchaseNotice"),
)
EVENT_TYPES = (("PRIZ", PURCHASE), ("PRIZ", APPLICATION))
AGE = timedelta(days=2)
HOLD_ERRORS = (
    CollectionHold,
    OSError,
    ValueError,
    TypeError,
    KeyError,
    AttributeError,
    OverflowError,
    RecursionError,
)


def scope(now, regions, day=None, types=None, include_events=False):
    if (
        now.utcoffset() is None
        or type(include_events) is not bool
        or not regions
        or len(set(regions)) != len(regions)
    ):
        raise ValueError("scope")
    latest = min(
        now.astimezone(UTC).date(), now.astimezone(ZoneInfo("Europe/Moscow")).date()
    ) - timedelta(days=1)
    day = latest if day is None else day
    if type(day) is not date or day > latest or day < latest - timedelta(days=6):
        raise ValueError("closed_day_scope")
    allowed = NOTICE_TYPES + (EVENT_TYPES if include_events else ())
    if types is not None:
        if (
            not types
            or len(set(types)) != len(types)
            or not set(types) <= {t for _, t in allowed}
        ):
            raise ValueError("document_type_scope")
        allowed = tuple((s, t) for s, t in allowed if t in types)
    keys = tuple(SliceKey(s, r, day, t) for r in regions for s, t in allowed)
    if not keys or len(keys) > MAX_SLICES:
        raise ValueError("scope_cap")
    return keys


def report(root, keys, profiles, *, now, cycle=None):
    root = Path(root)
    directory(root)
    store = Store(root / "store")
    evidence = {}
    review = []
    size = 0
    count = 0
    with cycle_lock(root), store.locked():
        for k in keys:
            try:
                e = store.existing(k, now, AGE)
            except HOLD_ERRORS:
                review.append(ident(k))
                continue
            if e is None:
                continue
            size += sum(map(len, e.archives))
            count += len(e.archives)
            if size > MAX_BATCH_BYTES or count > MAX_ARCHIVES:
                return {
                    "status": "HOLD",
                    "reason": "PREVIEW_BATCH_BUDGET",
                    "scope": [ident(k) for k in keys],
                    "current_market_complete": False,
                    "cycle": cycle,
                    "profiles": None,
                }
            evidence[k] = e
        snapshot = build_snapshot(keys, evidence, now=now, max_age=AGE)
        results = preview_profiles(snapshot, profiles, now=now)
    cells = [
        {
            "slice": ident(c.key),
            "status": "REVIEW" if ident(c.key) in review else c.status,
            "receipt_sha256": c.receipt_sha256,
            "notices": len(c.notices),
            "events": len(c.events),
        }
        for c in snapshot.cells
    ]
    complete = (
        snapshot.scope_verified
        and not review
        and (cycle is None or cycle["status"] == "VERIFIED_SLICES")
    )
    return {
        "status": "OBSERVED_SCOPE_VERIFIED" if complete else "HOLD",
        "scope": [ident(k) for k in keys],
        "cells": cells,
        "revision_holds": len(snapshot.conflicts),
        "selected": len(snapshot.notices),
        "events": len(snapshot.events),
        "current_market_complete": False,
        "cycle": cycle,
        "profiles": [
            {
                "id": p.profile_id,
                "screened": len(p.rows),
                "in": sum(r.screening == "IN" for r in p.rows),
                "review_queue": len(p.review_queue),
                "cancellation_review": len(p.cancellation_review),
                "cancellation_scope_verified": p.cancellation_scope_verified,
                "deferred": p.deferred_count,
            }
            for p in results
        ],
    }



def screen_pinned_plan(root, pin, *, now):
    """DTR profile projection of verified SOAP cells; no collection or run writes."""
    if now.utcoffset() is None:
        raise ValueError("clock")
    root = Path(root)
    plan = load_plan(root, pin)
    latest = min(
        now.astimezone(UTC).date(), now.astimezone(ZoneInfo("Europe/Moscow")).date()
    ) - timedelta(days=1)
    outputs = []
    for profile, subsystem, law in (
        ("arvectum-it", "PRIZ", "44fz"),
        ("arvectum-it-223", "RI223", "223fz"),
    ):
        if load_daily_tender_profile(profile).law != law:
            raise ValueError("profile_law")
        plan_cells = plan.keys()
        selected = tuple(key for key in plan_cells if key.subsystem == subsystem)
        out = {
            "profile_id": profile, "law": law, "state": "UNOBSERVED",
            "planned_cells": [ident(key) for key in selected], "verified_cells": [],
            "counts": None, "current_market_complete": False,
        }
        if selected and any(key.day > latest for key in selected):
            out["state"] = "WAITING_CLOSED_SCOPE"
        elif selected:
            evidence = report(root, selected, (profile,), now=now)
            out["verified_cells"] = [
                {"slice": cell["slice"], "receipt_sha256": cell["receipt_sha256"]}
                for cell in evidence.get("cells", [])
                if cell["status"] == "VERIFIED_SLICE"
            ]
            out["state"] = "INCOMPLETE_SCOPE"
            if (
                evidence["status"] == "OBSERVED_SCOPE_VERIFIED"
                and evidence["revision_holds"] == 0
                and len(out["verified_cells"]) == len(selected)
            ):
                row, = evidence["profiles"]
                out["state"] = "OBSERVED_SCOPE_ONLY"
                out["counts"] = {
                    "screened": row["screened"], "matched": row["in"],
                    "review_queue": row["review_queue"],
                    "cancellation_review": row["cancellation_review"],
                    "cancellation_scope_verified": row["cancellation_scope_verified"],
                    "deferred": row["deferred"],
                }
        outputs.append(out)
    load_plan(root, pin)
    return {
        "schema": "tender.dtr-soap-scope/1",
        "status": (
            "OBSERVED_PROFILE_SCOPE"
            if any(row["state"] == "OBSERVED_SCOPE_ONLY" for row in outputs)
            else "HOLD"
        ),
        "evaluated_at_utc": now.astimezone(UTC).isoformat(),
        "plan_sha256": plan.sha256,
        "current_market_complete": False,
        "profiles": outputs,
    }


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--store-root", required=True, type=Path)
    p.add_argument("--region", action="append")
    p.add_argument(
        "--plan-sha256",
        help="Pinned finite plan.json in the store root; coverage-only mode",
    )
    p.add_argument(
        "--screen-plan", action="store_true",
        help="Read-only DTR profile counters from a pinned finite plan; never collects",
    )
    p.add_argument("--dtr-plan", action="store_true", help="Show closed-day recovery gaps with --screen-plan")
    p.add_argument("--date", type=date.fromisoformat)
    p.add_argument("--document-type", action="append")
    p.add_argument("--include-events", action="store_true")
    p.add_argument("--profile", action="append")
    p.add_argument("--collect", action="store_true")
    p.add_argument("--governor", type=Path)
    p.add_argument("--budget", type=int, choices=(1, 2), default=1)
    p.add_argument(
        "--full-queue",
        action="store_true",
        help="Schema 2 durable full-scope queue; batch size only paces downloads",
    )
    p.add_argument("--queue-key-file", type=Path)
    p.add_argument("--archive-batch", type=int, default=2)
    p.add_argument(
        "--screen-output",
        type=Path,
        help="Exclusive private full-queue screening export directory",
    )
    a = p.parse_args(argv)
    if a.dtr_plan and not a.screen_plan:
        p.error("--dtr-plan requires --screen-plan")
    profiles = tuple(a.profile or ("arvectum-it", "arvectum-it-223"))
    now = datetime.now(UTC)
    if a.screen_plan:
        if (
            not a.plan_sha256 or a.collect or a.full_queue or a.queue_key_file
            or a.screen_output or a.region or a.date or a.document_type or a.include_events
            or a.profile or a.governor or a.budget != 1 or a.archive_batch != 2
        ):
            p.error("--screen-plan requires only a finite plan pin and read-only scope")
        try:
            result = screen_pinned_plan(a.store_root, a.plan_sha256, now=now)
            if a.dtr_plan:
                from src.modules.daily_tender_run.soap_discovery.dtr_planner import (
                    recovery_plan,
                )

                plan = load_plan(a.store_root, a.plan_sha256)
                result["dtr_recovery_plan"] = recovery_plan(plan, result, now=now)
        except HOLD_ERRORS:
            result = {
                "schema": "tender.dtr-soap-scope/1", "status": "HOLD",
                "reason": "INPUT_OR_EVIDENCE_REVIEW", "current_market_complete": False,
            }
        print(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
        return 0 if result["status"] == "OBSERVED_PROFILE_SCOPE" else 20
    if a.full_queue:
        from src.modules.daily_tender_run.soap_discovery.queue_runner import (
            tick as queue_tick,
        )

        try:
            if (
                not a.plan_sha256
                or a.region
                or a.date
                or a.document_type
                or a.include_events
            ):
                raise ValueError("full_queue_scope")
            if a.screen_output is not None:
                from src.modules.daily_tender_run.soap_discovery.full_screen import (
                    export_screened,
                )
                from src.modules.daily_tender_run.soap_discovery.generations import (
                    GenerationQueue,
                )

                root = a.store_root
                if (
                    a.collect
                    or a.queue_key_file is not None
                    or a.screen_output.resolve().is_relative_to(root.resolve())
                ):
                    raise ValueError("screen_mode")
                with cycle_lock(root):
                    plan = load_plan(root, a.plan_sha256, full=True)
                    result = export_screened(
                        GenerationQueue(root / "store"),
                        plan.keys(),
                        profiles,
                        now=datetime.now(UTC),
                        output=a.screen_output,
                    )
            else:
                if a.profile:
                    raise ValueError("profile_requires_screen_output")
                result = queue_tick(
                    a.store_root,
                    a.plan_sha256,
                    key_file=a.queue_key_file,
                    governor_path=a.governor,
                    batch_size=a.archive_batch,
                    collect=a.collect,
                )
        except HOLD_ERRORS:
            result = {
                "status": "HOLD",
                "reason": "INPUT_OR_EVIDENCE_REVIEW",
                "current_market_complete": False,
            }
        print(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
        return (
            0
            if result["status"]
            in ("OBSERVED_SLICES_VERIFIED", "OBSERVED_SCOPE_SCREENED")
            else 20
        )
    if a.screen_output is not None:
        p.error("--screen-output requires --full-queue")
    if a.queue_key_file is not None:
        p.error("--queue-key-file requires --full-queue")
    if a.plan_sha256 is not None:
        try:
            if a.region or a.date or a.document_type or a.include_events or a.profile:
                raise ValueError("mixed_scope")
            result = tick(
                a.store_root,
                a.plan_sha256,
                clock=lambda: datetime.now(UTC),
                governor=(lambda: read(a.governor, 65536))
                if a.governor is not None
                else None,
                governor_path=a.governor,
                budget=a.budget,
                collect=a.collect,
            )
        except HOLD_ERRORS:
            result = {
                "status": "HOLD",
                "reason": "INPUT_OR_EVIDENCE_REVIEW",
                "current_market_complete": False,
            }
        print(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
        return 0 if result["status"] == "OBSERVED_SLICES_VERIFIED" else 20
    try:
        if not a.region:
            raise ValueError("region_required")
        if not profiles or len(profiles) > 16 or len(set(profiles)) != len(profiles):
            raise ValueError("profile_scope")
        for profile in profiles:
            load_daily_tender_profile(profile)
        keys = scope(
            now,
            tuple(a.region),
            a.date,
            tuple(a.document_type) if a.document_type else None,
            a.include_events,
        )
        cycle = None
        if a.collect:
            raise ValueError("pinned_plan_required")
        result = report(
            a.store_root, keys, profiles, now=datetime.now(UTC), cycle=cycle
        )
    except HOLD_ERRORS:
        result = {
            "status": "HOLD",
            "reason": "INPUT_OR_EVIDENCE_REVIEW",
            "current_market_complete": False,
            "profiles": None,
        }
    print(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
    return 0 if result["status"] == "OBSERVED_SCOPE_VERIFIED" else 20


if __name__ == "__main__":
    raise SystemExit(main())
