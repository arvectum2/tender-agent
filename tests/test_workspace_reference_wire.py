"""Offline producer/contract conformance. No engine, database, socket or live grant."""

import json
import unittest
from contextlib import nullcontext
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[1] / "schemas" / "workspace"
SCHEMA = json.loads((ROOT / "procurement-reference-v1.schema.json").read_text("utf-8"))
EXAMPLE = json.loads((ROOT / "fixtures/procurement-reference-v1.synthetic.json").read_text("utf-8"))


class WireShapeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        Draft202012Validator.check_schema(SCHEMA)
        cls.validator = Draft202012Validator(SCHEMA, format_checker=Draft202012Validator.FORMAT_CHECKER)

    def changed(self, keys, value):
        result = deepcopy(EXAMPLE)
        node = result
        for key in keys[:-1]:
            node = node[key]
        node[keys[-1]] = value
        return result

    def test_example_full_and_unobserved(self):
        self.validator.validate(EXAMPLE)
        full, unobserved = EXAMPLE["items"]
        self.assertNotEqual(full["recorded_decision"]["value"], full["recommendation"]["value"])
        self.assertEqual(unobserved["workflow_status"], "POST_SUBMISSION")
        self.assertTrue(all(unobserved[key] is None for key in (
            "recorded_decision", "recommendation", "submission", "outcome",
        )))

    def test_nullable_and_minimum_maximum_representations(self):
        for base in (EXAMPLE["items"][:1], EXAMPLE["items"][1:]):
            with self.subTest(row=base[0]["deal_id"]):
                self.validator.validate(self.changed(("items",), base))
        for number in ("0" * 11, "0" * 19):
            with self.subTest(length=len(number)):
                self.validator.validate(self.changed(("items", 0, "procurement_number"), number))
        for value in ("DEFER", "GO_WITH_CONDITIONS"):
            with self.subTest(recorded_value=value):
                self.validator.validate(self.changed(("items", 0, "recorded_decision", "value"), value))
        self.validator.validate(self.changed(("items", 0, "outcome", "artifact_ref"), None))
        self.validator.validate(self.changed(("observed_at",), "2000-01-01T00:00:00.123456Z"))
        items = [dict(EXAMPLE["items"][1], deal_id=f"DL-synthetic-{i}") for i in range(21)]
        self.validator.validate(self.changed(("items",), items))

    def test_every_object_is_closed_and_every_field_present(self):
        paths = [(), ("items", 0)]
        paths.extend(("items", 0, k) for k in ("recorded_decision", "recommendation", "submission", "outcome"))
        for path in paths:
            sample = EXAMPLE
            for key in path:
                sample = sample[key]
            with self.subTest(path=path, extra=True):
                self.assertFalse(self.validator.is_valid(self.changed((*path, "display_title"), "not allowed")))
            for field in sample:
                changed = deepcopy(EXAMPLE)
                node = changed
                for key in path:
                    node = node[key]
                del node[field]
                with self.subTest(path=path, missing=field):
                    self.assertFalse(self.validator.is_valid(changed))

    def test_rejects_authority_promotions_and_invalid_source_metadata(self):
        i = ("items", 0)
        mutations = [
            (("schema",), "arvectum.workspace.internal-procurement-reference/1"),
            (("coverage",), "all"), (("canonical_authority",), True), (("canonical_authority",), 0),
            (("source_release",), "a" * 39), (("database_binding",), "x" * 64),
            (("binding_id",), "synthetic\n"), (("observed_at",), "2000-01-01T01:00:00+01:00"),
            (("items",), []), (("items",), [EXAMPLE["items"][1]] * 22),
            (i + ("deal_id",), "not-a-deal"), (i + ("procurement_number",), "0" * 12),
            (i + ("procurement_number",), "0" * 11 + "\n"), (i + ("procurement_number",), 0),
            (i + ("workflow_status",), "WON"), (i + ("current_legal_status",), "WON"),
            (i + ("recorded_decision", "owner_approval_verified"), True),
            (i + ("recorded_decision", "actor_reference_present"), 1),
            (i + ("recorded_decision", "code"), "BID"),
            (i + ("recorded_decision", "actor_type"), "OWNER"),
            (i + ("recommendation", "source"), "OWNER"), (i + ("recommendation", "value"), "BID"),
            (i + ("recommendation", "value"), "DEFER"), (i + ("recommendation", "value"), "GO_WITH_CONDITIONS"),
            (i + ("submission", "external_submission_verified"), True),
            (i + ("submission", "source"), "EXTERNAL"),
            (i + ("outcome", "external_outcome_verified"), True),
            (i + ("outcome", "code"), "LEGAL"), (i + ("outcome", "artifact_ref"), ""),
            (i + ("outcome", "at"), "2000-01-01"),
        ]
        for path, value in mutations:
            with self.subTest(path=path, value_type=type(value).__name__):
                self.assertFalse(self.validator.is_valid(self.changed(path, value)))


class ProducerWireTests(unittest.TestCase):
    def test_admitted_product_vocabulary_matches_wire(self):
        from src.modules.procurement_portfolio import workspace_reference as product

        defs = SCHEMA["$defs"]
        self.assertEqual(SCHEMA["properties"]["schema"]["const"], product.SCHEMA)
        self.assertEqual(SCHEMA["properties"]["items"]["maxItems"], product.MAX_DEALS)
        self.assertEqual(set(defs["bid"]["enum"]), product.BID_VALUES | {"UNKNOWN"})
        self.assertEqual(set(defs["decision"]["properties"]["code"]["enum"]), product._EXPLICIT_DECISION_CODES)
        self.assertEqual(set(defs["item"]["properties"]["workflow_status"]["enum"]),
                         {state.value for state in product.DealStatus} | {"UNKNOWN"})

    def test_actual_projection_against_golden_without_db(self):
        from src.modules.procurement_portfolio.workspace_reference import (
            ReferenceScope,
            read_internal_procurement,
        )

        at = datetime(2000, 1, 1, tzinfo=UTC)
        ids = ("DL-synthetic-evidence", "DL-synthetic-unknown")
        scope = ReferenceScope("synthetic-read-scope", "a" * 40, "b" * 64, frozenset(ids),
                               at - timedelta(minutes=1), at + timedelta(minutes=1))

        def row(**values):
            return [SimpleNamespace(_mapping=values)]

        def deal(key, status):
            return SimpleNamespace(deal_id=key, procurement_number=None, current_status=status, updated_at=at)

        results = iter((
            [deal(ids[0], "OUTCOME_CAPTURE"), deal(ids[1], "POST_SUBMISSION")],
            row(decision_id="synthetic-decision", decision_code="PORTFOLIO_BID_DECISION",
                decided_by_type="HUMAN", actor_known=True, value="DEFER", created_at=at),
            row(screening_id="synthetic-screening", result_status="PASS", created_at=at),
            row(event_id="synthetic-submission", created_at=at),
            row(outcome_intake_id="synthetic-outcome", outcome_code="WON", effective_at=at),
            SimpleNamespace(first=lambda: ("synthetic-artifact",)),
            [], [], [], [],
        ))
        checked = []

        def select_only(statement):
            self.assertTrue(statement.is_select)
            return next(results)

        def authorize():
            checked.append(1)
            return scope

        session = SimpleNamespace(new=(), dirty=(), deleted=(), no_autoflush=nullcontext(), execute=select_only)
        observed = read_internal_procurement(session, scope=scope, authorize=authorize, clock=lambda: at)
        self.assertEqual(len(checked), 2)
        self.assertEqual(next(results, "exhausted"), "exhausted")
        self.assertEqual(observed, EXAMPLE)
        Draft202012Validator(SCHEMA).validate(observed)

    def test_missing_rows_deny_instead_of_returning_zero_or_partial_portfolio(self):
        from src.modules.procurement_portfolio.workspace_reference import (
            ReferenceDenied,
            ReferenceScope,
            read_internal_procurement,
        )

        now = datetime(2000, 1, 1, tzinfo=UTC)
        scope = ReferenceScope("synthetic-read-scope", "a" * 40, "b" * 64,
                               frozenset({"DL-synthetic-evidence", "DL-synthetic-unknown"}),
                               now - timedelta(minutes=1), now + timedelta(minutes=1))
        for returned in ((), (SimpleNamespace(deal_id="DL-synthetic-evidence"),)):
            queries = []

            def select_only(statement, queries=queries, returned=returned):
                self.assertTrue(statement.is_select)
                queries.append(statement)
                return returned

            fake = SimpleNamespace(new=(), dirty=(), deleted=(), no_autoflush=nullcontext(), execute=select_only)
            with self.subTest(returned_count=len(returned)):
                with self.assertRaises(ReferenceDenied):
                    read_internal_procurement(fake, scope=scope, authorize=lambda: scope, clock=lambda: now)
                self.assertEqual(len(queries), 1)

    def test_missing_admission_or_expired_scope_never_starts_a_read(self):
        from src.modules.procurement_portfolio.workspace_reference import (
            ReferenceDenied,
            ReferenceScope,
            read_internal_procurement,
        )

        now = datetime(2000, 1, 1, tzinfo=UTC)
        scope = ReferenceScope("synthetic-read-scope", "a" * 40, "b" * 64, frozenset({"DL-synthetic-unknown"}),
                               now - timedelta(minutes=1), now + timedelta(minutes=1))
        for admission, clock in ((None, now), (scope, scope.expires_at)):
            with self.subTest(has_admission=admission is not None), self.assertRaises(ReferenceDenied):
                # No session object is needed: a missing/expired grant must fail before any read.
                read_internal_procurement(None, scope=scope, authorize=lambda a=admission: a, clock=lambda t=clock: t)

    def test_exact_screening_values_remain_separate_from_recorded_decisions(self):
        from src.modules.procurement_portfolio.workspace_reference import _screening

        at = datetime(2000, 1, 1, tzinfo=UTC)
        seen = set()
        for status, expected in (("PASS", "GO"), ("FAIL", "NO_GO"), ("NEEDS_REVIEW", "NEEDS_REVIEW"),
                                 ("UNRECOGNIZED", "UNKNOWN")):
            def select_only(statement, current=status):
                self.assertTrue(statement.is_select)
                return [SimpleNamespace(_mapping={
                    "screening_id": "synthetic-screening", "result_status": current, "created_at": at,
                })]

            with self.subTest(status=status):
                item = _screening(SimpleNamespace(execute=select_only), "DL-synthetic-evidence")
                self.assertEqual(item["value"], expected)
                seen.add(item["value"])
        self.assertEqual(seen, set(SCHEMA["$defs"]["recommendation"]["properties"]["value"]["enum"]))
