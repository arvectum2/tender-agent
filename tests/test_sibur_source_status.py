"""Offline synthetic public-page replay and freshness tests."""

import hashlib
import json
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from scripts.ops import read_sibur_source_status as reader
from src.modules.tender_connectors.sibur.parser import HEADERS, parse_page


class SiburSourceStatus(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.watch = self.root / "watch"
        self.sibur = self.root / "sibur"
        self.watch.mkdir(mode=0o700)
        self.sibur.mkdir(mode=0o700)
        self.run = "20261104T050000000001Z"
        self.snapshot = self.sibur / f"daily-commercial-{self.run}"
        self.snapshot.mkdir(mode=0o700)
        self.prior = self.sibur / "older.json"
        self.now = datetime(2026, 11, 4, 7, 30, tzinfo=UTC)
        self.write(self.prior, {"as_of": "2026-11-01T00:00:00+00:00", "rows": []})
        self.attempt = {
            "status": "blocked",
            "run_id": self.run,
            "started_at": "2026-11-04T05:00:01+00:00",
            "finished_at": "2026-11-04T05:01:00+00:00",
        }
        self.write(self.watch / "last_attempt.json", self.attempt)
        row = [
            "1234567/1",
            "Поставка АСУ ТП (синтетическая)",
            "АСУ ТП",
            "Тест",
            "03.11.2026",
            "04.11.2026 11:00:00",
            "Тест",
            "Прием предложений",
            "",
            "",
            "",
            "АСУ ТП",
            "",
        ]
        content = '<table class="table__table"><tr>' + "".join(
            f"<th>{v}</th>" for v in HEADERS
        )
        content += "</tr><tr>" + "".join(f"<td>{v}</td>" for v in row) + "</tr></table>"
        page = {
            "content": content,
            "pagination": '<a class="pagination__items-item _current">1</a>',
        }
        raw = self.write(self.snapshot / "page-001.json", page)
        parsed = parse_page(raw, 1)
        self.normalized = [
            {"external_id": row[0], "observations": list(parsed.records)}
        ]
        self.write(self.snapshot / "normalized.json", self.normalized)
        self.receipt = {
            "source": "sibur_public",
            "announced_pages": 1,
            "validated_pages": 1,
            "raw_rows": 1,
            "unique_ids": 1,
            "repeated_ids": 0,
            "repeated": [],
            "errors": [],
            "page_count_stable": True,
            "advertised_pages_traversed": True,
            "verification": "PUBLIC_LIST_SNAPSHOT_NOT_HISTORICAL_COVERAGE",
            "pages": [
                {
                    "page": 1,
                    "last_page": 1,
                    "bytes": len(raw),
                    "sha256": parsed.sha256,
                    "rows": 1,
                    "observed_at": "2026-11-04T05:00:30+00:00",
                }
            ],
        }
        self.write(self.snapshot / "receipts.json", self.receipt)

    def write(self, path, value):
        raw = json.dumps(value, ensure_ascii=False).encode()
        path.write_bytes(raw)
        path.chmod(0o600)
        return raw

    def read(self, now=None):
        return reader.read_sibur(
            self.watch, self.sibur, self.prior, now=now or self.now
        )

    def unavailable(self):
        data = self.read()
        self.assertEqual(data["state"], "UNAVAILABLE")
        self.assertNotIn("relevant_unexpired", data)
        self.assertNotIn("observed_at_utc", data)

    def test_current_source_not_combined_and_sha_pinned(self):
        data = self.read()
        self.assertEqual(data["state"], "VERIFIED_PUBLIC_SNAPSHOT")
        self.assertTrue(data["source_only"])
        self.assertEqual(
            (data["pages_verified"], data["relevant_unexpired"], data["shortlist"]),
            (1, 1, 1),
        )
        self.assertEqual(
            data["source_receipt_sha256"],
            hashlib.sha256((self.snapshot / "receipts.json").read_bytes()).hexdigest(),
        )
        self.assertNotIn("1234567/1", json.dumps(data))
        self.assertNotIn("combined_watch", data)

    def test_deadlines_recomputed_zero_is_verified_source_only(self):
        data = self.read(datetime(2026, 11, 4, 8, 1, tzinfo=UTC))
        self.assertEqual(data["state"], "VERIFIED_PUBLIC_SNAPSHOT")
        self.assertEqual((data["relevant_unexpired"], data["shortlist"]), (0, 0))

    def test_exact_freshness_boundary_and_stale_have_distinct_counts(self):
        boundary = datetime(2026, 11, 5, 17, 0, 30, tzinfo=UTC)
        self.assertEqual(self.read(boundary)["state"], "VERIFIED_PUBLIC_SNAPSHOT")
        stale = self.read(boundary + timedelta(microseconds=1))
        self.assertEqual(stale["state"], "STALE")
        self.assertEqual(stale["pages_verified"], 1)
        self.assertNotIn("relevant_unexpired", stale)
        self.assertNotIn("shortlist", stale)

    def test_missing_new_capture_never_falls_back(self):
        self.write(
            self.watch / "last_attempt.json",
            {
                "status": "blocked",
                "run_id": "20261104T070000000001Z",
                "started_at": "2026-11-04T07:00:01+00:00",
                "finished_at": "2026-11-04T07:00:02+00:00",
            },
        )
        self.unavailable()

    def test_pending_attempt_never_promoted(self):
        self.write(
            self.watch / "last_attempt.json", self.attempt | {"status": "in_progress"}
        )
        self.unavailable()

    def test_normalized_forgery_even_when_page_sha_unchanged(self):
        self.normalized[0]["observations"][0]["title"] = (
            "Поставка датчиков вместо АСУ ТП"
        )
        self.write(self.snapshot / "normalized.json", self.normalized)
        self.unavailable()

    def test_page_observed_after_attempt_and_bad_sha_rejected(self):
        self.receipt["pages"][0]["observed_at"] = "2026-11-04T05:01:01+00:00"
        self.write(self.snapshot / "receipts.json", self.receipt)
        self.unavailable()
        self.receipt["pages"][0]["observed_at"] = "2026-11-04T05:00:30+00:00"
        self.receipt["pages"][0]["sha256"] = "a" * 64
        self.write(self.snapshot / "receipts.json", self.receipt)
        self.unavailable()

    def test_symlink_and_nonprivate_custody(self):
        target = self.snapshot / "page-001.json"
        outside = self.root / "outside.json"
        target.rename(outside)
        target.symlink_to(outside)
        self.unavailable()
        target.unlink()
        outside.rename(target)
        target.chmod(0o644)
        self.unavailable()

    def test_concurrent_snapshot_read_does_not_emit_verified(self):
        real = reader._blob
        calls = 0

        def racing(path, *a, **kw):
            nonlocal calls
            data = real(path, *a, **kw)
            if path.name == "normalized.json":
                calls += 1
                if calls > 1:
                    return data + b" "
            return data

        with patch.object(reader, "_blob", side_effect=racing):
            self.unavailable()

    def shortlist(self, now=None):
        return reader.read_sibur_shortlist(
            self.watch, self.sibur, self.prior, now=now or self.now
        )

    def test_shortlist_uses_exact_same_scope_as_summary(self):
        report = self.shortlist()
        self.assertEqual(report["scope"], self.read())
        self.assertEqual(report["state"], "VERIFIED_PUBLIC_SHORTLIST")
        self.assertEqual(report["link_kind"], "OFFICIAL_REGISTRY_PAGE")
        self.assertEqual(len(report["items"]), report["scope"]["shortlist"])
        (item,) = report["items"]
        self.assertEqual(
            set(item),
            {"title", "url", "deadline", "deadline_precision", "source_time_utc"},
        )
        self.assertEqual(item["url"], reader.page_url(1))
        self.assertEqual(item["deadline"], "04.11.2026 11:00:00")
        self.assertEqual(item["deadline_precision"], "exact_time")
        self.assertNotIn("documentation", json.dumps(report))
        self.assertNotIn("1234567/1", json.dumps(report))

    def test_shortlist_verified_expired_zero_not_stale_or_missing(self):
        zero = self.shortlist(datetime(2026, 11, 4, 8, 1, tzinfo=UTC))
        self.assertEqual(
            (zero["state"], zero["items"]), ("VERIFIED_PUBLIC_SHORTLIST", [])
        )
        stale = self.shortlist(datetime(2026, 11, 5, 17, 1, tzinfo=UTC))
        self.assertEqual((stale["state"], stale["items"]), ("STALE", None))
        (self.snapshot / "page-001.json").unlink()
        missing = self.shortlist()
        self.assertEqual((missing["state"], missing["items"]), ("UNAVAILABLE", None))

    def test_link_and_title_scope_reject_unsafe_item_without_raw_output(self):
        status = self.read()
        c = {
            "title": "Synthetic <item>",
            "first_party_source_url": reader.page_url(1),
            "deadline_as_published": "04.11.2026",
            "deadline_precision": "date_only",
            "observed_at_utc": status["observed_at_utc"],
            "priority_score": 1,
            "external_id": "private-id",
            "deadline_utc": None,
        }
        (item,) = reader._project_items(status, [c])
        self.assertEqual(item["deadline"], "04.11.2026")
        self.assertEqual(item["deadline_precision"], "date_only")
        self.assertNotIn("private-id", json.dumps(item))
        for bad in (
            {"first_party_source_url": "javascript:alert(1)"},
            {
                "first_party_source_url": "https://www.sibur.ru/ru/procurement/buy/?PAGEN_1=1&evil=true"
            },
            {"first_party_source_url": reader.page_url(2)},
            {"observed_at_utc": "2026-11-04T05:00:29+00:00"},
            {"title": "x" * 2049},
        ):
            with (
                self.subTest(bad=next(iter(bad))),
                patch.object(reader, "_evaluate", return_value=(status, [c | bad])),
            ):
                result = self.shortlist()
                self.assertEqual(result["state"], "UNAVAILABLE")
                self.assertIsNone(result["items"])
                self.assertEqual(result["scope"], status)

    def test_optional_organizer_context_does_not_invent_buyer_or_price(self):
        plain = self.shortlist()
        rich = reader.read_sibur_shortlist(
            self.watch, self.sibur, self.prior, now=self.now, with_context=True
        )
        self.assertEqual(rich["schema"], "tender.sibur-private-shortlist/2")
        self.assertEqual(rich["context_kind"], "ORGANIZER_AS_PUBLISHED_NOT_BUYER")
        self.assertEqual(rich["scope"], plain["scope"])
        (row,) = rich["items"]
        self.assertEqual(row["organizer_as_published"], "Тест")
        self.assertIsNone(row["buyer_as_published"])
        self.assertIsNone(row["price_as_published"])
        self.assertEqual({k: row[k] for k in plain["items"][0]}, plain["items"][0])

    def test_context_untrusted_or_absent_organizer_stays_null(self):
        scope = self.read()
        candidate = {
            "title": "Synthetic",
            "first_party_source_url": reader.page_url(1),
            "deadline_as_published": "04.11.2026",
            "deadline_precision": "date_only",
            "observed_at_utc": scope["observed_at_utc"],
            "priority_score": 1,
            "external_id": "private",
            "deadline_utc": None,
            "buyer_as_published": "Unverified",
            "price_as_published": "Unverified",
        }
        for organizer in (None, "", 42, "a\nb", "x" * 2049):
            (item,) = reader._project_items(
                scope,
                [candidate | {"organizer_as_published": organizer}],
                with_context=True,
            )
            self.assertIsNone(item["organizer_as_published"])
            self.assertIsNone(item["buyer_as_published"])
            self.assertIsNone(item["price_as_published"])
