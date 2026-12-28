"""Pure candidate projection from already acquired procurement evidence, no I/O.

No repository, credentials, provider/LLM call, or owner command. The caller
must verify source/revision admission and validate each assertion against the
existing analysis service. This function cannot grant admission.
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation

from .analysis_catalog_contract import V11_SHA, decode_catalog

CATALOG_SHA = V11_SHA
CATALOG_VERSION = "1.1.0"
SHA = re.compile(r"[0-9a-f]{64}\Z")
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}\Z")
NOTICE = {
    "procurement_title": ("procedure.title", "purchaseObjectInfo"),
    "application_deadline": ("procedure.deadline_at", "endDT"),
    "nmck": ("economics.nmc", "maxPrice"),
}
POSITION = {
    "original_name": "position.name",
    "quantity": "position.quantity",
    "unit_original": "position.unit",
    "okpd2": "position.code",
}


def _require(ok):
    if not ok:
        raise ValueError("analysis prefill evidence not verified")


def _digest(value):
    return hashlib.sha256(
        json.dumps(
            value,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
            allow_nan=False,
        ).encode()
    ).hexdigest()


def _pin(value):
    _require(type(value) is str and SHA.fullmatch(value) is not None)
    return value


def _id(value):
    _require(type(value) is str and ID.fullmatch(value) is not None)
    return value


def _utc(value):
    _require(
        type(value) is str
        and not value.endswith("-00:00")
        and re.fullmatch(
            r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})",
            value,
        )
    )
    dt = datetime.fromisoformat(value)
    _require(
        dt.tzinfo is not None
        and dt.utcoffset() is not None
        and abs(dt.utcoffset()) <= timedelta(hours=14)
    )
    return dt.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _finite_decimal(value):
    _require(type(value) in (str, int))
    try:
        number = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError("invalid source decimal") from exc
    _require(
        number.is_finite()
        and number >= 0
        and number.as_tuple().exponent >= -6
        and number <= Decimal("1e18")
    )
    return "0" if number == 0 else format(number.normalize(), "f")


def _money_rub(excerpt):
    value = Decimal(_finite_decimal(excerpt)) * 100
    _require(value == value.to_integral_value() and value <= 10**15)
    return {"minor": int(value), "currency": "RUB"}


def catalog_identity(raw):
    sha, data = decode_catalog(raw)
    return data["catalog_version"], sha


def catalog(raw):
    _, data = decode_catalog(raw)
    return {r["id"]: r for r in data["fields"]}


def _address(fields, field_id, item_id):
    f = fields[field_id]
    _require(
        (f["cardinality"] == "SCALAR" and item_id is None)
        or (
            f["cardinality"] == "ITEM"
            and _id(item_id)
            and not item_id.startswith("manual:")
        )
    )
    return f


def _held_rows(held, ref_id):
    raw = held.get(ref_id)
    return (
        [raw]
        if type(raw) is dict
        else raw
        if type(raw) is list and len(raw) <= 32
        else []
    )


def _bound_ref(held, ref_id, *, revision, observed_at, field_id, item_id, state, value):
    """A trusted upstream witness binds exact field/value/source locator.

    The hash is evidence identity, not authority; service still checks
    ExtractionPrincipal and exact assertion digest. No guessing from a
    report display's KNOWN label.
    """
    matches = [
        ref
        for ref in _held_rows(held, ref_id)
        if type(ref) is dict
        and ref.get("field_id") == field_id
        and ref.get("item_id") == item_id
        and ref.get("fact_sha256") == _digest({"state": state, "value": value})
    ]
    _require(len(matches) == 1)
    return _source_ref(matches[0].get("evidence"), revision, observed_at)


def _source_ref(evidence, revision, observed_at):
    _require(
        type(evidence) is dict
        and evidence.get("kind") in ("SOURCE_DOCUMENT", "SOURCE_RECORD")
        and evidence.get("source_revision") == revision
        and _id(evidence.get("ref_id"))
        and _pin(evidence.get("artifact_sha256"))
        and type(evidence.get("locator")) is str
        and 0 < len(evidence["locator"]) <= 512
        and "://" not in evidence["locator"]
        and not evidence["locator"].startswith("/")
        and "\\" not in evidence["locator"]
        and ".." not in evidence["locator"].split("/")
        and "%" not in evidence["locator"]
        and not any(
            unicodedata.category(c).startswith("C") for c in evidence["locator"]
        )
        and datetime.fromisoformat(_utc(evidence["observed_at_utc"]))
        <= datetime.fromisoformat(observed_at)
    )
    allowed = {
        "kind",
        "ref_id",
        "artifact_sha256",
        "locator",
        "source_revision",
        "observed_at_utc",
    }
    _require(set(evidence) == allowed)
    original_clock = evidence["observed_at_utc"]
    _require(datetime.fromisoformat(original_clock).utcoffset() == timedelta(0))
    return dict(evidence, observed_at_utc=_utc(original_clock))


def _assertion(
    field_id, item_id, state, value, origin, verification, refs, revision, at, note=None
):
    content = {
        "origin": origin,
        "state": state,
        "value": value,
        "verification": verification,
        "evidence_refs": refs,
        "source_revision": revision,
        "observed_at_utc": at,
        "note": note,
    }
    return dict(
        assertion_id="prefill:" + _digest([field_id, item_id, content]), **content
    )


def project(
    *,
    catalog_raw,
    report,
    source_revision,
    observed_at_utc,
    held_source_refs,
    validate_value,
    structured=(),
    ai=(),
    historical=(),
    admitted_parent_ids=(),
):
    """Return candidate assertion groups; missing/unverified fields never clear prior values.

    validate_value(field_metadata, value) is the existing backend typed-value
    validator, injected by an integration caller. Structured/AI/historical
    candidate inputs are bounded dictionaries, never raw documents/chat.
    """
    fields = catalog(catalog_raw)
    version, catalog_sha = catalog_identity(catalog_raw)
    rev = _pin(source_revision)
    at = _utc(observed_at_utc)
    _require(
        callable(validate_value)
        and type(report) is dict
        and type(held_source_refs) is dict
    )
    _require(
        all(
            type(x) in (tuple, list) and len(x) <= 2048
            for x in (structured, ai, historical)
        )
    )
    _require(len(held_source_refs) <= 10000)
    groups, canonical, rejects = {}, {}, []
    parents = frozenset(_id(x) for x in admitted_parent_ids)

    def emit(c, mode):
        fid = c.get("field_id")
        iid = c.get("item_id")
        try:
            _require(type(c) is dict and fid in fields)
            f = _address(fields, fid, iid)
            state = c.get("state", "KNOWN")
            value = c.get("value")
            _require(
                state in ("KNOWN", "NOT_APPLICABLE")
                and (state == "KNOWN") == (value is not None)
            )
            if state == "KNOWN":
                validated = validate_value(f, value)
                _require(
                    type(validated) is type(value)
                    and _digest(validated) == _digest(value)
                )
                if f.get("unit") == "day_of_month":
                    _require(type(value) is int and 1 <= value <= 31)
                if f.get("unit") == "rank":
                    _require(type(value) is int and 1 <= value <= 10**18)
                if f.get("unit") == "percent":
                    _require(Decimal(value) <= 100)
            refs = c.get("source_refs", ())
            if mode == "declared":
                _require(
                    type(refs) in (list, tuple)
                    and 0 < len(refs) <= 16
                    and len(set(refs)) == len(refs)
                )
                evidence = [
                    _bound_ref(
                        held_source_refs,
                        rid,
                        revision=rev,
                        observed_at=at,
                        field_id=fid,
                        item_id=iid,
                        state=state,
                        value=value,
                    )
                    for rid in refs
                ]
                origin, verification, note = "DECLARED", "VERIFIED", None
                _require(f.get("read_only_origin") != "AI_ASSESSMENT")
            else:
                _require(
                    mode in ("ai", "historical")
                    and not f.get("canonical_projection")
                    and f.get("read_only_origin") != "SOURCE_OBSERVATION"
                    and (mode == "ai" or f.get("read_only_origin") != "AI_ASSESSMENT")
                )
                ids = c.get("parent_assertion_ids")
                _require(
                    type(ids) is list
                    and 0 < len(ids) <= 16
                    and len(set(ids)) == len(ids)
                    and all(_id(x) in parents for x in ids)
                )
                # AI/historical results are derived, not declarations. Source
                # witness remains in separately admitted parent assertions.
                rule = (
                    "existing-analysis-ai/1"
                    if mode == "ai"
                    else "historical-assistant-analysis/1"
                )
                evidence = [
                    {
                        "kind": "DERIVATION",
                        "ref_id": "derivation:" + _digest([rule, ids]),
                        "artifact_sha256": None,
                        "locator": None,
                        "source_revision": rev,
                        "observed_at_utc": at,
                        "derivation_rule": rule,
                        "parent_assertion_ids": ids,
                    }
                ]
                if mode == "ai":
                    _require(
                        type(refs) in (list, tuple)
                        and 0 < len(refs) <= 15
                        and len(set(refs)) == len(refs)
                    )
                    for rid in refs:
                        held = _held_rows(held_source_refs, rid)
                        e = {
                            _digest(x["evidence"]): x["evidence"]
                            for x in held
                            if type(x) is dict and type(x.get("evidence")) is dict
                        }
                        _require(len(e) == 1)
                        evidence.append(_source_ref(next(iter(e.values())), rev, at))
                origin, verification = "INFERRED", "UNVERIFIED"
                note = (
                    "Assistant-derived historical observation; not an original source"
                    if mode == "historical"
                    else "Existing AI analysis; not a verified declared fact"
                )
            _require(len({e["ref_id"] for e in evidence}) == len(evidence))
            a = _assertion(
                fid, iid, state, value, origin, verification, evidence, rev, at, note
            )
            target = canonical if f.get("canonical_projection") else groups
            bucket = target.setdefault((fid, iid), {})
            _require(a["assertion_id"] in bucket or len(bucket) < 64)
            bucket[a["assertion_id"]] = a
        except (ValueError, TypeError, KeyError, ArithmeticError, AttributeError):
            # No payload, raw source, credential or guessed field in diagnostics.
            rejects.append(
                {
                    "field_id": fid if type(fid) is str and fid in fields else None,
                    "reason": "UNVERIFIED_OR_UNSUPPORTED",
                }
            )

    proof = report.get("_verified_notice_facts")
    if (
        type(proof) is dict
        and re.fullmatch(r"[0-9]{19}", str(proof.get("registry_number", "")))
        and proof.get("registry_number") == report.get("procurement_number")
    ):
        file_id = proof.get("file_id")
        if type(file_id) is str and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", file_id):
            vals = proof.get("values")
            if type(vals) is dict:
                for key, (fid, tag) in NOTICE.items():
                    if key not in vals:
                        continue
                    try:
                        value = vals[key]
                        if key == "application_deadline":
                            value = _utc(value)
                        elif key == "nmck":
                            value = _money_rub(value)
                        emit(
                            {
                                "field_id": fid,
                                "item_id": None,
                                "value": value,
                                "source_refs": [f"eis-xml:{file_id}:{tag}"],
                            },
                            "declared",
                        )
                    except (ValueError, TypeError, ArithmeticError):
                        rejects.append(
                            {"field_id": fid, "reason": "UNVERIFIED_OR_UNSUPPORTED"}
                        )
    rows = report.get("line_items", [])
    if type(rows) is list and len(rows) <= 2048:
        for row in rows:
            if type(row) is not dict:
                continue
            iid = row.get("stable_item_id")
            refs = row.get("evidence_ids")
            if type(refs) is not list:
                continue
            for key, fid in POSITION.items():
                if row.get(key) is None:
                    continue
                try:
                    value = row[key]
                    if key == "quantity":
                        value = _finite_decimal(value)
                    # An evidence ID can be shared by the row; select only
                    # exact field/value witnesses, never a generic row label.
                    exact = [
                        r
                        for r in refs
                        if any(
                            type(w) is dict
                            and w.get("field_id") == fid
                            and w.get("item_id") == iid
                            for w in _held_rows(held_source_refs, r)
                        )
                    ]
                    emit(
                        {
                            "field_id": fid,
                            "item_id": iid,
                            "value": value,
                            "source_refs": exact,
                        },
                        "declared",
                    )
                except (ValueError, TypeError, ArithmeticError):
                    rejects.append(
                        {"field_id": fid, "reason": "UNVERIFIED_OR_UNSUPPORTED"}
                    )
    for candidates, mode in (
        (structured, "declared"),
        (ai, "ai"),
        (historical, "historical"),
    ):
        for c in candidates:
            if type(c) is dict:
                emit(c, mode)

    def pack(data):
        return [
            {"field_id": k[0], "item_id": k[1], "assertions": list(v.values())}
            for k, v in sorted(data.items(), key=lambda kv: (kv[0][0], kv[0][1] or ""))
        ]

    # No explicit unknown replacement: UI projects absent as UNKNOWN, while
    # the backend retains previous admitted verified evidence/owner override.
    return {
        "catalog_version": version,
        "catalog_sha256": catalog_sha,
        "source_revision": rev,
        "extraction_candidates": pack(groups),
        "canonical_observations": pack(canonical),
        "unresolved_scalar_fields": sorted(
            fid
            for fid, f in fields.items()
            if f["cardinality"] == "SCALAR"
            and (fid, None) not in groups
            and (fid, None) not in canonical
        ),
        "rejected": rejects,
    }
