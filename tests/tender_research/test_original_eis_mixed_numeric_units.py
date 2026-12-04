"""Contract unit forms and original XML source-field money remain strictly checked."""
from dataclasses import replace

import pytest

from src.tender_research.rag.numeric_absence_guard import contradicted_absence
from src.tender_research.rag.numeric_claim_evidence import (
    _observed_values,
    unsupported_explicit_numeric_claim,
)
from src.tender_research.rag.search_types import RagSearchHit


def _hit(text: str) -> RagSearchHit:
    return RagSearchHit(
        chunk_id="source-1",score=1.0,
        registry_number="0163200000326005243",tender_id="tid",
        tender_title="Дума",customer_name="Дума",document_id="doc-1",
        file_name="Original source",chunk_index=0,preview=text[:120],text=text,
    )


XML = (
    "Источник: официальный getDocsIP; Номер извещения 0163200000326005243. "
    "НМЦК РУБ — сумма контракта, НЕ лимит квалификационного опыта: 497178.33 "
    "Окончание заявок: 2026-10-30T11:00:00+03:00"
)


def test_labelled_official_nmc_rub_is_source_value_not_new_value():
    assert ("rub", "497178.33") in _observed_values(XML)
    assert unsupported_explicit_numeric_claim(
        "НМЦК составляет 497 178,33 руб.", [_hit(XML)],
    ) is None


def test_labelled_nmc_never_licenses_other_money_amounts():
    assert unsupported_explicit_numeric_claim(
        "НМЦК равна 15 000 000 руб.", [_hit(XML)]
    ) == "rub"


def test_contract_written_percent_and_sign_share_explicit_value():
    text = "Штраф составляет 1 процента цены, до 10 процентов; обеспечение 0,5%."
    observed = _observed_values(text)
    assert {("percent","1"),("percent","10"),("percent","0.5")} <= observed
    assert unsupported_explicit_numeric_claim(
        "Штраф 1%, другая санкция 10%, обеспечение 0.5%.", [_hit(text)]
    ) is None


def test_contract_source_cannot_authorize_another_percentage():
    text = "Штраф 1 процента, ограничение 10 процентов."
    assert unsupported_explicit_numeric_claim(
        "Штраф равен 25%.", [_hit(text)]
    ) == "percent"


def test_false_nmc_absence_rejected_for_attested_original_field():
    answer = "Начальная (максимальная) цена контракта не подтверждена выбранными фрагментами."
    assert contradicted_absence(answer, [_hit(XML)]) == "price"
    assert contradicted_absence("НМЦК не указана.", [_hit(XML)]) == "price"


def test_experience_threshold_not_evidence_of_nmc():
    answer = "Начальная (максимальная) цена контракта не подтверждена выбранными фрагментами."
    assert contradicted_absence(
        answer, [_hit("Квалификационный опыт от 15 000 000 рублей.")]
    ) is None


def test_source_provenanced_price_must_be_present_in_provided_chunks():
    doc = _hit(XML)
    other = replace(doc,text="Только перечень аналогичных договоров, без НМЦК.")
    assert contradicted_absence("НМЦК не подтверждена.", [other]) is None


def test_label_does_not_accept_arbitrary_qualifier_or_malformed_number():
    for source in (
        "НМЦК РУБ — порог опыта: 42",
        "НМЦК РУБ: 42abc",
        "НМЦК РУБ: 42.7.1",
        "НМЦК РУБ: 42e5",
    ):
        assert unsupported_explicit_numeric_claim("42 руб.", [_hit(source)]) == "rub"


def test_exact_decimal_normalization_preserves_fractional_zeros():
    assert unsupported_explicit_numeric_claim(
        "Цена 00042,5000 руб.", [_hit("НМЦК РУБ: 42.5")]
    ) is None


@pytest.mark.parametrize("source,answer,kind", [
    ("НМЦК РУБ: 12 34", "1234 руб.", "rub"),
    ("НМЦК РУБ: 42%", "42 руб.", "rub"),
    ("НМЦК РУБ: 42 .7.1", "42 руб.", "rub"),
    ("1,2,3%", "2,3%", "percent"),
    ("2,3%", "1,2,3 процента", "percent"),
    ("НМЦК РУБ: -42 руб.", "42 руб.", "rub"),
    ("НМЦК РУБ: 42 кг", "42 руб.", "rub"),
    ("НМЦК РУБ: 42 процента", "42 руб.", "rub"),
    ("12 34 рублей", "1234 руб.", "rub"),
    ("НМЦК РУБ: 42 руб./кг", "42 руб.", "rub"),
    ("НМЦК РУБ: 42 долларов", "42 руб.", "rub"),
    ("42 руб.", "42e0 руб.", "rub"),
    ("−42 руб.", "42 руб.", "rub"),
    ("2,3%", "1..2,3 процента", "percent"),
    ("2,3%", "2,3, процента", "percent"),
])
def test_review_invalid_numeric_tokens(source, answer, kind):
    assert unsupported_explicit_numeric_claim(answer, [_hit(source)]) == kind


@pytest.mark.parametrize("answer,source", [
    ("НМЦК не указана.", "Квалификационный опыт 15 000 000 руб."),
    ("Начальная цена контракта не указана.", "Стоимость опыта 42 руб."),
    ("НМЦК не указана.", "НМЦК РУБ: 12 34"),
    ("НМЦК не указана.", "НМЦК РУБ: 42%"),
    ("НМЦК не указана.", "НМЦК РУБ: 42 .7.1"),
    ("Процент не указан.", "1,2,3%"),
])
def test_review_invalid_or_unrelated_absence_evidence(answer, source):
    assert contradicted_absence(answer, [_hit(source)]) is None


@pytest.mark.parametrize("source,answer", [
    ("НМЦК РУБ: 1 234 567,50 руб.", "1234567.5 руб."),
    ("НМЦК РУБ: 42.5", "42,500 руб."),
    ("Критерий 2,3 процента", "2.30%"),
    ("Изменение -42 руб.", "-42 руб."),
    ("НМЦК РУБ: 42\tруб.", "42 руб."),
    ("Цена 1\u202f234,50 руб.", "1234.5 руб."),
])
def test_review_valid_exact_values(source, answer):
    assert unsupported_explicit_numeric_claim(answer, [_hit(source)]) is None
