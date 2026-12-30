import copy
import hashlib
import unittest
from dataclasses import replace
from datetime import UTC, datetime

from src.modules.owner_manual_register.analysis_catalog import load_catalog_version
from src.modules.owner_manual_register.analysis_quality import (
    ArchivedNotice,
    audit_analysis,
)
from src.modules.owner_manual_register.analysis_service import _effective

CATALOG = load_catalog_version("1.2.0")
DEAL = "DL-M-EXAMPLE"
PROCEDURE = "0000000000000000001"
AT = datetime(2026, 12, 30, 18, tzinfo=UTC)


def make_notice(
    extra_common=b"", currency=b"RUB", deadline=b"2027-01-11T13:00:00+03:00"
):
    xml = (
        b'<export xmlns="http://zakupki.gov.ru/oos/export/1"><epNotificationEF2020>'
        b"<versionNumber>1</versionNumber><commonInfo><purchaseNumber>"
        + PROCEDURE.encode()
        + b"</purchaseNumber><publishDTInEIS>2026-12-25T11:01:45+03:00</publishDTInEIS>"
        + extra_common
        + b"</commonInfo><notificationInfo><procedureInfo><collectingInfo><endDT>"
        + deadline
        + b"</endDT></collectingInfo></procedureInfo><contractConditionsInfo><maxPriceInfo>"
        b"<maxPrice>60000.00</maxPrice><currency><code>"
        + currency
        + b"</code></currency></maxPriceInfo></contractConditionsInfo></notificationInfo>"
        b"</epNotificationEF2020></export>"
    )
    return ArchivedNotice(xml, PROCEDURE, hashlib.sha256(xml).hexdigest(), 1, AT)


def row(fid, value=None, *, item=None, state=None, rev=None, coverage=None):
    out = {
        "field_id": fid,
        "kind": CATALOG.fields[fid].kind,
        "item_id": item,
        "updated_revision": 1,
        "extracted": [],
        "effective": {
            "state": state or ("UNKNOWN" if value is None else "KNOWN"),
            "value": value,
            "source_revision": rev,
            "verified": False,
        },
    }
    if coverage is not None:
        out["coverage"] = coverage
    return out


def money(minor, currency="RUB"):
    return {"minor": minor, "currency": currency}


def fixture(rows):
    tender = {
        "organization_id": "arvectum",
        "deal_id": DEAL,
        "revision": 2,
        "law": "44",
        "identity": {},
        "reported_procedure_id": PROCEDURE,
    }
    snapshot = {
        "deal_id": DEAL,
        "registry_revision": 2,
        "analysis_revision": 3,
        "catalog_sha256": CATALOG.sha256,
        "catalog_version": CATALOG.version,
        "fields": rows,
    }
    return {
        "tender": tender,
        "snapshot": snapshot,
        "catalog": CATALOG,
        "expected_deal_id": DEAL,
        "checked_at": AT,
    }


def audit(rows, original=None):
    return audit_analysis(**fixture(rows), original=original)


def comparisons(result):
    return {r["field_id"]: r for r in result["critical_source_consistency"]}


class TestOwnerAnalysisQuality(unittest.TestCase):
    def test_exact_archive_and_timezone(self):
        orig = make_notice()
        rows = [
            row("economics.nmc", money(6000000)),
            row("procedure.published_at", "2026-12-25T08:01:45Z"),
            row("procedure.deadline_at", "2027-01-11T10:00:00Z"),
        ]
        saved = copy.deepcopy(rows)
        result = audit(rows, orig)
        self.assertEqual(rows, saved)
        self.assertEqual(
            {x["state"] for x in comparisons(result).values()}, {"MATCH_ARCHIVED"}
        )
        self.assertEqual(result["existing_verified_count"], 0)
        self.assertFalse(result["full_extraction_verified"])
        self.assertFalse(result["current_live_status_verified"])
        self.assertFalse(result["fact_mutation_performed"])
        self.assertFalse(result["lifecycle_mutation_performed"])
        deadline = comparisons(result)["procedure.deadline_at"]
        ref = deadline["source_excerpts"][0]
        self.assertEqual(ref["excerpt"], "2027-01-11T13:00:00+03:00")
        self.assertEqual(
            ref["text_sha256"], hashlib.sha256(ref["excerpt"].encode()).hexdigest()
        )
        self.assertEqual(ref["source_revision"], orig.source_revision)

    def test_scale_conflict_not_a_mutation(self):
        result = audit([row("economics.nmc", money(600000000))], make_notice())
        check = comparisons(result)["economics.nmc"]
        self.assertEqual(check["state"], "CONFLICT_WITH_ARCHIVED")
        self.assertEqual(check["card_value"], money(600000000))
        self.assertEqual(check["archive_value"], money(6000000))

    def test_missing_unsupported_ambiguous_different_currency(self):
        cases = [
            (make_notice(currency=b"USD"), "economics.nmc", "SOURCE_FIELD_UNSUPPORTED"),
            (
                make_notice(deadline=b"2027-01-11T13:00:00"),
                "procedure.deadline_at",
                "SOURCE_FIELD_UNSUPPORTED",
            ),
            (
                make_notice(extra_common=b"<endDT>2027-01-11T13:00:00+03:00</endDT>"),
                "procedure.deadline_at",
                "SOURCE_FIELD_AMBIGUOUS",
            ),
            (make_notice(), "economics.nmc", "INCOMPARABLE_CURRENCY"),
        ]
        for original, fid, expected in cases:
            with self.subTest(expected=expected):
                r = audit([row("economics.nmc", money(6000000, "USD"))], original)
                self.assertEqual(comparisons(r)[fid]["state"], expected)

    def test_source_revision_not_mixed(self):
        original = make_notice()
        rows = [row("procedure.deadline_at", "2027-01-11T10:00:00Z", rev="a" * 64)]
        result = audit(rows, original)
        self.assertEqual(
            comparisons(result)["procedure.deadline_at"]["state"],
            "DIFFERENT_CARD_SOURCE_REVISION",
        )

    def test_unknown_unreviewed_unavailable_absent_and_conflict_distinct(self):
        orig = make_notice()
        coverage = {
            "state": "REVIEWED_NOT_FOUND",
            "source_revision": orig.source_revision,
            "reviewed_at_utc": "2026-12-30T18:00:00Z",
            "scope": "QUALIFIED_DOCUMENT_PACKET",
            "evidence_refs": [
                {
                    "kind": "SOURCE_RECORD",
                    "ref_id": "fixture:1",
                    "artifact_sha256": orig.source_revision,
                    "locator": "commonInfo[1]",
                    "source_revision": orig.source_revision,
                    "observed_at_utc": "2026-12-30T17:59:00Z",
                }
            ],
        }
        rows = [
            row("backup.custody", coverage={"state": "NOT_REVIEWED"}),
            row("domain.cost", coverage={"state": "SOURCE_UNAVAILABLE"}),
            row("hosting.cost", coverage=coverage),
            row("licenses.cost", state="CONFLICT"),
            row("economics.advance", money(0)),
            row("tls.cost", state="NOT_APPLICABLE"),
        ]
        r = audit(rows)
        self.assertEqual(
            [x["coverage_state"] for x in r["fields"]][:4],
            ["NOT_REVIEWED", "SOURCE_UNAVAILABLE", "REVIEWED_NOT_FOUND", "UNRECORDED"],
        )
        self.assertEqual(
            r["field_counts"],
            {"UNKNOWN": 3, "CONFLICT": 1, "KNOWN": 1, "NOT_APPLICABLE": 1},
        )
        self.assertEqual(
            comparisons(r)["economics.nmc"]["state"], "SOURCE_NOT_SUPPLIED"
        )
        self.assertIn("economics.nmc", r["missing_scalar_fields_from_readback"])

    def test_cross_field_checks(self):
        rows = [
            row("position.quantity", "4", item="stage:1"),
            row("position.unit_price", money(1500000), item="stage:1"),
            row("position.total_price", money(600000000), item="stage:1"),
            row("position.quantity", "1", item="stage:2"),
            row("position.unit_price", money(10), item="stage:3"),
            row("position.total_price", money(1), item="stage:2"),
            row("economics.payment_days", 7),
            row("scope.period_start", "2027-02-01"),
            row("scope.period_end", "2027-01-01"),
        ]
        r = audit(rows)
        findings = {x["code"]: x for x in r["findings"]}
        self.assertEqual(
            set(findings),
            {
                "POSITION_QUANTITY_PRICE_MISMATCH",
                "TIME_BASIS_UNRESOLVED",
                "CHRONOLOGY_REVERSED",
            },
        )
        self.assertEqual(
            findings["POSITION_QUANTITY_PRICE_MISMATCH"]["expected_minor"], 6000000
        )
        self.assertTrue(
            all(
                a[1] == "stage:1"
                for a in findings["POSITION_QUANTITY_PRICE_MISMATCH"]["addresses"]
            )
        )

    def test_fail_closed_wrong_version_identity_namespace_pin(self):
        o = make_notice()
        foreign = o.xml.replace(
            b"http://zakupki.gov.ru/oos/export/1", b"http://example.invalid/"
        )
        for bad in (
            replace(o, source_revision="b" * 64),
            replace(o, notice_version=2),
            replace(o, procedure_id="0" * 19),
            replace(
                o, xml=foreign, source_revision=hashlib.sha256(foreign).hexdigest()
            ),
        ):
            with self.subTest(bad=bad.notice_version), self.assertRaises(ValueError):
                audit([], bad)
        case = fixture([])
        case["tender"]["organization_id"] = "sionika"
        with self.assertRaises(ValueError):
            audit_analysis(**case, original=o)

    def test_notice_total_is_not_a_lot_price(self):
        case = fixture([row("economics.nmc", money(6000000))])
        case["tender"]["identity"] = {"lot_confirmed": True, "lot_id": "1"}
        r = audit_analysis(**case, original=make_notice())
        self.assertEqual(
            comparisons(r)["economics.nmc"]["state"], "LOT_PRICE_NOT_ANCHORED"
        )

    def test_verified_flag_requires_stock_coherent_assertion_witness(self):
        raw = row("backup.required")
        raw["effective"]["verified"] = True
        with self.assertRaises(ValueError):
            audit([raw])
        raw = row("backup.required", True)
        raw["effective"].update(
            verified=True, verification="UNVERIFIED", origin="SOURCE"
        )
        with self.assertRaises(ValueError):
            audit([raw])
        raw["effective"].update(verified=False, verification="VERIFIED")
        with self.assertRaises(ValueError):
            audit([raw])

    def test_legitimate_verified_declared_unknown_and_known_preserved(self):
        fld = "backup.required"
        for state, value in (("UNKNOWN", None), ("KNOWN", True)):
            a = {
                "assertion_id": "source:1",
                "origin": "DECLARED",
                "verification": "VERIFIED",
                "state": state,
                "value": value,
                "source_revision": "a" * 64,
                "observed_at_utc": "2026-12-30T17:59:00Z",
                "evidence_refs": [
                    {
                        "kind": "SOURCE_DOCUMENT",
                        "ref_id": "source:ref",
                        "artifact_sha256": "b" * 64,
                        "source_revision": "a" * 64,
                        "locator": "word/document.xml:paragraph[1]",
                        "observed_at_utc": "2026-12-30T17:58:00Z",
                    }
                ],
            }
            raw = row(fld, value, state=state)
            raw["extracted"] = [a]
            raw["effective"] = _effective(CATALOG.fields[fld], [a], None)
            self.assertEqual(audit([raw])["existing_verified_count"], 1)
            raw["effective"]["evidence_refs"] = []
            with self.assertRaises(ValueError):
                audit([raw])

    def test_wrong_card_revision_or_address_rejected(self):
        case = fixture([])
        case["snapshot"]["registry_revision"] = 1
        with self.assertRaises(ValueError):
            audit_analysis(**case)
        with self.assertRaises(ValueError):
            audit([row("economics.nmc", money(0)), row("economics.nmc", money(0))])


if __name__ == "__main__":
    unittest.main()
