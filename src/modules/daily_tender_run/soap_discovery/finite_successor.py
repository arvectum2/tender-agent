"""Narrow, separately admitted successor: same legacy 77/78 source types."""

from datetime import UTC, date, datetime
from pathlib import Path

from src.modules.daily_tender_run.soap_discovery.resumable import (
    CollectionHold,
    directory,
    read,
)
from src.modules.daily_tender_run.soap_discovery.soap_projection import digest

SUCCESSOR_START = date(2026, 12, 29)
SUCCESSOR_END = date(2026, 12, 30)
SUCCESSOR_CUTOFF = datetime(2027, 1, 2, tzinfo=UTC)


def scope(p, legacy):
    return (
        legacy
        if "successor" not in p
        else (
            SUCCESSOR_START,
            SUCCESSOR_END,
            SUCCESSOR_CUTOFF,
        )
    )


def predecessor(p, home):
    if "successor" not in p:
        return None
    s = p["successor"]
    if (
        type(s) is not dict
        or set(s) != {"schema", "home", "hold_sha256", "policy_sha256", "latest_sha256"}
        or s["schema"] != "tender.dtr-77-78-successor-20261229-30/1"
    ):
        raise CollectionHold("successor_scope")
    old = Path(s["home"])
    directory(old)
    if old == home or old.is_relative_to(home) or home.is_relative_to(old):
        raise CollectionHold("successor_home")
    return old


def preserved(p, home):
    old = predecessor(p, home)
    if old is None:
        return
    s = p["successor"]
    for filename, key in (
        ("HOLD", "hold_sha256"),
        ("policy.json", "policy_sha256"),
        ("latest.json", "latest_sha256"),
    ):
        if digest(read(old / filename, 65536)) != s[key]:
            raise CollectionHold("successor_predecessor_changed")
    # A successor must never reopen the existing queue or overwrite its data.
    import json

    prior = json.loads(read(old / "policy.json", 65536))
    if p["governor"] != prior["governor"]:
        raise CollectionHold("successor_governor_changed")
    for name in ("queue_root", "reports_root"):
        new, previous = Path(p[name]), Path(prior[name])
        directory(new)
        directory(previous)
        if (
            new == previous
            or new.is_relative_to(previous)
            or previous.is_relative_to(new)
        ):
            raise CollectionHold("successor_storage_overlap")


def admission(p, home, policy_pin, approval_pin):
    """Separate externally approved native gate; never issued by this module."""
    if "successor" not in p:
        if approval_pin is not None:
            raise CollectionHold("unexpected_successor_admission")
        return
    preserved(p, home)
    if approval_pin is None:
        raise CollectionHold("successor_admission_required")
    raw = read(home / "SUCCESSOR-ADMISSION.json", 4096)
    if digest(raw) != approval_pin:
        raise CollectionHold("successor_admission_identity")
    import json

    value = json.loads(raw)
    if value != {
        "schema": "tender.dtr-successor-activation/1",
        "policy_sha256": policy_pin,
        "predecessor_hold_sha256": p["successor"]["hold_sha256"],
        "first_day": SUCCESSOR_START.isoformat(),
        "last_day": SUCCESSOR_END.isoformat(),
        "vendor_cutoff_utc": SUCCESSOR_CUTOFF.isoformat(),
        "authority": "EXTERNALLY_REVIEWED_AND_OWNER_APPROVED_EXACT_SUCCESSOR",
    }:
        raise CollectionHold("successor_admission_scope")
