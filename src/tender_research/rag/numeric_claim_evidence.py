"""Detect explicit generated numeric-unit values absent from supplied source text.

Conservative error gate only; not semantic entailment, calculations or lot binding.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Sequence

from src.tender_research.rag.search_types import RagSearchHit

# Consume a maximal numeric-looking token before validating it. Matching a
# valid suffix of a broken number would turn malformed data into evidence.
_HORIZONTAL = " \u00a0\u202f"
_RAW_NUMBER = r"(?:[+\-−]+[ \u00a0\u202f]*)?[.,]*[0-9][0-9.,+\-− \u00a0\u202f]*(?:[eE][0-9.,+\-− \u00a0\u202f]*)?"
_UNIT = (
    r"тонн(?:а|ы)?\b|т\b|килограмм[а-я]*\b|кг\b|литр[а-я]*\b|л\b|"
    r"штук[а-я]*\b|шт\b|руб(?:лей|ля|ль)?\b\.?|₽|%|процент(?:ов|а)?\b"
)
_NUMBER_TOKEN = re.compile(rf"(?<![\w.,+\-−])({_RAW_NUMBER})")
# Only the exact known field label (including the historical derived XML form).
_NMCK_LABEL = re.compile(
    r"\bНМЦК[ \u00a0]+РУБ(?:[ \u00a0]+—[ \u00a0]+сумма контракта, НЕ лимит квалификационного опыта)?"
    r"[ \u00a0]*:[ \u00a0]*",
    re.IGNORECASE,
)
_RAW_AT = re.compile(_RAW_NUMBER)
_UNIT_AT = re.compile(rf"\s*({_UNIT})", re.IGNORECASE)
_VALID_NUMBER = re.compile(
    r"(?P<sign>[+\-−]?)(?P<whole>[0-9]+|[0-9]{1,3}(?:[ \u00a0\u202f][0-9]{3})+)"
    r"(?:[.,](?P<fraction>[0-9]+))?"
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


def _canonical_number(raw: str) -> str | None:
    """Normalize only a complete, well-formed decimal; preserve its sign."""
    match = _VALID_NUMBER.fullmatch(raw.rstrip(_HORIZONTAL))
    if match is None:
        return None
    whole = re.sub(r"[ \u00a0\u202f]", "", match["whole"]).lstrip("0") or "0"
    fraction = (match["fraction"] or "").rstrip("0")
    value = whole + ("." + fraction if fraction else "")
    return "-" + value if match["sign"] in ("-", "−") and value != "0" else value


def _labeled_nmck_tokens(text: str) -> Iterator[tuple[int, int, str | None]]:
    for label in _NMCK_LABEL.finditer(text):
        raw = _RAW_AT.match(text, label.end())
        if raw is None:
            continue
        value = _canonical_number(raw[0])
        end = raw.end()
        # Raw token includes horizontal separation. Allow explicit RUB or
        # an unambiguous field boundary, not arbitrary units or glued text.
        unit = _UNIT_AT.match(text, end)
        if unit is not None and "\n" not in text[end:unit.start(1)] and "\r" not in text[end:unit.start(1)]:
            end = unit.end()
            if _kind(unit[1]) != "rub" or text[end:end + 1] == "/":
                value = None
        elif end < len(text) and not (
            text[end] in "\r\n;)"
            or (raw[0][-1] in _HORIZONTAL and text.startswith("Окончание заявок:", end))
        ):
            value = None
        if value is not None and value.startswith("-"):
            value = None
        yield raw.start(), end, value


def has_labeled_nmck(text: str) -> bool:
    return any(value is not None for _, _, value in _labeled_nmck_tokens(text))


def _numeric_tokens(text: str) -> Iterator[tuple[str, str | None]]:
    labels = list(_labeled_nmck_tokens(text))
    for _, _, value in labels:
        yield "rub", value
    label_index = 0
    # Scan maximal tokens once, then inspect the suffix. Never backtrack
    # into a smaller numeric substring just to find a matching unit.
    for match in _NUMBER_TOKEN.finditer(text):
        while label_index < len(labels) and labels[label_index][1] <= match.start():
            label_index += 1
        if label_index < len(labels) and labels[label_index][0] <= match.start() < labels[label_index][1]:
            continue
        unit = _UNIT_AT.match(text, match.end())
        if unit is not None:
            yield _kind(unit[1]), _canonical_number(match[1])


def _observed_values(text: str) -> set[tuple[str, str]]:
    return {(kind, value) for kind, value in _numeric_tokens(text) if value is not None}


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
    for kind, value in _numeric_tokens(answer):
        if value is None or (kind, value) not in source_values:
            return kind
    return None
