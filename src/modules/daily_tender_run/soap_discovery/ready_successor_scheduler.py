"""Distinct R4 ready-successor scheduler consumer. No registration writer.
Run only from a separately authorized sealed-source native scheduler. This
module cannot authorize itself or consume an R3 finite-group admission.
"""

import os
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

from scripts.run_dtr_soap_shadow import atomic_latest, history_export, unsafe
from scripts.run_soap_full_queue_pilot import pilot_lock

from . import finite_group as fg
from . import finite_successor as fs
from . import ready_requalification as rq
from . import ready_successor as suc
from . import successor_registration as reg
from .generations import GenerationQueue
from .queue_runner import inspect, tick
from .resumable import directory, ident, js, put, read, syncdir
from .runner import cycle_lock
from .soap_projection import digest

DRAFT_PIN = "9f3b698806ede8fdffa58b2c1b3334b88951d1c47f7e677fc616e40a333948ca"
SOURCE_SCHEMA = "tender.dtr-ready-successor-r4-scheduler-source/1"
REGISTER_SCHEMA = "tender.dtr-ready-successor-r4-native-registration/1"
AUTH_SCHEMA = "tender.dtr-ready-successor-r4-owner-authorization/1"
IA_SCHEMA = "tender.dtr-ready-successor-r4-independent-admission/1"
INTENT_SCHEMA = "tender.dtr-ready-successor-r4-tick-intent/1"
RESULT_SCHEMA = "tender.dtr-ready-successor-r4-tick-result/1"
AUTHORITY = "EXTERNALLY_REVIEWED_AND_OWNER_APPROVED_EXACT_R4_SUCCESSOR"


def pinned(path, pin, cap=65536):
    raw = read(path, cap)
    rq.need(digest(raw) == pin, "r4_artifact_pin")
    return raw, rq.checked(raw)


def wall_clock():
    return datetime.now(UTC)


def iso(t):
    rq.need(type(t) is datetime and t.utcoffset() == timedelta(0), "r4_clock")
    return t.isoformat()


def registration(
    home, *, draft_pin, registration_pin, review_pin, authority_pin, source_pin, now
):
    """Validate separately supplied exact immutable owner/IA/native artifacts.
    Authenticated pin delivery remains outside this source; never issue any
    of those artifacts. Revalidate old HOLD on each invocation and guard.
    """
    iso(now)
    rq.need(fg.START <= now < suc.CUTOFF, "r4_cutoff")
    home = Path(home)
    directory(home)
    rq.need(draft_pin == DRAFT_PIN, "r4_exact_draft")
    _, d = pinned(home / "R4-DRAFT.json", draft_pin)
    rq.need(
        d["schema"] == "tender.dtr-ready-successor-registration-draft/1"
        and d["state"] == "INERT_REGISTRATION_DRAFT_NOT_AUTHORIZED"
        and d["registration_created"] is False
        and d["provider_authority"] is False
        and d["scheduler_activation"] is False
        and d["forbidden_consumer"] == "FINITE_GROUP_R3"
        and d["roots_sha256"] == reg.ROOTS_PIN
        and digest(js(d["root_identities"])) == reg.ROOTS_PIN
        and d["stage_receipt_sha256"] == reg.STAGE_PIN
        and d["old_hold_sha256"] == rq.HOLD_PIN
        and d["old_terminal_sha256"] == rq.TERMINAL_PIN
        and d["old_journal_sha256"] == reg.JOURNAL_PIN
        and d["scope"] == suc.SCOPE
        and d["plan_sha256"] == fg.PLAN_PIN
        and d["cutoff_utc"] == suc.CUTOFF.isoformat()
        and d["prior_ticks_used"] == 5
        and d["prior_tick_day_utc"] == "2026-12-31"
        and d["max_ticks_per_utc_day"] == 48
        and d["minimum_tick_interval_seconds"] == 1800
        and d["max_gets_per_tick"] == 2
        and d["max_archives_per_cell"] == 16
        and d["relist_or_recovery"] is False
        and d["max_new_listing_cells"] == 11
        and len(d["never_relist_cells"]) == 5,
        "r4_draft_scope",
    )
    ids = d["root_identities"]
    old_home = Path(ids["old_home"][0])
    old = Path(ids["old_queue"][0])
    stage = Path(ids["new_stage"][0])
    queue = Path(ids["new_queue"][0])
    base = Path(ids["future_home_parent"][0])
    rq.need(
        str(home) == ids["future_home"]
        and home.parent == base
        and queue == stage / "queue"
        and all(
            fg.identity(path) == ids[key]
            for key, path in (
                ("old_home", old_home),
                ("old_queue", old),
                ("new_stage", stage),
                ("new_queue", queue),
                ("future_home_parent", base),
            )
        )
        and fg.identity(home)[1] == fg.identity(base)[1]
        and fg.identity(home)[2]
        not in {x[2] for x in ids.values() if isinstance(x, list)},
        "r4_root_identity",
    )
    for p in (home / "journal", home / "reports"):
        directory(p)
    rq.need(
        not os.path.lexists(home / "FINITE-GROUP-ADMISSION.json")
        and not os.path.lexists(home / "SUCCESSOR-ADMISSION.json"),
        "r4_no_legacy_authority",
    )
    _, review = pinned(home / "R4-INDEPENDENT.json", review_pin, 4096)
    rq.need(
        review
        == {
            "schema": IA_SCHEMA,
            "verdict": "GO",
            "draft_sha256": draft_pin,
            "source_manifest_sha256": source_pin,
            "scope": AUTHORITY,
            "reviewed_at_utc": review["reviewed_at_utc"],
        }
        and suc.stamp(d["observed_at_utc"])
        <= suc.stamp(review["reviewed_at_utc"])
        <= now,
        "r4_independent_scope",
    )
    _, auth = pinned(home / "R4-AUTHORIZATION.json", authority_pin, 4096)
    rq.need(
        auth
        == {
            "schema": AUTH_SCHEMA,
            "actual_owner_confirmed": True,
            "draft_sha256": draft_pin,
            "source_manifest_sha256": source_pin,
            "independent_sha256": review_pin,
            "scope": AUTHORITY,
            "approved_at_utc": auth["approved_at_utc"],
            "owner_message_id": auth["owner_message_id"],
            "owner_reply_to": auth["owner_reply_to"],
            "natural_schedule_only": True,
        }
        and all(
            re.fullmatch(r"Sentinel_[0-9a-f]{32}", auth[k])
            for k in ("owner_message_id", "owner_reply_to")
        )
        and auth["owner_message_id"] != auth["owner_reply_to"]
        and suc.stamp(review["reviewed_at_utc"])
        <= suc.stamp(auth["approved_at_utc"])
        <= now,
        "r4_authorization_scope",
    )
    _, native = pinned(home / "R4-REGISTRATION.json", registration_pin, 4096)
    rq.need(
        native
        == {
            "schema": REGISTER_SCHEMA,
            "scope": AUTHORITY,
            "draft_sha256": draft_pin,
            "source_manifest_sha256": source_pin,
            "independent_sha256": review_pin,
            "authorization_sha256": authority_pin,
            "home_identity": fg.identity(home),
        },
        "r4_registration_scope",
    )
    fs.verify_sealed_source(
        Path(__file__).resolve().parents[4], source_pin, expected_schema=SOURCE_SCHEMA
    )
    old_terminal = read(old_home / "latest.json", 65536)
    rq.need(
        digest(old_terminal) == rq.TERMINAL_PIN
        and digest(read(old_home / "HOLD", 4096)) == rq.HOLD_PIN
        and digest(read(old / "plan.json", 65536)) == fg.PLAN_PIN
        and digest(read(queue / "plan.json", 65536)) == fg.PLAN_PIN
        and digest(read(stage / "INACTIVE-RECEIPT.json", 65536)) == reg.STAGE_PIN
        and reg.history(old_home, old_terminal) == d["old_consumed_ticks"],
        "r4_old_hold_or_stage_drift",
    )
    old_policy = rq.checked(read(old_home / "policy.json", 65536))
    return d, old_home, old, queue, old_policy


def row_map(rows):
    rq.need(type(rows) is list and len(rows) == 16, "r4_row_count")
    by = {r["slice"]: r for r in rows}
    rq.need(set(by) == set(suc.KEYS) and len(by) == 16, "r4_row_scope")
    return by


def safe_rows(rows):
    return all(
        c["status"] in ("MISSING", "NOT_DUE", "READY", "PENDING", "VERIFIED")
        and not unsafe(c)
        and not c.get("generation_count")
        for c in row_map(rows).values()
    )


def transition(d, before_rows, before_ledger, after_rows, after_ledger, selected):
    """Only one picked cell may evolve; verified cells and all other bytes fixed."""
    b = row_map(before_rows)
    a = row_map(after_rows)
    started = set(before_ledger)
    rq.need(
        started
        == {k for k, r in b.items() if r["status"] not in ("MISSING", "NOT_DUE")}
        and started <= set(after_ledger)
        and set(after_ledger)
        == {k for k, r in a.items() if r["status"] not in ("MISSING", "NOT_DUE")}
        and set(d["never_relist_cells"]) <= started,
        "r4_started_cells",
    )
    if selected is not None:
        rq.need(
            selected in b
            and b[selected]["status"] in ("MISSING", "READY", "PENDING")
            and (
                (selected in d["allowed_new_listing_cells"] and selected not in started)
                if b[selected]["status"] == "MISSING"
                else selected in started
            ),
            "r4_dispatch_scope",
        )
    for k in b:
        if k != selected:
            rq.need(
                b[k] == a[k] and before_ledger.get(k) == after_ledger.get(k),
                "r4_unrelated_change",
            )
    rq.need(set(after_ledger) - started <= {selected}, "r4_listing_cap")


def guard_scope(d, rows, ledger, k):
    by = row_map(rows)
    name = ident(k)
    state = by[name]["status"]
    return (
        safe_rows(rows)
        and name != fg.CELL
        and (
            (
                state == "MISSING"
                and name in d["allowed_new_listing_cells"]
                and name not in ledger
            )
            or (state in ("READY", "PENDING") and name in ledger)
        )
    )


def journal_state(home, d, registration_pin, now):
    """Reconstruct consumed claims from exact new journal; no replay on gaps."""
    iso(now)
    directory(home / "journal")
    directory(home / "reports")
    rows = d["successor_cells"]
    ledger = d["successor_ledger"]
    previous = None
    last = suc.stamp(d["retained_tick_at_utc"])
    day = d["prior_tick_day_utc"]
    counts = {day: d["prior_ticks_used"]}
    for entry in sorted((home / "journal").iterdir()):
        directory(entry)
        rq.need(
            {x.name for x in entry.iterdir()} == {"intent.json", "result.json"},
            "r4_incomplete_claim",
        )
        i = read(entry / "intent.json", 65536)
        r = read(entry / "result.json", 4 * 1024 * 1024)
        iv = rq.checked(i)
        rv = rq.checked(r)
        stamp = suc.stamp(iv["at_utc"])
        day = stamp.date().isoformat()
        count = counts.get(day, 0) + 1
        rq.need(
            entry.name == "tick-" + stamp.strftime("%Y-%m-%dT%H%M%S.%f%z")
            and stamp - last >= suc.MIN_INTERVAL
            and suc.stamp(d["not_before_utc"]) <= stamp <= now < suc.CUTOFF
            and count <= 48
            and iv
            == {
                "schema": INTENT_SCHEMA,
                "registration_sha256": registration_pin,
                "plan_sha256": fg.PLAN_PIN,
                "at_utc": stamp.isoformat(),
                "prior_result_sha256": previous,
                "daily_tick_used_utc": count,
                "before_ledger_sha256": digest(js(ledger)),
                "before_rows_sha256": digest(js(rows)),
            },
            "r4_intent_chain",
        )
        rq.need(
            set(rv)
            == {
                "schema",
                "registration_sha256",
                "intent_sha256",
                "previous_result_sha256",
                "tick_at_utc",
                "publication_utc",
                "observed_at_utc",
                "daily_tick_used_utc",
                "daily_tick_cap",
                "selected",
                "status",
                "coverage_cells",
                "ledger",
                "report_sha256",
                "active_shortlist_sha256",
                "market_complete",
            }
            and rv["schema"] == RESULT_SCHEMA
            and rv["registration_sha256"] == registration_pin
            and rv["intent_sha256"] == digest(i)
            and rv["previous_result_sha256"] == previous
            and rv["tick_at_utc"] == stamp.isoformat()
            and stamp
            <= suc.stamp(rv["observed_at_utc"])
            <= suc.stamp(rv["publication_utc"])
            <= now
            and rv["daily_tick_used_utc"] == count
            and rv["daily_tick_cap"] == 48
            and rv["market_complete"] is False
            and rv["status"] in ("PASS", "NO_WORK", "PAUSED"),
            "r4_terminal_hold_or_drift",
        )
        out = home / "reports" / ("report-" + entry.name)
        directory(out)
        rq.need(
            digest(read(out / "REPORT.json", 4 * 1024 * 1024)) == rv["report_sha256"]
            and digest(read(out / "active-shortlist.jsonl", 16 * 1024 * 1024))
            == rv["active_shortlist_sha256"],
            "r4_report_pin",
        )
        transition(d, rows, ledger, rv["coverage_cells"], rv["ledger"], rv["selected"])
        rows = rv["coverage_cells"]
        ledger = rv["ledger"]
        previous = digest(r)
        last = stamp
        counts[day] = count
    if previous is None:
        rq.need(not os.path.lexists(home / "latest.json"), "r4_unrecorded_latest")
    else:
        rq.need(
            digest(read(home / "latest.json", 4 * 1024 * 1024)) == previous,
            "r4_latest_pin",
        )
    return rows, ledger, previous, last, counts.get(now.date().isoformat(), 0)


def scheduler_tick(
    home, *, draft_pin, registration_pin, review_pin, authority_pin, source_pin
):
    """One future approved natural invocation; no CLI registration/activation.
    Real dispatcher is the existing strict-first finite-group worker. Nothing
    reaches it without the distinct external authorization, sealed source,
    exact old HOLD and durable exclusive consumed claim under new home lock.
    """
    now = wall_clock()
    home = Path(home)
    pins = {
        "draft_pin": draft_pin,
        "registration_pin": registration_pin,
        "review_pin": review_pin,
        "authority_pin": authority_pin,
        "source_pin": source_pin,
    }
    d, old_home, old, queue, policy = registration(home, now=now, **pins)
    with pilot_lock(old_home), pilot_lock(home):
        d, _, _, _, _ = registration(home, now=now, **pins)
        if os.path.lexists(home / "STOP") or os.path.lexists(home / "HOLD"):
            return {"status": "STOPPED_OWNER_OR_REVIEW", "provider_calls": 0}
        rows, ledger, prev, last, count = journal_state(home, d, registration_pin, now)
        if count >= 48:
            return {"status": "DAILY_TICK_CAP", "provider_calls": 0}
        if now - last < suc.MIN_INTERVAL or now < suc.stamp(d["not_before_utc"]):
            return {"status": "PAUSED_CADENCE", "provider_calls": 0}
        if prev is None:
            rq.need(
                reg.cloned_blobs(old, queue) == d["blob_identity_roster_sha256"],
                "r4_initial_blob_pin",
            )
        with cycle_lock(queue):
            before, _ = inspect(
                queue, fg.PLAN_PIN, GenerationQueue(queue / "store"), now
            )
            rq.need(
                before["cells"] == rows
                and safe_rows(rows)
                and rq.started_ledger(queue, rows, ledger) == ledger,
                "r4_before_ledger",
            )
        # Exclusive per-tick intent persists before any possible dispatch.
        name = "tick-" + now.strftime("%Y-%m-%dT%H%M%S.%f%z")
        entry = home / "journal" / name
        entry.mkdir(mode=0o700)
        intent = js(
            {
                "schema": INTENT_SCHEMA,
                "registration_sha256": registration_pin,
                "plan_sha256": fg.PLAN_PIN,
                "at_utc": now.isoformat(),
                "prior_result_sha256": prev,
                "daily_tick_used_utc": count + 1,
                "before_ledger_sha256": digest(js(ledger)),
                "before_rows_sha256": digest(js(rows)),
            }
        )
        try:
            put(entry / "intent.json", intent)
            # put fsyncs intent bytes and entry; persist the new entry in
            # its parent before any transport dispatch.
            syncdir(entry.parent)

            def guard(fresh, k):
                wall = wall_clock()
                registration(home, now=wall, **pins)
                return (
                    wall.date() == now.date()
                    and not os.path.lexists(home / "STOP")
                    and not os.path.lexists(home / "HOLD")
                    and read(entry / "intent.json", 65536) == intent
                    and fresh["cells"] == rows
                    and rq.started_ledger(queue, rows, ledger) == ledger
                    and guard_scope(d, rows, ledger, k)
                )

            result = tick(
                queue,
                fg.PLAN_PIN,
                key_file=Path(policy["key"]),
                governor_path=Path(policy["governor"]),
                batch_size=2,
                collect=True,
                before_dispatch=guard,
                provider_cutoff=suc.CUTOFF,
                strict_first=True,
            )
            cycle = result.get("cycle") or {}
            selected = cycle.get("slice")
            status = cycle.get("status", "NO_WORK")
            after = result["cells"]
            after_ledger = fg.ledger(queue, after)
            rq.need(
                rq.started_ledger(queue, after, after_ledger) == after_ledger,
                "r4_after_roster",
            )
            transition(d, rows, ledger, after, after_ledger, selected)
            if status not in ("PASS", "NO_WORK", "PAUSED") or not safe_rows(after):
                status = "HOLD"
            report = home / "reports" / ("report-" + name)
            # Reuse existing reporting of the exact old pinned history plus new queue.
            export = history_export(
                queue, fg.PLAN_PIN, policy, now=wall_clock(), destination=report
            )
            value = {
                "schema": RESULT_SCHEMA,
                "registration_sha256": registration_pin,
                "intent_sha256": digest(intent),
                "previous_result_sha256": prev,
                "tick_at_utc": now.isoformat(),
                "publication_utc": wall_clock().isoformat(),
                "observed_at_utc": export["active_shortlist"]["observed_at_utc"],
                "daily_tick_used_utc": count + 1,
                "daily_tick_cap": 48,
                "selected": selected,
                "status": status,
                "coverage_cells": after,
                "ledger": after_ledger,
                "report_sha256": digest(read(report / "REPORT.json", 4 * 1024 * 1024)),
                "active_shortlist_sha256": export["active_shortlist"]["sha256"],
                "market_complete": False,
            }
            # Neither a successful dispatcher nor a finished report can
            # override late scope/authority drift. The claim is consumed
            # already; HOLD rather than publish a success or retry.
            registration(home, now=wall_clock(), **pins)
            rq.need(
                not os.path.lexists(home / "STOP")
                and not os.path.lexists(home / "HOLD")
                and read(entry / "intent.json", 65536) == intent,
                "r4_final_claim_or_stop",
            )
            put(entry / "result.json", js(value))
            atomic_latest(home / "latest.json", js(value))
            if status == "HOLD":
                put(
                    home / "HOLD",
                    js(
                        {
                            "at_utc": now.isoformat(),
                            "reason": "R4_SOURCE_OR_DISPATCH_REVIEW_REQUIRED",
                        }
                    ),
                )
            return value
        except BaseException:
            # No blind retry after a consumed intent, even if result unavailable.
            if not os.path.lexists(home / "HOLD"):
                put(
                    home / "HOLD",
                    js(
                        {
                            "at_utc": now.isoformat(),
                            "reason": "R4_UNCONFIRMED_TICK_REVIEW_REQUIRED",
                        }
                    ),
                )
            raise


def dry_registration(preview, home, old, proposal, stage, future, *, now):
    """Actual approved-preview comparison only; never materialize a runtime home."""
    raw = read(Path(preview), 65536)
    rq.need(digest(raw) == DRAFT_PIN, "r4_exact_draft")
    saved = rq.checked(raw)
    current = reg.prepare(home, old, proposal, stage, future, now=now)
    volatile = {"observed_at_utc", "not_before_utc", "remaining_utc_day_ticks"}
    rq.need(
        {k: v for k, v in saved.items() if k not in volatile}
        == {k: v for k, v in current.items() if k not in volatile},
        "r4_dry_registration_drift",
    )
    return {
        "schema": "tender.dtr-ready-successor-r4-dry-registration/1",
        "state": "INERT_DRY_NOT_AUTHORIZED",
        "draft_sha256": DRAFT_PIN,
        "provider_calls": 0,
        "registration_created": False,
        "scheduler_activation": False,
        "remaining_utc_day_ticks": current["remaining_utc_day_ticks"],
        "cutoff_utc": current["cutoff_utc"],
        "verified_cells": current["verified_cells"],
        "pending_cells": current["pending_cells"],
        "missing_cells": current["missing_cells"],
        "documents": current["documents"],
    }
