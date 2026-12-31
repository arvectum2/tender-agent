"""Synthetic-only R4 admission, budget and existing dispatcher seams."""

from datetime import UTC, datetime, timedelta
from unittest import TestCase
from unittest.mock import patch

from src.modules.daily_tender_run.soap_discovery import ready_successor_scheduler as S
from src.modules.daily_tender_run.soap_discovery import resumable
from src.modules.daily_tender_run.soap_discovery.resumable import (
    CollectionHold,
    js,
    put,
)
from src.modules.daily_tender_run.soap_discovery.soap_projection import digest

from .test_successor_registration import NOW, Registration


class Scheduler(TestCase):
    def setUp(self):
        f = Registration("test_exact_readonly_registration_and_rollover_quota")
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.f = f
        self.d = f.review()
        raw = js(self.d)
        self.preview = f.f.root / "preview"
        put(self.preview, raw)
        self.dp = digest(raw)
        self.patch(S, DRAFT_PIN=self.dp)
        self.source = "a" * 64
        self.now = NOW + timedelta(minutes=31)
        self.patch(S, wall_clock=lambda: self.now)
        self.patch(S.fs, verify_sealed_source=lambda *a, **kw: None)

    def patch(self, module, **kw):
        p = patch.multiple(module, **kw)
        p.start()
        self.addCleanup(p.stop)

    def register_fixture(self):
        h = self.f.future
        h.mkdir(0o700)
        (h / "journal").mkdir(0o700)
        (h / "reports").mkdir(0o700)
        put(h / "pilot.lock", b"")
        put(self.f.home / "pilot.lock", b"")
        put(h / "R4-DRAFT.json", self.preview.read_bytes())
        review = js(
            {
                "schema": S.IA_SCHEMA,
                "verdict": "GO",
                "draft_sha256": self.dp,
                "source_manifest_sha256": self.source,
                "scope": S.AUTHORITY,
                "reviewed_at_utc": NOW.isoformat(),
            }
        )
        put(h / "R4-INDEPENDENT.json", review)
        auth = js(
            {
                "schema": S.AUTH_SCHEMA,
                "actual_owner_confirmed": True,
                "draft_sha256": self.dp,
                "source_manifest_sha256": self.source,
                "independent_sha256": digest(review),
                "scope": S.AUTHORITY,
                "approved_at_utc": NOW.isoformat(),
                "owner_message_id": "Sentinel_" + "1" * 32,
                "owner_reply_to": "Sentinel_" + "2" * 32,
                "natural_schedule_only": True,
            }
        )
        put(h / "R4-AUTHORIZATION.json", auth)
        native = js(
            {
                "schema": S.REGISTER_SCHEMA,
                "scope": S.AUTHORITY,
                "draft_sha256": self.dp,
                "source_manifest_sha256": self.source,
                "independent_sha256": digest(review),
                "authorization_sha256": digest(auth),
                "home_identity": S.fg.identity(h),
            }
        )
        put(h / "R4-REGISTRATION.json", native)
        self.pins = {
            "draft_pin": self.dp,
            "registration_pin": digest(native),
            "review_pin": digest(review),
            "authority_pin": digest(auth),
            "source_pin": self.source,
        }
        return h

    def test_dry_only_and_future_missing(self):
        f = self.f
        before = f.snapshot()
        r = S.dry_registration(
            self.preview, f.home, f.old, f.proposal, f.stage, f.future, now=self.now
        )
        self.assertFalse(r["registration_created"])
        self.assertFalse(r["scheduler_activation"])
        self.assertEqual(r["provider_calls"], 0)
        self.assertEqual(r["remaining_utc_day_ticks"], 43)
        self.assertFalse(f.future.exists())
        self.assertEqual(before, f.snapshot())

    def test_registration_exact_distinct_old_hold_and_external_pins(self):
        h = self.register_fixture()
        d, *_ = S.registration(h, now=self.now, **self.pins)
        self.assertEqual(d, self.d)
        with self.assertRaisesRegex(CollectionHold, "r4_artifact_pin"):
            S.registration(h, now=self.now, **dict(self.pins, authority_pin="0" * 64))
        put(h / "FINITE-GROUP-ADMISSION.json", b"legacy")
        with self.assertRaisesRegex(CollectionHold, "r4_no_legacy_authority"):
            S.registration(h, now=self.now, **self.pins)

    def test_guard_never_relist_and_only_selected_mutates(self):
        rows = self.d["successor_cells"]
        ledger = self.d["successor_ledger"]
        missing = next(r["slice"] for r in rows if r["status"] == "MISSING")
        pending = next(r["slice"] for r in rows if r["status"] == "PENDING")
        verified = next(k for k in ledger if k != pending)
        self.assertTrue(S.guard_scope(self.d, rows, ledger, S.suc.KEYS[missing]))
        self.assertTrue(S.guard_scope(self.d, rows, ledger, S.suc.KEYS[pending]))
        self.assertFalse(S.guard_scope(self.d, rows, ledger, S.suc.KEYS[verified]))
        b = [dict(r, status="MISSING") if r["slice"] == pending else r for r in rows]
        self.assertFalse(S.guard_scope(self.d, b, ledger, S.suc.KEYS[pending]))
        with self.assertRaisesRegex(CollectionHold, "r4_started_cells"):
            S.transition(
                self.d,
                rows,
                ledger,
                b,
                {k: v for k, v in ledger.items() if k != pending},
                missing,
            )

    def synthetic_runtime(self, h, *, failure=False):
        # Exact registration already validated; inject synthetic provider and report seams ONLY here.
        d = self.d
        rows = d["successor_cells"]
        ledger = d["successor_ledger"]
        chosen = next(
            k
            for k in ledger
            if next(r for r in rows if r["slice"] == k)["status"] == "PENDING"
        )
        self.calls = []
        original = S.registration

        def admission(*a, **kw):
            result = original(*a, **kw)
            return (
                *result[:-1],
                dict(result[-1], key="/synthetic/key", governor="/synthetic/governor"),
            )

        def fake_tick(root, pin, **kw):
            self.calls.append(kw)
            self.assertTrue(kw["collect"])
            self.assertTrue(kw["strict_first"])
            self.assertEqual(kw["batch_size"], 2)
            self.assertEqual(kw["provider_cutoff"], S.suc.CUTOFF)
            self.assertTrue(kw["before_dispatch"]({"cells": rows}, S.suc.KEYS[chosen]))
            if failure:
                raise CollectionHold("synthetic_unknown")
            return {"cells": rows, "cycle": {"slice": chosen, "status": "PASS"}}

        def report(root, pin, policy, *, now, destination):
            destination.mkdir(0o700)
            put(destination / "REPORT.json", b"fixture")
            put(destination / "active-shortlist.jsonl", b"fixture")
            return {
                "active_shortlist": {
                    "sha256": digest(b"fixture"),
                    "observed_at_utc": now.isoformat(),
                }
            }

        self.patch(
            S,
            registration=admission,
            tick=fake_tick,
            inspect=lambda *a: ({"cells": rows}, []),
            history_export=report,
        )

    def test_one_native_tick_carry_budget_cadence_and_next_day(self):
        h = self.register_fixture()
        before = self.f.snapshot()
        self.synthetic_runtime(h)
        rq = S.scheduler_tick(h, **self.pins)
        self.assertEqual(rq["daily_tick_used_utc"], 6)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.f.snapshot(), before)
        self.assertEqual(S.scheduler_tick(h, **self.pins)["status"], "PAUSED_CADENCE")
        self.assertEqual(len(self.calls), 1)
        self.now = datetime(2027, 1, 1, tzinfo=UTC)
        r = S.scheduler_tick(h, **self.pins)
        self.assertEqual(r["daily_tick_used_utc"], 1)
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(self.f.snapshot(), before)
        self.now = S.suc.CUTOFF
        with self.assertRaisesRegex(CollectionHold, "r4_cutoff"):
            S.scheduler_tick(h, **self.pins)
        self.assertEqual(len(self.calls), 2)

    def test_unknown_consumed_claim_cannot_replay(self):
        h = self.register_fixture()
        self.synthetic_runtime(h, failure=True)
        with self.assertRaisesRegex(CollectionHold, "synthetic_unknown"):
            S.scheduler_tick(h, **self.pins)
        self.assertEqual(len(self.calls), 1)
        self.assertTrue((h / "HOLD").exists())
        self.assertEqual(len(list((h / "journal").iterdir())), 1)
        self.assertEqual(
            S.scheduler_tick(h, **self.pins)["status"], "STOPPED_OWNER_OR_REVIEW"
        )
        self.assertEqual(len(self.calls), 1)
        with self.assertRaisesRegex(CollectionHold, "r4_incomplete_claim"):
            S.journal_state(h, self.d, self.pins["registration_pin"], self.now)

    def test_cap_and_old_scope_drift_stop_before_claim(self):
        h = self.register_fixture()
        self.synthetic_runtime(h)
        d = self.d
        self.patch(
            S,
            journal_state=lambda *a: (
                d["successor_cells"],
                d["successor_ledger"],
                None,
                NOW,
                48,
            ),
        )
        r = S.scheduler_tick(h, **self.pins)
        self.assertEqual(r["status"], "DAILY_TICK_CAP")
        self.assertFalse(self.calls)
        self.assertFalse(list((h / "journal").iterdir()))
        p = self.f.home / "HOLD"
        p.write_bytes(p.read_bytes() + b" ")
        with self.assertRaisesRegex(CollectionHold, "r4_old_hold_or_stage_drift"):
            S.scheduler_tick(h, **self.pins)
        self.assertFalse(self.calls)
        self.assertFalse(list((h / "journal").iterdir()))

    def test_new_intent_entry_and_parent_synced_before_dispatch(self):
        h = self.register_fixture()
        self.synthetic_runtime(h)
        order = []
        sync = S.syncdir
        dispatch = S.tick

        def sync_event(path):
            sync(path)
            if path.parent == h / "journal":
                order.append("intent-dir")
            elif path == h / "journal":
                order.append("journal-parent")

        def tick_event(*args, **kwargs):
            self.assertEqual(order, ["intent-dir", "journal-parent"])
            order.append("dispatch")
            return dispatch(*args, **kwargs)

        self.patch(resumable, syncdir=sync_event)
        self.patch(S, syncdir=sync_event, tick=tick_event)
        self.assertEqual(S.scheduler_tick(h, **self.pins)["status"], "PASS")
        self.assertEqual(order[:3], ["intent-dir", "journal-parent", "dispatch"])

    def test_journal_parent_sync_failure_never_dispatches(self):
        h = self.register_fixture()
        self.synthetic_runtime(h)

        def failed_sync(path):
            self.assertEqual(path, h / "journal")
            raise OSError("synthetic parent fsync failure")

        self.patch(S, syncdir=failed_sync)
        with self.assertRaisesRegex(OSError, "parent fsync"):
            S.scheduler_tick(h, **self.pins)
        self.assertFalse(self.calls)
        self.assertTrue((h / "HOLD").exists())
        self.assertFalse((h / "latest.json").exists())
        self.assertEqual(len(list((h / "journal").iterdir())), 1)
        self.assertEqual(
            S.scheduler_tick(h, **self.pins)["status"], "STOPPED_OWNER_OR_REVIEW"
        )
        self.assertFalse(self.calls)

    def test_late_old_hold_drift_after_report_consumes_claim_no_success(self):
        h = self.register_fixture()
        self.synthetic_runtime(h)
        report = S.history_export
        old_hold = self.f.home / "HOLD"
        original = old_hold.read_bytes()

        def drifting_report(*args, **kwargs):
            result = report(*args, **kwargs)
            old_hold.write_bytes(original + b" ")
            return result

        self.patch(S, history_export=drifting_report)
        with self.assertRaisesRegex(CollectionHold, "r4_old_hold_or_stage_drift"):
            S.scheduler_tick(h, **self.pins)
        self.assertEqual(len(self.calls), 1)
        self.assertTrue((h / "HOLD").exists())
        self.assertFalse((h / "latest.json").exists())
        entries = list((h / "journal").iterdir())
        self.assertEqual(len(entries), 1)
        self.assertEqual({p.name for p in entries[0].iterdir()}, {"intent.json"})
        # Restoring legitimate old evidence must not enable consumed retry.
        old_hold.write_bytes(original)
        self.assertEqual(
            S.scheduler_tick(h, **self.pins)["status"], "STOPPED_OWNER_OR_REVIEW"
        )
        self.assertEqual(len(self.calls), 1)
