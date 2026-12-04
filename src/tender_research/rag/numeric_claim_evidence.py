"""Detect explicit generated numeric-unit values absent from supplied source text.

Conservative error gate only; not semantic entailment, calculations or lot binding.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Sequence

from src.tender_research.rag.search_types import RagSearchHit

# Consume a maximal numeric-looking token before validating it. Matching a
# valid suffix of a broken number would turn malformed data into evidence.
# Horizontal Unicode separators are lexical boundaries, not permission to
# normalize arbitrary malformed numbers. Only recognized grouping spaces
# are accepted by _VALID_NUMBER below.
_HORIZONTAL = " \t\u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u202f\u205f\u3000"
_H = "[" + re.escape(_HORIZONTAL) + "]"
_DIVISION = "/⁄∕÷"
# A single period after a digit and before a separated new number can
# terminate a sentence/list. Repeated punctuation is part of a malformed
# maximal candidate even when its last period precedes whitespace.
_NUMERIC_TAIL = rf"(?:[0-9,+\-−{re.escape(_DIVISION)}{re.escape(_HORIZONTAL)}]|\.(?!{_H}+[0-9])|(?<![0-9])\.)"
_RAW_NUMBER = rf"(?:[+\-−]{_H}*)*[.,]*[0-9]{_NUMERIC_TAIL}*(?:[eE]{_NUMERIC_TAIL}*)?"
_UNIT = (
    r"тонн(?:а|ы)?\b|т\b|килограмм[а-я]*\b|кг\b|литр[а-я]*\b|л\b|"
    r"штук[а-я]*\b|шт\b|руб(?:лей|ля|ль)?\b\.?|₽|%|процент(?:ов|а)?\b"
)
_NUMBER_TOKEN = re.compile(rf"(?<![\w.,+\-−{re.escape(_DIVISION)}])({_RAW_NUMBER})")
# Only the exact known field label (including the historical derived XML form).
_NMCK_LABEL = re.compile(
    rf"\bНМЦК{_H}+РУБ(?:{_H}+—{_H}+сумма{_H}+контракта,{_H}+НЕ{_H}+лимит{_H}+квалификационного{_H}+опыта)?"
    rf"{_H}*:{_H}*",
    re.IGNORECASE,
)
_RAW_AT = re.compile(_RAW_NUMBER)
_UNIT_AT = re.compile(rf"\s*({_UNIT})", re.IGNORECASE)
_OTHER_UNIT_AT = re.compile(rf"\s*({_UNIT}|м3\b|единиц[а-я]*\b)", re.IGNORECASE)
_VALID_NUMBER = re.compile(
    r"(?P<sign>[+\-−]?)(?P<whole>[0-9]+|[0-9]{1,3}(?:[ \u00a0\u2009\u202f][0-9]{3})+)"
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
    if low == "м3" or low.startswith("единиц"):
        return "other_quantity"
    return low


def _canonical_number(raw: str) -> str | None:
    """Normalize only a complete, well-formed decimal; preserve its sign."""
    match = _VALID_NUMBER.fullmatch(raw.rstrip(_HORIZONTAL))
    if match is None:
        return None
    whole = re.sub(r"[ \u00a0\u2009\u202f]", "", match["whole"]).lstrip("0") or "0"
    fraction = (match["fraction"] or "").rstrip("0")
    value = whole + ("." + fraction if fraction else "")
    return "-" + value if match["sign"] in ("-", "−") and value != "0" else value


_SPACED_SLASH = re.compile(rf"{_H}+/{_H}+[+\-−]?[0-9]")
_SLASH_GAP = re.compile(rf"{_H}*[{re.escape(_DIVISION)}]{_H}*")


def _conflicting_suffix(text: str, end: int, *, labeled: bool = False) -> bool:
    """Reject compound units and glued tokens, not separated lists."""
    pos = end
    while pos < len(text) and text[pos] in _HORIZONTAL:
        pos += 1
    if pos == len(text) or text[pos] in "\r\n":
        return False
    denominator = re.match(rf"за{_H}+", text[pos:], re.IGNORECASE)
    if denominator:
        start = pos + denominator.end()
        if _OTHER_UNIT_AT.match(text, start):
            return True
        quantity = _RAW_AT.match(text, start)
        if quantity and _OTHER_UNIT_AT.match(text, quantity.end()):
            return True
    if _OTHER_UNIT_AT.match(text, pos):
        return True
    if text[pos] in _DIVISION:
        # A spaced slash between complete values is an enumeration; an
        # unspaced slash or a denominator unit is not a scalar value.
        return labeled or _SPACED_SLASH.match(text, end) is None
    return pos == end and (text[pos].isalnum() or text[pos] == "_")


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
            if _kind(unit[1]) != "rub" or _conflicting_suffix(text, end, labeled=True):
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


def _numeric_tokens(text: str, *, include_other_quantity: bool = False) -> Iterator[tuple[str, str | None]]:
    labels = list(_labeled_nmck_tokens(text))
    for _, _, value in labels:
        yield "rub", value
    label_index = 0
    previous_unit_end = -1
    previous_unbound = None
    unit_pattern = _OTHER_UNIT_AT if include_other_quantity else _UNIT_AT
    # Scan maximal tokens once. Only a comma immediately following an
    # already recognized unit is an unambiguous enumeration boundary.
    for match in _NUMBER_TOKEN.finditer(text):
        while label_index < len(labels) and labels[label_index][1] <= match.start():
            label_index += 1
        if label_index < len(labels) and labels[label_index][0] <= match.start() < labels[label_index][1]:
            previous_unit_end = labels[label_index][1]
            previous_unbound = None
            continue
        unit = unit_pattern.match(text, match.end())
        if unit is not None:
            raw = match[1]
            if match.start() == previous_unit_end and raw.startswith(","):
                raw = raw[1:]
            value = _canonical_number(raw)
            if previous_unbound is not None:
                prior = previous_unbound[1].rstrip(_HORIZONTAL)
                gap = text[previous_unbound.end():match.start()]
                # A decimal followed by a period and another number is not
                # an ordinary single-integer list marker.
                if re.search(r"[0-9][.,][0-9]", prior) and re.fullmatch(rf"\.{_H}+", gap):
                    value = None
            invalid_slash = (
                previous_unit_end >= 0
                and _SLASH_GAP.fullmatch(text, previous_unit_end, match.start()) is not None
                and _SPACED_SLASH.match(text, previous_unit_end) is None
            )
            if _conflicting_suffix(text, unit.end()) or invalid_slash or (
                match.start() == previous_unit_end and not match[1].startswith(",")
            ):
                value = None
            yield _kind(unit[1]), value
            previous_unit_end = unit.end()
            previous_unbound = None
        else:
            previous_unbound = match


def _observed_values(text: str, *, include_other_quantity: bool = False) -> set[tuple[str, str]]:
    return {
        (kind, value)
        for kind, value in _numeric_tokens(text, include_other_quantity=include_other_quantity)
        if value is not None
    }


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
