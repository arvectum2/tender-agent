from pathlib import Path

import pytest

from scripts.research.sionika_title_screen import (
    PROFILE_SHA256,
    ObservationMode,
    TitleStage,
    screen_title,
)

PROFILE = (
    Path(__file__).resolve().parents[1]
    / "specs/014-sionika-electrical-procurement/discovery-profile.v1.json"
).read_bytes()


@pytest.mark.parametrize(
    "title, expected",
    [
        ("Поставка электродвигателей 6 кВ", TitleStage.SUPPLY_CANDIDATE),
        ("Закупка трансформаторов", TitleStage.SUPPLY_CANDIDATE),
        ("Поставка шкафов управления", TitleStage.SUPPLY_CANDIDATE),
        ("Поставка ЧРП", TitleStage.SUPPLY_CANDIDATE),
        ("Приобретение ИБП", TitleStage.SUPPLY_CANDIDATE),
        ("Электродвигатель 6 кВ", TitleStage.EQUIPMENT_LINES_REQUIRED),
        ("Датчики давления", TitleStage.EQUIPMENT_LINES_REQUIRED),
        ("Поставка датчиков давления", TitleStage.EQUIPMENT_LINES_REQUIRED),
        ("Модернизация РЗА", TitleStage.MIXED_OR_WORKS_REVIEW),
        ("Поставка и монтаж трансформатора", TitleStage.MIXED_OR_WORKS_REVIEW),
        ("Замена выключателей", TitleStage.MIXED_OR_WORKS_REVIEW),
        ("Ремонт двигателей", TitleStage.WORKS_OR_SERVICE_REVIEW),
        ("Капитальный ремонт электродвигателя", TitleStage.WORKS_OR_SERVICE_REVIEW),
        ("Поверка расходомеров", TitleStage.WORKS_OR_SERVICE_REVIEW),
        ("Поставка запасных частей электропривода", TitleStage.ACCESSORY_SCOPE_REVIEW),
        ("Спрей для датчиков", TitleStage.ACCESSORY_SCOPE_REVIEW),
        ("Поставка крышек электродвигателя", TitleStage.ACCESSORY_SCOPE_REVIEW),
        ("Поставка ТМЦ", TitleStage.OUT_OF_SCOPE),
        ("Поставка игрушечных моторов", TitleStage.OUT_OF_SCOPE),
        ("Закупка моторных лодок", TitleStage.OUT_OF_SCOPE),
        ("Поставка музыкальных частотных анализаторов", TitleStage.OUT_OF_SCOPE),
        ("Поставка автомобильных выключателей", TitleStage.EQUIPMENT_LINES_REQUIRED),
        ("Не требуется поставка электродвигателя", TitleStage.EQUIPMENT_LINES_REQUIRED),
        ("Ремонт без поставки электрооборудования", TitleStage.MIXED_OR_WORKS_REVIEW),
        ("Поставка SVG", TitleStage.OUT_OF_SCOPE),
        ("Поставка кабеля", TitleStage.EQUIPMENT_LINES_REQUIRED),
        ("Поставка сборника стихов", TitleStage.OUT_OF_SCOPE),
        ("Поставка арматуры XЧРПX", TitleStage.OUT_OF_SCOPE),
    ],
)
def test_synthetic_title_context(title, expected):
    r = screen_title(PROFILE, title=title)
    assert r.stage is expected
    assert r.qualification == "REVIEW" and not r.bid_actionable
    assert r.profile_sha256 == PROFILE_SHA256


def test_exact_category_is_a_hint_not_product():
    r = screen_title(PROFILE, title="Поставка ТМЦ", category="ЭЛЕКТРООБОРУДОВАНИЕ")
    assert r.stage is TitleStage.EQUIPMENT_LINES_REQUIRED
    assert r.category_hint == "electrical"
    assert "CATEGORY_HINT_ONLY" in r.context
    r = screen_title(PROFILE, title="Поставка ТМЦ", category="Не электрооборудование")
    assert r.stage is TitleStage.OUT_OF_SCOPE and r.category_hint is None


@pytest.mark.parametrize("kind", [ObservationMode.PRICE_REQUEST, ObservationMode.SALE])
def test_market_research_not_supply_candidate(kind):
    r = screen_title(PROFILE, title="Поставка электродвигателя", observation_mode=kind)
    assert r.stage is TitleStage.EQUIPMENT_LINES_REQUIRED
    assert "NON_BID_OBSERVATION" in r.context and r.observation_mode is kind
    assert not r.bid_actionable


def test_pq_alias_requires_opt_in_and_context():
    assert (
        screen_title(PROFILE, title="Поставка STATCOM").stage is TitleStage.OUT_OF_SCOPE
    )
    r = screen_title(PROFILE, title="Поставка STATCOM", include_pq_research=True)
    assert r.stage is TitleStage.EQUIPMENT_LINES_REQUIRED
    assert "PQ_RESEARCH_ONLY" in r.context
    assert (
        screen_title(PROFILE, title="SVG", include_pq_research=True).stage
        is TitleStage.OUT_OF_SCOPE
    )
    r = screen_title(
        PROFILE,
        title="SVG для компенсации реактивной мощности",
        include_pq_research=True,
    )
    assert r.stage is TitleStage.EQUIPMENT_LINES_REQUIRED
    assert "PQ_RESEARCH_ONLY" in r.context


def test_source_pin_and_bounded_observation():
    for bad in (b"{}", PROFILE + b" ", bytearray(PROFILE), b"a" * 65537):
        with pytest.raises(ValueError):
            screen_title(bad, title="Поставка трансформатора")
    for bad in (
        None,
        "",
        " ",
        "A" * 2049,
        "Т" * 1025,
        "bad" + chr(0),
        chr(0x202E) + "ТМЦ",
    ):
        with pytest.raises(ValueError):
            screen_title(PROFILE, title=bad)
    with pytest.raises(ValueError):
        screen_title(PROFILE, title="ТМЦ", include_pq_research=1)
    with pytest.raises(ValueError):
        screen_title(PROFILE, title="ТМЦ", observation_mode="BUYER_PROCUREMENT")
