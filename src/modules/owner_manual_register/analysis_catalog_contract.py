"""Frozen append-only catalogue identities; pure decoding, no admission authority."""

import hashlib
import json

V11_SHA = "d6be20c906b5acd4f74fcca6d56544430fa92fb85d90c16f8a24611f9cb70eeb"
V12_SHA = "f170c8005753ee845edc63ae3f0d5212eedcec42be4077d55834f83ef00432a0"
VERSIONS = {V11_SHA: ("1.1.0", 145), V12_SHA: ("1.2.0", 175)}
NEGATIVE_FIELDS = frozenset(
    {
        "economics.margin",
        "economics.profit_estimate",
        "economics.profit_margin_pct",
        "economics.return_on_cost_pct",
    }
)


def decode_catalog(raw):
    if type(raw) is not bytes or not 0 < len(raw) <= 512 * 1024:
        raise ValueError("invalid catalog bytes")
    sha = hashlib.sha256(raw).hexdigest()
    if sha not in VERSIONS:
        raise ValueError("unrecognized catalog identity")
    version, count = VERSIONS[sha]
    data = json.loads(raw)
    if (
        data["schema"] != "ta.procurement-analysis-catalog/1"
        or data["catalog_version"] != version
        or data["field_count"] != count
        or len(data["fields"]) != count
        or len({i["id"] for i in data["fields"]}) != count
    ):
        raise ValueError("catalog envelope drift")
    return sha, data


def verify_append_only(old_raw, new_raw):
    old_sha, old = decode_catalog(old_raw)
    new_sha, new = decode_catalog(new_raw)
    if (
        old_sha != V11_SHA
        or new_sha != V12_SHA
        or new["fields"][:145] != old["fields"]
        or any(old[key] != new[key] for key in ("schema", "storage_states", "origins"))
        or any(new["groups"].get(k) != v for k, v in old["groups"].items())
    ):
        raise ValueError("catalog append-only proof failed")
    return True


def catalog_compatible_predecessor(current_sha, previous_sha):
    """Recognize exact current/known historical receipt identity; never wildcard."""
    return current_sha in VERSIONS and (
        previous_sha == current_sha
        or (current_sha == V12_SHA and previous_sha == V11_SHA)
    )
