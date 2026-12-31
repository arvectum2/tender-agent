"""Inert draft of the one-cell local READY successor. No runtime authority.

This module computes a review packet and verifies a separately staged queue.
It has no apply, dispatch, scheduler, approval-generation or transport entrypoint.
"""
from datetime import date, datetime, timedelta
from pathlib import Path

from . import finite_group, ready_requalification as requal
from .full_queue import FullQueue
from .resumable import directory, ident, js, read
from .soap_catalog import SliceKey
from .soap_projection import digest

PROPOSAL_PIN = "4954e5d226f06cfb7769d9215314cada800d78c065eceb9e706db578035b1b0c"
SEAL_PIN = "927380bed7b486847331cb602df473c66a1d1c80b5ec6e8601c0e908b72a108e"
SOURCE = "4d84b2906d3bb3eb00f3763d88b093d3261b8e7f"
TREE = "aec9021265ed247ba38a01295b86c91b30f7a3ef"
CUTOFF = finite_group.CUTOFF
MIN_INTERVAL = timedelta(minutes=30)
DOCS = ("epNotificationEF2020", "epNotificationEZK2020",
        "epNotificationEOK2020", "purchaseNotice")
SCOPE = {"regions": ["77", "78"], "document_types": list(DOCS),
         "first_day": "2026-12-29", "last_allowed_day": "2026-12-30",
         "vendor_cutoff_utc": CUTOFF.isoformat(), "planned_cells_per_day": 8,
         "max_listing_cells": 16}


KEYS = {ident(k): k for day in (date(2026,12,29), date(2026,12,30))
        for region in ("77","78") for doc in DOCS
        for k in (SliceKey("RI223" if doc == "purchaseNotice" else "PRIZ", region, day, doc),)}


def stamp(s):
    t = datetime.fromisoformat(s)
    requal.need(t.utcoffset() == timedelta(0), "successor_clock")
    return t


def draft(hold_raw, terminal_raw, intent_raw, proposal_raw, seal_raw, *, now):
    """Exact historical bytes -> owner-review packet, not approval."""
    requal.need(type(now) is datetime and now.utcoffset() == timedelta(0)
                and finite_group.START <= now < CUTOFF, "successor_cutoff")
    requal.need(tuple(map(digest, (hold_raw, terminal_raw, intent_raw, proposal_raw, seal_raw)))
                == (requal.HOLD_PIN, requal.TERMINAL_PIN, requal.INTENT_PIN,
                    PROPOSAL_PIN, SEAL_PIN), "successor_input_pins")
    hold, terminal, intent, proof, seal = map(requal.checked,
        (hold_raw, terminal_raw, intent_raw, proposal_raw, seal_raw))
    tick = stamp(terminal["tick_at_utc"])
    requal.need(hold == {"at_utc": tick.isoformat(), "reason": "SOURCE_OR_DISPATCH_REVIEW_REQUIRED"}
                and intent == {"at_utc": tick.isoformat(), "plan_sha256": finite_group.PLAN_PIN}
                and terminal["tick_intent_sha256"] == requal.INTENT_PIN
                and terminal["status"] == "HOLD"
                and terminal["current_market_complete"] is False
                and terminal["scope"] == SCOPE
                and terminal["plan_sha256"] == finite_group.PLAN_PIN
                and terminal["daily_tick_cap"] == 48 and terminal["daily_tick_used_utc"] == 5
                and terminal["governor_cap"] == 2 and terminal["per_cell_archive_cap"] == 16
                and tick <= stamp(terminal["publication_utc"])
                <= stamp(proof["observed_at_utc"]) <= now, "successor_prior_binding")
    rows = terminal["coverage"]["cells"]
    by = {row["slice"]: row for row in rows}
    key = ident(requal.KEY)
    requal.need(len(rows) == len(by) == 16 and set(by) == set(KEYS) and {r["status"] for r in rows}
                <= {"VERIFIED", "PENDING", "READY", "MISSING"}
                and {s: sum(r["status"] == s for r in rows) for s in ("VERIFIED","READY","PENDING","MISSING")}
                == {"VERIFIED":3,"READY":1,"PENDING":1,"MISSING":11}
                and by[key]["status"] == "READY", "successor_ready_scope")
    old = terminal["finite_group_ledger"]
    requal.need(set(old) == {k for k, row in by.items() if row["status"] != "MISSING"}
                and by[key]["distinct"] == by[key]["verified"] == 3
                and by[key]["documents"] == 204, "successor_ledger_scope")
    requal.need(proof["schema"] == "tender.dtr-ready-seal-proposal/1"
                and proof["state"] == "INERT_LOCAL_PROPOSAL_NOT_ADMITTED"
                and proof["source_commit"] == SOURCE and proof["source_tree"] == TREE
                and proof["hold_sha256"] == requal.HOLD_PIN
                and proof["terminal_sha256"] == requal.TERMINAL_PIN
                and proof["plan_sha256"] == finite_group.PLAN_PIN
                and proof["slice"] == key and proof["old_cell_ledger_sha256"] == old[key]
                and proof["seal_sha256"] == SEAL_PIN and proof["archive_count"] == 3
                and proof["documents"] == 204 and proof["provider_calls"] == 0
                and proof["queue_changed"] is False and proof["live_queue_changed"] is False
                and proof["old_hold_preserved"] is True
                and proof["receipt_chain_sha256"] == by[key]["receipt_chain_sha256"]
                == seal["receipt_chain_sha256"] and seal["documents"] == 204
                and seal["archive_count"] == seal["listed_count"] == 3,
                "successor_local_proof")
    new = {**old, key: proof["proposed_cell_ledger_sha256"]}
    requal.need(new[key] != old[key], "successor_transition")
    after = [({**r, "status": "VERIFIED"} if r["slice"] == key else r) for r in rows]
    not_before = max(now, tick + MIN_INTERVAL)
    requal.need(not_before < CUTOFF, "successor_cutoff")
    return {"schema": "tender.dtr-ready-successor-draft/1",
            "state": "INERT_NOT_AUTHORIZED", "provider_authority": False,
            "scheduler_activation": False, "old_hold_sha256": requal.HOLD_PIN,
            "old_terminal_sha256": requal.TERMINAL_PIN,
            "proposal_sha256": PROPOSAL_PIN, "seal_sha256": SEAL_PIN,
            "plan_sha256": finite_group.PLAN_PIN, "scope": SCOPE,
            "old_ledger": old, "successor_ledger": new, "successor_cells": after,
            "retained_tick_at_utc": tick.isoformat(), "prior_ticks_used": 5,
            "prior_tick_day_utc": tick.date().isoformat(),
            "remaining_utc_day_ticks": 43 if now.date() == tick.date() else 48,
            "not_before_utc": not_before.isoformat(), "max_ticks_per_utc_day": 48,
            "minimum_tick_interval_seconds": 1800, "max_gets_per_tick": 2,
            "max_archives_per_cell": 16, "relist_or_recovery": False,
            "cutoff_utc": CUTOFF.isoformat()}


def verify_staged_queue(old_root, new_root, hold_raw, terminal_raw, intent_raw,
                        proposal_raw, seal_raw, *, now):
    """Requalify an already prepared separate queue; never create or mutate it."""
    old_root, new_root = Path(old_root), Path(new_root)
    directory(old_root)
    directory(new_root)
    requal.need(not (old_root == new_root or old_root.is_relative_to(new_root)
                     or new_root.is_relative_to(old_root)), "successor_isolation")
    packet = draft(hold_raw, terminal_raw, intent_raw, proposal_raw, seal_raw, now=now)
    rows = packet["successor_cells"]
    ledger = packet["successor_ledger"]
    requal.need(digest(read(new_root / "plan.json", 65536)) == finite_group.PLAN_PIN
                and requal.started_ledger(new_root, rows, ledger) == ledger,
                "successor_staged_ledger")
    q = FullQueue(new_root / "store")
    wanted_blobs = set()
    with q.store.locked():
        for row in rows:
            k = KEYS[row["slice"]]
            state = q._status(k, verify_blobs=True, now=now)
            requal.need(state == {name: value for name, value in row.items() if name != "slice"},
                        "successor_staged_state")
            if row["status"] == "MISSING":
                continue
            d, _, listing, _ = q._listing(k)
            for _, entry_status, receipt in q._entries(k, d, listing):
                if entry_status == "VERIFIED":
                    wanted_blobs.add(receipt["archive_sha256"])
        requal.need({p.name for p in q.store.blobs.iterdir()} == wanted_blobs,
                    "successor_blob_roster")
        requal.need(read(q._cell(requal.KEY) / "complete-v2.json", 65536) == seal_raw
                    and requal.started_ledger(new_root, rows, ledger) == ledger
                    and digest(read(new_root / "plan.json", 65536)) == finite_group.PLAN_PIN,
                    "successor_staged_changed")
    return {"schema": "tender.dtr-ready-successor-stage-review/1",
            "draft_sha256": digest(js(packet)), "state": "VERIFIED_DRAFT_NOT_AUTHORIZED",
            "provider_calls": 0, "queue_changed": False,
            "verified_cells": 4, "pending_cells": 1, "missing_cells": 11,
            "documents": sum(row.get("documents", 0) for row in rows),
            "scheduler_activation": False}
