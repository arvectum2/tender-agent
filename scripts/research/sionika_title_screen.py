"""Inactive TA-014-T04 title-stage discovery candidate; pure, no I/O.

Inputs remain untrusted source observations. This does not admit a source,
prove positions or capability, infer eligibility or produce any bid action.
"""

import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass
from enum import StrEnum
from functools import lru_cache

PROFILE_SHA256 = "863065d4b5e73ad4a65dcf4386aee4545883da34673027f3a1cd2c848de5e71b"
PROFILE_REVISION = "candidate/1"
SCREEN_REVISION = "candidate/1"
MAX_TITLE_BYTES = 2048


class TitleStage(StrEnum):
    SUPPLY_CANDIDATE = "SUPPLY_CANDIDATE"
    EQUIPMENT_LINES_REQUIRED = "EQUIPMENT_LINES_REQUIRED"
    MIXED_OR_WORKS_REVIEW = "MIXED_OR_WORKS_REVIEW"
    ACCESSORY_SCOPE_REVIEW = "ACCESSORY_SCOPE_REVIEW"
    WORKS_OR_SERVICE_REVIEW = "WORKS_OR_SERVICE_REVIEW"
    OUT_OF_SCOPE = "OUT_OF_SCOPE"


class ObservationMode(StrEnum):
    BUYER_PROCUREMENT = "BUYER_PROCUREMENT"
    PRICE_REQUEST = "PRICE_REQUEST"
    SALE = "SALE"
    UNKNOWN = "UNKNOWN"


# Context rules are deliberately conservative; these are not product codes
# or the owner's confirmed portfolio. Match word stems only at a boundary.
def _stems(words: tuple[str, ...]) -> re.Pattern[str]:
    return re.compile(
        r"\b(?:" + "|".join(re.escape(x) for x in words) + r")\w*", re.IGNORECASE
    )


_SUPPLY = _stems(("поставк", "закупк", "приобретен"))
_WORK = _stems(
    (
        "строительств",
        "смр",
        "капремонт",
        "проектирован",
        "проектн",
        "монтаж",
        "демонтаж",
        "пусконалад",
        "пнр",
        "ремонт",
        "обслуживан",
        "сервис",
        "поверк",
        "калибров",
        "установк",
        "внедрен",
        "услуг",
    )
)
_MIXED = _stems(("замен", "модернизац", "реконструкц", "перевооружен"))
_ACCESSORY_STEMS = _stems(
    (
        "расходник",
        "расходн",
        "запчаст",
        "аксессуар",
        "комплектующ",
        "крышк",
        "крышек",
        "чехол",
        "колпак",
        "спрей",
        "уплотнен",
    )
)
_ACCESSORY_PHRASE = re.compile(r"\bзапасн\w*\s+част\w*\b", re.IGNORECASE)
_CABLE_HINT = re.compile(r"\bкабел(?:ь|я|ю|ем|е|и|ей|ям|ями|ях|ьн\w*)\b", re.IGNORECASE)
# Anchor strong electrical product terms already present in the seed.
# Broad controller/automation/measurement/frequency terms are discovery only.
_ELECTRICAL = re.compile(
    r"\b(?:электродвигател\w*|электропривод\w*|электрооборудован\w*|"
    r"трансформатор\w*|выключател\w*|токопровод\w*|"
    r"распределительн\w*\s+устройств\w*|"
    r"шкаф\w*\s+управлен\w*|релейн\w*\s+защит\w*|"
    r"чрп|рза|кипиа|ибп|ктп)\b",
    re.IGNORECASE,
)
# Generic equipment, category-only, ambiguous aliases and brand hints remain
# review; don't manufacture a confirmed product by a broad substring.
_PQ_CONTEXT = re.compile(
    r"\b(?:реактивн\w*\s+мощност\w*|гармоник\w*|"
    r"электроэнерг\w*|компенсац\w*|кв(?:ар)?|cos\s*[φф])\b",
    re.IGNORECASE,
)
_NEGATED = re.compile(
    r"\b(?:не\s+планиру\w*|не\s+требу\w*|без\s+постав\w*|"
    r"не\s+постав\w*)\b",
    re.IGNORECASE,
)
_NEGATIVE_CONTEXT = _stems(
    (
        "игруш",
        "автомобил",
        "бытов",
        "смартфон",
        "фотограф",
        "музык",
        "лодочн",
        "лодк",
        "лодок",
    )
)
_WORK_NAMES = frozenset(
    (
        "ПНР / электромонтаж",
        "Инженерные работы",
        "СМР и ПНР",
        "Ремонт электродвигателей",
        "Сервис приводов и компрессоров",
    )
)


def _checked_text(text: str, max_bytes: int) -> str:
    if type(text) is not str or not text.strip():
        raise ValueError("empty or invalid observation text")
    if any(unicodedata.category(c).startswith("C") for c in text):
        raise ValueError("unsupported control in observation text")
    if len(text.encode("utf-8")) > max_bytes:
        raise ValueError("observation text over limit")
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split()).replace(
        "ё", "е"
    )


@dataclass(frozen=True, slots=True)
class TitleObservation:
    stage: TitleStage
    observation_mode: ObservationMode
    matched_groups: tuple[str, ...]
    category_hint: str | None
    context: tuple[str, ...]
    profile_sha256: str = PROFILE_SHA256
    screen_revision: str = SCREEN_REVISION
    # This lexical result never qualifies an offer for participation.
    qualification: str = "REVIEW"
    bid_actionable: bool = False


@dataclass(frozen=True, slots=True)
class _DiscoveryProfile:
    rules: tuple[tuple[str, re.Pattern[str]], ...]
    categories: tuple[tuple[str, str], ...]
    pq_positive: tuple[re.Pattern[str], ...]
    pq_ambiguous: tuple[re.Pattern[str], ...]


@lru_cache(maxsize=1)
def _load_profile(profile_bytes: bytes) -> _DiscoveryProfile:
    """Compile the exact previously reviewed, source-only T02 seed."""
    if (
        len(profile_bytes) > 65536
        or hashlib.sha256(profile_bytes).hexdigest() != PROFILE_SHA256
    ):
        raise ValueError("unknown discovery profile revision")
    profile = json.loads(profile_bytes)
    rules = []
    for evidence in profile["keyword_evidence"]:
        for rule in evidence["rules"]:
            # Preserve the exact evidence in JSON. Legacy source encodes
            # double slash for two recognized regex escape families.
            rx = (
                rule["regex"]
                .replace(chr(92) * 2 + "b", chr(92) + "b")
                .replace(chr(92) * 2 + "s", chr(92) + "s")
            )
            rules.append((rule["name"], re.compile(rx, re.IGNORECASE)))
    categories = tuple(
        (_checked_text(k, MAX_TITLE_BYTES), v)
        for k, v in profile["published_category_hints"]["mapping"].items()
    )
    pq = profile["contextual_pq_seed"]
    return _DiscoveryProfile(
        tuple(rules),
        categories,
        tuple(
            re.compile(r"(?<!\w)" + re.escape(x.casefold()) + r"(?!\w)")
            for x in pq["positive_examples"]
        ),
        tuple(
            re.compile(r"(?<!\w)" + re.escape(x.casefold()) + r"(?!\w)")
            for x in pq["ambiguous_aliases_require_context"]
        ),
    )


def screen_title(
    profile_bytes: bytes,
    *,
    title: str,
    category: str | None = None,
    observation_mode: ObservationMode = ObservationMode.UNKNOWN,
    include_pq_research: bool = False,
) -> TitleObservation:
    """Pure lexical classification, never a statement of actual eligibility."""
    if type(profile_bytes) is not bytes or len(profile_bytes) > 65536:
        raise ValueError("invalid discovery profile")
    profile = _load_profile(profile_bytes)
    if (
        type(observation_mode) is not ObservationMode
        or type(include_pq_research) is not bool
    ):
        raise ValueError("invalid observation context")
    text = _checked_text(title, MAX_TITLE_BYTES)
    category_hint = None
    if category is not None:
        category_hint = dict(profile.categories).get(
            _checked_text(category, MAX_TITLE_BYTES)
        )
    groups = tuple(name for name, rx in profile.rules if rx.search(text))
    strong = bool(_ELECTRICAL.search(text))
    cable_hint = bool(_CABLE_HINT.search(text))
    relevant = (
        any(x not in _WORK_NAMES for x in groups)
        or category_hint is not None
        or strong
        or cable_hint
    )
    supply = bool(_SUPPLY.search(text))
    work = bool(_WORK.search(text)) or any(x in _WORK_NAMES for x in groups)
    mixed = bool(_MIXED.search(text))
    accessory = bool(_ACCESSORY_STEMS.search(text) or _ACCESSORY_PHRASE.search(text))
    negative = bool(_NEGATIVE_CONTEXT.search(text))
    negated = bool(_NEGATED.search(text))
    pq_positive = include_pq_research and any(
        x.search(text) for x in profile.pq_positive
    )
    pq_alias = (
        include_pq_research
        and bool(_PQ_CONTEXT.search(text))
        and any(x.search(text) for x in profile.pq_ambiguous)
    )
    pq_review = pq_positive or pq_alias
    market = observation_mode in (ObservationMode.PRICE_REQUEST, ObservationMode.SALE)
    flags = tuple(
        name
        for name, active in (
            ("SUPPLY_CUE", supply),
            ("WORK_CUE", work),
            ("MIXED_CUE", mixed),
            ("ACCESSORY_CUE", accessory),
            ("ELECTRICAL_ANCHOR", strong),
            ("CABLE_PRODUCT_HINT", cable_hint),
            ("AMBIGUOUS_OR_NEGATIVE_CONTEXT", negative),
            ("NEGATED_SUPPLY_CONTEXT", negated),
            ("CATEGORY_HINT_ONLY", category_hint is not None and not groups),
            ("PQ_RESEARCH_ONLY", pq_review),
            ("NON_BID_OBSERVATION", market),
        )
        if active
    )

    if (relevant or strong) and (mixed or (work and supply)):
        stage = TitleStage.MIXED_OR_WORKS_REVIEW
    elif work or mixed:
        stage = TitleStage.WORKS_OR_SERVICE_REVIEW
    elif accessory and (relevant or strong):
        stage = TitleStage.ACCESSORY_SCOPE_REVIEW
    elif strong and supply and relevant and not (negative or negated or market):
        stage = TitleStage.SUPPLY_CANDIDATE
    elif (relevant or strong or pq_review) and not (
        negative and not strong and category_hint is None
    ):
        stage = TitleStage.EQUIPMENT_LINES_REQUIRED
    else:
        stage = TitleStage.OUT_OF_SCOPE
    return TitleObservation(stage, observation_mode, groups, category_hint, flags)
