"""Offline synthetic source link tests; no SRM navigation or provider calls."""

import json
from datetime import UTC, datetime

import pytest

from scripts.ops import read_sibur_lookup_shortlist as m
from scripts.ops import read_sibur_source_status as v2
from src.modules.tender_connectors.sibur.parser import parse_page
from tests.test_sibur_source_status import SiburSourceStatus as Fixture


@pytest.fixture
def source():
    fixture = Fixture()
    fixture.setUp()
    try:
        yield fixture
    finally:
        fixture.doCleanups()


def replace_number_cell(source, markup):
    p = source.snapshot / "page-001.json"
    obj = json.loads(p.read_text())
    obj["content"] = obj["content"].replace("<td>1234567/1</td>", f"<td>{markup}</td>")
    raw = source.write(p, obj)
    pg = parse_page(raw, 1)
    source.write(
        source.snapshot / "normalized.json",
        [{"external_id": "1234567/1", "observations": list(pg.records)}],
    )
    source.receipt["pages"][0]["sha256"] = pg.sha256
    source.receipt["pages"][0]["bytes"] = len(raw)
    source.write(source.snapshot / "receipts.json", source.receipt)


def read(source, now=None):
    return m.read_lookup_shortlist(
        source.watch, source.sibur, source.prior, now=now or source.now
    )


def test_exact_number_and_generic_portal_preserve_registry_and_context(source):
    replace_number_cell(
        source, '<a href="https://srm.sibur.ru/" target="_blank">1234567/1</a>'
    )
    old = v2.read_sibur_shortlist(
        source.watch, source.sibur, source.prior, now=source.now, with_context=True
    )
    new = read(source)
    assert new["schema"] == "tender.sibur-private-shortlist/3"
    assert new["state"] == "VERIFIED_PUBLIC_SHORTLIST"
    assert new["scope"] == old["scope"] and new["link_kind"] == "OFFICIAL_REGISTRY_PAGE"
    (row,) = new["items"]
    assert row["procedure_number_as_published"] == "1234567/1"
    assert row["portal_shortcut_url"] == "https://srm.sibur.ru/"
    assert row["portal_shortcut_kind"] == "OFFICIAL_SRM_PORTAL_NOT_DIRECT_CARD"
    assert {k: row[k] for k in old["items"][0]} == old["items"][0]
    assert "direct_card_url" not in row and row["url"] != row["portal_shortcut_url"]


@pytest.mark.parametrize(
    "markup",
    [
        "1234567/1",
        '<a href="https://srm.sibur.ru/1234567/">1234567/1</a>',
        '<a href="https://srm.sibur.ru/?id=1234567">1234567/1</a>',
        '<a href="https://srm.sibur.ru.evil/">1234567/1</a>',
        '<a href=" https://srm.sibur.ru/">1234567/1</a>',
        '<a href="https://srm.sibur.ru/" href="https://other.invalid/">1234567/1</a>',
        '<a href="https://srm.sibur.ru/"><span>1234567</span></a>/1',
    ],
)
def test_unverified_portal_never_replaces_number_or_registry(source, markup):
    if markup.endswith("</a>/1"):
        # Existing source parser normalizes separate text tokens with spaces,
        # so malformed displayed identity is rejected before enrichment.
        with pytest.raises(ValueError):
            replace_number_cell(source, markup)
        return
    replace_number_cell(source, markup)
    (row,) = read(source)["items"]
    assert row["procedure_number_as_published"] == "1234567/1"
    assert row["portal_shortcut_url"] is None
    assert row["portal_shortcut_kind"] == "UNAVAILABLE"
    assert row["url"].startswith("https://www.sibur.ru/ru/procurement/buy/")


def test_stale_and_changed_source_not_promoted(source, monkeypatch):
    replace_number_cell(source, '<a href="https://srm.sibur.ru/">1234567/1</a>')
    stale = read(source, datetime(2026, 11, 5, 18, tzinfo=UTC))
    assert stale["state"] == "STALE" and stale["items"] is None
    target = source.snapshot / "page-001.json"
    target.write_bytes(target.read_bytes() + b" ")
    assert read(source)["items"] is None


def test_changed_latest_context_rejected(source, monkeypatch):
    real = m._evaluate
    called = 0

    def changing(*a, **kw):
        nonlocal called
        called += 1
        status, candidates = real(*a, **kw)
        return (status if called == 1 else status | {"run_id": "different"}), candidates

    monkeypatch.setattr(m, "_evaluate", changing)
    assert read(source)["items"] is None
