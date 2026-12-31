"""Explicitly selected finite WSF-07B pilot. This module does not grant access."""

import re
from datetime import timedelta

from . import workspace_successor as common

SCHEMA = "arvectum.tender.internal-procurement-access/3"
RECEIPT = "arvectum.tender.internal-procurement-activation/3"
PROFILE = "finite_exact_one_record"
PREFIX = "ARVECTUM_WSF07B_FINITE_"
MAX_WINDOW = timedelta(hours=1)


def need(condition, message):
    if not condition:
        raise ValueError(message)


def selection(values):
    """Read a closed, separately supplied selection; an empty selection is not a fallback."""
    expected = {PREFIX + k for k in common.SELECTION_NAMES} | {PREFIX + "PROFILE"}
    need(type(values) is dict and set(values) == expected and values[PREFIX + "PROFILE"] == PROFILE,
         "incomplete finite pilot selection")
    return common.selection({common.PREFIX + k: values[PREFIX + k] for k in common.SELECTION_NAMES})


def stamp(value):
    need(type(value) is str and re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|\+00:00)", value
    ) is not None, "finite pilot UTC timestamp required")
    return common.utc(value)


def verify(raw, pin, release, selected, read_private, now, legacy_deadline):
    """Intersect a new time-bounded owner selection with an exact historical scope.

    The historical manifest is only an upper bound on scope. The current
    receipt and its selected digest are required independently. This code
    verifies approved input; it cannot enroll a producer, create an owner
    decision, or issue a credential.
    """
    need(common.match(pin, r"[a-f0-9]{64}") and common.match(release, r"[a-f0-9]{40}") and
         common.digest(raw) == pin, "finite pilot release or policy pin mismatch")
    receipt_raw = read_private(selected["receipt_path"])
    old_raw = read_private(selected["legacy_path"])
    need(common.digest(receipt_raw) == selected["receipt_sha256"] and
         common.digest(old_raw) == selected["legacy_manifest_sha256"], "finite pilot evidence pin mismatch")
    p, receipt, old = map(common.strict_json, (raw, receipt_raw, old_raw))
    need(type(p) is dict and set(p) == common.FIELDS | {"admission_mode"} and p["schema"] == SCHEMA and
         p["admission_mode"] == PROFILE and p["draft_blob"] == selected["contract_blob"] and
         p["source_release"] == release, "finite pilot policy mismatch")
    need(type(old) is dict and set(old) == common.FIELDS and old["schema"] == common.LEGACY_SCHEMA and
         old["draft_blob"] == common.LEGACY_DRAFT and common.match(old["source_release"], r"[a-f0-9]{40}"),
         "finite pilot legacy anchor mismatch")
    old_start, old_end = common.utc(old["starts_at"]), common.utc(old["expires_at"])
    need(old_start < old_end <= legacy_deadline and old_end - old_start <= timedelta(days=30),
         "finite pilot legacy interval mismatch")
    start, end = stamp(p["starts_at"]), stamp(p["expires_at"])
    need(now.utcoffset() == timedelta(0) and old_end <= start <= now < end and
         timedelta(0) < end - start <= MAX_WINDOW, "finite pilot not within its exact window")
    old_ids, ids = old["deal_ids"], p["deal_ids"]
    need(type(old_ids) is list and 1 <= len(old_ids) <= 21 and
         all(common.match(i, r"DL-[A-Za-z0-9-]{1,60}") for i in old_ids) and len(set(old_ids)) == len(old_ids) and
         type(ids) is list and len(ids) == 1 and common.match(ids[0], r"DL-[A-Za-z0-9-]{1,60}") and ids[0] in old_ids,
         "finite pilot must select one identity already in the anchor")
    need(common.match(old["binding_id"], r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}") and
         common.match(old["database_binding"], r"[a-f0-9]{64}") and
         all(p[k] == old[k] for k in ("binding_id", "database_binding")),
         "finite pilot source binding changed")
    need(common.match(old["token_sha256"], r"[a-f0-9]{64}") and common.match(p["token_sha256"], r"[a-f0-9]{64}") and
         p["token_sha256"] != old["token_sha256"], "finite pilot requires separately bound access")
    expected = {
        "schema": RECEIPT, "decision": selected["decision"], "producer_release": release,
        "producer_contract_blob": selected["contract_blob"], "producer_policy_sha256": pin,
        "consumer_policy_sha256": selected["consumer_policy_sha256"],
        "legacy_manifest_sha256": selected["legacy_manifest_sha256"], "admitted_count": 1,
        "admission_mode": PROFILE, "starts_at": p["starts_at"], "expires_at": p["expires_at"],
    }
    need(type(receipt) is dict and type(receipt.get("admitted_count")) is int and receipt == expected,
         "finite pilot receipt mismatch")
    return p, start, end
