"""Bounded immutable discovery snapshot over the existing MI receipt format.

This is an offline consumer, not a downloader, persistence service or proof of
national coverage. Pins must come from the trusted acquisition boundary.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Literal

from src.modules.daily_tender_run.soap_discovery.cancellation import (
    APPLICATION,
    PURCHASE,
    CancellationEvent,
    scan_events,
)
from src.modules.daily_tender_run.soap_discovery.soap_projection import (
    Notice,
    ProjectionError,
    digest,
    document_for,
    latest_observed,
    scan,
)

DOCUMENTS = {
    "PRIZ": ("44fz", "epNotificationEF2020"),
    "RI223": ("223fz", "purchaseNotice"),
}
MAX_SLICES = 16
MAX_ARCHIVES = 16
MAX_RECEIPT_BYTES = 2 * 1024 * 1024
MAX_BATCH_BYTES = 32 * 1024 * 1024
MAX_NOTICES = 2048


@dataclass(frozen=True, order=True)
class SliceKey:
    subsystem: str
    region: str
    day: date
    document_type: str | None = None

    def __post_init__(self):
        if (
            self.subsystem not in DOCUMENTS
            or not re.fullmatch(r"[0-9]{2}", self.region)
            or type(self.day) is not date
        ):
            raise ValueError("invalid_slice")

        if self.document_type not in (PURCHASE, APPLICATION) or self.law != "44fz":
            object.__setattr__(
                self, "document_type", document_for(self.law, self.document_type)
            )

    @property
    def law(self):
        return DOCUMENTS[self.subsystem][0]


def scan_slice(
    raw: bytes, sha: str, key: SliceKey
) -> tuple[Notice | CancellationEvent, ...]:
    if key.document_type in (PURCHASE, APPLICATION):
        return scan_events(raw, sha, key.document_type)
    return scan(raw, sha, key.law, key.document_type)


@dataclass(frozen=True)
class Evidence:
    receipt_bytes: bytes
    receipt_sha256: str
    archives: tuple[bytes, ...]


@dataclass(frozen=True)
class Cell:
    key: SliceKey
    status: Literal["MISSING", "INCOMPLETE", "STALE", "INVALID", "VERIFIED_SLICE"]
    reason: str
    receipt_sha256: str | None = None
    notices: tuple[Notice, ...] = ()
    events: tuple[CancellationEvent, ...] = ()


@dataclass(frozen=True)
class Snapshot:
    cells: tuple[Cell, ...]
    notices: tuple[Notice, ...]
    conflicts: tuple[tuple[str, str], ...]

    @property
    def scope_verified(self) -> bool:
        return not self.conflicts and all(
            c.status == "VERIFIED_SLICE" for c in self.cells
        )

    @property
    def missing_or_review(self) -> tuple[SliceKey, ...]:
        return tuple(c.key for c in self.cells if c.status != "VERIFIED_SLICE")

    @property
    def events(self) -> tuple[CancellationEvent, ...]:
        # All source variants retained, deduplicating only identical XML evidence.
        by_sha = {}
        for cell in self.cells:
            for event in cell.events:
                previous = by_sha.get(event.xml_sha256)
                if previous is None or (event.archive_sha256, event.member) < (
                    previous.archive_sha256,
                    previous.member,
                ):
                    by_sha[event.xml_sha256] = event
        return tuple(by_sha[h] for h in sorted(by_sha))

    def cancellation_scope_verified(self, law: str) -> bool:
        if law not in ("44fz", "223fz"):
            raise ValueError("unsupported_law")
        # Only the observed region/day window; never a legal current-status proof.
        if law == "223fz":
            return False
        required = {
            SliceKey(c.key.subsystem, c.key.region, c.key.day, PURCHASE)
            for c in self.cells
            if c.key.law == law and c.key.document_type not in (PURCHASE, APPLICATION)
        }
        verified = {c.key for c in self.cells if c.status == "VERIFIED_SLICE"}
        return bool(required) and required <= verified

    @property
    def current_market_complete(self) -> bool:
        # Never infer legal freshness or full procurement-type coverage here.
        return False

    def for_law(self, law: str) -> tuple[Notice, ...]:
        if law not in ("44fz", "223fz"):
            raise ValueError("unsupported_law")
        return tuple(n for n in self.notices if n.law == law)


def unique_object(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError("duplicate_json_key")
        result[key] = value
    return result


def verify(key: SliceKey, e: Evidence, now: datetime, max_age: timedelta) -> Cell:
    try:
        raw = e.receipt_bytes
        if len(raw) > MAX_RECEIPT_BYTES or digest(raw) != e.receipt_sha256:
            raise ValueError("receipt_identity")
        r = json.loads(raw, object_pairs_hook=unique_object)
        if not isinstance(r, dict):
            raise TypeError("receipt_shape")
        expected = {
            "schema_version": "mi-eis-soap-receipt/0.1",
            "subsystem": key.subsystem,
            "region": key.region,
            "exact_date": key.day.isoformat(),
            "document_type": key.document_type,
        }
        if any(r.get(k) != v for k, v in expected.items()):
            raise ValueError("receipt_scope")
        at = datetime.fromisoformat(r["attempt_utc"])
        if at.utcoffset() is None or at > now:
            raise ValueError("receipt_clock")
        if (
            r.get("status") != "complete_with_archive_scan"
            or r.get("archive_scan_complete") is not True
            or r.get("soap_status") != "completed"
        ):
            return Cell(
                key, "INCOMPLETE", "provider_or_scan_incomplete", e.receipt_sha256
            )
        if now - at > max_age:
            return Cell(key, "STALE", "receipt_age", e.receipt_sha256)
        count = r.get("archive_count")
        manifest = r.get("archives")
        if (
            type(count) is not int
            or not 0 <= count <= MAX_ARCHIVES
            or not isinstance(manifest, list)
            or len(manifest) != count
            or len(e.archives) != count
        ):
            raise ValueError("archive_count")
        if count == 0:
            # Current provider contract does not independently prove a zero cell.
            return Cell(key, "INCOMPLETE", "zero_archives_unverified", e.receipt_sha256)
        rows = []
        seen = set()
        for i, (entry, archive) in enumerate(zip(manifest, e.archives, strict=True), 1):
            if (
                not isinstance(entry, dict)
                or type(entry.get("index")) is not int
                or entry["index"] != i
            ):
                raise ValueError("archive_index")
            sha = entry["archive_sha256"]
            if not isinstance(sha, str) or sha in seen:
                raise ValueError("duplicate_archive")
            seen.add(sha)
            notices = scan_slice(archive, sha, key)
            if type(entry.get("xml_documents_inspected")) is not int or entry[
                "xml_documents_inspected"
            ] != len(notices):
                raise ValueError("xml_count")
            rows.extend(notices)
            if len(rows) > MAX_NOTICES:
                raise ValueError("notice_budget")
        return Cell(
            key,
            "VERIFIED_SLICE",
            "exact_receipt_and_archives",
            e.receipt_sha256,
            tuple(rows) if key.document_type not in (PURCHASE, APPLICATION) else (),
            tuple(rows) if key.document_type in (PURCHASE, APPLICATION) else (),
        )
    except (
        ValueError,
        TypeError,
        KeyError,
        OverflowError,
        UnicodeError,
        RecursionError,
    ):
        return Cell(key, "INVALID", "source_evidence_invalid")


def build_snapshot(
    expected: tuple[SliceKey, ...],
    evidence: Mapping[SliceKey, Evidence],
    *,
    now: datetime,
    max_age: timedelta,
) -> Snapshot:
    if (
        not expected
        or len(expected) > MAX_SLICES
        or len(set(expected)) != len(expected)
        or not set(evidence) <= set(expected)
    ):
        raise ValueError("scope")
    if (
        now.utcoffset() is None
        or max_age <= timedelta(0)
        or max_age > timedelta(days=366)
    ):
        raise ValueError("freshness_policy")
    if any(k.day > now.date() + timedelta(days=1) for k in expected):
        raise ValueError("future_scope")
    if (
        sum(len(e.archives) for e in evidence.values()) > MAX_ARCHIVES
        or sum(len(a) for e in evidence.values() for a in e.archives) > MAX_BATCH_BYTES
    ):
        raise ValueError("batch_budget")
    cells = tuple(
        verify(k, evidence[k], now, max_age)
        if k in evidence
        else Cell(k, "MISSING", "no_receipt")
        for k in sorted(expected)
    )
    groups: dict[tuple[str, str], list[Notice]] = {}
    for c in cells:
        for n in c.notices:
            groups.setdefault((n.law, n.registry), []).append(n)
    if sum(len(c.notices) + len(c.events) for c in cells) > MAX_NOTICES:
        raise ValueError("notice_budget")
    selected = []
    conflicts = []
    for key, rows in sorted(groups.items()):
        try:
            selected.extend(latest_observed(tuple(rows)))
        except ProjectionError:
            conflicts.append(key)
    return Snapshot(cells, tuple(selected), tuple(conflicts))
