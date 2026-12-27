#!/usr/bin/env python3
"""Pace a fixed, owner-approved one-cell SOAP pilot without resubmitting any request."""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import stat
import sys
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from src.modules.daily_tender_run.soap_discovery.backlog import load_plan
from src.modules.daily_tender_run.soap_discovery.full_queue import checked_key
from src.modules.daily_tender_run.soap_discovery.queue_runner import tick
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

MAX_TOTAL_GETS = 16
MAX_GETS_PER_CYCLE = 2


@contextmanager
def pilot_lock(root):
    lock = root / "pilot.lock"
    fd = os.open(lock, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        before = os.fstat(fd)
        if (
            not stat.S_ISREG(before.st_mode)
            or before.st_nlink != 1
            or before.st_uid != os.getuid()
            or stat.S_IMODE(before.st_mode) != 0o600
            or not os.path.samestat(before, lock.lstat())
        ):
            raise CollectionHold("pilot_lock_identity")
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
        if not os.path.samestat(before, lock.lstat()):
            raise CollectionHold("pilot_lock_changed")
    finally:
        os.close(fd)


def cell_action(state, *, already_started, total_cap):
    if (
        state.get("review")
        or state.get("retry_waiting")
        or state.get("retry_ready")
        or state.get("retry_reasons")
        or state.get("local_pending")
        or state.get("expired_links")
        or state.get("refresh_ready")
        or state.get("generation_count")
    ):
        return "STOP_REVIEW"
    kind = state["status"]
    if kind == "MISSING":
        return "STOP_PREVIOUS_ATTEMPT" if already_started else "START_FIRST_LISTING"
    listed = state.get("listed")
    distinct = state.get("distinct")
    verified = state.get("verified")
    pending = state.get("pending")
    if not (
        type(listed) is int
        and type(distinct) is int
        and type(verified) is int
        and type(pending) is int
        and 0 < distinct <= listed
        and 0 <= verified <= distinct
        and pending == distinct - verified
    ):
        return "STOP_REVIEW"
    if distinct > total_cap:
        return "STOP_TOTAL_GET_CAP"
    if not already_started:
        return "STOP_FOREIGN_ATTEMPT"
    if kind == "VERIFIED" and pending == 0:
        return "COMPLETE"
    if kind == "READY" and pending == 0:
        return "SEAL_LOCAL"
    if kind == "PENDING" and pending > 0:
        return "CONTINUE_SAVED_ARCHIVES"
    return "STOP_REVIEW"


def run(
    root, pin, *, exact_cell, key_file, governor, total_cap, collect=False, execute=tick
):
    if type(total_cap) is not int or not 2 <= total_cap <= MAX_TOTAL_GETS:
        raise ValueError("total_get_cap")
    root = Path(root)
    directory(root)
    g = Path(governor)
    if not g.is_absolute() or g.resolve() != g:
        raise CollectionHold("governor_identity")
    with pilot_lock(root):
        plan = load_plan(root, pin, full=True)
        (key,) = plan.keys()
        if ident(key) != exact_cell:
            raise CollectionHold("pilot_cell_mismatch")
        history = root / "pilot-start.json"
        pattern = js(
            {
                "schema": 1,
                "slice": exact_cell,
                "plan_sha256": pin,
                "max_gets": total_cap,
            }
        )
        started = os.path.lexists(history)
        if started and read(history, 65536) != pattern:
            raise CollectionHold("pilot_start_identity")
        before = execute(root, pin, collect=False)
        (state,) = before["cells"]
        if state["slice"] != exact_cell:
            raise CollectionHold("pilot_report_binding")
        action = cell_action(state, already_started=started, total_cap=total_cap)
        proof = {
            "schema": "tender.soap-fixed-cell-pilot/1",
            "slice": exact_cell,
            "plan_sha256": pin,
            "total_get_cap": total_cap,
            "current_market_complete": False,
            "action": action,
            "state": state,
            "cycle": None,
        }
        if not collect or action in {
            "COMPLETE",
            "STOP_REVIEW",
            "STOP_PREVIOUS_ATTEMPT",
            "STOP_TOTAL_GET_CAP",
            "STOP_FOREIGN_ATTEMPT",
        }:
            return proof
        if before["rate_limit_until_utc"] or not queue_disk_admitted(root):
            return proof | {"action": "PAUSE_RESOURCE_OR_PROVIDER"}
        cap = governor_limit(read(g, 65536), datetime.now(UTC))
        if not cap:
            return proof | {"action": "PAUSE_RESOURCE_OR_PROVIDER"}
        checked_key(key_file, root)

        def guard(fresh, key):
            (latest,) = fresh["cells"]
            if (
                ident(key) != exact_cell
                or latest != state
                or os.path.lexists(history) != started
                or (started and read(history, 65536) != pattern)
                or cell_action(latest, already_started=started, total_cap=total_cap)
                != action
            ):
                return False
            if action == "START_FIRST_LISTING":
                put(history, pattern)
            return True

        result = execute(
            root,
            pin,
            key_file=key_file,
            governor_path=g,
            batch_size=min(MAX_GETS_PER_CYCLE, total_cap, cap),
            collect=True,
            before_dispatch=guard,
        )
        (after,) = result["cells"]
        if after["slice"] != exact_cell:
            raise CollectionHold("pilot_report_binding")
        cycle = result.get("cycle") or {}
        if cycle.get("reason") == "CALLER_STATE_CHANGED":
            final_action = "STOP_STATE_CHANGED"
        elif cycle.get("status") == "PAUSED":
            final_action = "PAUSE_RESOURCE_OR_PROVIDER"
        else:
            final_action = cell_action(
                after, already_started=os.path.lexists(history), total_cap=total_cap
            )
        return proof | {
            "action": final_action,
            "state": after,
            "cycle": result["cycle"],
        }


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--store-root", required=True, type=Path)
    p.add_argument("--plan-sha256", required=True)
    p.add_argument("--exact-cell", required=True)
    p.add_argument("--queue-key-file", required=True, type=Path)
    p.add_argument("--governor", required=True, type=Path)
    p.add_argument("--total-get-cap", type=int, default=16)
    p.add_argument("--collect", action="store_true")
    a = p.parse_args(argv)
    try:
        out = run(
            a.store_root,
            a.plan_sha256,
            exact_cell=a.exact_cell,
            key_file=a.queue_key_file,
            governor=a.governor,
            total_cap=a.total_get_cap,
            collect=a.collect,
        )
    except (CollectionHold, OSError, ValueError, TypeError, KeyError, OverflowError):
        out = {
            "schema": "tender.soap-fixed-cell-pilot/1",
            "action": "STOP_INPUT_OR_EVIDENCE",
            "current_market_complete": False,
        }
    print(json.dumps(out, sort_keys=True, separators=(",", ":")))
    return 0 if out["action"] == "COMPLETE" else 20


if __name__ == "__main__":
    raise SystemExit(main())
