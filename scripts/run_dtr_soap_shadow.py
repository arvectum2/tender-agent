#!/usr/bin/env python3
"""Dedicated bounded daily SOAP shadow; default dry, never a DTR DB writer."""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from contextlib import ExitStack
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.advance_soap_queue_daily_plan import extend
from scripts.run_soap_full_queue_pilot import pilot_lock
from src.modules.daily_tender_run.soap_discovery import finite_group, finite_successor
from src.modules.daily_tender_run.soap_discovery.backlog import load_plan
from src.modules.daily_tender_run.soap_discovery.failure import Failure
from src.modules.daily_tender_run.soap_discovery.full_screen import export_screened
from src.modules.daily_tender_run.soap_discovery.generations import GenerationQueue
from src.modules.daily_tender_run.soap_discovery.queue_runner import (
    closed_day,
    inspect,
    tick,
)
from src.modules.daily_tender_run.soap_discovery.resumable import (
    CollectionHold,
    Store,
    directory,
    ident,
    js,
    put,
    read,
    syncdir,
)
from src.modules.daily_tender_run.soap_discovery.runner import (
    cycle_lock,
    governor_limit,
    queue_disk_admitted,
)
from src.modules.daily_tender_run.soap_discovery.soap_catalog import (
    SliceKey,
    scan_slice,
)
from src.modules.daily_tender_run.soap_discovery.streaming import hash_stream, open_blob

REGIONS = ("77", "78")
DOCS = (
    "epNotificationEF2020",
    "epNotificationEZK2020",
    "epNotificationEOK2020",
    "purchaseNotice",
)
PROFILES = ("arvectum-it", "arvectum-it-223")
START = date(2026, 12, 27)
END = date(2026, 12, 29)
END_UTC = datetime(2026, 12, 31, tzinfo=UTC)
MAX_GETS = 16
MAX_TICKS = 48


def digest(raw):
    return sha256(raw).hexdigest()


def unsafe(c):
    fields = (
        "review",
        "retry_waiting",
        "retry_ready",
        "retry_reasons",
        "local_pending",
        "expired_links",
        "refresh_ready",
        "generation_count",
        "rate_limit_until_utc",
    )
    d = c.get("distinct", 0)
    return (
        c.get("status") == "REVIEW"
        or any(c.get(f) for f in fields)
        or (type(d) is int and d > MAX_GETS)
    )


def fresh_plan(root, now, *, mutate, dates=(START, END, END_UTC)):
    start, end, _ = dates
    pin = digest(read(root / "plan.json", 16384))
    old = load_plan(root, pin, full=True)
    if (
        old.first_day != start
        or not start <= old.last_day <= end
        or old.regions != REGIONS
        or set(old.document_types) != set(DOCS)
    ):
        raise CollectionHold("shadow_scope_changed")
    nextday = old.last_day + timedelta(days=1)
    if nextday <= min(end, closed_day(now)):
        a = extend(root, pin, nextday, now=now, apply=mutate)
        return (a["next_sha256"] if mutate else pin), a
    return pin, None


def historical(root, key, item, now):
    if item["format"] == "finite":
        store = Store(root / "store")
        d = store.cells / ident(key)
        raw = read(d / "receipt.json", 65536)
        if (
            digest(raw) != item["receipt_pin"]
            or digest(read(d / "commit.json", 65536)) != item["commit_pin"]
        ):
            raise CollectionHold("history_pin")
        captured = datetime.fromisoformat(json.loads(raw)["attempt_utc"])
        if captured.utcoffset() is None or captured > now:
            raise CollectionHold("history_clock")
        with store.locked():
            e = store.existing(key, captured, timedelta(days=2))
            if e is None:
                raise CollectionHold("history_missing")
            return tuple(n for b in e.archives for n in scan_slice(b, digest(b), key))
    if item["format"] != "generation":
        raise CollectionHold("history_format")
    q = GenerationQueue(root / "store")
    cell = q.root / "cells" / ident(key)
    if (
        digest(read(cell / "complete-v2.json", 65536)) != item["commit_pin"]
        or digest(read(cell / "listing-v2.json", 65536)) != item["receipt_pin"]
        or q.status(key, now=now)["status"] != "VERIFIED"
    ):
        raise CollectionHold("history_pin")
    return q


def history_export(root, pin, policy, *, now, destination=None):
    start, _, _ = finite_successor.scope(policy, (START, END, END_UTC))
    with ExitStack() as locks:
        locks.enter_context(cycle_lock(root))
        plan = load_plan(root, pin, full=True)
        q = GenerationQueue(root / "store")
        known = {}
        locked_roots = {root}
        for item in policy["history"]:
            r = Path(item["root"])
            directory(r)
            k = SliceKey(
                item["subsystem"],
                item["region"],
                date.fromisoformat(item["day"]),
                item["document_type"],
            )
            if k.day >= start or k in known or r == root:
                raise CollectionHold("history_scope")
            if r not in locked_roots:
                locks.enter_context(cycle_lock(r))
                locked_roots.add(r)
            known[k] = historical(r, k, item, now)
        planned = plan.keys()
        newkeys = tuple(k for k in planned if k.day <= closed_day(now))
        if set(known).intersection(newkeys):
            raise CollectionHold("historical_overlap")
        scopes = tuple(sorted((*known, *newkeys), key=ident))

        class Combined:
            def __init__(self):
                self.root = root.parent

            def status(self, k):
                p = known.get(k)
                if type(p) is tuple:
                    return {"status": "VERIFIED", "documents": len(p)}
                return (p or q).status(k, now=now)

            def iter_documents(self, k, **kwargs):
                p = known.get(k)
                if type(p) is tuple:
                    yield from p
                else:
                    yield from (p or q).iter_documents(k, **kwargs)

        merged = Combined()
        if destination is None:
            return {
                "historical_cells": len(known),
                "new_due_cells": len(newkeys),
                "historical_documents": sum(
                    merged.status(k)["documents"] for k in known
                ),
            }
        return export_screened(merged, scopes, PROFILES, now=now, output=destination)


def atomic_latest(path, data):
    new = json.loads(data)
    publication = datetime.fromisoformat(new["publication_utc"])
    observed = datetime.fromisoformat(new["observed_at_utc"])
    if (
        publication.utcoffset() != timedelta(0)
        or observed.utcoffset() != timedelta(0)
        or publication < observed
    ):
        raise CollectionHold("publication_clock")
    if os.path.lexists(path):
        previous = json.loads(read(path, 65536))
        old_observed = datetime.fromisoformat(previous["observed_at_utc"])
        old_publication = datetime.fromisoformat(previous["publication_utc"])
        if (
            publication < old_publication
            or observed < old_observed
            or (
                observed == old_observed
                and (
                    new["report_sha256"] != previous["report_sha256"]
                    or new["active_shortlist_sha256"]
                    != previous["active_shortlist_sha256"]
                )
            )
        ):
            raise CollectionHold("publication_regression")
    tmp = path.parent / (".latest-" + digest(data) + ".json")
    put(tmp, data)
    os.replace(tmp, path)
    syncdir(path.parent)


TERMINAL = {
    "PASS",
    "NO_WORK",
    "DAILY_TICK_CAP",
    "PAUSE_RESOURCE",
    "PAUSED",
    "HOLD",
    "HOLD_SOURCE_REVIEW",
}


def journal_complete(entry, reports, *, now=None):
    if now is None:
        now = datetime.now(UTC)
    try:
        directory(entry)
        raw = read(entry / "intent.json", 65536)
        intent = json.loads(raw)
        result = json.loads(read(entry / "result.json", 65536))
        if (
            set(intent) != {"plan_sha256", "at_utc"}
            or result["schema"] != "tender.dtr-soap-owner-latest/1"
            or result["status"] not in TERMINAL
            or result["tick_intent_sha256"] != digest(raw)
            or result["plan_sha256"] != intent["plan_sha256"]
            or result["tick_at_utc"] != intent["at_utc"]
        ):
            return False
        t = datetime.fromisoformat(intent["at_utc"])
        if t.utcoffset() != timedelta(0) or entry.name != "tick-" + t.isoformat(
            timespec="microseconds"
        ).replace(":", ""):
            return False
        output = reports / ("report-" + entry.name)
        directory(output)
        if Path(result["report_dir"]) != output:
            return False
        report = read(output / "REPORT.json", 4 * 1024 * 1024)
        data = json.loads(report)
        if (
            digest(report) != result["report_sha256"]
            or data["active_shortlist"]["sha256"] != result["active_shortlist_sha256"]
            or data["active_shortlist"]["observed_at_utc"] != result["observed_at_utc"]
        ):
            return False
        with open_blob(output / "active-shortlist.jsonl") as row_file:
            if hash_stream(row_file) != result["active_shortlist_sha256"]:
                return False
        observed = datetime.fromisoformat(result["observed_at_utc"])
        published = datetime.fromisoformat(result["publication_utc"])
        return (
            observed.utcoffset() == published.utcoffset() == timedelta(0)
            and t <= observed <= published <= now
        )
    except (CollectionHold, OSError, ValueError, TypeError, KeyError, OverflowError):
        return False


def attempt_status(home, status, now):
    data = js(
        {
            "schema": "tender.dtr-soap-shadow-attempt/1",
            "observed_at_utc": now.isoformat(),
            "status": status,
            "current_market_complete": False,
        }
    )
    path = home / "attempt-status.json"
    if os.path.lexists(path):
        old = json.loads(read(path, 65536))
        if datetime.fromisoformat(old["observed_at_utc"]) > now:
            raise CollectionHold("attempt_clock_regression")
    tmp = home / (".attempt-" + digest(data) + ".json")
    put(tmp, data)
    os.replace(tmp, path)
    syncdir(home)
    return json.loads(data)


def preflight_publication_clock(home, now):
    if now.utcoffset() != timedelta(0):
        raise CollectionHold("clock_timezone")
    for name, schema in (
        ("attempt-status.json", "tender.dtr-soap-shadow-attempt/1"),
        ("latest.json", "tender.dtr-soap-owner-latest/1"),
    ):
        path = home / name
        if not os.path.lexists(path):
            continue
        old = json.loads(read(path, 65536))
        if old["schema"] != schema:
            raise CollectionHold("clock_receipt_schema")
        obs = datetime.fromisoformat(old["observed_at_utc"])
        pub = (
            datetime.fromisoformat(old["publication_utc"])
            if name == "latest.json"
            else obs
        )
        if (
            obs.utcoffset() != timedelta(0)
            or pub.utcoffset() != timedelta(0)
            or not obs <= pub <= now
        ):
            raise CollectionHold("clock_regressed")


def summary(result):
    c = result["cells"]
    return {
        "states": dict(Counter(x["status"] for x in c)),
        "verified_archives": sum(x.get("verified", 0) for x in c),
        "pending_archives": sum(x.get("pending", 0) for x in c),
        "documents": sum(x.get("documents", 0) for x in c),
        "review_cells": sum(unsafe(x) for x in c),
        "rate_limit_until_utc": result.get("rate_limit_until_utc"),
        "oldest_incomplete": min(
            (
                x["slice"].split("-", 1)[1]
                for x in c
                if x["status"] not in ("VERIFIED", "NOT_DUE")
            ),
            default=None,
        ),
        "cells": c,
    }


def first_timeout(root, pin, proof, now):
    """Recognize one retained timeout without allowing another provider call."""
    blocked = [c for c in proof["cells"] if unsafe(c)]
    if proof["rate_limit_until_utc"] or len(blocked) != 1:
        return None
    c = blocked[0]
    if (
        c["status"] != "PENDING"
        or c.get("retry_reasons") != {"DOWNLOAD_TIMEOUT": 1}
        or c.get("retry_waiting", 0) + c.get("retry_ready", 0) != 1
        or unsafe(
            {
                k: v
                for k, v in c.items()
                if k not in {"retry_reasons", "retry_waiting", "retry_ready"}
            }
        )
    ):
        return None
    try:
        with cycle_lock(root):
            plan = load_plan(root, pin, full=True)
            planned = plan.keys()
            k = next(key for key in planned if ident(key) == c["slice"])
            _, due, claim = GenerationQueue(root / "store").base.first_timeout_claim(
                k, now
            )
    except (CollectionHold, OSError, ValueError, TypeError, KeyError, StopIteration):
        return None
    return {
        "slice": c["slice"],
        "due_at_utc": due.isoformat(),
        "state": "DUE" if now >= due else "BACKOFF",
        "same_listing_only": True,
        "retry_budget": 1,
    }, (k, claim)


def narrow_dispatch_diagnostic(cycle, root):
    """Only bounded categorical supervisor evidence, never exception or URL."""
    allowed = {
        "RESOURCE_HOLD",
        "TIMEOUT_NOT_DUE",
        "CALLER_STATE_CHANGED",
        "SUPERVISOR_TIMEOUT",
        "UNCLASSIFIED",
        *(f.name for f in Failure),
    }
    if type(cycle) is not dict:
        cycle = {}
    status = cycle.get("status")
    reason = cycle.get("reason")
    if status not in {"PASS", "HOLD", "PAUSED"}:
        status = "UNCONFIRMED"
    if reason is not None and (type(reason) is not str or reason not in allowed):
        reason = "UNCLASSIFIED"
    if status != "PASS" and reason is None:
        reason = "UNCLASSIFIED"
    path = root / "store/cells" / finite_successor.ONE_LISTING_CELL
    if os.path.lexists(path):
        stage = "CELL_INTENT_PRESENT_OR_UNCERTAIN"
    else:
        stage = "NO_DURABLE_CELL_INTENT"
    return {
        "schema": "tender.dtr-one-listing-diagnostic/1",
        "supervisor_status": status,
        "supervisor_reason": reason,
        "capture_stage": stage,
        "http_result_confirmed": False,
    }


def group_dispatch_diagnostic(cycle, action):
    """Retain a bounded status/reason even if the grouped dispatcher stopped."""
    allowed = {
        "RESOURCE_HOLD", "TIMEOUT_NOT_DUE", "CALLER_STATE_CHANGED",
        "SUPERVISOR_TIMEOUT", "UNCLASSIFIED", "ARCHIVE_ONLY_NOT_DUE",
        *(f.name for f in Failure),
    }
    c = cycle if type(cycle) is dict else {}
    status = c.get("status")
    reason = c.get("reason")
    if type(status) is not str or status not in {"PASS", "HOLD", "PAUSED"}:
        status = "NO_DISPATCH" if cycle is None else "UNCONFIRMED"
    if reason is not None and (type(reason) is not str or reason not in allowed):
        reason = "UNCLASSIFIED"
    if reason is None and status in {"HOLD", "PAUSED", "UNCONFIRMED"}:
        reason = "UNCLASSIFIED"
    if status == "NO_DISPATCH":
        reason = ("SOURCE_REVIEW" if action == "HOLD_SOURCE_REVIEW" else
                  "RESOURCE_HOLD" if action == "PAUSE_RESOURCE" else None)
    return {"schema": "tender.dtr-finite-dispatch-diagnostic/1",
            "supervisor_status": status, "supervisor_reason": reason,
            "http_result_confirmed": False}


def run(
    policy,
    pin,
    *,
    collect=False,
    now=None,
    executor=tick,
    successor_approval=None,
    one_listing=None,
    group_approval=None,
    group_source=None,
):
    if one_listing is not None and (not collect or successor_approval is not None):
        raise CollectionHold("trial_narrow_authority_only")
    raw = read(policy, 65536)
    if digest(raw) != pin:
        raise CollectionHold("policy_pin")
    p = json.loads(raw)
    grouped = "finite_group" in p
    if (
        (not grouped and (group_approval is not None or group_source is not None))
        or (grouped and (one_listing is not None or successor_approval is not None))
        or (not collect and (group_approval is not None or group_source is not None))
    ):
        raise CollectionHold("group_separate_authority_only")
    recovery_mode = p.get("recovery_mode", "legacy-stop")
    if recovery_mode not in ("legacy-stop", "one-first-sealed-timeout"):
        raise CollectionHold("shadow_recovery_policy")
    now = datetime.now(UTC) if now is None else now
    root = Path(p["queue_root"])
    home = policy.parent
    journal = home / "journal"
    reports = Path(p["reports_root"])
    governor = Path(p["governor"])
    for d in (root, home, journal, reports):
        directory(d)
    dates = finite_successor.scope(p, (START, END, END_UTC))
    start, end, cutoff = dates
    ancestor = finite_successor.predecessor(p, home)
    prior_trial = finite_successor.retained_prior_trial(p, home)
    with ExitStack() as locks:
        if ancestor is not None:
            locks.enter_context(pilot_lock(ancestor))
        if prior_trial is not None:
            locks.enter_context(pilot_lock(prior_trial))
        locks.enter_context(pilot_lock(home))
        if prior_trial is not None:
            finite_successor.retained_prior_trial(p, home)
        finite_successor.preserved(p, home)
        if grouped and not collect:
            finite_group.validate(p, home)
        claim_pin = None
        dispatch_pin = None
        if collect:
            if grouped:
                finite_group.admission(p, home, pin, group_source, group_approval, now)
            elif one_listing is None:
                finite_successor.admission(p, home, pin, successor_approval)
            else:
                if (
                    os.path.lexists(home / "ONE-LISTING-DISPATCH.json")
                    or os.path.lexists(home / "ONE-LISTING-TERMINAL.json")
                    or any(journal.iterdir())
                ):
                    raise CollectionHold("trial_dispatch_already_consumed")
                claim_pin = finite_successor.one_listing_admission(
                    p, home, pin, one_listing, now, claim_required=True
                )
            try:
                preflight_publication_clock(home, now)
            except (
                CollectionHold,
                OSError,
                ValueError,
                TypeError,
                KeyError,
                OverflowError,
            ):
                return {
                    "status": "HOLD_CLOCK_OR_RECEIPT",
                    "current_market_complete": False,
                }
        if collect and (
            os.path.lexists(home / "STOP") or os.path.lexists(home / "HOLD")
        ):
            return attempt_status(home, "STOPPED_OWNER_OR_REVIEW", now)
        if collect and now >= cutoff:
            return attempt_status(home, "PILOT_EXPIRED", now)
        if collect and any(
            not journal_complete(e, reports, now=now)
            for e in journal.iterdir()
            if e.name.startswith("tick-")
        ):
            return attempt_status(home, "HOLD_PREVIOUS_INCOMPLETE_TICK", now)
        queue_pin, roll = fresh_plan(
            root, now, mutate=collect and one_listing is None, dates=dates
        )
        with cycle_lock(root):
            before, eligible = inspect(
                root, queue_pin, GenerationQueue(root / "store"), now
            )
        proof = summary(before)
        if not collect:
            return {
                "status": "DRY",
                **(
                    {"predecessor_latest_sha256": p["successor"]["latest_sha256"]}
                    if ancestor
                    else {}
                ),
                "plan_sha256": queue_pin,
                "plan_roll": roll,
                "history": history_export(root, queue_pin, p, now=now),
                "coverage": proof,
                "provider_calls": 0,
                "current_market_complete": False,
            }
        before_ledger = None
        if grouped:
            before_ledger = finite_group.ledger(root, before["cells"])
            if not finite_group.prior_ledger(home, now, before_ledger):
                return {
                    "status": "PAUSED_CADENCE",
                    "current_market_complete": False,
                    "provider_calls": 0,
                }
        if one_listing is not None:
            if (
                queue_pin != one_listing["plan"]
                or roll is not None
                or len(before["cells"]) != 8
                or not all(c["status"] == "MISSING" for c in before["cells"])
                or not eligible
                or ident(eligible[0]) != finite_successor.ONE_LISTING_CELL
                or eligible[0].document_type != finite_successor.ONE_LISTING_DOC
            ):
                raise CollectionHold("trial_dispatch_scope")
            # This distinct one-use receipt is exclusive and durable even
            # if publication or the actual provider result is uncertain.
            raw_dispatch = js(
                {
                    "schema": "tender.dtr-one-listing-dispatch/1",
                    "policy_sha256": pin,
                    "plan_sha256": queue_pin,
                    "claim_sha256": claim_pin,
                    "approval_sha256": one_listing["approval"],
                    "at_utc": now.isoformat(),
                    "cell": finite_successor.ONE_LISTING_CELL,
                }
            )
            put(home / "ONE-LISTING-DISPATCH.json", raw_dispatch)
            dispatch_pin = digest(raw_dispatch)
        count = sum(
            e.name.startswith("tick-" + now.date().isoformat())
            for e in journal.iterdir()
        )
        d = journal / (
            "tick-" + now.isoformat(timespec="microseconds").replace(":", "")
        )
        d.mkdir(mode=0o700)
        intent = js({"plan_sha256": queue_pin, "at_utc": now.isoformat()})
        put(d / "intent.json", intent)
        action = "NO_WORK"
        cycle = None
        recovery = (
            first_timeout(root, queue_pin, proof, now)
            if recovery_mode == "one-first-sealed-timeout" and one_listing is None
            else None
        )
        maxcap = governor_limit(read(governor, 65536), datetime.now(UTC))
        if count >= MAX_TICKS:
            action = "DAILY_TICK_CAP"
        elif not maxcap or not queue_disk_admitted(root):
            action = "PAUSE_RESOURCE"
        elif proof["rate_limit_until_utc"] or (
            proof["review_cells"] and recovery is None
        ):
            action = "HOLD_SOURCE_REVIEW"
        elif recovery is not None and recovery[0]["state"] == "BACKOFF":
            # Preserve the original ledger and do not substitute another cell.
            action = "PAUSED"
        elif eligible or recovery is not None:
            original = {x["slice"]: x for x in before["cells"]}

            def guard(fresh, k):
                if one_listing is not None:
                    if (
                        finite_successor.one_listing_admission(
                            p,
                            home,
                            pin,
                            one_listing,
                            datetime.now(UTC),
                            claim_required=True,
                        )
                        != claim_pin
                        or digest(read(home / "ONE-LISTING-DISPATCH.json", 4096))
                        != dispatch_pin
                        or ident(k) != finite_successor.ONE_LISTING_CELL
                        or k.document_type != finite_successor.ONE_LISTING_DOC
                        or len(fresh["cells"]) != 8
                        or not all(c["status"] == "MISSING" for c in fresh["cells"])
                    ):
                        return False
                elif grouped:
                    finite_group.admission(
                        p, home, pin, group_source, group_approval, datetime.now(UTC)
                    )
                    if (
                        ident(k) == finite_group.CELL
                        or finite_group.ledger(root, fresh["cells"]) != before_ledger
                    ):
                        return False
                elif ancestor is not None:
                    finite_successor.admission(p, home, pin, successor_approval)
                actual = {x["slice"]: x for x in fresh["cells"]}
                if actual != original:
                    return False
                if recovery is not None:
                    return (
                        k == recovery[1][0] and actual[ident(k)]["status"] == "PENDING"
                    )
                if any(unsafe(x) for x in actual.values()):
                    return False
                return actual[ident(k)]["status"] in ("MISSING", "PENDING", "READY")

            before = executor(
                root,
                queue_pin,
                key_file=Path(p["key"]),
                governor_path=governor,
                batch_size=1 if recovery is not None else min(2, maxcap),
                collect=True,
                before_dispatch=guard,
                **({"first_timeout": recovery[1]} if recovery is not None else {}),
                **(
                    {"provider_cutoff": finite_successor.ONE_LISTING_CUTOFF}
                    if one_listing is not None
                    else {"provider_cutoff": finite_group.CUTOFF, "strict_first": True}
                    if grouped
                    else {}
                ),
            )
            cycle = before.get("cycle")
            action = (cycle or {}).get("status", "NO_WORK")
        proof = summary(before)
        recovery_after = (
            first_timeout(root, queue_pin, proof, datetime.now(UTC))
            if recovery_mode == "one-first-sealed-timeout"
            and proof["review_cells"]
            and one_listing is None
            else None
        )
        if proof["review_cells"] and recovery_after is None:
            action = "HOLD_SOURCE_REVIEW"
        if recovery_after is not None:
            proof["classified_recovery"] = recovery_after[0]
        if action.startswith("HOLD") and not os.path.lexists(home / "HOLD"):
            put(
                home / "HOLD",
                js(
                    {
                        "at_utc": now.isoformat(),
                        "reason": "SOURCE_OR_DISPATCH_REVIEW_REQUIRED",
                    }
                ),
            )
        output = reports / ("report-" + d.name)
        r = history_export(
            root, queue_pin, p, now=datetime.now(UTC), destination=output
        )
        started_by_day = Counter(
            c["slice"].split("-", 1)[1][:10]
            for c in proof["cells"]
            if c["status"] not in {"MISSING", "NOT_DUE"}
        )
        result = {
            "schema": "tender.dtr-soap-owner-latest/1",
            **(
                {"predecessor_latest_sha256": p["successor"]["latest_sha256"]}
                if ancestor
                else {}
            ),
            "tick_intent_sha256": digest(intent),
            "tick_at_utc": now.isoformat(),
            "publication_utc": datetime.now(UTC).isoformat(),
            "observed_at_utc": r["active_shortlist"]["observed_at_utc"],
            "scope": {
                "regions": list(REGIONS),
                "document_types": list(DOCS),
                "first_day": start.isoformat(),
                "last_allowed_day": end.isoformat(),
                "vendor_cutoff_utc": cutoff.isoformat(),
                "planned_cells_per_day": 8,
                "max_listing_cells": 8 * ((end - start).days + 1),
            },
            **(
                {
                    "dispatch_diagnostic": narrow_dispatch_diagnostic(cycle, root),
                    "authority_scope": {
                        "one_listing_only": True,
                        "cell": finite_successor.ONE_LISTING_CELL,
                        "document_type": finite_successor.ONE_LISTING_DOC,
                        "max_listing_posts": 1,
                        "max_archive_gets": 2,
                        "deadline_utc": finite_successor.ONE_LISTING_CUTOFF.isoformat(),
                        "dispatch_sha256": dispatch_pin,
                        "scheduler_activation": False,
                    },
                }
                if one_listing is not None
                else {}
            ),
            **(
                {
                    "finite_group_ledger": finite_group.ledger(root, before["cells"]),
                    "dispatch_diagnostic": group_dispatch_diagnostic(cycle, action),
                    "finite_group_admission_sha256": group_approval,
                    "finite_group_source_manifest_sha256": group_source,
                }
                if grouped
                else {}
            ),
            "started_cells_not_exact_post_counts": dict(started_by_day),
            "status": action,
            "closed_through": closed_day(now).isoformat(),
            "plan_sha256": queue_pin,
            "plan_roll": roll,
            "coverage": proof,
            "governor_cap": maxcap,
            "daily_tick_used_utc": count + 1,
            "daily_tick_cap": MAX_TICKS,
            "per_cell_archive_cap": MAX_GETS,
            "report_dir": str(output),
            "report_sha256": digest(read(output / "REPORT.json", 4 * 1024 * 1024)),
            "active_shortlist_sha256": r["active_shortlist"]["sha256"],
            "current_market_complete": False,
        }
        put(d / "result.json", js(result))
        try:
            atomic_latest(home / "latest.json", js(result))
            attempt_status(home, action, datetime.now(UTC))
        except (CollectionHold, OSError, ValueError, TypeError, KeyError):
            if not os.path.lexists(home / "HOLD"):
                put(
                    home / "HOLD",
                    js(
                        {
                            "at_utc": datetime.now(UTC).isoformat(),
                            "reason": "PUBLICATION_REVIEW_REQUIRED",
                        }
                    ),
                )
            raise
        return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--policy", type=Path, required=True)
    p.add_argument("--policy-sha256", required=True)
    p.add_argument("--owner-approved-scheduled-run", action="store_true")
    p.add_argument("--successor-approval-sha256")
    p.add_argument("--finite-group-approval-sha256")
    p.add_argument("--finite-group-source-manifest-sha256")
    a = p.parse_args()
    try:
        if a.finite_group_approval_sha256 is not None:
            now = datetime.now(UTC)
            if not finite_group.START <= now < finite_group.CUTOFF:
                print(
                    json.dumps(
                        {
                            "status": "NO_GROUP_WINDOW",
                            "current_market_complete": False,
                            "provider_calls": 0,
                        }
                    )
                )
                return 0
        result = run(
            a.policy,
            a.policy_sha256,
            collect=a.owner_approved_scheduled_run,
            successor_approval=a.successor_approval_sha256,
            group_approval=a.finite_group_approval_sha256,
            group_source=a.finite_group_source_manifest_sha256,
        )
    except (CollectionHold, OSError, ValueError, TypeError, KeyError, OverflowError):
        if a.owner_approved_scheduled_run:
            try:
                if digest(read(a.policy, 65536)) == a.policy_sha256:
                    with pilot_lock(a.policy.parent):
                        if a.finite_group_approval_sha256 is not None:
                            v = json.loads(read(a.policy, 65536))
                            if v.get("finite_group", {}).get(
                                "home_identity"
                            ) == finite_group.identity(a.policy.parent):
                                hold = a.policy.parent / "HOLD"
                                if not os.path.lexists(hold):
                                    put(
                                        hold,
                                        js(
                                            {
                                                "reason": "GROUP_INPUT_OR_EVIDENCE_REVIEW_REQUIRED",
                                                "at_utc": datetime.now(UTC).isoformat(),
                                            }
                                        ),
                                    )
                        attempt_status(
                            a.policy.parent, "HOLD_INPUT_OR_EVIDENCE", datetime.now(UTC)
                        )
            except (
                CollectionHold,
                OSError,
                ValueError,
                TypeError,
                KeyError,
                OverflowError,
            ):
                pass
        print(
            json.dumps(
                {"status": "HOLD_INPUT_OR_EVIDENCE", "current_market_complete": False}
            )
        )
        return 20
    print(json.dumps(result, sort_keys=True))
    return 20 if result["status"].startswith(("HOLD", "STOPPED")) else 0


if __name__ == "__main__":
    raise SystemExit(main())
