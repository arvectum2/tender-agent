"""Synthetic-only regressions for bounded first-page public search."""
from datetime import date
import pytest
from src.modules.tender_operator_agent_demo import procurement_discovery as discovery


def _card(n):
    return {"title": f"Закупка {n}", "notice_number": "" if n is None else str(n),
            "reestr_number": "" if n is None else str(n), "customer_name": "Заказчик",
            "initial_price": 1000000.0, "publication_date": "06.07.2026",
            "deadline": "20.07.2026", "status": "Подача заявок",
            "procedure_type": "Электронный аукцион", "source_url": None,
            "warnings": []}


@pytest.mark.parametrize("law", ["44fz", "223fz"])
@pytest.mark.parametrize("numbers,total,expected_calls,complete", [
    ([1, 2], 2, 1, True),
    ([1, 1], 2, 2, False),
    ([1, None], 2, 2, False),
    ([1, 2], 3, 2, False),
])
def test_search_stops_only_when_first_page_exhausts_exact_total(monkeypatch, law, numbers, total, expected_calls, complete):
    calls = []
    def fake_fetch(url):
        calls.append(url)
        if len(calls) == 1:
            return {"status": "parsed", "html": f'<a onclick="downloadCsv(\'q\', \'{total}\')"></a>'}
        return {"status": "network_error", "html": None}
    monkeypatch.setattr(discovery, "fetch_public_44fz_search_page", fake_fetch)
    monkeypatch.setattr(discovery, "parse_44fz_search_results", lambda _: [_card(n) for n in numbers])
    result = discovery.search_public_44fz(query="test", law=law, max_results=10,
        reference_date=date(2026, 7, 10), apply_supplier_relevance=False)
    assert result["outcome"] == "success_with_results"
    assert result["source_coverage_complete"] is complete
    assert len(calls) == expected_calls
    if complete:
        assert result["warnings"] == []
        assert result["has_more"] is False
        assert result["returned_count"] == total
    else:
        assert result["warnings"]


@pytest.mark.parametrize("law", ["44fz", "223fz"])
def test_exact_first_page_cannot_make_truncated_response_complete(monkeypatch, law):
    monkeypatch.setattr(discovery, "fetch_public_44fz_search_page", lambda _: {
        "status": "parsed", "html": "<div class=\"search-results__total\">2</div>"})
    monkeypatch.setattr(discovery, "parse_44fz_search_results", lambda _: [_card(1), _card(2)])
    result = discovery.search_public_44fz(query="test", law=law, max_results=1,
        reference_date=date(2026, 7, 10), apply_supplier_relevance=False)
    assert result["returned_count"] == 1
    assert result["source_coverage_complete"] is False
