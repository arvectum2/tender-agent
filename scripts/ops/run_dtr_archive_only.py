"""Separate exact archive-only continuation, default dry, no listing or scheduler."""

import argparse
import base64
import json
import os
import stat
from contextlib import ExitStack
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

from scripts.run_dtr_soap_shadow import history_export
from scripts.run_soap_full_queue_pilot import pilot_lock
from src.modules.daily_tender_run.soap_discovery import finite_successor
from src.modules.daily_tender_run.soap_discovery.failure import Failure
from src.modules.daily_tender_run.soap_discovery.full_queue import FullQueue
from src.modules.daily_tender_run.soap_discovery.generations import GenerationQueue
from src.modules.daily_tender_run.soap_discovery.queue_runner import inspect, tick
from src.modules.daily_tender_run.soap_discovery.resumable import (
    CollectionHold,
    directory,
    js,
    put,
    read,
)
from src.modules.daily_tender_run.soap_discovery.runner import (
    cycle_lock,
    governor_limit,
    queue_disk_admitted,
)
from src.modules.daily_tender_run.soap_discovery.soap_catalog import SliceKey
from src.modules.daily_tender_run.soap_discovery.soap_projection import digest

CELL = "PRIZ-2026-12-29-77"
KEY = SliceKey("PRIZ", "77", date(2026, 12, 29), "epNotificationEF2020")
ARCHIVE_SCHEMA = "tender.dtr-archive-only-proposal-package/1"
INDICES = [3, 4, 5, 6, 7, 8]
PRIOR_TERMINAL = "87bc485db9436550e0f281addfcaf8c7b30af50728bb76df5d972bc0319eb52c"
PRIOR_LISTING = "ee8efa7793f23c0aa7ba9c73ab152cd958198c6b6dcc5fb0fff236e8edf9addd"
PRIOR_SCOPE_POLICY = "e97930a405b7918c65b5b7db5cb9f7c63198ae1d1cc1277519f91d3b91f297d4"


def need(v, reason):
    if not v:
        raise CollectionHold(reason)


def timestamp(value):
    try:
        n = int(value)
        if 946684800 <= n <= 4102444800:
            return datetime.fromtimestamp(n, UTC)
        if 946684800000 <= n <= 4102444800000:
            return datetime.fromtimestamp(n / 1000, UTC)
    except (ValueError, TypeError, OverflowError):
        pass
    try:
        t = datetime.fromisoformat(value)
        return t.astimezone(UTC) if t.utcoffset() is not None else None
    except (ValueError, TypeError, AttributeError):
        return None


def declared_expiries(url):
    """Return only possible time metadata; never URL, query or token text."""
    pairs = [
        (k.lower(), v)
        for k, v in parse_qsl(urlsplit(url).query, keep_blank_values=True)
    ]
    query = dict(pairs)
    names = {
        "x-amz-date",
        "x-amz-expires",
        "x-goog-date",
        "x-goog-expires",
        "expires",
        "expiry",
        "expiration",
        "expire",
        "exp",
        "se",
    }
    for name in names:
        need(sum(k == name for k, _ in pairs) <= 1, "archive_expiry_ambiguous")
    found = []
    for prefix in ("x-amz", "x-goog"):
        if prefix + "-date" in query and prefix + "-expires" in query:
            try:
                start = datetime.strptime(
                    query[prefix + "-date"], "%Y%m%dT%H%M%SZ"
                ).replace(tzinfo=UTC)
                sec = int(query[prefix + "-expires"])
                need(0 <= sec <= 604800, "archive_expiry_ambiguous")
                found.append(start + timedelta(seconds=sec))
            except (ValueError, OverflowError):
                raise CollectionHold("archive_expiry_ambiguous") from None
        elif prefix + "-date" in query or prefix + "-expires" in query:
            raise CollectionHold("archive_expiry_ambiguous")
    for k in ("expires", "expiry", "expiration", "expire", "exp", "se"):
        if k in query:
            t = timestamp(query[k])
            need(t is not None, "archive_expiry_ambiguous")
            found.append(t)
    for val in query.values():
        if val.count(".") == 2 and len(val) <= 32768:
            try:
                raw = val.split(".")[1]
                value = json.loads(
                    base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))
                )
                if type(value) is dict and type(value.get("exp")) is int:
                    t = timestamp(str(value["exp"]))
                    if t is not None:
                        found.append(t)
            except (ValueError, UnicodeError, TypeError):
                pass
    return found


def read_plan(path, pin):
    need(path.is_absolute() and path.resolve() == path, "archive_control_path")
    control = path.parent
    directory(control)
    st = control.lstat()
    raw = read(path, 65536)
    need(digest(raw) == pin, "archive_plan_pin")
    v = json.loads(raw)
    need(
        v["control_path"] == str(control)
        and v["control_identity"]
        == [st.st_dev, st.st_ino, st.st_uid, stat.S_IMODE(st.st_mode)],
        "archive_control_identity",
    )
    need(
        v["schema"] == "tender.dtr-archive-only-plan/1"
        and v["cell"] == CELL
        and v["document_type"] == KEY.document_type
        and v["indices"] == INDICES
        and v["max_gets"] == 6
        and v["max_per_tick"] == 2
        and v["max_listing_posts"] == 0
        and v["prior_terminal_sha256"] == PRIOR_TERMINAL
        and v["listing_sha256"] == PRIOR_LISTING
        and v["policy_sha256"] == PRIOR_SCOPE_POLICY,
        "archive_plan_scope",
    )
    return v


def observed_context(v, control):
    home = Path(v["prior_home"])
    root = Path(v["queue_root"])
    for d in (home, root, control):
        directory(d)
    need(
        not any(
            a == b or a.is_relative_to(b) or b.is_relative_to(a)
            for a, b in ((control, home), (control, root))
        ),
        "archive_control_overlap",
    )
    raw = read(home / "policy.json", 65536)
    need(digest(raw) == PRIOR_SCOPE_POLICY, "archive_policy_changed")
    p = json.loads(raw)
    need(Path(p["queue_root"]) == root, "archive_queue_changed")
    need(
        digest(read(root / "plan.json", 16384)) == v["plan_sha256"],
        "archive_stock_plan_changed",
    )
    for name, key in (
        ("ONE-LISTING-ADMISSION.json", "prior_approval_sha256"),
        ("ONE-LISTING-CLAIM.json", "prior_claim_sha256"),
        ("ONE-LISTING-DISPATCH.json", "prior_dispatch_sha256"),
        ("ONE-LISTING-TERMINAL.json", "prior_terminal_sha256"),
        ("latest.json", "prior_terminal_sha256"),
    ):
        need(
            digest(read(home / name, 65536)) == v[key], "archive_prior_receipt_changed"
        )
    need(
        not any(
            os.path.lexists(home / n)
            for n in ("STOP", "HOLD", "SUCCESSOR-ADMISSION.json")
        ),
        "archive_prior_gate",
    )
    terminal = json.loads(read(home / "ONE-LISTING-TERMINAL.json", 65536))
    journal = list((home / "journal").iterdir())
    need(
        len(journal) == 1
        and journal[0].is_dir()
        and digest(read(journal[0] / "result.json", 65536)) == PRIOR_TERMINAL
        and digest(read(journal[0] / "intent.json", 65536))
        == terminal["tick_intent_sha256"],
        "archive_prior_journal_changed",
    )
    need(
        terminal["status"] == "PASS"
        and terminal["coverage"]["states"] == {"MISSING": 7, "PENDING": 1}
        and terminal["authority_scope"]["cell"] == CELL
        and terminal["current_market_complete"] is False,
        "archive_prior_terminal",
    )
    finite_successor.preserved(p, home)
    prior_trial = finite_successor.retained_prior_trial(p, home)
    ancestor = finite_successor.predecessor(p, home)
    return home, root, p, ancestor, prior_trial


def current(v, root, p, expected_pending, *, now, prior_verified):
    need(now.utcoffset() == timedelta(0), "archive_clock")
    with cycle_lock(root):
        result, eligible = inspect(
            root, v["plan_sha256"], GenerationQueue(root / "store"), now
        )
        exact = next(c for c in result["cells"] if c["slice"] == CELL)
        q = FullQueue(root / "store")
        with q.store.locked():
            d, intent, m, urls = q._urls(KEY, Path(p["key"]))
            need(
                digest(intent) == v["intent_sha256"]
                and digest(js(m)) == PRIOR_LISTING
                and m["distinct_count"] == 8,
                "archive_listing_changed",
            )
            at = datetime.fromisoformat(json.loads(intent)["attempt_utc"])
            cutoff = min(at + timedelta(hours=1), finite_successor.ONE_LISTING_CUTOFF)
            need(
                cutoff.isoformat() == v["deadline_utc"] and at <= now < cutoff,
                "archive_cutoff",
            )
            entries = list(q._entries(KEY, d, m, verify_blobs=True))
            pending = [i for i, status, _ in entries if status == "PENDING"]
            verified = {
                str(i): digest(read(d / f"archive-{i:08d}.json", 65536))
                for i, status, _ in entries
                if status == "VERIFIED"
            }
            need(
                all(verified.get(str(i)) == pin for i, pin in prior_verified.items()),
                "archive_verified_preimage_changed",
            )
            need(
                all(st in ("PENDING", "VERIFIED") for _, st, _ in entries),
                "archive_entry_review",
            )
            need(
                pending == expected_pending and len(verified) + len(pending) == 8,
                "archive_pending_changed",
            )
            need(
                not exact.get("generation_count")
                and not exact.get("expired_links")
                and not exact.get("review")
                and not exact.get("rate_limit_until_utc"),
                "archive_source_review",
            )
            need(not pending or KEY in eligible, "archive_not_eligible")
            expiry = []
            for i in pending:
                times = declared_expiries(urls[i - 1])
                expiry.append(
                    {
                        "index": i,
                        "state": "UNKNOWN"
                        if not times
                        else "DECLARED_FUTURE"
                        if min(times) > now
                        else "DECLARED_EXPIRED",
                        "declared_utc": min(times).isoformat() if times else None,
                    }
                )
                need(not times or min(times) > now, "archive_declared_expired")
    return {
        "pending": pending,
        "verified": verified,
        "state": exact["status"],
        "documents": exact["documents"],
        "expiry": expiry,
        "market_complete": False,
    }


def capacity(p, root, now):
    n = governor_limit(read(Path(p["governor"]), 65536), now)
    return n if queue_disk_admitted(root) else 0


def cycle_summary(result):
    cycle = result.get("cycle") or {}
    reason = cycle.get("reason")
    status = cycle.get("status")
    fixed = {
        "RESOURCE_HOLD",
        "ARCHIVE_ONLY_NOT_DUE",
        "CALLER_STATE_CHANGED",
        "SUPERVISOR_TIMEOUT",
        "UNCLASSIFIED",
        *(f.name for f in Failure),
    }
    return {
        "status": status
        if type(status) is str and status in {"PASS", "HOLD", "PAUSED"}
        else "UNCONFIRMED",
        "reason": reason
        if reason is None or (type(reason) is str and reason in fixed)
        else "UNCLASSIFIED",
    }


def approval_value(v, plan_pin, source_manifest):
    return {
        "schema": "tender.dtr-archive-only-external-admission/1",
        "plan_sha256": plan_pin,
        "source_manifest_sha256": source_manifest,
        "prior_terminal_sha256": PRIOR_TERMINAL,
        "listing_sha256": PRIOR_LISTING,
        "cell": CELL,
        "document_type": KEY.document_type,
        "indices": INDICES,
        "max_listing_posts": 0,
        "max_archive_gets": 6,
        "max_per_tick": 2,
        "deadline_utc": v["deadline_utc"],
        "scheduler_activation": False,
        "unknown_expiry_policy": "EXISTING_UNATTEMPTED_GET_ONLY_STOP_ON_ERROR",
        "authority": "EXTERNALLY_REVIEWED_AND_OWNER_APPROVED_EXACT_ARCHIVE_ONLY",
    }


def run(
    plan,
    plan_pin,
    source_manifest,
    *,
    approval_pin=None,
    execute=False,
    clock=lambda: datetime.now(UTC),
    worker=tick,
):
    v = read_plan(plan, plan_pin)
    control = plan.parent
    home, root, p, ancestor, prior = observed_context(v, control)
    with ExitStack() as locks:
        for d in (ancestor, prior, home, control):
            if d is not None:
                locks.enter_context(pilot_lock(d))
        need(read_plan(plan, plan_pin) == v, "archive_control_changed")
        observed_context(v, control)
        for n in ("ARCHIVE-ONLY-CLAIM.json", "ARCHIVE-ONLY-TERMINAL.json"):
            need(not os.path.lexists(control / n), "archive_continuation_consumed")
        need(not any(control.glob("batch-*.json")), "archive_continuation_consumed")
        now = clock()
        initial = current(
            v, root, p, INDICES, now=now, prior_verified=v["verified_receipts"]
        )
        cap = capacity(p, root, now)
        if not execute:
            return {
                "status": "DRY",
                "initial": initial,
                "cap": cap,
                "deadline_utc": v["deadline_utc"],
                "provider_calls": 0,
                "approval_issued": False,
                "scheduler_activation": False,
            }
        need(cap >= 2 and approval_pin is not None, "archive_resource_or_approval")
        finite_successor.verify_sealed_source(
            Path(__file__).resolve().parents[2],
            source_manifest,
            expected_schema=ARCHIVE_SCHEMA,
        )
        raw = read(control / "ARCHIVE-ONLY-ADMISSION.json", 4096)
        need(
            digest(raw) == approval_pin
            and json.loads(raw) == approval_value(v, plan_pin, source_manifest),
            "archive_approval_scope",
        )
        cutoff = datetime.fromisoformat(v["deadline_utc"])
        now = clock()
        need(now < cutoff, "archive_cutoff")
        need(read_plan(plan, plan_pin) == v, "archive_control_changed")
        claim = js(
            {
                "plan_sha256": plan_pin,
                "approval_sha256": approval_pin,
                "prior_terminal_sha256": PRIOR_TERMINAL,
                "at_utc": now.isoformat(),
                "indices": INDICES,
            }
        )
        put(control / "ARCHIVE-ONLY-CLAIM.json", claim)
        prior_verified = initial["verified"]
        pending = list(INDICES)
        batches = []
        status = "PASS"
        for j in range(3):
            now = clock()
            if now >= cutoff or capacity(p, root, now) < 2:
                status = "HOLD_RESOURCE_OR_CLOCK"
                break
            try:
                need(read_plan(plan, plan_pin) == v, "archive_control_changed")
                observed_context(v, control)
                finite_successor.verify_sealed_source(
                    Path(__file__).resolve().parents[2],
                    source_manifest,
                    expected_schema=ARCHIVE_SCHEMA,
                )
                need(
                    digest(read(control / "ARCHIVE-ONLY-ADMISSION.json", 4096))
                    == approval_pin,
                    "archive_approval_changed",
                )
                need(
                    digest(read(control / "ARCHIVE-ONLY-CLAIM.json", 4096))
                    == digest(claim),
                    "archive_claim_changed",
                )
                before = current(
                    v, root, p, pending, now=now, prior_verified=prior_verified
                )
                selected = pending[:2]
                need(len(selected) == 2, "archive_batch_scope")
                batch_cutoff = min(
                    [cutoff]
                    + [
                        datetime.fromisoformat(x["declared_utc"])
                        for x in before["expiry"]
                        if x["index"] in selected and x.get("declared_utc")
                    ]
                )
                need(clock() < batch_cutoff, "archive_declared_expired")
                intent = js(
                    {
                        "claim_sha256": digest(claim),
                        "batch": j + 1,
                        "indices": selected,
                        "cutoff_utc": batch_cutoff.isoformat(),
                        "at_utc": now.isoformat(),
                    }
                )
                put(control / f"batch-{j + 1}-intent.json", intent)
                grant = {
                    "slice": CELL,
                    "listing_sha256": PRIOR_LISTING,
                    "indices": selected,
                }

                selected_tuple = tuple(selected)
                before_count = len(before["verified"])
                pending_count = len(pending)

                def guard(
                    fresh,
                    k,
                    indices=selected_tuple,
                    before_count=before_count,
                    pending_count=pending_count,
                    dispatch_cutoff=batch_cutoff,
                ):
                    if k != KEY or clock() >= dispatch_cutoff or len(indices) != 2:
                        return False
                    need(read_plan(plan, plan_pin) == v, "archive_control_changed")
                    observed_context(v, control)
                    need(
                        digest(read(control / "ARCHIVE-ONLY-ADMISSION.json", 4096))
                        == approval_pin,
                        "archive_approval_changed",
                    )
                    need(
                        digest(read(control / "ARCHIVE-ONLY-CLAIM.json", 4096))
                        == digest(claim),
                        "archive_claim_changed",
                    )
                    observed = next(c for c in fresh["cells"] if c["slice"] == CELL)
                    return (
                        observed["status"] == "PENDING"
                        and observed["verified"] == before_count
                        and observed["pending"] == pending_count
                        and not observed["review"]
                        and not observed.get("rate_limit_until_utc")
                    )

                result = worker(
                    root,
                    v["plan_sha256"],
                    collect=True,
                    key_file=Path(p["key"]),
                    governor_path=Path(p["governor"]),
                    batch_size=2,
                    before_dispatch=guard,
                    provider_cutoff=batch_cutoff,
                    archive_only=grant,
                )
                diag = cycle_summary(result)
                batch = {"batch": j + 1, "indices": selected, "cycle": diag}
                try:
                    after = current(
                        v,
                        root,
                        p,
                        pending[2:],
                        now=clock(),
                        prior_verified=prior_verified,
                    )
                    need(
                        all(str(i) in after["verified"] for i in selected),
                        "archive_batch_unverified",
                    )
                    prior_verified = after["verified"]
                    pending = pending[2:]
                    batch["after"] = after
                    if diag["status"] != "PASS":
                        status = "HOLD_BATCH"
                except (CollectionHold, OSError, ValueError, KeyError, TypeError):
                    status = "HOLD_BATCH_UNVERIFIED"
                put(control / f"batch-{j + 1}-result.json", js(batch))
                batches.append(batch)
                if status != "PASS":
                    break
            except (CollectionHold, OSError, ValueError, KeyError, TypeError):
                status = "HOLD_UNCERTAIN"
                break
        # Observed queue state/report only, no wider source calls.
        with cycle_lock(root):
            observed, _ = inspect(
                root, v["plan_sha256"], GenerationQueue(root / "store"), clock()
            )
        cell = next(c for c in observed["cells"] if c["slice"] == CELL)
        terminal = {
            "schema": "tender.dtr-archive-only-terminal/1",
            "status": status,
            "claim_sha256": digest(claim),
            "batches": batches,
            "observed_cell": cell,
            "current_market_complete": False,
            "new_listing_authorized": False,
            "scheduler_activation": False,
        }
        try:
            out = control / "report"
            r = history_export(root, v["plan_sha256"], p, now=clock(), destination=out)
            terminal.update(
                report_sha256=digest(read(out / "REPORT.json", 4 * 1024 * 1024)),
                active_shortlist_sha256=r["active_shortlist"]["sha256"],
            )
        except (CollectionHold, OSError, ValueError, KeyError, TypeError):
            terminal["report_status"] = "HOLD"
        put(control / "ARCHIVE-ONLY-TERMINAL.json", js(terminal))
        return terminal


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan", type=Path, required=True)
    ap.add_argument("--plan-sha256", required=True)
    ap.add_argument("--source-manifest-sha256", required=True)
    ap.add_argument("--approval-sha256")
    ap.add_argument("--execute-owner-approved-once", action="store_true")
    a = ap.parse_args()
    try:
        r = run(
            a.plan,
            a.plan_sha256,
            a.source_manifest_sha256,
            approval_pin=a.approval_sha256,
            execute=a.execute_owner_approved_once,
        )
    except (CollectionHold, OSError, ValueError, KeyError, TypeError):
        r = {
            "status": "HOLD_ARCHIVE_ONLY",
            "provider_calls_unconfirmed": a.execute_owner_approved_once,
            "current_market_complete": False,
        }
    print(json.dumps(r, sort_keys=True))
    return 20 if r["status"].startswith("HOLD") else 0


if __name__ == "__main__":
    raise SystemExit(main())
