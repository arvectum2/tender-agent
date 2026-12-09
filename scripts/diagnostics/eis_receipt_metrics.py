"""Offline projection of already verified, normalized receipt evidence.

No collector, database, network, scheduler or authenticity authority. Callers
must attest and pin source-specific receipts before constructing these records.
"""

import hashlib
import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from math import ceil

from src.tender_research.eis_access import AccessReason

_CHANNELS = {"soap", "public_http", "browser", "operator", "stored"}
_STAGES = {"search", "listing", "card", "inventory", "attachment"}
_RESULTS = {
    "pending",
    "verified_card",
    "verified_original",
    "reused_original",
    "failure",
    "explicit_empty",
    "unverified",
}
_RESTRICTIONS = {
    "anubis_challenge",
    "captcha_challenge",
    "http_403",
    "http_429",
    "http_503",
}
_ORIGINAL = {"verified_original", "reused_original"}


def pin(value):
    if type(value) is not str or re.fullmatch(r"[0-9a-f]{64}", value) is None:
        raise ValueError("invalid receipt digest")


def utc(value):
    if type(value) is not datetime or value.utcoffset() != timedelta(0):
        raise ValueError("UTC clock required")


@dataclass(frozen=True, slots=True)
class Target:
    law: str
    channel: str
    stage: str
    identity_sha256: str
    edition_sha256: str | None

    def __post_init__(self):
        if (
            self.law not in ("44fz", "223fz", "capital_repair")
            or self.channel not in _CHANNELS
            or self.stage not in _STAGES
        ):
            raise ValueError("invalid EIS scope")
        pin(self.identity_sha256)
        if self.edition_sha256 is not None:
            pin(self.edition_sha256)

    @property
    def group(self):
        return self.law, self.channel, self.stage

    @property
    def cross_channel(self):
        return self.law, self.stage, self.identity_sha256, self.edition_sha256


@dataclass(frozen=True, slots=True)
class Attempt:
    target: Target
    generation_sha256: str
    attempt_sha256: str
    receipt_sha256: str
    admitted_at: datetime
    finished_at: datetime | None
    result: str
    reason: str | None = None
    original_sha256: str | None = None
    original_size: int | None = None
    current_revision_confirmed: bool = False
    absence_claim: bool = False

    def __post_init__(self):
        if type(self.target) is not Target:
            raise ValueError("invalid target")
        for digest in (
            self.generation_sha256,
            self.attempt_sha256,
            self.receipt_sha256,
        ):
            pin(digest)
        utc(self.admitted_at)
        if self.finished_at is not None:
            utc(self.finished_at)
            if self.finished_at < self.admitted_at:
                raise ValueError("completion before admission")
        if self.result not in _RESULTS or (self.result == "pending") != (
            self.finished_at is None
        ):
            raise ValueError("invalid attempt result")
        if (
            type(self.current_revision_confirmed) is not bool
            or type(self.absence_claim) is not bool
        ):
            raise ValueError("invalid evidence flags")
        if self.reason is not None and (
            type(self.reason) is not str
            or self.reason not in {r.value for r in AccessReason}
        ):
            raise ValueError("invalid access reason")
        if (self.result == "failure") != (self.reason is not None):
            raise ValueError("failure reason mismatch")
        if self.current_revision_confirmed and (
            self.target.edition_sha256 is None
            or self.result not in {"verified_card", *_ORIGINAL}
        ):
            raise ValueError("unconfirmed revision")
        if self.result in _ORIGINAL:
            if self.target.stage != "attachment" or self.target.edition_sha256 is None:
                raise ValueError("unbound original")
            pin(self.original_sha256)
            if type(self.original_size) is not int or self.original_size <= 0:
                raise ValueError("invalid original size")
            if (self.result == "reused_original") != (self.target.channel == "stored"):
                raise ValueError("reuse channel mismatch")
        elif self.original_sha256 is not None or self.original_size is not None:
            raise ValueError("unexpected original evidence")
        if self.result == "verified_card" and self.target.stage != "card":
            raise ValueError("wrong card stage")
        if self.result == "explicit_empty" and not self.absence_claim:
            raise ValueError("empty claim missing")


@dataclass(frozen=True, slots=True)
class Inventory:
    """Complete denominator only if caller has exact pinned request membership."""

    law: str
    channel: str
    stage: str
    receipt_sha256: str
    targets: tuple[Target, ...]
    complete: bool

    def __post_init__(self):
        pin(self.receipt_sha256)
        if (
            self.law not in ("44fz", "223fz", "capital_repair")
            or self.channel not in _CHANNELS
            or self.stage not in _STAGES
            or type(self.complete) is not bool
        ):
            raise ValueError("invalid inventory scope")
        if (
            type(self.targets) is not tuple
            or any(type(t) is not Target or t.group != self.group for t in self.targets)
            or len(set(self.targets)) != len(self.targets)
        ):
            raise ValueError("invalid inventory membership")

    @property
    def group(self):
        return self.law, self.channel, self.stage


@dataclass(frozen=True, slots=True)
class Package:
    package_sha256: str
    receipt_sha256: str
    generation_sha256: str
    targets: tuple[Target, ...]
    inventory_verified: bool
    first_admitted_at: datetime | None

    def __post_init__(self):
        for digest in (
            self.package_sha256,
            self.receipt_sha256,
            self.generation_sha256,
        ):
            pin(digest)
        if type(self.inventory_verified) is not bool:
            raise ValueError("invalid package flags")
        if self.first_admitted_at is not None:
            utc(self.first_admitted_at)
        if (
            type(self.targets) is not tuple
            or (self.inventory_verified and not self.targets)
            or any(
                type(t) is not Target
                or t.stage != "attachment"
                or t.edition_sha256 is None
                for t in self.targets
            )
        ):
            raise ValueError("unbound package membership")
        if (
            len({t.cross_channel for t in self.targets}) != len(self.targets)
            or len({t.law for t in self.targets}) > 1
        ):
            raise ValueError("ambiguous package membership")


def rate(n, d):
    return {"numerator": n, "denominator": d, "ratio": n / d if d else None}


def percentile(values, p):
    return sorted(values)[ceil(len(values) * p) - 1] if values else None


def summarize(
    *,
    attempts,
    inventories,
    packages,
    window_start,
    as_of,
    scope_sha256,
    version_sha256,
):
    """Window-scoped descriptive metrics, never an authorization or live baseline."""
    utc(window_start)
    utc(as_of)
    pin(scope_sha256)
    pin(version_sha256)
    if as_of < window_start:
        raise ValueError("invalid report window")
    unique = {}
    receipt_owners = {}
    duplicates = 0
    for a in attempts:
        if (
            type(a) is not Attempt
            or not window_start <= a.admitted_at <= as_of
            or (a.finished_at is not None and a.finished_at > as_of)
        ):
            raise ValueError("attempt outside report window")
        if a.attempt_sha256 in unique:
            if unique[a.attempt_sha256] != a:
                raise ValueError("conflicting immutable attempt")
            duplicates += 1
            continue
        if a.receipt_sha256 in receipt_owners:
            raise ValueError("receipt shared across attempts")
        unique[a.attempt_sha256] = a
        receipt_owners[a.receipt_sha256] = a.attempt_sha256
    cohorts = {}
    for i in inventories:
        if type(i) is not Inventory or i.group in cohorts:
            raise ValueError("ambiguous request inventory")
        cohorts[i.group] = i
    grouped = defaultdict(list)
    by_target_generation = defaultdict(list)
    positives = set()
    original_pins = {}
    for a in unique.values():
        grouped[a.target.group].append(a)
        by_target_generation[a.target, a.generation_sha256].append(a)
        key = a.target.cross_channel, a.generation_sha256
        if a.result in {"verified_card", *_ORIGINAL}:
            positives.add(key)
        if a.result in _ORIGINAL:
            # Exact immutable edition/document identity may not name two byte sequences.
            k = a.target.cross_channel
            value = (a.original_sha256, a.original_size)
            if k in original_pins and original_pins[k] != value:
                raise ValueError("conflicting original evidence")
            original_pins[k] = value
    rows = []
    absence = Counter()
    for group in sorted(set(grouped) | set(cohorts)):
        records = grouped[group]
        observed = {a.target for a in records}
        inventory = cohorts.get(group)
        requested = set(inventory.targets) if inventory else set()
        if inventory and inventory.complete and not observed <= requested:
            raise ValueError("attempt outside complete inventory")
        denom = len(requested) if inventory and inventory.complete else None
        targets = observed | requested
        by_identity = defaultdict(list)
        for a in records:
            by_identity[a.target].append(a)
        cards = {a.target for a in records if a.result == "verified_card"}
        originals = {a.target for a in records if a.result in _ORIGINAL}
        reused = {a.target for a in records if a.result == "reused_original"}
        fresh = {a.target for a in records if a.result == "verified_original"}
        # Do not let an earlier generation establish currency for a later one.
        confirmed = set()
        for t, observations in by_identity.items():
            latest = max(a.admitted_at for a in observations)
            latest_generations = {
                a.generation_sha256 for a in observations if a.admitted_at == latest
            }
            if all(
                any(
                    a.current_revision_confirmed and a.generation_sha256 == generation
                    for a in observations
                )
                for generation in latest_generations
            ):
                confirmed.add(t)
        reasons = defaultdict(list)
        local_absence = Counter()
        for a in records:
            if a.reason is not None:
                reasons[a.reason].append(a)
            if a.absence_claim:
                if (
                    a.reason is not None
                    or (a.target.cross_channel, a.generation_sha256) in positives
                ):
                    local_absence["false"] += 1
                elif a.result == "explicit_empty":
                    local_absence["attested_empty"] += 1
                else:
                    local_absence["unknown"] += 1
        absence.update(local_absence)
        generations = sum(
            len({a.generation_sha256 for a in v}) - 1 for v in by_identity.values()
        )
        retries = sum(
            len(v) - len({a.generation_sha256 for a in v}) for v in by_identity.values()
        )
        rows.append(
            {
                "source": "eis",
                "law": group[0],
                "channel": group[1],
                "stage": group[2],
                "attempts": len(records),
                "attempted_distinct": len(observed),
                "known_requested_distinct": len(requested),
                "requested_denominator": denom,
                "inventory_receipt_sha256": inventory.receipt_sha256
                if inventory
                else None,
                "card_success": rate(len(cards), len(observed))
                if group[2] == "card"
                else None,
                "original_success": rate(len(originals), denom)
                if group[2] == "attachment"
                else None,
                "reuse": rate(len(reused), denom) if group[2] == "attachment" else None,
                "fresh_original_identities": len(fresh),
                "reused_original_identities": len(reused),
                "verified_original_bytes_distinct_identity": sum(
                    original_pins[t.cross_channel][1] for t in originals
                ),
                "repeat_attempts_within_window": retries,
                "new_generations_within_window": generations,
                "unconfirmed_revision": rate(len(observed - confirmed), len(observed)),
                "not_attempted_known": len(targets - observed),
                "access_failures": [
                    {
                        "reason": reason,
                        "events": len(v),
                        "affected_identities": len({a.target for a in v}),
                        "restriction": reason in _RESTRICTIONS,
                        "first_observed_utc": min(a.finished_at for a in v).isoformat(),
                        "last_observed_utc": max(a.finished_at for a in v).isoformat(),
                    }
                    for reason, v in sorted(reasons.items())
                ],
                "absence_claims": {
                    "false": local_absence["false"],
                    "attested_empty": local_absence["attested_empty"],
                    "unknown": local_absence["unknown"],
                    "total": sum(local_absence.values()),
                },
            }
        )
    completed = []
    incomplete = []
    unknown_inventory = 0
    unknown_start = 0
    seen_packages = set()
    package_receipts = []
    for p in packages:
        if type(p) is not Package or p.package_sha256 in seen_packages:
            raise ValueError("ambiguous package")
        seen_packages.add(p.package_sha256)
        package_receipts.append(("package", p.package_sha256, p.receipt_sha256))
        if not p.inventory_verified:
            unknown_inventory += 1
            continue
        if p.first_admitted_at is None or p.first_admitted_at < window_start:
            unknown_start += 1
            continue
        if p.first_admitted_at > as_of:
            raise ValueError("package admission outside report window")
        member_records = [
            by_target_generation[t, p.generation_sha256] for t in p.targets
        ]
        all_records = [a for v in member_records for a in v]
        start = p.first_admitted_at
        if any(a.admitted_at < start for a in all_records):
            raise ValueError("package admission later than member")
        ends = [
            min((a.finished_at for a in v if a.result in _ORIGINAL), default=None)
            for v in member_records
        ]
        if any(end is None for end in ends):
            incomplete.append((as_of - start).total_seconds())
        else:
            completed.append((max(ends) - start).total_seconds())
    cross_channels = defaultdict(set)
    for a in unique.values():
        cross_channels[a.target.cross_channel, a.generation_sha256].add(
            a.target.channel
        )
    receipt_pins = [
        ("attempt", a.attempt_sha256, a.receipt_sha256) for a in unique.values()
    ]
    receipt_pins += [
        ("inventory", ":".join(i.group), i.receipt_sha256) for i in cohorts.values()
    ]
    receipt_pins += package_receipts
    return {
        "schema": "eis_receipt_metrics_v1",
        "receipt_set_sha256": hashlib.sha256(
            json.dumps(sorted(receipt_pins), separators=(",", ":")).encode()
        ).hexdigest(),
        "cross_channel_additional_attempted_channels": sum(
            len(v) - 1 for v in cross_channels.values()
        ),
        "scope_sha256": scope_sha256,
        "version_sha256": version_sha256,
        "window_start_utc": window_start.isoformat(),
        "as_of_utc": as_of.isoformat(),
        "evidence_scope": "caller_attested_offline_receipts",
        "operational_baseline": None,
        "target": None,
        "unique_attempts": len(unique),
        "duplicate_replays": duplicates,
        "groups": rows,
        "false_absence": {
            "false": absence["false"],
            "attested_empty": absence["attested_empty"],
            "unknown": absence["unknown"],
            "total_claims": sum(absence.values()),
        },
        "package_latency_seconds": {
            "complete_count": len(completed),
            "p50": percentile(completed, 0.5),
            "p95": percentile(completed, 0.95),
            "right_censored_count": len(incomplete),
            "right_censored_elapsed_seconds": sorted(incomplete),
            "unknown_inventory_count": unknown_inventory,
            "unknown_start_count": unknown_start,
            "total_package_samples": len(seen_packages),
        },
    }


def _unique_object(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError("duplicate evidence key")
        value[key] = item
    return value


def _object(value, keys):
    if type(value) is not dict or set(value) != set(keys):
        raise ValueError("unexpected evidence fields")
    return value


def _array(value):
    if type(value) is not list:
        raise ValueError("evidence list required")
    return value


def _time(value):
    if type(value) is not str:
        raise ValueError("invalid evidence timestamp")
    t = datetime.fromisoformat(value)
    utc(t)
    if t.isoformat() != value:
        raise ValueError("noncanonical UTC timestamp")
    return t


def _target(value):
    return Target(
        **_object(
            value, ("law", "channel", "stage", "identity_sha256", "edition_sha256")
        )
    )


def normalize_access_failure(
    *,
    target,
    generation_sha256,
    attempt_sha256,
    receipt_sha256,
    admitted_at,
    observation,
    absence_claim=False,
):
    """Project a bound A01 observation without retaining challenge text or URL.

    Receipt integrity, admission and target identity are the caller's independent
    obligations; an observation alone cannot authorize an attempt or prove absence.
    """
    obs = _object(
        observation,
        (
            "schema",
            "reason",
            "channel",
            "stage",
            "observed_at_utc",
            "http_status",
            "body_sha256",
            "retry_not_before_utc",
            "absence_proven",
            "automatic_fallback_allowed",
        ),
    )
    if (
        type(target) is not Target
        or type(obs["schema"]) is not int
        or obs["schema"] != 1
    ):
        raise ValueError("invalid access observation")
    if obs["channel"] != target.channel or obs["stage"] != target.stage:
        raise ValueError("access observation scope mismatch")
    if (
        obs["absence_proven"] is not False
        or obs["automatic_fallback_allowed"] is not False
    ):
        raise ValueError("invalid access observation flags")
    status = obs["http_status"]
    if status is not None and (type(status) is not int or not 100 <= status <= 599):
        raise ValueError("invalid HTTP status")
    reason = obs["reason"]
    if type(reason) is not str or reason not in {r.value for r in AccessReason}:
        raise ValueError("invalid access reason")
    if reason in ("timeout", "transport_error", "tls_error") and status is not None:
        raise ValueError("access status mismatch")
    if reason == "http_other" and status in (None, 200, 403, 429, 503):
        raise ValueError("access status mismatch")
    if reason in ("http_403", "http_429", "http_503") and status != int(reason[-3:]):
        raise ValueError("access status mismatch")
    if status in (403, 429, 503) and reason not in (
        f"http_{status}",
        "anubis_challenge",
        "captcha_challenge",
    ):
        raise ValueError("access status mismatch")
    if obs["body_sha256"] is not None:
        pin(obs["body_sha256"])
    observed = _time(obs["observed_at_utc"])
    if (
        obs["retry_not_before_utc"] is not None
        and _time(obs["retry_not_before_utc"]) < observed
    ):
        raise ValueError("access clock mismatch")
    return Attempt(
        target,
        generation_sha256,
        attempt_sha256,
        receipt_sha256,
        admitted_at,
        observed,
        "failure",
        reason,
        absence_claim=absence_claim,
    )


def summarize_pinned_json(raw, expected_sha256):
    """Consume only explicit pinned, caller-attested normalized receipts."""
    pin(expected_sha256)
    if (
        type(raw) is not bytes
        or not 0 < len(raw) <= 16 * 1024 * 1024
        or hashlib.sha256(raw).hexdigest() != expected_sha256
    ):
        raise ValueError("input digest or size mismatch")
    value = _object(
        json.loads(raw, object_pairs_hook=_unique_object),
        (
            "schema",
            "source",
            "scope_sha256",
            "version_sha256",
            "window_start_utc",
            "as_of_utc",
            "attempts",
            "inventories",
            "packages",
        ),
    )
    if value["schema"] != "eis_normalized_receipts_v1" or value["source"] != "eis":
        raise ValueError("unsupported evidence schema")
    attempts = []
    for item in _array(value["attempts"]):
        record = _object(
            item,
            (
                "target",
                "generation_sha256",
                "attempt_sha256",
                "receipt_sha256",
                "admitted_at",
                "finished_at",
                "result",
                "reason",
                "original_sha256",
                "original_size",
                "current_revision_confirmed",
                "absence_claim",
            ),
        )
        attempts.append(
            Attempt(
                **{
                    **record,
                    "target": _target(record["target"]),
                    "admitted_at": _time(record["admitted_at"]),
                    "finished_at": None
                    if record["finished_at"] is None
                    else _time(record["finished_at"]),
                }
            )
        )
    inventories = []
    for item in _array(value["inventories"]):
        record = _object(
            item, ("law", "channel", "stage", "receipt_sha256", "targets", "complete")
        )
        inventories.append(
            Inventory(
                **{
                    **record,
                    "targets": tuple(_target(t) for t in _array(record["targets"])),
                }
            )
        )
    packages = []
    for item in _array(value["packages"]):
        record = _object(
            item,
            (
                "package_sha256",
                "receipt_sha256",
                "generation_sha256",
                "targets",
                "inventory_verified",
                "first_admitted_at",
            ),
        )
        packages.append(
            Package(
                **{
                    **record,
                    "targets": tuple(_target(t) for t in _array(record["targets"])),
                    "first_admitted_at": None
                    if record["first_admitted_at"] is None
                    else _time(record["first_admitted_at"]),
                }
            )
        )
    return {
        **summarize(
            attempts=attempts,
            inventories=inventories,
            packages=packages,
            window_start=_time(value["window_start_utc"]),
            as_of=_time(value["as_of_utc"]),
            scope_sha256=value["scope_sha256"],
            version_sha256=value["version_sha256"],
        ),
        "input_sha256": expected_sha256,
    }


def main():
    import argparse
    import os
    import stat

    parser = argparse.ArgumentParser(
        description="Offline EIS normalized receipt metrics (not operational baseline)"
    )
    parser.add_argument("--input", required=True)
    parser.add_argument("--sha256", required=True)
    args = parser.parse_args()
    try:
        # Never follow a final symlink or block on a FIFO/device. The digest pins
        # precisely the bytes read; no path is opened a second time.
        fd = os.open(args.input, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as handle:
            st = os.fstat(handle.fileno())
            if not stat.S_ISREG(st.st_mode) or not 0 < st.st_size <= 16 * 1024 * 1024:
                raise ValueError("invalid evidence file")
            raw = handle.read(16 * 1024 * 1024 + 1)
        result = summarize_pinned_json(raw, args.sha256)
    except (OSError, ValueError, TypeError, OverflowError, RecursionError):
        parser.exit(2, "Invalid or unverified offline evidence\n")
    print(json.dumps(result, sort_keys=True, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
