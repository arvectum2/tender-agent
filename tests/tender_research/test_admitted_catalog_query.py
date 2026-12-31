"""Source-only TA-013 AC14 slice; no real ACL, DB or provider claims."""

from __future__ import annotations

import unittest
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.orm import Session

from src.tender_research.catalog_query import (
    MAX_SCOPE,
    CatalogQuery,
    build_catalog_page,
    project_catalog_row,
)
from src.tender_research.models import ProcurementTender
from src.tender_research.repository import TenderRepository

A, B, C, D, PRIVATE, MISSING = (str(UUID(int=i)) for i in range(1, 7))
N = "0000000000000000001"
LABEL = "Электронный аукцион"
CARD = (
    f"https://zakupki.gov.ru/epz/order/notice/ea44/view/common-info.html?regNumber={N}"
)
AT = datetime(2027, 1, 1, 12, tzinfo=UTC)


def payload():
    return {
        "discovery": {
            "registry_number": N,
            "law_type": "44fz",
            "card_url": CARD,
            "raw": {
                "reestr_number": N,
                "law": "44fz",
                "card_url": CARD,
                "procedure_type": LABEL,
                "secret": "not public",
            },
        },
        "source_secret": "not public",
    }


def stored_method(fields):
    p = fields.get("raw_payload")
    d = p.get("discovery", {}) if isinstance(p, dict) else {}
    raw = d.get("raw", {})
    return {
        **fields,
        "method_discovery_registry": d.get("registry_number"),
        "method_discovery_law": d.get("law_type"),
        "method_card_url": d.get("card_url"),
        "method_raw_registry": raw.get("reestr_number"),
        "method_raw_law": raw.get("law"),
        "method_raw_card_url": raw.get("card_url"),
        "method_raw_label": raw.get("procedure_type"),
    }


def project(fields):
    return project_catalog_row(stored_method(fields))


def row(**changes):
    return dict(
        {
            "id": A,
            "source": "eis",
            "external_id": N,
            "registry_number": N,
            "title": "Сопровождение сайта",
            "law_type": "44-ФЗ",
            "region": "Москва",
            "customer_name": "Музей",
            "customer_inn": "0000000000",
            "nmck_amount": 100.25,
            "currency": "RUB",
            "application_deadline": AT,
            "raw_payload": payload(),
        },
        **changes,
    )


class QueryValidation(unittest.TestCase):
    def test_invalid(self):
        for bad in [
            {"laws": ["PRIZ"]},
            {"laws": ["44fz", "44fz"]},
            {"regions": ["A", "a"]},
            {"purchase_methods": [""]},
            {"price_from": "1"},
            {"price_from": "NaN", "currency": "RUB"},
            {"price_from": "-1", "currency": "RUB"},
            {"price_from": "2", "price_to": "1", "currency": "RUB"},
            {"price_from": 1.1, "currency": "RUB"},
            {"currency": "rubles"},
            {"limit": 0},
            {"offset": MAX_SCOPE + 1},
            {"limit": True},
            {"deadline_from": "2027-01-01T00:00"},
            {"deadline_from": 1798761600},
            {"deadline_from": "2027-02-01T00:00Z", "deadline_to": "2027-01-01T00:00Z"},
            {"unknown_fields": ["status"]},
            {"unknown_fields": ["price"], "price_to": "0", "currency": "RUB"},
            {"unknown_fields": ["region"], "regions": ["Москва"]},
            {"admitted_tender_ids": [A]},
            {"status": "OPEN"},
        ]:
            with self.subTest(bad=bad), self.assertRaises(ValidationError):
                CatalogQuery(**bad)

    def test_known_unknown(self):
        r = project(
            row(
                law_type="RI223",
                region=None,
                nmck_amount=None,
                currency=None,
                application_deadline=AT.replace(tzinfo=None),
            )
        )
        self.assertEqual(r.law, "UNKNOWN")
        self.assertIsNone(r.purchase_method)
        self.assertEqual(
            set(r.unknown_fields),
            {"law", "purchase_method", "region", "price", "currency", "deadline"},
        )
        self.assertNotIn("source_secret", repr(r.model_dump()))
        self.assertEqual(r.value_basis, "LEGACY_CURRENT_PROJECTION")

    def test_invalid_method_does_not_infer(self):
        for edit in [
            lambda p: p["discovery"].update(registry_number="wrong"),
            lambda p: p["discovery"]["raw"].update(procedure_type="Открытый конкурс"),
            lambda p: p["discovery"]["raw"].update(reestr_number="wrong"),
            lambda p: p["discovery"]["raw"].update(law="223fz"),
            lambda p: p["discovery"].update(
                card_url=CARD.replace("zakupki.gov.ru", "example.org")
            ),
            lambda p: (
                p["discovery"].update(card_url=CARD + "&regNumber=wrong"),
                p["discovery"]["raw"].update(card_url=CARD + "&regNumber=wrong"),
            ),
            lambda p: p["discovery"].update(raw={"purchaseCodeName": LABEL}),
        ]:
            with self.subTest(edit=edit):
                p = payload()
                edit(p)
                self.assertIsNone(project(row(raw_payload=p)).purchase_method)
        self.assertEqual(project(row()).purchase_method, LABEL)
        self.assertIsNone(project(row(law_type="223fz")).purchase_method)
        self.assertIsNone(project(row(source="other")).purchase_method)
        self.assertIsNone(project(row(external_id="other")).purchase_method)

    def test_existing_parser_to_projection_roundtrip(self):
        from src.tender_research.pipeline import _json_safe_discovered
        from src.tender_research.providers.public_44fz_search import (
            Public44FzSearchProvider,
            parse_44fz_search_results,
        )
        from src.tender_research.registry_discovery import _search_item_to_discovered

        cards = parse_44fz_search_results(f'<a href="{CARD}">{N}</a>')
        self.assertEqual(len(cards), 1)
        item = Public44FzSearchProvider._card_to_item(cards[0])
        discovered = _search_item_to_discovered(item)
        stored = {"discovery": _json_safe_discovered(discovered)}
        self.assertEqual(project(row(raw_payload=stored)).purchase_method, LABEL)

    def test_aware_range_and_currency(self):
        a = project(row())
        b = project(row(id=B, nmck_amount=100.25, currency="USD"))
        c = project(row(id=C, application_deadline=AT + timedelta(seconds=1)))
        query = CatalogQuery(
            price_from="100.25",
            price_to="100.25",
            currency="rub",
            deadline_from="2027-01-01T15:00:00+03:00",
            deadline_to="2027-01-01T12:00:00Z",
        )
        page = build_catalog_page([a, b, c], (A, B, C), query)
        self.assertEqual([r.id for r in page.rows], [A])
        self.assertEqual(page.rows[0].price, Decimal("100.25"))

    def test_defense_in_depth(self):
        a = project(row())
        other = project(row(id=PRIVATE))
        for rows, scope in [([a, other], (A,)), ([a, a], (A,)), ([a], (A, A))]:
            with self.assertRaises(ValueError):
                build_catalog_page(rows, scope, CatalogQuery())


class RepositoryCases(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite+pysqlite:///:memory:")
        ProcurementTender.__table__.create(self.engine)
        self.session = Session(self.engine)
        self.repo = TenderRepository(self.session)
        for fields in [
            row(),
            row(
                id=B,
                source="eis",
                external_id="B",
                registry_number="B",
                law_type="223 ФЗ",
                region="Санкт-Петербург",
                raw_payload={"purchaseCodeName": LABEL},
                nmck_amount=0,
            ),
            row(
                id=C,
                source="commercial",
                external_id="C",
                registry_number=None,
                law_type="commercial",
                region="МОСКВА",
                currency="USD",
                raw_payload=None,
                nmck_amount=101,
            ),
            row(
                id=D,
                source="eis",
                external_id="D",
                registry_number=None,
                law_type=None,
                region=None,
                customer_name=None,
                customer_inn=None,
                nmck_amount=None,
                currency=None,
                application_deadline=None,
                raw_payload=None,
            ),
            row(
                id=PRIVATE,
                source="restricted",
                external_id="PRIVATE",
                title="secret tenant",
                region="PRIVATE",
                customer_name="private buyer",
                raw_payload=None,
            ),
        ]:
            self.session.add(ProcurementTender(**fields))
        self.session.commit()
        self.sql = []
        event.listen(self.engine, "before_cursor_execute", self.capture)

    def capture(self, conn, cursor, statement, parameters, context, executemany):
        self.sql.append((statement, parameters))

    def tearDown(self):
        self.session.close()
        self.engine.dispose()

    def search(self, query=None, scope=(A, B, C, D)):
        return self.repo.search_admitted_tenders(scope, query or CatalogQuery())

    def test_actual_repository_finite_scope(self):
        p = self.search()
        self.assertEqual([r.id for r in p.rows], [A, B, C, D])
        self.assertEqual(
            (p.scope_count, p.read_count, p.missing_count, p.matched_count),
            (4, 4, 0, 4),
        )
        self.assertEqual(p.coverage_state, "FINITE_ADMITTED_PROJECTION")
        self.assertEqual(p.market_coverage, "UNKNOWN")
        self.assertEqual(p.unknown_counts["law"], 1)
        self.assertEqual(p.unknown_counts["purchase_method"], 3)
        self.assertEqual(p.facets["law"], {"223fz": 1, "44fz": 1, "commercial": 1})
        self.assertEqual(sum(p.facets["region"].values()), 3)
        self.assertEqual(len(p.facets["region"]), 2)
        self.assertNotIn("PRIVATE", p.model_dump_json())
        self.assertNotIn("secret", p.model_dump_json())
        self.assertEqual(len(self.sql), 1)
        statement, params = self.sql[0]
        self.assertIn("WHERE procurement_tenders.id IN", statement)
        self.assertTrue({A, B, C, D}.issubset(params))
        self.assertNotIn(PRIVATE, params)
        self.assertNotIn(", procurement_tenders.raw_payload,", statement)
        self.assertIn("JSON_EXTRACT", statement)

    def test_filters_and_facet_scope(self):
        p = self.search(
            CatalogQuery(
                laws=["44fz", "commercial"],
                regions=["москва", "самара"],
                buyer="муЗЕЙ",
                text="САЙТА",
                limit=1,
            )
        )
        self.assertEqual([r.id for r in p.rows], [A])
        self.assertEqual(p.matched_count, 2)
        self.assertEqual(p.facets["law"], {"44fz": 1, "commercial": 1})
        self.assertTrue(p.has_more)
        self.assertEqual(
            [
                r.id
                for r in self.search(
                    CatalogQuery(
                        laws=["44fz", "commercial"],
                        regions=["Москва"],
                        offset=1,
                        limit=1,
                    )
                ).rows
            ],
            [C],
        )
        self.assertEqual(
            self.search(CatalogQuery(purchase_methods=[LABEL])).matched_count, 1
        )
        self.assertEqual(
            self.search(
                CatalogQuery(buyer_inn="0000000000", source="EIS")
            ).matched_count,
            2,
        )
        self.assertEqual(self.search(CatalogQuery(text="private")).matched_count, 0)

    def test_unknown_and_zero_and_no_currency_cross_match(self):
        p = self.search(CatalogQuery(unknown_fields=["price", "law"]))
        self.assertEqual([r.id for r in p.rows], [D])
        self.assertEqual(self.search(CatalogQuery(laws=["UNKNOWN"])).rows[0].id, D)
        p = self.search(CatalogQuery(price_from="0", price_to="0", currency="RUB"))
        self.assertEqual([r.id for r in p.rows], [B])
        self.assertEqual(p.rows[0].price, Decimal(0))
        self.assertEqual(
            self.search(CatalogQuery(price_from="100", currency="USD")).matched_count, 1
        )

    def test_partial_and_empty_no_query(self):
        p = self.search(scope=(A, MISSING))
        self.assertEqual(
            (p.scope_count, p.read_count, p.missing_count, p.matched_count),
            (2, 1, 1, 1),
        )
        self.assertEqual(p.coverage_state, "PARTIAL_ADMITTED_PROJECTION")
        self.assertEqual(p.market_coverage, "UNKNOWN")
        self.sql.clear()
        p = self.search(scope=())
        self.assertEqual(self.sql, [])
        self.assertEqual(p.matched_count, 0)
        self.assertEqual(p.market_coverage, "UNKNOWN")

    def test_unadmitted_requires_valid_explicit_finite_identity(self):
        for scope in (
            None,
            [A],
            (A, A),
            ("arbitrary",),
            tuple(str(UUID(int=i)) for i in range(MAX_SCOPE + 1)),
        ):
            with self.assertRaises(ValueError):
                self.search(scope=scope)
        with self.assertRaises(TypeError):
            self.repo.search_admitted_tenders((A,), {})
        with self.assertRaises(ValidationError):
            self.repo.search_admitted_tenders(
                (A,), CatalogQuery.model_construct(limit=100000)
            )
        self.assertEqual(self.sql, [])

    def test_query_never_flushes_or_mutates(self):
        pending = ProcurementTender(
            **row(id=MISSING, external_id="pending", registry_number=None)
        )
        self.session.add(pending)
        p = self.search(scope=(A, MISSING))
        self.assertEqual(p.missing_count, 1)
        self.assertIn(pending, self.session.new)
        self.assertEqual(len(self.sql), 1)
        self.assertTrue(self.sql[0][0].startswith("SELECT"))
        self.session.rollback()
        self.assertEqual(
            self.session.execute(select(func.count(ProcurementTender.id))).scalar_one(),
            5,
        )


if __name__ == "__main__":
    unittest.main()
