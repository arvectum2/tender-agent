#!/usr/bin/env python3
"""Append the next closed day to a pinned, durable DTR SOAP collection plan.

Default dry run. An authorized apply updates only the private plan file; no
provider, DB, queue-cell or history cleanup action is part of this script.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from src.modules.daily_tender_run.soap_discovery.backlog import load_plan
from src.modules.daily_tender_run.soap_discovery.full_queue import FullQueue
from src.modules.daily_tender_run.soap_discovery.queue_runner import closed_day
from src.modules.daily_tender_run.soap_discovery.resumable import (
    CollectionHold,
    directory,
    js,
    put,
    read,
    syncdir,
)
from src.modules.daily_tender_run.soap_discovery.runner import cycle_lock
from src.modules.daily_tender_run.soap_discovery.soap_projection import digest


def extend(root, prior_pin, target_day, *, now, apply=False):
    root = Path(root)
    directory(root)
    if (
        now.utcoffset() is None
        or type(target_day) is not date
        or type(apply) is not bool
    ):
        raise CollectionHold("roll_parameters")
    with cycle_lock(root):
        FullQueue(root / "store")
        old = load_plan(root, prior_pin, full=True)
        if target_day != old.last_day + timedelta(days=1) or target_day > closed_day(
            now
        ):
            raise CollectionHold("one_consecutive_closed_day_required")
        before = read(root / "plan.json", 16384)
        if digest(before) != prior_pin:
            raise CollectionHold("plan_identity")
        raw = js(
            {
                "schema": 2,
                "first_day": old.first_day.isoformat(),
                "last_day": target_day.isoformat(),
                "regions": list(old.regions),
                "document_types": list(old.document_types),
            }
        )
        new_pin = digest(raw)
        if apply:
            history = root / "plan-history"
            if not os.path.lexists(history):
                history.mkdir(mode=0o700)
                syncdir(root)
            directory(history)
            saved = history / (prior_pin + ".json")
            if os.path.lexists(saved):
                if read(saved, 16384) != before:
                    raise CollectionHold("prior_plan_history_identity")
            else:
                put(saved, before)
            # Exclusive staging retains failures for review; the live plan is
            # replaced only after checking bytes under the same collector lock.
            tmp = root / (".next-" + new_pin + ".json")
            put(tmp, raw)
            if read(root / "plan.json", 16384) != before or read(tmp, 16384) != raw:
                raise CollectionHold("plan_changed")
            os.replace(tmp, root / "plan.json")
            syncdir(root)
            load_plan(root, new_pin, full=True)
        return {
            "schema": "tender.dtr-soap-plan-roll/1",
            "mode": "APPLIED" if apply else "DRY_RUN",
            "prior_sha256": prior_pin,
            "next_sha256": new_pin,
            "first_day": old.first_day.isoformat(),
            "last_day": target_day.isoformat(),
            "added_cells": len(old.regions) * len(old.document_types),
            "regions": list(old.regions),
            "document_types": list(old.document_types),
            "provider_requests": 0,
            "source_archive_removal": False,
        }


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--store-root", type=Path, required=True)
    p.add_argument("--prior-plan-sha256", required=True)
    p.add_argument("--append-closed-day", type=date.fromisoformat, required=True)
    p.add_argument("--apply-authorized", action="store_true")
    a = p.parse_args(argv)
    try:
        r = extend(
            a.store_root,
            a.prior_plan_sha256,
            a.append_closed_day,
            now=datetime.now(UTC),
            apply=a.apply_authorized,
        )
    except (CollectionHold, OSError, ValueError, TypeError, KeyError, OverflowError):
        print(
            json.dumps(
                {
                    "schema": "tender.dtr-soap-plan-roll/1",
                    "mode": "HOLD",
                    "provider_requests": 0,
                },
                sort_keys=True,
            )
        )
        return 20
    print(json.dumps(r, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
