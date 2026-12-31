"""Synthetic registration preview using local fake archive fixtures only."""

from datetime import UTC, datetime, timedelta
from unittest import TestCase
from unittest.mock import patch

from src.modules.daily_tender_run.soap_discovery import finite_group as fg
from src.modules.daily_tender_run.soap_discovery import ready_requalification as rq
from src.modules.daily_tender_run.soap_discovery import ready_successor as suc
from src.modules.daily_tender_run.soap_discovery import successor_registration as R
from src.modules.daily_tender_run.soap_discovery.resumable import (
    CollectionHold,
    js,
    put,
)
from src.modules.daily_tender_run.soap_discovery.soap_projection import digest

from .test_ready_successor import NOW, TICK, Successor


class Registration(TestCase):
    def patch(self, module, **kw):
        p = patch.multiple(module, **kw)
        p.start()
        self.addCleanup(p.stop)

    def setUp(self):
        f = Successor("test_draft_no_authority_and_budget")
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.f = f
        self.old = f.old
        self.home = f.root / "home"
        self.home.mkdir(0o700)
        (self.home / "journal").mkdir(0o700)
        self.stage = f.root / "stage"
        self.stage.mkdir(0o700)
        self.new = self.stage / "queue"
        f.new.rename(self.new)
        self.proposal = f.root / "proposal"
        self.proposal.mkdir(0o700)
        self.future = f.root / "future"
        for path in (self.old, self.new):
            put(path / "cycle.lock", b"")
            (path / "scratch").mkdir(0o700)
        policy = js({"synthetic": True})
        put(self.home / "policy.json", policy)
        pp = digest(policy)
        admission = js(
            {
                "schema": "tender.dtr-finite-group-admission/1",
                "home_identity": fg.identity(self.home),
                "plan_sha256": fg.PLAN_PIN,
                "policy_sha256": pp,
                "cutoff_utc": suc.CUTOFF.isoformat(),
                "max_ticks_per_utc_day": 48,
                "max_gets_per_tick": 2,
                "minimum_tick_interval_seconds": 1800,
                "relist_or_recovery": False,
            }
        )
        put(self.home / "FINITE-GROUP-ADMISSION.json", admission)
        ap = digest(admission)
        rows = []
        template = rq.checked(f.terminal)
        for i in range(1, 6):
            tick = TICK - timedelta(minutes=30 * (5 - i))
            name = "tick-" + tick.strftime("%Y-%m-%dT%H%M%S.%f%z")
            d = self.home / "journal" / name
            d.mkdir(0o700)
            intent = js({"at_utc": tick.isoformat(), "plan_sha256": fg.PLAN_PIN})
            result = js(
                dict(
                    template,
                    tick_at_utc=tick.isoformat(),
                    publication_utc=(tick + timedelta(minutes=5)).isoformat(),
                    tick_intent_sha256=digest(intent),
                    status="HOLD" if i == 5 else "PASS",
                    daily_tick_used_utc=i,
                    finite_group_admission_sha256=ap,
                    predecessor_latest_sha256="a" * 64,
                )
            )
            put(d / "intent.json", intent)
            put(d / "result.json", result)
            rows.append(
                {
                    "entry": name,
                    "intent_sha256": digest(intent),
                    "result_sha256": digest(result),
                }
            )
        hold = f.hold
        put(self.home / "HOLD", hold)
        put(self.home / "latest.json", result)
        proof = js(dict(rq.checked(f.proof), terminal_sha256=digest(result)))
        put(self.proposal / "REQUALIFICATION-PROPOSAL.json", proof)
        put(self.proposal / "complete-v2.PROPOSED.json", f.seal)
        self.patch(
            rq, TERMINAL_PIN=digest(result), INTENT_PIN=digest(intent), TICK=name
        )
        self.patch(suc, PROPOSAL_PIN=digest(proof))
        roots = {
            k: fg.identity(v)
            for k, v in {
                "old_home": self.home,
                "old_queue": self.old,
                "new_stage": self.stage,
                "new_queue": self.new,
                "future_home_parent": self.stage.parent,
            }.items()
        }
        roots["future_home"] = str(self.future)
        bl = list((self.old / "store/blobs").iterdir())
        docs = sum(x.get("documents", 0) for x in template["coverage"]["cells"])
        args = (hold, result, intent, proof, f.seal)
        d = suc.draft(*args, now=NOW)
        receipt = js(
            {
                "schema": "tender.dtr-ready-successor-stage-review/1",
                "draft_sha256": digest(js(d)),
                "state": "VERIFIED_DRAFT_NOT_AUTHORIZED",
                "provider_calls": 0,
                "queue_changed": False,
                "verified_cells": 4,
                "pending_cells": 1,
                "missing_cells": 11,
                "documents": docs,
                "scheduler_activation": False,
                "blob_count": len(bl),
                "clone_method": "DARWIN_CLONEFILE_NO_FALLBACK",
                "old_hold_preserved": True,
                "source_commit": R.STAGE_SOURCE,
                "source_tree": R.STAGE_TREE,
                "cutoff_utc": d["cutoff_utc"],
                "prior_ticks_used": 5,
                "prior_tick_day_utc": d["prior_tick_day_utc"],
                "remaining_utc_day_ticks": d["remaining_utc_day_ticks"],
                "max_ticks_per_utc_day": 48,
                "new_registration": False,
                "live_queue_changed": False,
                "created_at_utc": NOW.isoformat(),
            }
        )
        put(self.stage / "INACTIVE-RECEIPT.json", receipt)
        self.patch(
            R,
            ROOTS_PIN=digest(js(roots)),
            JOURNAL_PIN=digest(js(rows)),
            OLD_ADMISSION_PIN=ap,
            OLD_POLICY_PIN=pp,
            STAGE_PIN=digest(receipt),
            BLOBS=len(bl),
            DOCUMENTS=docs,
            BLOB_BYTES=sum(x.stat().st_size for x in bl),
        )

    def review(self, now=NOW):
        return R.prepare(
            self.home, self.old, self.proposal, self.stage, self.future, now=now
        )

    def snapshot(self):
        return {
            str(x): x.read_bytes()
            for root in (self.home, self.old, self.proposal, self.stage)
            for x in root.rglob("*")
            if x.is_file()
        }

    def test_exact_readonly_registration_and_rollover_quota(self):
        before = self.snapshot()
        r = self.review()
        self.assertEqual(r["state"], "INERT_REGISTRATION_DRAFT_NOT_AUTHORIZED")
        self.assertEqual(
            (
                r["remaining_utc_day_ticks"],
                r["max_new_listing_cells"],
                len(r["never_relist_cells"]),
            ),
            (43, 11, 5),
        )
        self.assertFalse(r["registration_created"])
        self.assertFalse(r["provider_authority"])
        self.assertFalse(r["scheduler_activation"])
        self.assertFalse(r["replay"])
        self.assertEqual(r["forbidden_consumer"], "FINITE_GROUP_R3")
        self.assertEqual(r["prior_ticks_used"], 5)
        self.assertEqual(len(r["old_consumed_ticks"]), 5)
        self.assertEqual(self.snapshot(), before)
        self.assertFalse(self.future.exists())
        self.assertEqual(
            self.review(datetime(2027, 1, 1, tzinfo=UTC))["remaining_utc_day_ticks"], 48
        )
        self.assertEqual(self.snapshot(), before)

    def test_cutoff_future_home_and_stage_drift(self):
        with self.assertRaisesRegex(CollectionHold, "successor_cutoff"):
            self.review(suc.CUTOFF)
        self.future.mkdir(0o700)
        with self.assertRaisesRegex(CollectionHold, "registration_isolation"):
            self.review()
        self.future.rmdir()
        f = self.stage / "INACTIVE-RECEIPT.json"
        f.write_bytes(f.read_bytes() + b" ")
        with self.assertRaisesRegex(CollectionHold, "registration_stage_pin"):
            self.review()

    def test_prior_tick_and_blob_drift(self):
        d = min((self.home / "journal").iterdir())
        f = d / "result.json"
        original = f.read_bytes()
        f.write_bytes(js(dict(rq.checked(original), daily_tick_used_utc=0)))
        with self.assertRaisesRegex(CollectionHold, "registration_tick_binding"):
            self.review()
        f.write_bytes(original)
        blob = next((self.new / "store/blobs").iterdir())
        blob.write_bytes(blob.read_bytes() + b"x")
        with self.assertRaisesRegex(CollectionHold, "registration_blob_sha"):
            self.review()
