import json
import unittest
from pathlib import Path

from src.modules.owner_manual_register import analysis_prefill as p

CATALOG = (
    Path(__file__).resolve().parents[1]
    / "specs/015-granular-procurement-card/field-catalog.v1.json"
).read_bytes()
REV = "a" * 64
AT = "2026-12-27T10:00:00Z"
ORIG = "b" * 64


def witness(fid, value, ref="doc:1", item=None, state="KNOWN"):
    return {
        "field_id": fid,
        "item_id": item,
        "fact_sha256": p._digest({"state": state, "value": value}),
        "evidence": {
            "kind": "SOURCE_DOCUMENT",
            "ref_id": ref,
            "artifact_sha256": ORIG,
            "locator": "section:1",
            "source_revision": REV,
            "observed_at_utc": AT,
        },
    }


def candidate(fid, value, refs, item=None):
    return {"field_id": fid, "item_id": item, "value": value, "source_refs": refs}


def validate(field, value):
    """Focused fixture validator; production injects exact backend validator."""
    if field["type"] == "boolean" and type(value) is not bool:
        raise ValueError()
    if field["type"] == "integer" and type(value) is not int:
        raise ValueError()
    if field["type"] == "enum" and value not in field["values"]:
        raise ValueError()
    return value


def run(**opts):
    args = {
        "catalog_raw": CATALOG,
        "report": {},
        "source_revision": REV,
        "observed_at_utc": AT,
        "held_source_refs": {},
        "validate_value": validate,
    }
    args.update(opts)
    return p.project(**args)


class Prefill(unittest.TestCase):
    def test_confirmed_notice_and_canonical_separate(self):
        report = {
            "procurement_number": "1" * 19,
            "_verified_notice_facts": {
                "registry_number": "1" * 19,
                "file_id": "fixture",
                "values": {
                    "procurement_title": "Fixture",
                    "application_deadline": "2026-12-28T12:00:00+03:00",
                    "nmck": "12.34",
                },
            },
        }
        h = {
            "eis-xml:fixture:purchaseObjectInfo": witness(
                "procedure.title", "Fixture", "doc:t"
            ),
            "eis-xml:fixture:endDT": witness(
                "procedure.deadline_at", "2026-12-28T09:00:00Z", "doc:d"
            ),
            "eis-xml:fixture:maxPrice": witness(
                "economics.nmc", {"minor": 1234, "currency": "RUB"}, "doc:m"
            ),
        }
        v = run(report=report, held_source_refs=h)
        self.assertEqual(
            [x["field_id"] for x in v["extraction_candidates"]],
            ["procedure.deadline_at"],
        )
        self.assertEqual(
            {x["field_id"] for x in v["canonical_observations"]},
            {"procedure.title", "economics.nmc"},
        )
        a = v["extraction_candidates"][0]["assertions"][0]
        self.assertEqual((a["origin"], a["verification"]), ("DECLARED", "VERIFIED"))
        self.assertEqual(a["value"], "2026-12-28T09:00:00Z")
        self.assertEqual(run(report=report)["extraction_candidates"], [])

    def test_false_conflicting_same_field_retained_no_owner_override(self):
        h = {
            "r1": witness("domain.required", False, "doc:1"),
            "r2": witness("domain.required", True, "doc:2"),
        }
        v = run(
            held_source_refs=h,
            structured=[
                candidate("domain.required", False, ["r1"]),
                candidate("domain.required", True, ["r2"]),
            ],
        )
        a = v["extraction_candidates"][0]["assertions"]
        self.assertEqual({x["value"] for x in a}, {False, True})
        self.assertTrue(all("owner_override" not in x for x in a))
        self.assertEqual(
            run(
                held_source_refs=h, structured=[candidate("domain.required", 0, ["r1"])]
            )["extraction_candidates"],
            [],
        )

    def test_same_position_row_witness_separate_fields(self):
        item = "item:1"
        h = {
            "r": [
                witness("position.name", "Fixture", "doc:a", item),
                witness("position.quantity", "2", "doc:b", item),
            ]
        }
        report = {
            "line_items": [
                {
                    "stable_item_id": item,
                    "original_name": "Fixture",
                    "quantity": "2",
                    "unit_original": "шт.",
                    "evidence_ids": ["r"],
                }
            ]
        }
        v = run(report=report, held_source_refs=h)
        self.assertEqual(
            [x["field_id"] for x in v["extraction_candidates"]],
            ["position.name", "position.quantity"],
        )
        self.assertTrue(all(x["item_id"] == item for x in v["extraction_candidates"]))
        self.assertEqual(run(report=report)["extraction_candidates"], [])

    def test_ai_requires_source_locator_and_real_parent_historical_distinct(self):
        a = {
            "field_id": "hosting.required",
            "value": True,
            "parent_assertion_ids": ["parent:1"],
            "source_refs": ["r"],
        }
        h = {"r": witness("hosting.required", False)}
        self.assertEqual(run(ai=[a], held_source_refs=h)["extraction_candidates"], [])
        self.assertEqual(
            run(ai=[a], admitted_parent_ids=["parent:1"])["extraction_candidates"], []
        )
        v = run(ai=[a], held_source_refs=h, admitted_parent_ids=["parent:1"])
        z = v["extraction_candidates"][0]["assertions"][0]
        self.assertEqual((z["origin"], z["verification"]), ("INFERRED", "UNVERIFIED"))
        self.assertEqual(
            {e["kind"] for e in z["evidence_refs"]}, {"DERIVATION", "SOURCE_DOCUMENT"}
        )
        v = run(historical=[a], admitted_parent_ids=["parent:1"])
        z = v["extraction_candidates"][0]["assertions"][0]
        self.assertEqual(
            z["evidence_refs"][0]["derivation_rule"], "historical-assistant-analysis/1"
        )

    def test_wrong_revision_value_unknown_and_explicit_out_of_range(self):
        h = {
            "r": witness("hosting.required", True),
            "d": witness("sla.reporting_due_day", 32),
        }
        h["r"]["evidence"]["source_revision"] = "c" * 64
        v = run(
            held_source_refs=h,
            structured=[
                candidate("hosting.required", True, ["r"]),
                candidate("sla.reporting_due_day", 32, ["d"]),
                candidate("unknown.field", True, ["r"]),
            ],
        )
        self.assertEqual(v["extraction_candidates"], [])
        self.assertIn("hosting.required", v["unresolved_scalar_fields"])
        self.assertEqual(len(v["rejected"]), 3)

    def test_no_canonical_inferred_and_bad_catalog(self):
        v = run(
            historical=[
                {
                    "field_id": "decision.owner_outcome",
                    "value": "WON",
                    "parent_assertion_ids": ["p"],
                }
            ],
            admitted_parent_ids=["p"],
        )
        self.assertEqual(v["extraction_candidates"], [])
        self.assertEqual(v["canonical_observations"], [])
        with self.assertRaises(ValueError):
            run(catalog_raw=CATALOG + b" ")

    def test_canonical_decimal_timezone_metadata_and_manual_item_denied(self):
        h = {"r": witness("position.quantity", "1", item="source:1")}
        report = {
            "line_items": [
                {
                    "stable_item_id": "source:1",
                    "quantity": "1.00",
                    "evidence_ids": ["r"],
                }
            ]
        }
        self.assertEqual(
            run(report=report, held_source_refs=h)["extraction_candidates"][0][
                "assertions"
            ][0]["value"],
            "1",
        )
        h["r"]["fact_sha256"] = p._digest({"state": "KNOWN", "value": "1.00"})
        self.assertEqual(
            run(report=report, held_source_refs=h)["extraction_candidates"], []
        )
        report = {
            "procurement_number": "1" * 19,
            "_verified_notice_facts": {
                "registry_number": "1" * 19,
                "file_id": "fixture",
                "values": {"application_deadline": "2026-12-28T12:00:00+14:01"},
            },
        }
        self.assertEqual(run(report=report)["extraction_candidates"], [])
        h = {"r": witness("domain.required", False)}
        h["r"]["evidence"]["observed_at_utc"] = "2026-12-27T13:00:00+03:00"
        self.assertEqual(
            run(
                held_source_refs=h,
                structured=[candidate("domain.required", False, ["r"])],
            )["extraction_candidates"],
            [],
        )
        h["r"]["evidence"]["observed_at_utc"] = "2026-12-27T10:00:00+00:00"
        self.assertEqual(
            run(
                held_source_refs=h,
                structured=[candidate("domain.required", False, ["r"])],
            )["extraction_candidates"][0]["assertions"][0]["evidence_refs"][0][
                "observed_at_utc"
            ],
            AT,
        )
        h["r"]["evidence"]["locator"] = "section:\u202e1"
        self.assertEqual(
            run(
                held_source_refs=h,
                structured=[candidate("domain.required", False, ["r"])],
            )["extraction_candidates"],
            [],
        )
        h = {"r": witness("position.quantity", "1", item="manual:1")}
        self.assertEqual(
            run(
                held_source_refs=h,
                structured=[candidate("position.quantity", "1", ["r"], "manual:1")],
            )["extraction_candidates"],
            [],
        )


class NoticeWitness(unittest.TestCase):
    def test_exact_notice_bytes_scope_and_currency(self):
        import hashlib

        from src.modules.owner_manual_register.analysis_prefill_notice import (
            notice_witnesses,
        )

        number = "1" * 19
        raw = (
            "<epNotificationEA><versionNumber>2</versionNumber><commonInfo><purchaseNumber>"
            + number
            + "</purchaseNumber><purchaseObjectInfo>Fixture</purchaseObjectInfo><publishDTInEIS>2026-12-27T10:00:00Z</publishDTInEIS>"
            "<endDT>2026-12-28T12:00:00+03:00</endDT><maxPrice>12.34</maxPrice><currency><code>RUB</code></currency>"
            "<customer><INN>1234567890</INN><KPP>123456789</KPP></customer></commonInfo></epNotificationEA>"
        ).encode()
        report = {
            "procurement_number": number,
            "_verified_notice_facts": {
                "registry_number": number,
                "file_id": "fixture",
                "values": {
                    "procurement_title": "Fixture",
                    "application_deadline": "2026-12-28T12:00:00+03:00",
                    "nmck": "12.34",
                },
            },
        }
        args = {
            "xml_bytes": raw,
            "artifact_sha256": hashlib.sha256(raw).hexdigest(),
            "source_revision": REV,
            "observed_at_utc": AT,
            "expected_number": number,
            "expected_version": 2,
            "report": report,
            "allow_unqualified": True,
        }
        w = notice_witnesses(**args)
        out = run(report=report, **w)
        self.assertEqual(
            {x["field_id"] for x in out["canonical_observations"]},
            {"economics.nmc", "procedure.title"},
        )
        self.assertEqual(
            {x["field_id"] for x in out["extraction_candidates"]},
            {
                "procedure.deadline_at",
                "procedure.published_at",
                "customer.inn",
                "customer.kpp",
            },
        )
        with self.assertRaises(ValueError):
            notice_witnesses(**dict(args, expected_version=3))
        missing = raw.replace(b"<currency><code>RUB</code></currency>", b"")
        w = notice_witnesses(
            **dict(
                args,
                xml_bytes=missing,
                artifact_sha256=hashlib.sha256(missing).hexdigest(),
            )
        )
        self.assertNotIn("eis-xml:fixture:maxPrice", w["held_source_refs"])
        wrong = raw.replace(
            b"<maxPrice>12.34</maxPrice>", b"<maxPrice>13.34</maxPrice>"
        )
        w = notice_witnesses(
            **dict(
                args, xml_bytes=wrong, artifact_sha256=hashlib.sha256(wrong).hexdigest()
            )
        )
        self.assertNotIn("eis-xml:fixture:maxPrice", w["held_source_refs"])
        with self.assertRaises(ValueError):
            notice_witnesses(**dict(args, allow_unqualified=False))
        official = raw.replace(
            b"<epNotificationEA>",
            b'<epNotificationEA xmlns="http://zakupki.gov.ru/44fz/types/1">',
        )
        w = notice_witnesses(
            **dict(
                args,
                xml_bytes=official,
                artifact_sha256=hashlib.sha256(official).hexdigest(),
                allow_unqualified=False,
            )
        )
        self.assertIn("eis-xml:fixture:maxPrice", w["held_source_refs"])
        # Actual first-party XML uses several exact OOS namespaces.
        mixed = (
            raw.replace(
                b"<epNotificationEA>",
                b'<epNotificationEA xmlns="http://zakupki.gov.ru/oos/EPtypes/1" xmlns:b="http://zakupki.gov.ru/oos/base/1" xmlns:c="http://zakupki.gov.ru/oos/common/1">',
            )
            .replace(b"<purchaseNumber>", b"<b:purchaseNumber>")
            .replace(b"</purchaseNumber>", b"</b:purchaseNumber>")
            .replace(b"<customer>", b"<customer><c:fullName>Fixture buyer</c:fullName>")
            .replace(
                b"</commonInfo>",
                b"</commonInfo><purchaseResponsibleInfo><responsibleOrgInfo><c:fullName>Other organizer</c:fullName></responsibleOrgInfo></purchaseResponsibleInfo>",
            )
        )
        mixed = (
            b'<export xmlns="http://zakupki.gov.ru/oos/export/1">'
            + mixed
            + b"</export>"
        )
        w = notice_witnesses(
            **dict(
                args,
                xml_bytes=mixed,
                artifact_sha256=hashlib.sha256(mixed).hexdigest(),
                allow_unqualified=False,
            )
        )
        out = run(report=report, **w)
        buyer = [
            x for x in out["canonical_observations"] if x["field_id"] == "customer.name"
        ]
        self.assertEqual(buyer[0]["assertions"][0]["value"], "Fixture buyer")
        foreign_mixed = mixed.replace(
            b"http://zakupki.gov.ru/oos/common/1",
            b"http://zakupki.gov.ru/oos/foreign/1",
        )
        with self.assertRaises(ValueError):
            notice_witnesses(
                **dict(
                    args,
                    xml_bytes=foreign_mixed,
                    artifact_sha256=hashlib.sha256(foreign_mixed).hexdigest(),
                    allow_unqualified=False,
                )
            )
        foreign = raw.replace(
            b"<epNotificationEA>", b'<epNotificationEA xmlns="urn:foreign">'
        )
        with self.assertRaises(ValueError):
            notice_witnesses(
                **dict(
                    args,
                    xml_bytes=foreign,
                    artifact_sha256=hashlib.sha256(foreign).hexdigest(),
                )
            )
        foreign = raw.replace(
            b"<purchaseNumber>", b'<evil:purchaseNumber xmlns:evil="urn:foreign">'
        ).replace(b"</purchaseNumber>", b"</evil:purchaseNumber>")
        with self.assertRaises(ValueError):
            notice_witnesses(
                **dict(
                    args,
                    xml_bytes=foreign,
                    artifact_sha256=hashlib.sha256(foreign).hexdigest(),
                )
            )
        misplaced = raw.replace(
            b"<publishDTInEIS>2026-12-27T10:00:00Z</publishDTInEIS>", b""
        ).replace(
            b"</commonInfo>",
            b"</commonInfo><unrelated><publishDTInEIS>2026-12-27T10:00:00Z</publishDTInEIS></unrelated>",
        )
        w = notice_witnesses(
            **dict(
                args,
                xml_bytes=misplaced,
                artifact_sha256=hashlib.sha256(misplaced).hexdigest(),
            )
        )
        self.assertNotIn("eis-xml:fixture:publishDTInEIS", w["held_source_refs"])
        with self.assertRaises(ValueError):
            notice_witnesses(
                **dict(args, report=dict(report, notice_revision_requires_review=True))
            )

    def test_customer_identifiers_require_direct_customer_fields(self):
        import hashlib

        from src.modules.owner_manual_register.analysis_prefill_notice import (
            notice_witnesses,
        )

        number = "2" * 19
        report = {
            "procurement_number": number,
            "_verified_notice_facts": {
                "registry_number": number,
                "file_id": "fixture",
                "values": {},
            },
        }

        def projected(customer):
            raw = (
                '<epNotificationEA xmlns="http://zakupki.gov.ru/oos/EPtypes/1">'
                "<versionNumber>2</versionNumber><commonInfo><purchaseNumber>"
                + number
                + "</purchaseNumber><customer>"
                + customer
                + "</customer></commonInfo></epNotificationEA>"
            ).encode()
            w = notice_witnesses(
                xml_bytes=raw,
                artifact_sha256=hashlib.sha256(raw).hexdigest(),
                source_revision=REV,
                observed_at_utc=AT,
                expected_number=number,
                expected_version=2,
                report=report,
            )
            out = run(report=report, **w)
            values = {
                c["field_id"]: c["assertions"][0]
                for c in out["extraction_candidates"]
                if c["field_id"] in {"customer.inn", "customer.kpp"}
            }
            return w, values

        nested = (
            "<contactPerson><INN>9876543210</INN><KPP>987654321</KPP></contactPerson>"
        )
        with self.subTest("nested identity must remain unknown"):
            w, values = projected(nested)
            self.assertFalse(values)
            self.assertFalse(
                any(
                    c["field_id"] in {"customer.inn", "customer.kpp"}
                    for c in w["held_source_refs"].values()
                )
            )
        with self.subTest("explicit buyer identity independent of unrelated child"):
            _, values = projected("<INN>1234567890</INN><KPP>123456789</KPP>" + nested)
            self.assertEqual(values["customer.inn"]["value"], "1234567890")
            self.assertEqual(values["customer.kpp"]["value"], "123456789")
            self.assertIn(
                "/customer[1]/INN[1]",
                values["customer.inn"]["evidence_refs"][0]["locator"],
            )
            self.assertIn(
                "/customer[1]/KPP[1]",
                values["customer.kpp"]["evidence_refs"][0]["locator"],
            )
        with self.subTest("ambiguous direct identity is not guessed"):
            _, values = projected(
                "<INN>1234567890</INN><INN>9876543210</INN><KPP>123456789</KPP>"
            )
            self.assertNotIn("customer.inn", values)
            self.assertEqual(values["customer.kpp"]["value"], "123456789")
        with self.subTest("blank duplicates are still duplicate direct fields"):
            _, values = projected(
                "<INN>1234567890</INN><INN/><KPP/><KPP>123456789</KPP>"
            )
            self.assertFalse(values)
        with self.subTest("mixed-content identifier is not a scalar source field"):
            _, values = projected(
                "<INN>1234567890<contactPerson/></INN><KPP>123456789<other/></KPP>"
            )
            self.assertFalse(values)


class BatchPlanning(unittest.TestCase):
    def test_no_canonical_unknown_clear_or_owner_edits_and_keys_stable(self):
        from src.modules.owner_manual_register.analysis_prefill_batch import (
            command_payloads,
        )

        h = {
            "r": witness("domain.required", False),
            "s": witness("hosting.required", True, "doc:2"),
        }
        v = run(
            held_source_refs=h,
            structured=[
                candidate("domain.required", False, ["r"]),
                candidate("hosting.required", True, ["s"]),
            ],
        )
        args = {
            "catalog_raw": CATALOG,
            "organization_id": "fixture",
            "deal_id": "deal",
            "batch_id": "batch:1",
            "expected_revision": 4,
        }
        q = command_payloads(v, **args)
        self.assertEqual([x["expected_revision"] for x in q], [4, 5])
        self.assertTrue(all(x["operation"] == "REPLACE_EXTRACTION" for x in q))
        self.assertTrue(all("fact" not in x for x in q))
        self.assertEqual(q, command_payloads(v, **args))
        altered = json.loads(json.dumps(v))
        altered["extraction_candidates"][0]["assertions"][0]["value"] = True
        self.assertEqual(
            q[0]["idempotency_key"],
            command_payloads(altered, **args)[0]["idempotency_key"],
        )
        foreign = command_payloads(v, **dict(args, deal_id="another"))
        self.assertNotEqual(q[0]["idempotency_key"], foreign[0]["idempotency_key"])
        impossible = json.loads(json.dumps(v))
        impossible["extraction_candidates"][0]["field_id"] = "decision.owner_outcome"
        with self.assertRaises(ValueError):
            command_payloads(impossible, **args)
        self.assertEqual(command_payloads(run(), **args), [])


class ExistingReportEntry(unittest.TestCase):
    def test_current_report_optin_and_archived_review_no_candidates(self):
        import hashlib

        from src.modules.owner_manual_register.analysis_prefill_notice import (
            prepare_existing_eis_analysis,
        )

        number = "2" * 19
        raw = (
            "<epNotificationEA><versionNumber>1</versionNumber><commonInfo><purchaseNumber>"
            + number
            + "</purchaseNumber><purchaseObjectInfo>Fixture</purchaseObjectInfo><endDT>2026-12-28T10:00:00Z</endDT>"
            "</commonInfo></epNotificationEA>"
        ).encode()
        sha = hashlib.sha256(raw).hexdigest()
        proof = {
            "registry_number": number,
            "file_id": "fixture",
            "document": "notice.xml",
            "values": {
                "procurement_title": "Fixture",
                "application_deadline": "2026-12-28T10:00:00Z",
            },
        }
        report = {"procurement_number": number, "_verified_notice_facts": proof}
        metadata = {
            "procurement_source": "zakupki_gov_ru_getdocs_ip",
            "procurement_id": number,
            "_verified_notice_facts": proof,
            "original_getdocs_archive_sha256": "c" * 64,
            "notice_revision_selected": {
                "purchase_number": number,
                "version": 1,
                "file_id": "fixture",
                "current_live_eis_verified": True,
            },
            "official_eis_procedure": {
                "status": "ATTESTED_COMPETITIVE",
                "source_purchase_number": number,
                "source_version": 1,
                "notice_xml_sha256": sha,
                "archive_sha256": "c" * 64,
            },
            "files": [
                {
                    "file_id": "fixture",
                    "display_name": "notice.xml",
                    "extension": ".xml",
                    "size_bytes": len(raw),
                }
            ],
        }
        args = {
            "metadata": metadata,
            "report": report,
            "original_xml": raw,
            "catalog_raw": CATALOG,
            "source_revision": REV,
            "observed_at_utc": AT,
            "validate_value": validate,
            "allow_unqualified": True,
        }
        v = prepare_existing_eis_analysis(**args)
        self.assertEqual(v["state"], "SOURCE_CANDIDATES_AWAIT_ADMISSION")
        self.assertEqual(
            v["prefill"]["extraction_candidates"][0]["field_id"],
            "procedure.deadline_at",
        )
        archived = json.loads(json.dumps(metadata))
        archived["notice_revision_selected"]["current_live_eis_verified"] = False
        self.assertEqual(
            prepare_existing_eis_analysis(**dict(args, metadata=archived)),
            {"state": "SOURCE_REVISION_REVIEW", "prefill": None},
        )
        foreign = json.loads(json.dumps(metadata))
        foreign["files"][0]["file_id"] = "wrong"
        with self.assertRaises(ValueError):
            prepare_existing_eis_analysis(**dict(args, metadata=foreign))
