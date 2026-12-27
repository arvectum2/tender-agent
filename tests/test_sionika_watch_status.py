"""Tests for the receipt-only SIBUR/GEH owner feed, with no network."""

import contextlib
import io
import json
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from typing import ClassVar
from unittest.mock import patch

from scripts.ops import read_sionika_watch_status as reader


class SionikaWatchStatus(unittest.TestCase):
    NOW = datetime(2026, 11, 4, 9, tzinfo=UTC)
    ATTEMPT: ClassVar[dict] = {
        "status": "blocked",
        "run_id": "20261104T032004100001Z",
        "started_at": "2026-11-04T03:20:04.200000+00:00",
        "finished_at": "2026-11-04T03:20:40.300000+00:00",
        "reason": "private raw code and scope",
    }
    SUCCESS: ClassVar[dict] = {
        "status": "completed",
        "run_id": "20261101T032004100001Z",
        "completed_at": "2026-11-01T03:21:03.400000+00:00",
        "sibur_relevant": 12,
        "geh_relevant": 27,
        "production_database_modified": False,
        "external_submissions_sent": False,
        "report_json": "private report pathname",
        "shortlist_signature": {"private": [1, 2]},
    }

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / "receipts"
        self.root.mkdir(mode=0o700)
        self.write(reader.ATTEMPT, self.ATTEMPT)
        self.write(reader.SUCCESS, self.SUCCESS)

    def write(self, name, value):
        self.write_raw(name, json.dumps(value).encode())

    def write_raw(self, name, raw):
        path = self.root / name
        path.write_bytes(raw)
        path.chmod(0o600)

    def read(self):
        return reader.read_status(self.root, now=self.NOW)

    def test_metadata_only_historical_and_blocked(self):
        data = self.read()
        self.assertEqual(data["schema"], "tender.owner-status-input/1")
        self.assertEqual(data["sionika"]["source"], reader.SOURCE)
        self.assertEqual(data["sionika"]["last_attempt"]["status"], "blocked")
        self.assertNotIn("sibur_relevant", data["sionika"]["last_attempt"])
        self.assertEqual(data["sionika"]["last_success"]["sibur_relevant"], 12)
        self.assertEqual(data["sionika"]["last_success"]["geh_relevant"], 27)
        self.assertNotIn("private", json.dumps(data))
        self.assertNotIn("fresh", json.dumps(data))

    def test_optional_success_before_first_success(self):
        (self.root / reader.SUCCESS).unlink()
        self.assertNotIn("last_success", self.read()["sionika"])

    def test_consistent_completed_pair_required(self):
        self.write(reader.ATTEMPT, self.SUCCESS)
        self.assertEqual(self.read()["sionika"]["last_attempt"]["status"], "completed")
        self.write(reader.SUCCESS, self.SUCCESS | {"sibur_relevant": 120})
        with self.assertRaises(ValueError):
            self.read()

    def test_future_nonmonotone_and_malformed_timestamps_rejected(self):
        for value in (
            "2026-11-04T10:20:40.300000+00:00",
            "2026-11-04T03:20:00+00:00",
            "2026-11-04 03:20:40.300000+00:00",
        ):
            with self.subTest(value=value):
                self.write(reader.ATTEMPT, self.ATTEMPT | {"finished_at": value})
                with self.assertRaises(ValueError):
                    self.read()

    def test_unexpected_private_success_count_is_not_coerced(self):
        self.write(
            reader.SUCCESS, self.SUCCESS | {"sibur_relevant": True, "geh_relevant": -1}
        )
        past = self.read()["sionika"]["last_success"]
        self.assertNotIn("sibur_relevant", past)
        self.assertNotIn("geh_relevant", past)

    def test_inconsistent_receipt_replacement_fails_closed(self):
        attempt = json.dumps(self.ATTEMPT).encode()
        success = json.dumps(self.SUCCESS).encode()
        next_attempt = json.dumps(
            self.ATTEMPT | {"finished_at": "2026-11-04T03:20:41+00:00"}
        ).encode()
        with (
            patch.object(
                reader, "_read", side_effect=[attempt, success, next_attempt, success]
            ),
            self.assertRaisesRegex(ValueError, "inconsistent receipt snapshot"),
        ):
            self.read()

    def test_non_private_file_and_parent_rejected(self):
        (self.root / reader.SUCCESS).chmod(0o644)
        with self.assertRaises(ValueError):
            self.read()
        (self.root / reader.SUCCESS).chmod(0o600)
        self.root.chmod(0o750)
        with self.assertRaises(ValueError):
            self.read()

    def test_symlink_hardlink_and_oversized_receipts_rejected(self):
        p = self.root / reader.SUCCESS
        outside = self.root.parent / "outside.json"
        p.rename(outside)
        p.symlink_to(outside)
        with self.assertRaises(OSError):
            self.read()
        p.unlink()
        p.hardlink_to(outside)
        with self.assertRaises(ValueError):
            self.read()
        p.unlink()
        self.write_raw(reader.SUCCESS, b"[" * (reader.MAX_RECEIPT + 1))
        with self.assertRaises(ValueError):
            self.read()

    def test_duplicate_keys_and_non_authorized_report_flags_rejected(self):
        self.write_raw(reader.ATTEMPT, b'{"status":"blocked","status":"completed"}')
        with self.assertRaisesRegex(ValueError, "duplicate field"):
            self.read()
        self.write(reader.ATTEMPT, self.ATTEMPT)
        self.write(reader.SUCCESS, self.SUCCESS | {"external_submissions_sent": True})
        with self.assertRaisesRegex(ValueError, "invalid receipt scope"):
            self.read()

    def test_cli_on_invalid_does_not_echo_paths_or_payload(self):
        self.write_raw(reader.SUCCESS, b"private raw data")
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = reader.main(["--root", str(self.root)])
        self.assertEqual(
            (rc, out.getvalue(), err.getvalue()),
            (2, "", "SIONIKA_STATUS_UNAVAILABLE\n"),
        )


if __name__ == "__main__":
    unittest.main()
