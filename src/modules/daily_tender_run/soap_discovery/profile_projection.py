"""Offline adapter to the existing DTR screening callback; no live status claims."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from src.modules.daily_tender_run.soap_discovery.cancellation import review_required
from src.modules.daily_tender_run.soap_discovery.soap_catalog import Snapshot


@dataclass(frozen=True)
class ScreenedNotice:
    registry: str
    law: str
    revision: int
    xml_sha256: str
    title: str
    price_rub: str | None
    deadline_utc: str | None
    screening: str
    score: float
    reasons: tuple[str, ...]
    query_hints: tuple[str, ...]
    eligibility: str = "UNVERIFIED"
    cancellation_evidence: tuple[str, ...] = ()


@dataclass(frozen=True)
class ProfileResult:
    profile_id: str
    law: str
    source_scope_verified: bool
    current_market_complete: bool
    rows: tuple[ScreenedNotice, ...]
    review_queue: tuple[ScreenedNotice, ...]
    deferred_count: int
    cancellation_review: tuple[ScreenedNotice, ...] = ()
    cancellation_scope_verified: bool = False


def screen_snapshot(
    snapshot: Snapshot, profile: Any, screen: Callable[..., Any], *, now: datetime
) -> ProfileResult:
    if (
        now.utcoffset() is None
        or profile.law not in ("44fz", "223fz")
        or type(profile.max_deep_analysis) is not int
        or profile.max_deep_analysis < 0
    ):
        raise ValueError("invalid_profile_or_clock")
    rows = []
    events = snapshot.events
    for n in snapshot.for_law(profile.law):
        deadline = n.deadline_utc.isoformat() if n.deadline_utc is not None else None
        # Never pass a naive raw timestamp to the legacy Moscow-default parser.
        card = {
            "title": n.title,
            "initial_price": str(n.price_rub) if n.price_rub is not None else None,
            "deadline": deadline,
            "status": "UNKNOWN",
        }
        outcome, score, reasons = screen(profile, card, now=now)
        if outcome not in ("IN", "OUT"):
            raise ValueError("unexpected_screening_outcome")
        # Literal query hints are informational, not the EIS morphology engine.
        hints = tuple(
            q
            for q in profile.queries
            if q.strip() and q.casefold() in n.title.casefold()
        )
        rows.append(
            ScreenedNotice(
                n.registry,
                n.law,
                n.version,
                n.xml_sha256,
                n.title,
                card["initial_price"],
                deadline,
                outcome,
                score,
                tuple(reasons),
                hints,
                cancellation_evidence=review_required(n, events),
            )
        )
    admitted = tuple(
        sorted(
            (r for r in rows if r.screening == "IN" and not r.cancellation_evidence),
            key=lambda r: (-r.score, r.registry),
        )
    )
    # The analysis budget limits review queue only, never source coverage/counts.
    return ProfileResult(
        profile.profile_id,
        profile.law,
        snapshot.scope_verified,
        False,
        tuple(rows),
        admitted[: profile.max_deep_analysis],
        max(0, len(admitted) - profile.max_deep_analysis),
        tuple(r for r in rows if r.cancellation_evidence),
        snapshot.cancellation_scope_verified(profile.law),
    )
