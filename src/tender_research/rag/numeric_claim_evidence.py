"""Detect explicit generated numeric-unit values absent from supplied source text.

Conservative error gate only; not semantic entailment, calculations or lot binding.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from src.tender_research.rag.search_types import RagSearchHit

_VALUE_UNIT = re.compile(
    r"(?<![\w.])(\d[\d \u00a0]*(?:[.,]\d+)?)\s*"
    r"(тонн(?:а|ы)?|т\b|килограмм[а-я]*|кг\b|литр[а-я]*|л\b|штук[а-я]*|шт\b|"
    r"руб(?:лей|ля|ль|\.)?|₽|%|процент(?:ов|а)?\b)",
    re.IGNORECASE,
)
# Match only the exact field label or its known derived XML rendering.
# This is lexical evidence, not proof of source provenance or lot identity.
_LABELED_NMCK_RUB = re.compile(
    r"\bНМЦК[ \u00a0]+РУБ(?:[ \u00a0]+—[ \u00a0]+сумма контракта, НЕ лимит квалификационного опыта)?"
    r"[ \u00a0]*:[ \u00a0]*(\d[\d \u00a0]*(?:[.,]\d+)?)(?![\w.,]|[ \u00a0]*\d)",
    re.IGNORECASE,
)
_UNIT_KIND = {
    "%": "percent",
    "₽": "rub",
    "т": "tonnes",
    "кг": "kilograms",
    "л": "litres",
    "шт": "pieces",
}


def _kind(token: str) -> str:
    low = token.casefold().rstrip(".")
    if low in _UNIT_KIND:
        return _UNIT_KIND[low]
    for name, kind in (
        ("тонн", "tonnes"),
        ("килограмм", "kilograms"),
        ("литр", "litres"),
        ("штук", "pieces"),
        ("руб", "rub"),
        ("процент", "percent"),
    ):
        if low.startswith(name):
            return kind
    return low


def _canonical_number(raw: str) -> str:
    """Exact lexical decimal normalization without float rounding."""
    raw = raw.replace(" ", "").replace("\u00a0", "").replace(",", ".")
    whole, _, fraction = raw.partition(".")
    whole = whole.lstrip("0") or "0"
    fraction = fraction.rstrip("0")
    return whole + ("." + fraction if fraction else "")


def _observed_values(text: str) -> set[tuple[str, str]]:
    result = {
        (_kind(match.group(2)), _canonical_number(match.group(1)))
        for match in _VALUE_UNIT.finditer(text)
    }
    result.update(
        ("rub", _canonical_number(match.group(1)))
        for match in _LABELED_NMCK_RUB.finditer(text)
    )
    return result


def unsupported_explicit_numeric_claim(
    answer: str, contexts: Sequence[RagSearchHit]
) -> str | None:
    """Return a unit type if a generated explicit unit-value is absent from supplied text.

    Does not infer correctness, scope, currency conversions, lot applicability,
    document revisions, arithmetic, or missing numeric facts.
    """
    source_values = set()
    for context in contexts:
        source_values.update(_observed_values(context.text))
    for kind, value in _observed_values(answer):
        if (kind, value) not in source_values:
            return kind
    return None
