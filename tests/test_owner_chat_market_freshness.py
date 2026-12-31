"""Bounded read-only DUAL-04 archive time and terminal attempt reconciliation."""
from datetime import timedelta
from unittest import TestCase

from src.modules.owner_manual_register.chat_schemas import MarketCandidatesRequest
from src.modules.owner_manual_register.chat_source import market_candidates
from tests.test_owner_chat_source import NOW, snapshot


class MarketFreshness(TestCase):
    def read(self, data, now=NOW, **kwargs):
        return market_candidates(lambda _: data, MarketCandidatesRequest(
            correlation_id="freshness-fixture", **kwargs
        ), now)

    def check_dated(self, data, now=NOW):
        out = self.read(data, now)
        self.assertEqual(out["source_state"], "DATED_ARCHIVE_ONLY")
        self.assertEqual(out["matched_count"], 1)
        self.assertEqual(len(out["rows"]), 1)
        self.assertFalse(out["current_market_complete"])
        self.assertFalse(out["market_absence_proven"])
        self.assertEqual(out["rows"][0]["official_live_status"], "UNVERIFIED")
        self.assertEqual(out["rows"][0]["eligibility"], "UNVERIFIED")
        return out

    def test_matching_pass_no_work_observed(self):
        for status in ("PASS", "NO_WORK"):
            with self.subTest(status=status):
                s = snapshot()
                s["latest"]["status"] = s["attempt"]["status"] = status
                s["attempt"]["observed_at_utc"] = s["latest"]["publication_utc"]
                self.assertEqual(self.read(s)["source_state"], "OBSERVED_SCOPED_ARCHIVE")

    def test_hold_stop_failed_and_mismatched_dated(self):
        cases = [("HOLD","HOLD"), ("PASS","STOPPED_OWNER_OR_REVIEW"),
                 ("PASS","HOLD"), ("PASS","NO_WORK"), ("NO_WORK","PASS"),
                 ("NO_WORK","HOLD_CLOCK_OR_RECEIPT")]
        for latest, attempt in cases:
            with self.subTest(latest=latest, attempt=attempt):
                s = snapshot(); s["latest"]["status"]=latest; s["attempt"]["status"]=attempt
                out = self.check_dated(s)
                self.assertEqual(out["latest_attempt"]["status"],attempt)

    def test_attempt_clock_and_state(self):
        for patch in ({"observed_at_utc":"2026-12-28T09:30:59Z"},
                      {"observed_at_utc":"2026-12-28T08:59:59Z"},
                      {"observed_at_utc":None},
                      {"read_state":"UNAVAILABLE"},
                      {"read_state":"DATED_ONLY"}):
            with self.subTest(patch=patch):
                s=snapshot(); s["attempt"].update(patch); self.check_dated(s)
        s=snapshot(); self.check_dated(s,NOW+timedelta(minutes=31))
        # Recent attempt cannot revive a report outside the existing hourly bound.
        s=snapshot(); later=NOW+timedelta(minutes=31)
        s["attempt"]["observed_at_utc"]=later.isoformat()
        self.check_dated(s,later)

    def test_empty_filter_and_invalid_pointer_never_market_absence(self):
        s=snapshot(); s["attempt"]["status"]="STOPPED_OWNER_OR_REVIEW"
        out=self.read(s,max_nmc_kopecks=1)
        self.assertEqual(out["source_state"],"DATED_ARCHIVE_ONLY")
        self.assertEqual(out["matched_count"],0)
        self.assertFalse(out["market_absence_proven"])
        bad=snapshot(); bad["attempt"]["observed_at_utc"]=(NOW+timedelta(seconds=1)).isoformat()
        out=self.read(bad)
        self.assertEqual(out["source_state"],"UNAVAILABLE")
        self.assertIsNone(out["matched_count"])
        self.assertFalse(out["market_absence_proven"])

    def test_price_ceiling_keeps_explicit_unknown_review_only_when_requested(self):
        s = snapshot()
        known = s["projection"]["rows"][0]
        s["projection"]["rows"].extend([
            dict(known, registry_number="unknown", price_rub=None,
                 state="NEEDS_REVIEW", review_reasons=["PRICE_UNCONFIRMED"]),
            dict(known, registry_number="above", price_rub="60000.01",
                 state="NEEDS_REVIEW", review_reasons=["BUYER_UNCONFIRMED"]),
        ])
        # An exact comparable ceiling includes its boundary and never above it.
        out = self.read(s, max_nmc_kopecks=6000000, include_review=True)
        self.assertEqual([r["procedure_id"] for r in out["rows"]], ["12345", "unknown"])
        self.assertEqual(out["matched_count"], 2)
        review = out["rows"][1]
        self.assertIsNone(review["nmc_rub"])
        self.assertEqual(review["observed_state"], "NEEDS_REVIEW")
        self.assertEqual(review["review_reasons"], ["PRICE_UNCONFIRMED"])
        self.assertFalse(out["current_market_complete"])
        self.assertFalse(out["market_absence_proven"])
        strict = self.read(s, max_nmc_kopecks=6000000, include_review=False)
        self.assertEqual([r["procedure_id"] for r in strict["rows"]], ["12345"])
        only_review = self.read(s, max_nmc_kopecks=5999999, include_review=True)
        self.assertEqual([r["procedure_id"] for r in only_review["rows"]], ["unknown"])
        self.assertFalse(only_review["market_absence_proven"])

    def test_price_ceiling_cannot_invent_review_qualification(self):
        for patch in ({"state": "OBSERVED_CANDIDATE", "review_reasons": []},
                      {"state": "NEEDS_REVIEW", "review_reasons": ["BUYER_UNCONFIRMED"]}):
            with self.subTest(patch=patch):
                s = snapshot()
                s["projection"]["rows"][0].update(price_rub=None, **patch)
                out = self.read(s, max_nmc_kopecks=6000000, include_review=True)
                self.assertEqual(out["rows"], [])
                self.assertFalse(out["market_absence_proven"])
