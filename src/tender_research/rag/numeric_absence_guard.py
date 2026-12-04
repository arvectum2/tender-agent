"""Conservative exact-source numeric contradiction screen, not legal entailment."""

from __future__ import annotations

import re
from collections.abc import Sequence

from src.tender_research.rag.numeric_claim_evidence import (
    _RAW_NUMBER,
    _canonical_number,
    _observed_values,
    has_labeled_nmck,
)
from src.tender_research.rag.search_types import RagSearchHit

# Require an *explicit* absence claim for a specific field, not a generic
# uncertainty expression or another unrelated numeric field.
_ABSENT = {
    "quantity": re.compile(
        r"(?:об[ъь]ем|количеств[оа]|масса)\s+(?:товара\s+)?(?:не\s+указан[оа]?|не\s+определен[оа]?|отсутствует|неизвест[а-я]*)"
        r"|(?:не\s+указан[оа]?|не\s+определен[оа]?)\s+(?:об[ъь]ем|количеств[оа]|масса)",
        re.IGNORECASE,
    ),
    "term": re.compile(
        r"(?:срок(?:и)?|дата)\s+(?:исполнения\s+)?(?:не\s+указан[ыа]?|не\s+определен[ыа]?|неизвест[а-я]*)",
        re.IGNORECASE,
    ),
    "percent": re.compile(
        r"(?:процент|значимость\s+критерия|доля)\s+(?:не\s+указан[ао]?|не\s+определен[ао]?)",
        re.IGNORECASE,
    ),
    "price": re.compile(
        r"(?:цена|стоимость)\s+(?:не\s+указан[ао]?|не\s+определен[ао]?|неизвест[а-я]*)",
        re.IGNORECASE,
    ),
}
_NMCK_DENIAL = re.compile(
    r"(?:\bнмцк\b|начальн\w*\s+(?:\(максимальн\w*\)\s*)?цен\w*"
    r"(?:\s+контракт\w*)?)\s+"
    r"(?:не\s+(?:подтвержд[её]н\w*|указан\w*|определ[её]н\w*|извест\w*)|отсутств\w*)",
    re.IGNORECASE,
)
_OTHER_QUANTITY = re.compile(
    rf"(?<![\w.,+\-−])(?>({_RAW_NUMBER}))\s*(?:м3\b|единиц[а-я]*\b)",
    re.IGNORECASE,
)
_TERM = re.compile(r"\b(?:20\d{2}[.-]\d{2}[.-]\d{2}|\d{1,2}[./]\d{1,2}[./]20\d{2})\b")
_FIELD_UNITS = {
    "quantity": {"tonnes", "kilograms", "litres", "pieces"},
    "percent": {"percent"},
    "price": {"rub"},
}


def _has_evidence(field: str, text: str) -> bool:
    if field == "term":
        return _TERM.search(text) is not None
    if field == "quantity" and any(
        _canonical_number(m[1]) is not None for m in _OTHER_QUANTITY.finditer(text)
    ):
        return True
    return any(kind in _FIELD_UNITS[field] for kind, _ in _observed_values(text))


def contradicted_absence(answer: str, contexts: Sequence[RagSearchHit]) -> str | None:
    """Flag only explicit 'value absent' plus same-field directly visible value.

    False negatives are intentional; finding a numeric string cannot establish
    contractual applicability, legal effect or that the model is fully correct.
    """
    if _NMCK_DENIAL.search(answer):
        if any(has_labeled_nmck(chunk.text) for chunk in contexts):
            return "price"
        # A specific NMC denial must not fall through to the generic
        # price check, which can find unrelated experience/penalty values.
        answer = _NMCK_DENIAL.sub(" ", answer)
    for field, denial in _ABSENT.items():
        if not denial.search(answer):
            continue
        for chunk in contexts:
            if _has_evidence(field, chunk.text):
                return field
    return None
