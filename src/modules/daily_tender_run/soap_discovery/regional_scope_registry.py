"""Evidence-bound finite-lane planning, separate from dispatcher admission."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from src.modules.daily_tender_run.soap_discovery.backlog import TYPES
from src.modules.daily_tender_run.soap_discovery.queue_runner import closed_day
from src.modules.daily_tender_run.soap_discovery.regional_coverage import capacity_floor
from src.modules.daily_tender_run.soap_discovery.resumable import ident
from src.modules.daily_tender_run.soap_discovery.soap_catalog import SliceKey

SUBSYSTEMS = {"44fz": "PRIZ", "223fz": "RI223"}
KINDS = {
    "EXACT_FINITE_POLICY",
    "HISTORICAL_MEASUREMENT",
    "OFFICIAL_DESCRIPTOR_ONLY",
    "PROPOSED_NONADMITTED",
}
CODES = re.compile(r"[0-9]{2}")
SHA = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True, slots=True)
class Lane:
    law: str
    selectors: tuple[str, ...]
    document_types: tuple[str, ...]
    evidence_kind: str
    evidence_sha256: str
    first_day: date | None = None
    last_day: date | None = None
    vendor_cutoff_utc: datetime | None = None

    def __post_init__(self):
        if self.law not in SUBSYSTEMS or self.evidence_kind not in KINDS:
            raise ValueError("unverified_law_or_evidence_kind")
        types = {doc for sub, doc in TYPES if sub == SUBSYSTEMS[self.law]}
        if (
            type(self.selectors) is not tuple
            or len(self.selectors) > 100
            or any(
                type(code) is not str or not CODES.fullmatch(code)
                for code in self.selectors
            )
            or len(set(self.selectors)) != len(self.selectors)
            or type(self.document_types) is not tuple
            or not self.document_types
            or len(set(self.document_types)) != len(self.document_types)
            or not set(self.document_types) <= types
            or type(self.evidence_sha256) is not str
            or not SHA.fullmatch(self.evidence_sha256)
        ):
            raise ValueError("invalid_scope")
        if self.evidence_kind == "EXACT_FINITE_POLICY":
            if (
                not self.selectors
                or type(self.first_day) is not date
                or type(self.last_day) is not date
                or not self.first_day <= self.last_day
                or (self.last_day - self.first_day).days > 31
                or type(self.vendor_cutoff_utc) is not datetime
                or self.vendor_cutoff_utc.utcoffset() != timedelta(0)
                or self.vendor_cutoff_utc.date() <= self.last_day
            ):
                raise ValueError("finite_clock_or_scope")
        elif any(
            value is not None
            for value in (self.first_day, self.last_day, self.vendor_cutoff_utc)
        ):
            raise ValueError("unconfirmed_policy_clock")

    def covered_keys(self):
        if self.evidence_kind != "EXACT_FINITE_POLICY":
            return ()
        return tuple(
            SliceKey(
                SUBSYSTEMS[self.law], selector, self.first_day + timedelta(days=i), typ
            )
            for i in range((self.last_day - self.first_day).days + 1)
            for selector in self.selectors
            for typ in self.document_types
        )


def make_plan(*, lanes, receipt_states, now, interlock, tick_ceiling, archive_reserve):
    """Return a non-dispatchable source inventory and candidate cohorts.

    Finite policies are trace references to previously admitted scopes, not
    live authority. The caller supplies only states from validated receipts.
    Unknown/timeout/review never turn into candidate relists.
    """
    if (
        now.utcoffset() is None
        or type(lanes) is not tuple
        or len(lanes) > 128
        or any(type(lane) is not Lane for lane in lanes)
        or type(interlock) is not bool
        or type(archive_reserve) is not int
        or type(tick_ceiling) is not int
        or not 0 <= archive_reserve < tick_ceiling <= 86400
        or not isinstance(receipt_states, dict)
    ):
        raise ValueError("planning_limits")
    closed = closed_day(now)
    closed_candidates = []
    states = Counter()
    by_law = defaultdict(Counter)
    rows = []
    admitted = set()
    for lane in lanes:
        own = Counter()
        for k in lane.covered_keys():
            key = ident(k)
            if key in admitted:
                raise ValueError("overlapping_finite_scope")
            admitted.add(key)
            prior = receipt_states.get(key, "NO_CLOSED_OBSERVATION")
            if k.day > closed:
                if prior == "VERIFIED":
                    raise ValueError("future_evidence")
                state = "NOT_DUE"
            elif prior == "VERIFIED":
                state = "VERIFIED_PRESERVE"
            elif now >= lane.vendor_cutoff_utc:
                state = "FINITE_SCOPE_EXPIRED"
            elif interlock:
                state = "ACTIVE_INTERLOCK"
            elif prior == "APPROVED_NOT_ROLLED":
                state = "PLAN_ROLL_AND_RECONCILE_REQUIRED"
            elif prior != "MISSING":
                state = "PRIOR_ATTEMPT_RECONCILE"
            else:
                state = "CANDIDATE_FOR_REVIEW"
                closed_candidates.append((k, lane.evidence_sha256))
            own[state] += 1
        by_law[lane.law].update(own)
        states.update(own)
        rows.append(
            {
                "law": lane.law,
                "selectors": sorted(lane.selectors),
                "document_types": sorted(lane.document_types),
                "evidence_kind": lane.evidence_kind,
                "evidence_sha256": lane.evidence_sha256,
                "states": dict(sorted(own.items())),
                "operationally_eligible": False,
            }
        )
    # Prioritize recently closed data, then alternate laws and keep sparse
    # cohorts exact. At most one governed actor may later be authorized.
    ordered = defaultdict(list)
    for k, pin in sorted(
        closed_candidates, key=lambda rec: (-rec[0].day.toordinal(), ident(rec[0]))
    ):
        ordered[k.day].append((k, pin))
    slots = tick_ceiling - archive_reserve
    queue = []
    for day, bucket in ordered.items():
        a, b = ([row for row in bucket if row[0].law == law] for law in SUBSYSTEMS)
        for idx in range(max(len(a), len(b))):
            for group in (a, b):
                if idx >= len(group) or len(queue) >= slots:
                    continue
                k, pin = group[idx]
                queue.append(
                    {
                        "slice": ident(k),
                        "law": k.law,
                        "region": k.region,
                        "document_type": k.document_type,
                        "day": day.isoformat(),
                        "policy_evidence_sha256": pin,
                    }
                )
    return {
        "schema": "tender.dtr-regional-source-registry-plan/1",
        "as_of_utc": now.astimezone(UTC).isoformat(),
        "closed_through": closed.isoformat(),
        "hold_active": interlock,
        "profile_universe_verified": False,
        "nationwide_region_roster_verified": False,
        "current_market_complete": False,
        "any_dispatch_authorized": False,
        "registry": rows,
        "coverage_counts": dict(states),
        "by_law": {law: dict(by_law[law]) for law in SUBSYSTEMS},
        "one_actor_required": True,
        "minimum_reserved_nonlisting_ticks": archive_reserve,
        "max_preview_listing_cells": slots,
        "candidate_review_queue": queue,
        "candidate_cells_not_in_preview_budget": len(closed_candidates) - len(queue),
        "historical_max_hypothesis_not_entitlement": capacity_floor(
            {"44fz": 99, "223fz": 99}, tick_ceiling=tick_ceiling
        ),
    }
