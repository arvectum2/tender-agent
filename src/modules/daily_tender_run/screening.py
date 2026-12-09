"""Shared pure DTR screening; unchanged rules extracted from service."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

from src.modules.daily_tender_run.schemas import DailyTenderProfile

_MOSCOW = ZoneInfo("Europe/Moscow")


_DATE_ONLY_DEADLINE_RE = re.compile(r"(?:\d{2}\.\d{2}\.\d{4}|\d{4}-\d{2}-\d{2})")


def _number(value: Any) -> float | None:
    if value in (None, "") or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _parse_deadline(value: Any) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    if _DATE_ONLY_DEADLINE_RE.fullmatch(text):
        # Unknown clock time, NOT midnight. Downstream management and
        # notification contracts already accept deadline_at=None.
        return None
    candidates = (
        "%d.%m.%Y %H:%M",
        "%d.%m.%Y %H:%M:%S",
        "%Y-%m-%dT%H:%M:%S",
    )
    for fmt in candidates:
        try:
            parsed = datetime.strptime(text, fmt).replace(tzinfo=_MOSCOW)
        except ValueError:
            continue
        return parsed.astimezone(UTC)
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=_MOSCOW)
    return parsed.astimezone(UTC)


def _screen_card(
    profile: DailyTenderProfile,
    card: dict[str, Any],
    *,
    now: datetime | None = None,
) -> tuple[str, float, list[str]]:
    now = now or datetime.now(UTC)
    title = str(card.get("title") or "").strip()
    title_text = title.casefold()
    reasons: list[str] = []
    score = 0.0

    status = str(card.get("status") or "").casefold()
    if "отмен" in status:
        return "OUT", 0.0, ["procurement_cancelled"]

    deadline = _parse_deadline(card.get("deadline"))
    if deadline is not None and deadline <= now:
        return "OUT", 0.0, ["application_deadline_expired"]

    excluded = [
        keyword
        for keyword in profile.exclude_keywords
        if keyword.casefold() in title_text
    ]
    if excluded:
        return "OUT", 0.0, [f"excluded_keyword:{keyword}" for keyword in excluded]

    matches = [
        keyword
        for keyword in profile.include_keywords
        if keyword.casefold() in title_text
    ]
    custom_matches = [
        keyword
        for keyword in profile.custom_work_keywords
        if keyword.casefold() in title_text
    ]
    strong_custom_matches = [
        keyword
        for keyword in profile.strong_custom_work_keywords
        if keyword.casefold() in title_text
    ]
    license_supply_matches = [
        keyword
        for keyword in profile.license_supply_keywords
        if keyword.casefold() in title_text
    ]
    support_matches = [
        keyword
        for keyword in profile.support_only_keywords
        if keyword.casefold() in title_text
    ]
    security_matches = [
        keyword
        for keyword in profile.security_infra_keywords
        if keyword.casefold() in title_text
    ]

    remote_support_candidate = bool(
        support_matches
        and any(
            keyword.casefold() in title_text
            for keyword in profile.remote_support_subject_keywords
        )
    )

    score += min(len(matches), 6) * 6.0
    score += min(len(custom_matches), 4) * 16.0

    if license_supply_matches and not strong_custom_matches:
        return (
            "OUT",
            score,
            [
                "license_or_hardware_supply_without_custom_development",
                *[f"supply_signal:{keyword}" for keyword in license_supply_matches[:4]],
            ],
        )
    if support_matches and not strong_custom_matches and not remote_support_candidate:
        return (
            "OUT",
            score,
            [
                "support_only_without_custom_development",
                *[f"support_signal:{keyword}" for keyword in support_matches[:4]],
            ],
        )
    if security_matches and not strong_custom_matches:
        return (
            "OUT",
            score,
            [
                "security_infrastructure_without_custom_development",
                *[f"security_signal:{keyword}" for keyword in security_matches[:4]],
            ],
        )
    if profile.require_include_keyword and profile.include_keywords and not matches:
        return "OUT", score, ["no_profile_keyword_match"]
    if (
        profile.require_custom_work_keyword
        and profile.custom_work_keywords
        and not custom_matches
        and not remote_support_candidate
    ):
        return "OUT", score, ["no_custom_work_signal"]

    if matches:
        reasons.append("profile_keywords:" + ",".join(matches[:6]))
    if custom_matches:
        reasons.append("custom_work:" + ",".join(custom_matches[:4]))
    if remote_support_candidate:
        reasons.append("remote_support_candidate_requires_scope_review")
        score += 16
    if license_supply_matches and strong_custom_matches:
        reasons.append("license_supply_requires_deep_review")
        score -= 8
    if support_matches and strong_custom_matches:
        reasons.append("support_dependency_requires_deep_review")
        score -= 6
    if security_matches and strong_custom_matches:
        reasons.append("security_requirements_require_deep_review")
        score -= 10

    nmck = _number(card.get("initial_price"))
    if profile.min_nmck is not None:
        if nmck is None:
            reasons.append("nmck_unknown")
            score -= 5
        elif nmck < profile.min_nmck:
            return "OUT", score, ["nmck_below_profile_minimum"]
    if profile.max_nmck is not None:
        if nmck is None:
            reasons.append("nmck_unknown")
            score -= 5
        elif nmck > profile.max_nmck:
            return "OUT", score, ["nmck_above_profile_maximum"]
    if profile.preferred_max_nmck is not None and nmck is not None:
        if nmck > profile.preferred_max_nmck:
            reasons.append("nmck_above_preferred_scale")
            score -= 20
        if nmck > profile.preferred_max_nmck * 5:
            reasons.append("nmck_enterprise_scale")
            score -= 20

    if deadline is not None:
        hours = max(0.0, (deadline - now).total_seconds() / 3600)
        if hours < 24:
            reasons.append("deadline_under_24h")
            score -= 12
        elif hours < 72:
            reasons.append("deadline_under_72h")
            score -= 4
        else:
            score += 4
    else:
        reasons.append("deadline_unknown")
        if _DATE_ONLY_DEADLINE_RE.fullmatch(str(card.get("deadline") or "").strip()):
            reasons.append("deadline_date_only_time_unverified")
        score -= 5

    if nmck is not None:
        score += 3
    return "IN", max(0.0, score), reasons
