"""Separate exact finite continuation of the verified R5/R2 seed.

Private cooperative store; no claim creation, schedule installation or transport.
A separately approved canonical home is the only scope that can run the group.
"""

import json
import os
import stat
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from src.modules.daily_tender_run.soap_discovery import finite_successor
from src.modules.daily_tender_run.soap_discovery.full_queue import FullQueue
from src.modules.daily_tender_run.soap_discovery.resumable import (
    CollectionHold,
    directory,
    ident,
    js,
    read,
)
from src.modules.daily_tender_run.soap_discovery.soap_catalog import SliceKey
from src.modules.daily_tender_run.soap_discovery.soap_projection import digest
from src.modules.daily_tender_run.soap_discovery.streaming import hash_stream, open_blob

START = datetime(2026, 12, 31, tzinfo=UTC)
CUTOFF = datetime(2027, 1, 2, tzinfo=UTC)
PLAN_PIN = "a900930b834c5773314e6b8d04a1a443102f7d18e5dca6ad0fcc868783aee005"
SCHEMA = "tender.dtr-finite-group-sealed/2"
R1_STAGE_PIN = "309a37e75f9000e449ff32ff49e8b713f55eb8522f01d7120892db3893519aec"
KEY = SliceKey("PRIZ", "77", date(2026, 12, 29), "epNotificationEF2020")
CELL = ident(KEY)
R5_POLICY = "e97930a405b7918c65b5b7db5cb9f7c63198ae1d1cc1277519f91d3b91f297d4"
R5_TERMINAL = "87bc485db9436550e0f281addfcaf8c7b30af50728bb76df5d972bc0319eb52c"
R2_TERMINAL = "a281f746bcb32dc447ad4bac51159dc807b0ac386e2ff4a689cb27e34ba0b59e"
LISTING = "ee8efa7793f23c0aa7ba9c73ab152cd958198c6b6dcc5fb0fff236e8edf9addd"
COMPLETE = "c88563ab141ef6dd0e6426e746da6f1f8fa024fa2f230914fab84f1a9b479a90"
CHAIN = "66ee069409a8600d0bbd4beebf74b1fc823e3c76fb656b95747da8526d92ca5c"


def need(value, reason):
    if not value:
        raise CollectionHold(reason)


def identity(path):
    directory(path)
    s = path.lstat()
    return [str(path), s.st_dev, s.st_ino, s.st_uid, stat.S_IMODE(s.st_mode)]


def proof(path):
    with open_blob(path) as file:
        size = os.fstat(file.fileno()).st_size
        sha = hash_stream(file)
    return {"size": size, "sha256": sha}


def seed_roster(root, *, full_verify=True):
    """Read only full verified cell and exact referenced blobs, no decryption."""
    q = FullQueue(root / "store")
    with q.store.locked():
        s = q._status(KEY, verify_blobs=full_verify)
        need(
            s["status"] == "VERIFIED"
            and s["distinct"] == s["verified"] == 8
            and s["documents"] == 789
            and not s["rejected_members"]
            and s["receipt_chain_sha256"] == CHAIN,
            "group_seed_state",
        )
        cell = q._cell(KEY)
        need(
            digest(read(cell / "listing-v2.json", 65536)) == LISTING
            and digest(read(cell / "complete-v2.json", 65536)) == COMPLETE,
            "group_seed_identity",
        )
        d, _, m, _ = q._listing(KEY)
        hashes = []
        for _, state, row in q._entries(KEY, d, m):
            need(state == "VERIFIED", "group_seed_archive")
            hashes.append(row["archive_sha256"])
        names = {"intent.json", "listing-v2.json", "listing.sealed", "complete-v2.json"}
        names.update(
            f"archive-{n:08d}{suffix}"
            for n in range(1, 9)
            for suffix in (".intent", ".transfer.json", ".json")
        )
        need({p.name for p in cell.iterdir()} == names, "group_seed_roster")
        files = [cell / n for n in names] + [
            q.store.blobs / h for h in sorted(set(hashes))
        ]
        roster = {p.relative_to(root).as_posix(): proof(p) for p in files}
        need(
            all(roster["store/blobs/" + h]["sha256"] == h for h in hashes),
            "group_seed_blob",
        )
        return roster


def validate(p, home):
    group = p["finite_group"]
    need(
        type(group) is dict
        and set(group)
        == {
            "schema",
            "home_identity",
            "queue_identity",
            "r5_home",
            "r2_control",
            "seed_manifest_sha256",
            "prior_draft",
        }
        and group["schema"] == "tender.dtr-finite-group-policy/1"
        and group["home_identity"] == identity(home)
        and group["queue_identity"] == identity(Path(p["queue_root"]))
        and p.get("recovery_mode") == "legacy-stop"
        and "successor" in p
        and "prior_trial" not in p,
        "group_scope_identity",
    )
    root = Path(p["queue_root"])
    draft = group["prior_draft"]
    need(
        type(draft) is dict
        and set(draft) == {"home_identity", "manifest_sha256"}
        and type(draft["home_identity"]) is list
        and len(draft["home_identity"]) == 5
        and type(draft["home_identity"][0]) is str,
        "group_prior_draft_identity",
    )
    prior_home = Path(draft["home_identity"][0])
    need(
        draft["home_identity"] == identity(prior_home)
        and draft["manifest_sha256"] == R1_STAGE_PIN
        and digest(read(prior_home.parent / "MANIFEST.json", 65536)) == R1_STAGE_PIN
        and not any(
            a == prior_home
            or a.is_relative_to(prior_home)
            or prior_home.is_relative_to(a)
            for a in (home, root)
        ),
        "group_prior_draft_identity",
    )
    directory(prior_home / "journal")
    need(
        not any((prior_home / "journal").iterdir())
        and not any(
            os.path.lexists(prior_home / n)
            for n in (
                "FINITE-GROUP-ADMISSION.json",
                "SUCCESSOR-ADMISSION.json",
                "latest.json",
                "attempt-status.json",
                "HOLD",
                "STOP",
            )
        ),
        "group_prior_draft_not_dormant",
    )
    need(digest(read(root / "plan.json", 16384)) == PLAN_PIN, "group_plan_pin")
    old = Path(group["r5_home"])
    control = Path(group["r2_control"])
    for d in (old, control):
        directory(d)
    old_raw = read(old / "policy.json", 65536)
    need(digest(old_raw) == R5_POLICY, "group_r5_policy")
    old_policy = json.loads(old_raw)
    old_root = Path(old_policy["queue_root"])
    need(
        not any(
            a == b or a.is_relative_to(b) or b.is_relative_to(a)
            for a in (home, root)
            for b in (old, old_root, control)
        )
        and p["governor"] == old_policy["governor"]
        and p["history"] == old_policy["history"]
        and p["successor"] == old_policy["successor"],
        "group_predecessor_binding",
    )
    finite_successor.preserved(old_policy, old)
    finite_successor.retained_prior_trial(old_policy, old)
    need(
        Path(p["reports_root"]) == home / "reports"
        and Path(p["key"]) == home / "keys" / "listing.key",
        "group_runtime_path_scope",
    )
    for name, pin in (
        (
            "ONE-LISTING-ADMISSION.json",
            "07563cd47cf719d4cdf336494a95c734d14c680d1e5496de63704f9569acb722",
        ),
        (
            "ONE-LISTING-CLAIM.json",
            "9a32925e7f6bff6f1a5aa688e21523ef520495a0d7b12448ed16a81085f9759a",
        ),
        (
            "ONE-LISTING-DISPATCH.json",
            "42034646a661a69c756f6474fd5b5703084fa143853fee9df0291c396a155bd7",
        ),
        ("ONE-LISTING-TERMINAL.json", R5_TERMINAL),
        ("latest.json", R5_TERMINAL),
    ):
        need(digest(read(old / name, 65536)) == pin, "group_r5_terminal")
    need(not os.path.lexists(old / "SUCCESSOR-ADMISSION.json"), "group_r5_authority")
    for name, pin in (
        (
            "ARCHIVE-ONLY-ADMISSION.json",
            "ee81ba9186591acb1298ba84ad712e370f38c6ae99fa440e59f56402a6222a4e",
        ),
        (
            "ARCHIVE-ONLY-CLAIM.json",
            "3f1001721b6282f99d4f1d93d1fcf0a26ac798f6f30d47c31284360886581ca1",
        ),
        (
            "batch-1-result.json",
            "475eecc50bc1f94678cf2942ff7e7582c9684740cc53a9fd9b2464b221181067",
        ),
        (
            "batch-2-result.json",
            "90adc59a71fae806f7b4bc8efe772b98043596e5a2869cbad94bcdfcd23146b3",
        ),
        (
            "batch-3-result.json",
            "55dfd734bef3f4385cbdfd3173686e79f8b6cca366ace9cdc79257fbd38bac43",
        ),
    ):
        need(digest(read(control / name, 65536)) == pin, "group_r2_receipt")
    r2 = read(control / "ARCHIVE-ONLY-TERMINAL.json", 65536)
    need(digest(r2) == R2_TERMINAL, "group_r2_terminal")
    r2v = json.loads(r2)
    need(
        r2v["status"] == "PASS"
        and r2v["observed_cell"]["status"] == "VERIFIED"
        and r2v["observed_cell"]["receipt_chain_sha256"] == CHAIN
        and r2v["current_market_complete"] is False
        and r2v["scheduler_activation"] is False,
        "group_r2_outcome",
    )
    raw = read(home / "SEED.json", 65536)
    need(digest(raw) == group["seed_manifest_sha256"], "group_seed_manifest")
    manifest = json.loads(raw)
    need(
        manifest
        == {
            "schema": "tender.dtr-finite-group-seed/1",
            "r5_terminal_sha256": R5_TERMINAL,
            "r2_terminal_sha256": R2_TERMINAL,
            "files": seed_roster(old_root, full_verify=False),
        }
        and manifest["files"] == seed_roster(root, full_verify=False),
        "group_seed_copy",
    )
    return group


def approval_value(p, home, policy_pin, source_manifest):
    return {
        "schema": "tender.dtr-finite-group-admission/1",
        "policy_sha256": policy_pin,
        "source_manifest_sha256": source_manifest,
        "home_identity": identity(home),
        "plan_sha256": PLAN_PIN,
        "r2_terminal_sha256": R2_TERMINAL,
        "start_utc": START.isoformat(),
        "cutoff_utc": CUTOFF.isoformat(),
        "max_new_listing_cells": 15,
        "max_gets_per_tick": 2,
        "max_ticks_per_utc_day": 48,
        "minimum_tick_interval_seconds": 1800,
        "relist_or_recovery": False,
        "seed_manifest_sha256": p["finite_group"]["seed_manifest_sha256"],
        "authority": "EXTERNALLY_REVIEWED_AND_OWNER_APPROVED_EXACT_FINITE_GROUP",
    }


def admission(p, home, policy_pin, source_manifest, approval_pin, now):
    validate(p, home)
    need(
        now.utcoffset() == timedelta(0)
        and START <= now < CUTOFF
        and source_manifest is not None
        and approval_pin is not None
        and not os.path.lexists(home / "SUCCESSOR-ADMISSION.json"),
        "group_admission_window",
    )
    finite_successor.verify_sealed_source(
        Path(__file__).resolve().parents[4],
        source_manifest,
        expected_schema=SCHEMA,
    )
    raw = read(home / "FINITE-GROUP-ADMISSION.json", 65536)
    need(
        digest(raw) == approval_pin
        and json.loads(raw) == approval_value(p, home, policy_pin, source_manifest),
        "group_admission_scope",
    )


def ledger(root, rows):
    """Durably remember started cell identity; never relist a lost prior cell."""
    out = {}
    for row in rows:
        name = row["slice"]
        if row["status"] in ("MISSING", "NOT_DUE"):
            continue
        d = root / "store/cells" / name
        directory(d)
        files = {}
        for p in sorted(d.iterdir()):
            if p.name == "generations":
                raise CollectionHold("group_generation_forbidden")
            if p.name in (
                "intent.json",
                "listing-v2.json",
                "listing.sealed",
                "complete-v2.json",
            ) or p.name.startswith("archive-"):
                files[p.name] = proof(p)
            else:
                raise CollectionHold("group_unexpected_cell_file")
        need("intent.json" in files, "group_cell_intent")
        out[name] = digest(js(files))
    need(CELL in out and len(out) <= 16, "group_ledger_scope")
    return out


def prior_ledger(home, now, current):
    journal = home / "journal"
    entries = sorted(journal.glob("tick-*"))
    if not entries:
        need(set(current) == {CELL}, "group_unrecorded_cell")
        need(not os.path.lexists(home / "latest.json"), "group_unrecorded_latest")
        return True
    previous = read(entries[-1] / "result.json", 4 * 1024 * 1024)
    need(
        digest(previous) == digest(read(home / "latest.json", 4 * 1024 * 1024)),
        "group_latest_journal_binding",
    )
    v = json.loads(previous)
    prior = v["finite_group_ledger"]
    need(prior == current, "group_started_evidence_changed")
    stamp = datetime.fromisoformat(v["tick_at_utc"])
    need(stamp.utcoffset() == timedelta(0) and stamp <= now, "group_clock")
    return now - stamp >= timedelta(minutes=30)
