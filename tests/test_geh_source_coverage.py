"""Synthetic receipt coverage (no DB admission and no live source requests)."""

import hashlib
import json
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

from scripts.ops import read_geh_capture_coverage as m


class GehCoverage(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.snap = self.root / "geh-active-refresh-20261104T050000Z"
        self.snap.mkdir(mode=0o700)
        self.ingest = self.snap / "guarded-ingest"
        self.ingest.mkdir(mode=0o700)
        self.now = datetime(2026, 11, 4, 10, tzinfo=UTC)
        self.plan = [{"observation": {"external_id": "private-synthetic"}}]
        self.review = [{"external_id": "private-review", "reason": "synthetic"}]
        self.plan_sha = self.write("verified-active-plan.json", self.plan)
        self.write("review.json", self.review)
        self.receipts = []
        for pg, seconds in [(1, 8), (2, 7)]:
            name = f"geh_active_p{pg}"
            digest = self.raw(name + ".html", f"synthetic {pg}".encode())
            self.receipts.append(
                {
                    "name": name,
                    "current_page": pg,
                    "rows": 1,
                    "advertised_last_page": 2,
                    "sha256": digest,
                    "observed_at": f"2026-11-04T05:00:0{seconds}+00:00",
                }
            )
        self.write("gpb-geh-section-receipts.json", self.receipts)
        self.capture = {
            "complete": True,
            "failed": [],
            "expected_pages": 2,
            "verified_pages": 2,
            "observed_utc": "2026-11-04T05:00:09+00:00",
        }
        self.write("capture-status.json", self.capture)
        self.cycle = {
            "status": "blocked",
            "source": "etp_gpb",
            "scope": "geh_group",
            "created_at": "2026-11-04T05:00:01+00:00",
            "finished_at": "2026-11-04T05:00:10+00:00",
            "source_rows": 2,
            "accepted": 1,
            "review": 1,
            "pages": 2,
            "reported_pages": 2,
            "plan_sha256": self.plan_sha,
        }
        self.write("cycle-status.json", self.cycle)
        self.state = {
            "status": "in_progress",
            "stage": "preflight",
            "plan_sha256": self.plan_sha,
        }
        self.write("guarded-ingest/state.json", self.state)

    def raw(self, rel, b):
        p = self.snap / rel
        p.write_bytes(b)
        p.chmod(0o600)
        return hashlib.sha256(b).hexdigest()

    def write(self, rel, value):
        return self.raw(rel, json.dumps(value).encode())

    def read(self, now=None):
        with patch.object(m, "plan_for", return_value=(self.plan, self.review)):
            return m.read_coverage(self.root, now=now or self.now)

    def unavailable(self):
        v = self.read()
        self.assertEqual(v["capture_state"], "UNAVAILABLE")
        self.assertNotIn("source_rows", v)
        self.assertFalse(v["admission_verified"])

    def test_complete_capture_out_of_order_clock_is_not_admission(self):
        a = self.read()
        self.assertEqual(a["capture_state"], "VERIFIED_SOURCE_ONLY")
        self.assertEqual(
            (
                a["pages_verified"],
                a["source_rows"],
                a["accepted_plan_rows"],
                a["review_rows"],
            ),
            (2, 2, 1, 1),
        )
        self.assertEqual(a["recorded_ingest_status"], "in_progress")
        self.assertEqual(a["from_utc"], "2026-11-04T05:00:07+00:00")
        self.assertEqual(a["through_utc"], "2026-11-04T05:00:08+00:00")
        self.assertFalse(
            a["admission_verified"]
            or a["current_shortlist_confirmed"]
            or a["market_complete"]
        )
        self.assertNotIn("private", json.dumps(a))

    def test_stale_dated_counts_only_and_no_verified_shortlist(self):
        a = self.read(datetime(2026, 11, 5, 17, 1, tzinfo=UTC))
        self.assertEqual(a["capture_state"], "STALE")
        self.assertFalse(a["current_shortlist_confirmed"])
        self.assertEqual(a["pages_verified"], 2)

    def test_newest_missing_evidence_never_falls_back(self):
        (self.root / "geh-active-refresh-20261104T060000Z").mkdir(mode=0o700)
        self.unavailable()

    def test_raw_hash_or_review_mismatch_rejected(self):
        self.raw("geh_active_p1.html", b"changed")
        self.unavailable()
        self.raw("geh_active_p1.html", b"synthetic 1")
        self.write("review.json", [])
        self.unavailable()

    def test_even_recorded_ingest_completed_is_not_reverified(self):
        self.write("cycle-status.json", self.cycle | {"status": "completed"})
        self.write(
            "guarded-ingest/state.json",
            self.state | {"status": "completed", "stage": "verified"},
        )
        a = self.read()
        self.assertEqual(a["recorded_ingest_status"], "completed")
        self.assertFalse(a["admission_verified"])
        self.assertFalse(a["current_shortlist_confirmed"])

    def test_wrong_ingest_plan_and_nonprivate_page_rejected(self):
        self.write("guarded-ingest/state.json", self.state | {"plan_sha256": "a" * 64})
        self.unavailable()
        self.write("guarded-ingest/state.json", self.state)
        (self.snap / "geh_active_p1.html").chmod(0o644)
        self.unavailable()

    def test_capture_or_terminal_clock_invalid(self):
        self.write("capture-status.json", self.capture | {"verified_pages": 1})
        self.unavailable()
        self.write("capture-status.json", self.capture)
        self.write(
            "cycle-status.json",
            self.cycle | {"finished_at": "2026-11-04T05:00:06+00:00"},
        )
        self.unavailable()

    def test_receipt_page_denominator_requires_exact_integer(self):
        self.receipts[0]["advertised_last_page"] = 2.0
        self.write("gpb-geh-section-receipts.json", self.receipts)
        self.unavailable()
        self.receipts[0]["advertised_last_page"] = True
        self.write("gpb-geh-section-receipts.json", self.receipts)
        self.unavailable()
