"""Exact, revocable successor selection; no authority created by this module."""
import hashlib
import json
import re
from datetime import datetime, timedelta

LEGACY_SCHEMA = "arvectum.tender.internal-procurement-access/1"
SCHEMA = "arvectum.tender.internal-procurement-access/2"
RECEIPT = "arvectum.tender.internal-procurement-activation/2"
LEGACY_DRAFT = "9c0f7caa552613ab598d9de05b819524a74e8c73"
FIELDS = {"schema", "draft_blob", "binding_id", "source_release",
          "database_binding", "deal_ids", "starts_at", "expires_at", "token_sha256"}
HEADER = "x-arvectum-wsf07b-successor"
PREFIX = "ARVECTUM_WORKSPACE_PROCUREMENT_"
SELECTION_NAMES = {
    "CONTRACT_BLOB": "contract_blob", "RECEIPT_SHA256": "receipt_sha256",
    "LEGACY_MANIFEST_SHA256": "legacy_manifest_sha256",
    "CONSUMER_POLICY_SHA256": "consumer_policy_sha256", "DECISION": "decision",
    "RECEIPT": "receipt_path", "LEGACY_MANIFEST": "legacy_path",
}


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def match(value, pattern):
    return type(value) is str and re.fullmatch(pattern, value) is not None


def strict_json(raw):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError("duplicate document key")
            result[key] = value
        return result

    def reject(_):
        raise ValueError("nonfinite JSON")

    return json.loads(raw, object_pairs_hook=pairs, parse_constant=reject)


def selection(exports):
    selected = {field: exports[PREFIX + name] for name, field in SELECTION_NAMES.items()
                if PREFIX + name in exports}
    if not selected:
        return None
    if set(selected) != set(SELECTION_NAMES.values()):
        raise ValueError("incomplete successor selection")
    if (not match(selected["contract_blob"], r"[0-9a-f]{40}")
            or selected["contract_blob"] == LEGACY_DRAFT
            or not match(selected["decision"], r"[A-Z0-9-]{12,160}")
            or any(not match(selected[k], r"[0-9a-f]{64}")
                   for k in ("receipt_sha256", "legacy_manifest_sha256", "consumer_policy_sha256"))
            or any(not selected[k] for k in ("receipt_path", "legacy_path"))):
        raise ValueError("invalid successor selection")
    return selected


def wire(release, manifest_pin, selected):
    return ":".join(("2", release, selected["contract_blob"], manifest_pin,
                     selected["consumer_policy_sha256"]))


def utc(value):
    if type(value) is not str:
        raise ValueError("explicit UTC timestamp required")
    result = datetime.fromisoformat(value)
    if result.utcoffset() != timedelta(0):
        raise ValueError("UTC required")
    return result


def validate(raw, pin, release, selected, read_private, now):
    """Re-read exact selected receipt and prior manifest on every authorization.

    OS retains active grant/project checks; source retains bearer and DB checks.
    Removing or altering any selected source document denies admission.
    """
    if not match(pin, r"[0-9a-f]{64}") or not match(release, r"[0-9a-f]{40}"):
        raise ValueError("release pins required")
    if digest(raw) != pin:
        raise ValueError("manifest pin mismatch")
    receipt_raw = read_private(selected["receipt_path"])
    old_raw = read_private(selected["legacy_path"])
    if (digest(receipt_raw) != selected["receipt_sha256"]
            or digest(old_raw) != selected["legacy_manifest_sha256"]):
        raise ValueError("successor evidence pin mismatch")
    d, receipt, old = map(strict_json, (raw, receipt_raw, old_raw))
    if (type(d) is not dict or set(d) != FIELDS | {"admission_mode"}
            or d["schema"] != SCHEMA or d["draft_blob"] != selected["contract_blob"]
            or d["source_release"] != release or d["admission_mode"] != "standing_revocable"
            or d["expires_at"] is not None):
        raise ValueError("successor manifest mismatch")
    if (type(old) is not dict or set(old) != FIELDS or old["schema"] != LEGACY_SCHEMA
            or old["draft_blob"] != LEGACY_DRAFT
            or not match(old["source_release"], r"[0-9a-f]{40}")):
        raise ValueError("legacy anchor mismatch")
    old_start, old_end = utc(old["starts_at"]), utc(old["expires_at"])
    if not old_start < old_end <= utc("2026-12-17T09:35:36.060836+00:00") or old_end-old_start > timedelta(days=30):
        raise ValueError("legacy interval mismatch")
    start = utc(d["starts_at"])
    if now.utcoffset() != timedelta(0) or not old_start <= start <= now:
        raise ValueError("successor not effective")
    for doc in (d, old):
        ids = doc["deal_ids"]
        if (type(ids) is not list or len(ids) != 12
                or any(not match(i, r"DL-[A-Za-z0-9-]{1,60}") for i in ids)
                or len(set(ids)) != 12
                or not match(doc["database_binding"], r"[0-9a-f]{64}")
                or not match(doc["token_sha256"], r"[0-9a-f]{64}")
                or not match(doc["binding_id"], r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}")):
            raise ValueError("historical scope mismatch")
    if any(d[k] != old[k] for k in ("binding_id", "database_binding", "token_sha256")) or set(d["deal_ids"]) != set(old["deal_ids"]):
        raise ValueError("successor scope changed")
    expected = {
        "schema": RECEIPT, "decision": selected["decision"],
        "producer_release": release, "producer_contract_blob": selected["contract_blob"],
        "producer_policy_sha256": pin, "consumer_policy_sha256": selected["consumer_policy_sha256"],
        "legacy_manifest_sha256": selected["legacy_manifest_sha256"],
        "admitted_count": 12, "excluded_count": 9,
        "admission_mode": "standing_revocable", "expires_at": None,
    }
    if (type(receipt) is not dict
            or type(receipt.get("admitted_count")) is not int
            or type(receipt.get("excluded_count")) is not int
            or receipt != expected):
        raise ValueError("successor receipt mismatch")
    return d, start
