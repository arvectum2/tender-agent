"""Read-only READY requalification: derive an exact seal for a separate successor.

No downloader, credentials, relisting, journal mutation, or scheduler entrypoint.
The old HOLD remains authoritative until a separately admitted successor.
"""
import json
from datetime import UTC, date, datetime
from pathlib import Path

from . import finite_group
from .full_queue import FullQueue
from .resumable import CollectionHold, directory, ident, js, read
from .soap_catalog import SliceKey, unique_object
from .soap_projection import digest

HOLD_PIN = "b07dca2a0c3396a2d6b0005297cdddab6f171bd449ad3fe4f7448a0c76f105de"
TERMINAL_PIN = "5ec054f0b92e1449b366ad25270a9354b8fc7f1b766d2979c5132c1ddec4b80e"
INTENT_PIN = "a95fb916083627541a3545fb50cf0e2290a9df0c9a0a8ef1a5c72eff93abb17e"
TICK = "tick-2026-12-31T093243.245299+0000"
KEY = SliceKey("PRIZ", "77", date(2026, 12, 29), "epNotificationEZK2020")


def need(ok, reason):
    if not ok:
        raise CollectionHold(reason)


def checked(raw):
    value = json.loads(raw, object_pairs_hook=unique_object)
    need(type(value) is dict and js(value) == raw, "ready_canonical")
    return value


def roster(cell, count):
    directory(cell)
    names = {"intent.json", "listing-v2.json", "listing.sealed"}
    names.update(
        f"archive-{i:08d}{suffix}"
        for i in range(1, count + 1)
        for suffix in (".intent", ".transfer.json", ".json")
    )
    need({p.name for p in cell.iterdir()} == names, "ready_roster")
    return {name: finite_group.proof(cell / name) for name in sorted(names)}


def propose_ready_seal(queue, key, expected_row, expected_ledger, *, now):
    """Return seal bytes and evidence, never write into the queue.

    Hold the existing store lock during native XML verification. Neither URL
    decryption nor transport is called. Reject incomplete, extra, retry,
    partial, already-complete or changed files and mismatched old counters.
    """
    need(type(now) is datetime and now.utcoffset() == UTC.utcoffset(now),
         "ready_clock")
    n = expected_row.get("distinct")
    need(type(n) is int and 1 <= n <= 16 and expected_row.get("status") == "READY"
         and expected_row.get("slice") == ident(key), "ready_scope")
    q = FullQueue(Path(queue) / "store")
    with q.store.locked():
        cell = q._cell(key)
        before = roster(cell, n)
        need(digest(js(before)) == expected_ledger, "ready_ledger")
        result = q._status(key, verify_blobs=True, now=now)
        need(result == {k: v for k, v in expected_row.items() if k != "slice"}
             and result["status"] == "READY" and result["listed"] == n
             and result["verified"] == n and result["documents"] > 0
             and not any(result[k] for k in (
                 "review", "pending", "local_pending", "retry_ready",
                 "retry_waiting", "retry_reasons", "expired_links",
                 "partial_archives", "rejected_members", "rate_limit_until_utc",
             )), "ready_full_verify")
        _, intent, listing, _ = q._listing(key)
        seal = js({"schema": 1, "intent_sha256": digest(intent),
                   "listing_sha256": digest(js(listing)), "listed_count": n,
                   "archive_count": n, "documents": result["documents"],
                   "receipt_chain_sha256": result["receipt_chain_sha256"]})
        need(roster(cell, n) == before, "ready_ledger_changed")
        after = {**before, "complete-v2.json": {"size": len(seal), "sha256": digest(seal)}}
        evidence = {"schema": "tender.dtr-ready-seal-proposal/1",
                    "slice": ident(key), "archive_count": n,
                    "documents": result["documents"],
                    "old_cell_ledger_sha256": expected_ledger,
                    "proposed_cell_ledger_sha256": digest(js(after)),
                    "seal_sha256": digest(seal),
                    "receipt_chain_sha256": result["receipt_chain_sha256"],
                    "provider_calls": 0, "queue_changed": False}
        return seal, evidence


def started_ledger(queue, rows, ledger):
    """Reject any unrecorded or lost cell, including outside admitted scope."""
    cell_root = queue / "store/cells"
    directory(cell_root)
    entries = list(cell_root.iterdir())
    need({entry.name for entry in entries} == set(ledger), "ready_cell_roster")
    for entry in entries:
        directory(entry)
    result = finite_group.ledger(queue, rows)
    need({entry.name for entry in cell_root.iterdir()} == set(ledger), "ready_cell_roster")
    return result


def journal_roster(home):
    directory(home / "journal")
    return sorted(p.name for p in (home / "journal").glob("tick-*"))


def prepare_incident(home, queue, *, now):
    """Only the exact stopped finite R2/R3 incident; no scheduler or write."""
    home, queue = Path(home), Path(queue)
    directory(home)
    directory(queue)
    old_hold = read(home / "HOLD", 4096)
    old_terminal = read(home / "latest.json", 65536)
    journal = home / "journal" / TICK
    directory(journal)
    old_intent = read(journal / "intent.json", 4096)
    old_plan = read(queue / "plan.json", 65536)
    old_journal = journal_roster(home)
    need(digest(old_hold) == HOLD_PIN and digest(old_terminal) == TERMINAL_PIN
         and digest(old_intent) == INTENT_PIN
         and read(journal / "result.json", 65536) == old_terminal
         and old_journal[-1:] == [TICK],
         "ready_incident_pins")
    terminal = checked(old_terminal)
    hold = checked(old_hold)
    intent = checked(old_intent)
    need(hold == {"at_utc": terminal["tick_at_utc"],
                  "reason": "SOURCE_OR_DISPATCH_REVIEW_REQUIRED"}
         and intent["at_utc"] == terminal["tick_at_utc"]
         and terminal["tick_intent_sha256"] == INTENT_PIN
         and terminal["status"] == "HOLD" and terminal["current_market_complete"] is False
         and terminal["plan_sha256"] == finite_group.PLAN_PIN
         and digest(old_plan) == finite_group.PLAN_PIN,
         "ready_incident_binding")
    rows = terminal["coverage"]["cells"]
    ledger = terminal["finite_group_ledger"]
    row = [r for r in rows if r["slice"] == ident(KEY)]
    need(len(row) == 1 and row[0]["distinct"] == 3 and row[0]["documents"] == 204
         and started_ledger(queue, rows, ledger) == ledger, "ready_incident_ledger")
    seal, evidence = propose_ready_seal(queue, KEY, row[0], ledger[ident(KEY)], now=now)
    need(started_ledger(queue, rows, ledger) == ledger
         and read(home / "HOLD", 4096) == old_hold
         and read(home / "latest.json", 65536) == old_terminal
         and read(journal / "result.json", 65536) == old_terminal
         and read(journal / "intent.json", 4096) == old_intent
         and read(queue / "plan.json", 65536) == old_plan
         and journal_roster(home) == old_journal,
         "ready_incident_changed")
    return seal, {**evidence, "hold_sha256": HOLD_PIN, "terminal_sha256": TERMINAL_PIN,
                  "plan_sha256": finite_group.PLAN_PIN}
