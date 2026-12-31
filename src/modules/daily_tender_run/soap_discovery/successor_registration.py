"""Exact local staged R4 registration preview, never a scheduler/admission grant.
No writer, dispatcher, transport, key access, registration or authorization mint.
The finite-group R3 runtime must not consume this distinct packet schema.
"""

import os
from pathlib import Path

from . import finite_group as fg
from . import ready_requalification as rq
from . import ready_successor as suc
from .full_queue import FullQueue
from .resumable import directory, ident, js, read
from .soap_projection import digest
from .streaming import hash_stream, open_blob

STAGE_PIN = "20e6742a2442f100465ab3b54ca48637af8f92c9077c091254bf7936cd17e64e"
OLD_ADMISSION_PIN = "fa6fb59adfe8baa1a1fadbe316d21fb5dac224d797f2477851f5cf9d9163ae06"
OLD_POLICY_PIN = "d8bbe7bb885d01a4b8684c67e00feff07f5f05fa80dbdddd3ef30cd03ce1dbdf"
ROOTS_PIN = "442efe82b3721636419d9744009da328d8cc361d9d4a53d4ff4bf0674368e1b1"
JOURNAL_PIN = "7dd2c15bfb3630f95cda3de4d1450deabe8966ba85ba335f102b1c94a80fe21b"
STAGE_SOURCE = "f3154b32b8a997150ffdcb3c9d4f4deb3e654be0"
STAGE_TREE = "52511daf622c8adf3952e09abe2776a3e95c5672"
BLOBS = 15
DOCUMENTS = 1312
BLOB_BYTES = 34944747


def roots(home, old, stage, future):
    """Root identities as private bytes, pinned independently of paths in Git."""
    new = stage / "queue"
    base = stage.parent
    for p in (home, old, stage, new, base):
        directory(p)
    rq.need(
        future.parent == base
        and not os.path.lexists(future)
        and future.resolve() == future
        and home != old
        and not any(
            a == b or a.is_relative_to(b) or b.is_relative_to(a)
            for a, b in (
                (home, old),
                (home, stage),
                (old, stage),
                (home, future),
                (old, future),
                (stage, future),
            )
        ),
        "registration_isolation",
    )
    ids = {
        k: fg.identity(v)
        for k, v in (
            ("old_home", home),
            ("old_queue", old),
            ("new_stage", stage),
            ("new_queue", new),
            ("future_home_parent", base),
        )
    }
    rq.need(
        len({(v[1], v[2]) for v in ids.values()}) == len(ids)
        and len({v[1] for v in ids.values()}) == 1,
        "registration_root_identity",
    )
    ids["future_home"] = str(future)
    rq.need(digest(js(ids)) == ROOTS_PIN, "registration_roots_pin")
    return ids


def history(home, terminal_raw):
    """Five consumed intents, exact bytes, not a fabricated predecessor link."""
    admission_raw = read(home / "FINITE-GROUP-ADMISSION.json", 65536)
    rq.need(
        digest(admission_raw) == OLD_ADMISSION_PIN
        and digest(read(home / "policy.json", 65536)) == OLD_POLICY_PIN
        and not os.path.lexists(home / "SUCCESSOR-ADMISSION.json"),
        "registration_old_admission",
    )
    admission = rq.checked(admission_raw)
    rq.need(
        admission["schema"] == "tender.dtr-finite-group-admission/1"
        and admission["home_identity"] == fg.identity(home)
        and admission["plan_sha256"] == fg.PLAN_PIN
        and admission["policy_sha256"] == OLD_POLICY_PIN
        and admission["cutoff_utc"] == suc.CUTOFF.isoformat()
        and admission["max_ticks_per_utc_day"] == 48
        and admission["max_gets_per_tick"] == 2
        and admission["minimum_tick_interval_seconds"] == 1800
        and admission["relist_or_recovery"] is False,
        "registration_old_scope",
    )
    directory(home / "journal")
    entries = sorted((home / "journal").iterdir())
    rq.need(
        len(entries) == 5 and entries[-1].name == rq.TICK, "registration_journal_count"
    )
    rows = []
    last = None
    anchor = None
    for i, x in enumerate(entries, 1):
        directory(x)
        rq.need(
            {p.name for p in x.iterdir()} == {"intent.json", "result.json"},
            "registration_tick_roster",
        )
        ir = read(x / "intent.json", 4096)
        rr = read(x / "result.json", 65536)
        a = rq.checked(ir)
        b = rq.checked(rr)
        tick = suc.stamp(b["tick_at_utc"])
        rq.need(
            x.name == "tick-" + tick.strftime("%Y-%m-%dT%H%M%S.%f%z")
            and a == {"at_utc": tick.isoformat(), "plan_sha256": fg.PLAN_PIN}
            and b["tick_intent_sha256"] == digest(ir)
            and b["plan_sha256"] == fg.PLAN_PIN
            and b["finite_group_admission_sha256"] == OLD_ADMISSION_PIN
            and b["scope"] == suc.SCOPE
            and b["daily_tick_cap"] == 48
            and b["daily_tick_used_utc"] == i
            and b["governor_cap"] == 2
            and b["per_cell_archive_cap"] == 16
            and b["current_market_complete"] is False
            and b["status"] == ("HOLD" if i == 5 else "PASS")
            and tick.date().isoformat() == "2026-12-31"
            and tick <= suc.stamp(b["publication_utc"])
            and (last is None or tick - last >= suc.MIN_INTERVAL),
            "registration_tick_binding",
        )
        if anchor is None:
            anchor = b["predecessor_latest_sha256"]
        rq.need(b["predecessor_latest_sha256"] == anchor, "registration_old_anchor")
        last = tick
        rows.append(
            {"entry": x.name, "intent_sha256": digest(ir), "result_sha256": digest(rr)}
        )
    rq.need(
        rr == terminal_raw and digest(js(rows)) == JOURNAL_PIN,
        "registration_history_pin",
    )
    return rows


def stage_receipt(stage, args, *, now):
    raw = read(stage / "INACTIVE-RECEIPT.json", 65536)
    rq.need(
        digest(raw) == STAGE_PIN
        and {x.name for x in stage.iterdir()} == {"queue", "INACTIVE-RECEIPT.json"},
        "registration_stage_pin",
    )
    value = rq.checked(raw)
    created = suc.stamp(value["created_at_utc"])
    rq.need(created <= now, "registration_stage_clock")
    d = suc.draft(*args, now=created)
    expected = {
        "schema": "tender.dtr-ready-successor-stage-review/1",
        "draft_sha256": digest(js(d)),
        "state": "VERIFIED_DRAFT_NOT_AUTHORIZED",
        "provider_calls": 0,
        "queue_changed": False,
        "verified_cells": 4,
        "pending_cells": 1,
        "missing_cells": 11,
        "documents": DOCUMENTS,
        "scheduler_activation": False,
        "blob_count": BLOBS,
        "clone_method": "DARWIN_CLONEFILE_NO_FALLBACK",
        "old_hold_preserved": True,
        "source_commit": STAGE_SOURCE,
        "source_tree": STAGE_TREE,
        "cutoff_utc": d["cutoff_utc"],
        "prior_ticks_used": 5,
        "prior_tick_day_utc": d["prior_tick_day_utc"],
        "remaining_utc_day_ticks": d["remaining_utc_day_ticks"],
        "max_ticks_per_utc_day": 48,
        "new_registration": False,
        "live_queue_changed": False,
        "created_at_utc": created.isoformat(),
    }
    rq.need(value == expected, "registration_stage_receipt")
    return raw


def cloned_blobs(old, new):
    """No decryption or provider; compare all immutable local archive identities."""
    a = FullQueue(old / "store")
    b = FullQueue(new / "store")
    with a.store.locked(), b.store.locked():
        names = {x.name for x in a.store.blobs.iterdir()}
        rq.need(
            len(names) == BLOBS and names == {x.name for x in b.store.blobs.iterdir()},
            "registration_blob_roster",
        )
        ids = [set(), set()]
        rows = []
        total = 0
        for h in sorted(names):
            with open_blob(a.store.blobs / h) as x, open_blob(b.store.blobs / h) as y:
                u = os.fstat(x.fileno())
                v = os.fstat(y.fileno())
                rq.need(
                    hash_stream(x) == hash_stream(y) == h
                    and u.st_size == v.st_size
                    and u.st_dev == v.st_dev,
                    "registration_blob_sha",
                )
                ids[0].add((u.st_dev, u.st_ino))
                ids[1].add((v.st_dev, v.st_ino))
                total += u.st_size
                rows.append(
                    {
                        "sha256": h,
                        "bytes": u.st_size,
                        "old_identity": [u.st_dev, u.st_ino],
                        "new_identity": [v.st_dev, v.st_ino],
                    }
                )
        rq.need(
            total == BLOB_BYTES
            and len(ids[0]) == len(ids[1]) == BLOBS
            and ids[0].isdisjoint(ids[1]),
            "registration_blob_identity",
        )
    return digest(js(rows))


def prepare(home, old, proposal, stage, future, *, now):
    """Review exact actual stage/current HOLD, compute versioned inert registration.
    No live home or scheduler creation. Later registration must recheck all
    evidence and bind a distinct independently accepted R4 scheduler source.
    """
    home, old, proposal, stage, future = map(Path, (home, old, proposal, stage, future))
    directory(proposal)
    identities = roots(home, old, stage, future)
    rq.need(
        not any(
            proposal == x or proposal.is_relative_to(x) or x.is_relative_to(proposal)
            for x in (home, old, stage, future)
        ),
        "registration_proposal_isolation",
    )

    def inputs():
        return (
            read(home / "HOLD", 4096),
            read(home / "latest.json", 65536),
            read(home / "journal" / rq.TICK / "intent.json", 4096),
            read(proposal / "REQUALIFICATION-PROPOSAL.json", 4096),
            read(proposal / "complete-v2.PROPOSED.json", 4096),
        )

    args = inputs()
    d = suc.draft(*args, now=now)
    prev = history(home, args[1])
    sr = stage_receipt(stage, args, now=now)
    seal, proof = rq.prepare_incident(home, old, now=now)
    rq.need(
        seal == args[-1]
        and proof["old_cell_ledger_sha256"] == d["old_ledger"][ident(rq.KEY)],
        "registration_old_seal",
    )
    new = stage / "queue"
    for root in (old, new):
        rq.need(
            {x.name for x in root.iterdir()}
            == {"plan.json", "cycle.lock", "scratch", "store"}
            and read(root / "cycle.lock", 0) == b"",
            "registration_queue_roster",
        )
        directory(root / "scratch")
        rq.need(not list((root / "scratch").iterdir()), "registration_scratch")
    blob_pin = cloned_blobs(old, new)
    observed = suc.verify_staged_queue(old, new, *args, now=now)
    rq.need(
        observed["documents"] == DOCUMENTS
        and observed["verified_cells"] == 4
        and observed["pending_cells"] == 1
        and observed["missing_cells"] == 11,
        "registration_staged_counts",
    )
    seal2, proof2 = rq.prepare_incident(home, old, now=now)
    rq.need(
        seal2 == seal
        and proof2 == proof
        and roots(home, old, stage, future) == identities
        and history(home, args[1]) == prev
        and inputs() == args
        and stage_receipt(stage, args, now=now) == sr
        and cloned_blobs(old, new) == blob_pin,
        "registration_drift",
    )
    started = sorted(d["successor_ledger"])
    missing = sorted(
        x["slice"] for x in d["successor_cells"] if x["status"] == "MISSING"
    )
    rq.need(
        len(started) == 5 and len(missing) == 11 and not set(started) & set(missing),
        "registration_listing_budget",
    )
    return {
        "schema": "tender.dtr-ready-successor-registration-draft/1",
        "state": "INERT_REGISTRATION_DRAFT_NOT_AUTHORIZED",
        "provider_authority": False,
        "scheduler_activation": False,
        "registration_created": False,
        "requires_independent_actual_acceptance": True,
        "requires_separate_owner_authorization": True,
        "requires_distinct_scheduler_source_review": True,
        "forbidden_consumer": "FINITE_GROUP_R3",
        "root_identities": identities,
        "roots_sha256": ROOTS_PIN,
        "old_hold_sha256": rq.HOLD_PIN,
        "old_terminal_sha256": rq.TERMINAL_PIN,
        "old_admission_sha256": OLD_ADMISSION_PIN,
        "old_policy_sha256": OLD_POLICY_PIN,
        "old_journal_sha256": JOURNAL_PIN,
        "old_consumed_ticks": prev,
        "stage_receipt_sha256": STAGE_PIN,
        "stage_source_commit": STAGE_SOURCE,
        "stage_source_tree": STAGE_TREE,
        "proposal_sha256": suc.PROPOSAL_PIN,
        "seal_sha256": suc.SEAL_PIN,
        "blob_identity_roster_sha256": blob_pin,
        "plan_sha256": fg.PLAN_PIN,
        "scope": d["scope"],
        "old_ledger": d["old_ledger"],
        "successor_ledger": d["successor_ledger"],
        "successor_cells": d["successor_cells"],
        "prior_tick_day_utc": d["prior_tick_day_utc"],
        "prior_ticks_used": 5,
        "retained_tick_at_utc": d["retained_tick_at_utc"],
        "max_ticks_per_utc_day": 48,
        "remaining_utc_day_ticks": d["remaining_utc_day_ticks"],
        "not_before_utc": d["not_before_utc"],
        "minimum_tick_interval_seconds": 1800,
        "max_gets_per_tick": 2,
        "max_archives_per_cell": 16,
        "max_new_listing_cells": 11,
        "allowed_new_listing_cells": missing,
        "never_relist_cells": started,
        "relist_or_recovery": False,
        "manual_dispatch": False,
        "replay": False,
        "cutoff_utc": d["cutoff_utc"],
        "documents": DOCUMENTS,
        "verified_cells": 4,
        "pending_cells": 1,
        "missing_cells": 11,
        "market_complete": False,
        "observed_at_utc": now.isoformat(),
    }
